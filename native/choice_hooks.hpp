// The dialogue choice's half that reads and writes the running game. dinput8.cpp
// includes it once, after its dialogue helpers; choice_hold.hpp holds the rules
// and can be tested without the game. Everything here that writes to the window
// runs inside the UI step, on the game's UI thread.
#include "choice_hold.hpp"

template <class T> static json optional_json(const std::optional<T> &value);

static neur::ChoiceHold choice_hold;   // under dialogue_mutex
static neur::ChoiceLease choice_lease; // under dialogue_mutex
static std::atomic<bool> choice_hook_installed{};
static std::atomic<bool> choice_hold_ready{}; // that hook, and the highlight function is the known one

static uintptr_t dialogue_window() { return exe_base + build->message_manager; }
static std::optional<neur::ChoiceWindow> dialogue_choice_window() {
  if (!build)
    return std::nullopt;
  return neur::read_choice_window(dialogue_window(), [](uintptr_t address, auto &value) {
    return read_at(address, value);
  });
}

// The bridge's word on the choice, or the end of it with `lease_ms` 0. A choice
// can be open in any game mode, so this does not depend on the Pod's lease.
static void lease_choice(const json &control, uint32_t lease_ms) {
  neur::ChoiceLease lease;
  lease.menu = control.value("choice_menu", uint64_t{});
  lease.expires = now_ms() + lease_ms;
  if (control.contains("choice_option") && control["choice_option"].is_number_integer())
    lease.option = control["choice_option"].get<int>();
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  choice_lease = lease_ms ? lease : neur::ChoiceLease{};
}
static void clear_choice() {
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  choice_lease = {};
}

// After an error in one of the two hooks: the human confirms again.
static void release_choice() noexcept {
  try {
    std::optional<int32_t> back_close;
    {
      std::lock_guard<std::mutex> lock(dialogue_mutex);
      choice_lease = {};
      back_close = choice_hold.release();
    }
    if (back_close)
      write_at(dialogue_window() + 0x35c, *back_close);
  } catch (...) {
  }
}

// The dialogue choice on screen, or null. Under dialogue_mutex, so that the
// window's state and the option texts belong together.
static json choice_json() {
  const auto window = dialogue_choice_window();
  const auto open = window ? choice_menu.observe(*window) : std::nullopt;
  if (!open)
    return nullptr;
  return {{"menu", open->menu},
          {"question", open->question},
          {"options", open->options},
          {"cursor", optional_json(open->cursor)},
          {"confirm_delay", optional_json(open->confirm_delay)},
          {"closes_in", optional_json(open->closes_in)},
          {"hold", choice_hold.name(open->menu)}};
}

// Put the cursor on an option as the game's cursor function (977ee0) does. Only
// the highlight function the address table names is called.
static void move_choice_cursor(uintptr_t window, int32_t cursor, int32_t base) {
  using Highlight = void(WINAPI *)(void *, int32_t);
  constexpr uint32_t highlight_slot = 0xe8;
  uintptr_t vtable{}, function{};
  if (write_at(window + 0x168, cursor) && read_at(window, vtable) &&
      read_at(vtable + highlight_slot, function) &&
      function == exe_base + build->choice_highlight)
    reinterpret_cast<Highlight>(function)(reinterpret_cast<void *>(window), cursor - base);
}

// Before the message windows run: who the choice belongs to in this frame.
static void run_choice() {
  const auto window = dialogue_choice_window();
  if (!window)
    return;
  neur::ChoiceStep step;
  std::optional<int32_t> back_close;
  {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    const auto open = choice_menu.observe(*window);
    if (!open) {
      choice_hold.frame(open, false, false, {}, 0);
      return;
    }
    neur::ChoiceFacts facts;
    facts.hooked = enable_pod_control && choice_hold_ready.load();
    facts.read = read_at(exe_base + build->choice_recorder, facts.recorder) &&
                 read_at(exe_base + build->phase, facts.phase) &&
                 read_at(exe_base + build->text_language, facts.language);
    const std::string before = choice_hold.name(open->menu);
    choice_hold.frame(open, neur::choice_holdable(facts),
                      (GetAsyncKeyState(VK_F8) & 0x8000) != 0, choice_lease, now_ms());
    if (const std::string after = choice_hold.name(open->menu); after != before)
      log_line("dialogue choice " + std::to_string(open->menu) + " " + after);
    int32_t value{};
    if (read_at(dialogue_window() + 0x35c, value))
      back_close = choice_hold.back_close(value);
    // Without a time limit the confirm check moves the cursor.
    if (window->closes_in >= 0)
      step = choice_hold.step(*window, open->menu, now_ms());
  }
  // Outside the lock: the highlight function may draw text.
  if (back_close)
    write_at(dialogue_window() + 0x35c, *back_close);
  if (step.cursor)
    move_choice_cursor(dialogue_window(), *step.cursor, window->base);
}

// The dialogue window's confirm check, after the game moved the cursor: nothing
// leaves the answer to the game, else the answer to give without asking it.
static std::optional<bool> answer_choice() {
  const auto window = dialogue_choice_window();
  if (!window || !window->choosing())
    return std::nullopt;
  neur::ChoiceStep step;
  std::optional<int32_t> back_close;
  {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    const auto open = choice_menu.observe(*window);
    if (!open)
      return std::nullopt;
    step = choice_hold.step(*window, open->menu, now_ms());
    if (step.confirm == neur::ChoiceStep::Confirm::accept)
      back_close = choice_hold.free_back_close();
  }
  if (step.confirm == neur::ChoiceStep::Confirm::game)
    return std::nullopt;
  if (step.cursor)
    move_choice_cursor(dialogue_window(), *step.cursor, window->base);
  if (back_close)
    write_at(dialogue_window() + 0x35c, *back_close);
  return step.confirm == neur::ChoiceStep::Confirm::accept;
}

// The message windows' choice-confirm check is true when the player confirms the
// option under the cursor. The dialogue window is the static
// cUINormalMessageWindow; +170 is 5 while it shows a choice, +160 holds the
// option count, +164 the base index and +168 the cursor (-1 before a move).
using ChoiceConfirm = uint64_t(WINAPI *)(void *);
static ChoiceConfirm original_choice_confirm{};
static uint64_t choice_confirm_unguarded(void *window, uint64_t &result_out, bool &called) {
  const bool dialogue = reinterpret_cast<uintptr_t>(window) == dialogue_window();
  const auto hers = dialogue ? answer_choice() : std::nullopt;
  const auto result = result_out = hers ? uint64_t{*hers} : original_choice_confirm(window);
  called = true;
  if (!result || !dialogue)
    return result;
  const auto shown = dialogue_choice_window();
  if (!shown || !shown->choosing())
    return result;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  const auto chosen = choice_menu.take(*shown);
  log_line("choice confirmed by=" + std::string(hers ? "neuro" : "human") +
           " count=" + std::to_string(shown->count) + " base=" + std::to_string(shown->base) +
           " cursor=" + std::to_string(shown->cursor) +
           " text=" + (chosen ? *chosen : std::string("(unmatched)")));
  if (!chosen)
    return result;
  std::string dialogue_id;
  push_dialogue("cho-", "", *chosen, dialogue_id, choice_menu.menu());
  observe_text(build->choice_confirm, *chosen, "choice_confirmed", dialogue_id);
  return result;
}
static uint64_t WINAPI choice_confirm_hook(void *window) {
  uint64_t result{};
  bool called = false;
  try {
    return choice_confirm_unguarded(window, result, called);
  } catch (...) {
    note_hook_error("choice confirm");
    release_choice();
  }
  return called ? result : original_choice_confirm(window);
}
