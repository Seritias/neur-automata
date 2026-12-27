// The dialogue choice's half that reads and writes the running game. dinput8.cpp
// includes it once, after its dialogue helpers; choice_hold.hpp holds the rules
// and can be tested without the game. Everything here that writes to the window
// runs inside the UI step, on the game's UI thread.
#include "choice_hold.hpp"
#include "credits_shooter.hpp"

template <class T> static json optional_json(const std::optional<T> &value);
static std::optional<neur::credits::Phase> credits_phase();

static neur::ChoiceHold choice_hold;   // under dialogue_mutex
static neur::ChoiceLease choice_lease; // under dialogue_mutex
static std::atomic<bool> choice_hook_installed{};
static uintptr_t choice_window{}; // of the last frame's choice; under dialogue_mutex

// The windows that ask Neuro something: static objects of one base class, with the
// choice's fields at the same offsets.
struct AskingWindow {
  uint32_t neur::Addresses::*object;
  uint32_t neur::Addresses::*highlight; // its function that highlights an option
  bool advances;                        // it goes on by the first of a message's two timers
  // The confirm hook is in, and the highlight function's code is the known one.
  std::atomic<bool> hold_ready{};
  uintptr_t address() const { return exe_base + build->*object; }
};
static AskingWindow dialogue_window{&neur::Addresses::message_manager,
                                    &neur::Addresses::choice_highlight, true};
static AskingWindow novel_window{&neur::Addresses::novel_window,
                                 &neur::Addresses::novel_highlight, false};
static AskingWindow pod_window{&neur::Addresses::pod_talk_window,
                               &neur::Addresses::pod_highlight, false};
static const AskingWindow *asking_window(uintptr_t address) {
  for (const auto *window : {&dialogue_window, &novel_window, &pod_window})
    if (build && window->address() == address)
      return window;
  return nullptr;
}
static std::optional<neur::ChoiceWindow> read_choice(const AskingWindow &window) {
  return neur::read_choice_window(
      window.address(), [](uintptr_t address, auto &value) { return read_at(address, value); },
      window.advances);
}
struct ChoosingWindow {
  const AskingWindow &window;
  neur::ChoiceWindow fields;
};
// The window that shows a choice, or the dialogue window when none does.
static std::optional<ChoosingWindow> choosing_window() {
  if (!build)
    return std::nullopt;
  for (const auto *window : {&novel_window, &pod_window})
    if (const auto fields = read_choice(*window); fields && fields->choosing())
      return ChoosingWindow{*window, *fields};
  const auto dialogue = read_choice(dialogue_window);
  return dialogue ? std::optional(ChoosingWindow{dialogue_window, *dialogue}) : std::nullopt;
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
    uintptr_t window{};
    {
      std::lock_guard<std::mutex> lock(dialogue_mutex);
      choice_lease = {};
      back_close = choice_hold.release();
      window = choice_window;
    }
    if (back_close && window)
      write_at(window + 0x35c, *back_close);
  } catch (...) {
  }
}

// The dialogue choice on screen, or null. Under dialogue_mutex, so that the
// window's state and the option texts belong together.
static json choice_json() {
  const auto window = choosing_window();
  const auto open = window ? choice_menu.observe(window->fields) : std::nullopt;
  if (!open)
    return nullptr;
  json row{{"menu", open->menu},
           {"question", open->question},
           {"options", open->options},
           {"cursor", optional_json(open->cursor)},
           {"confirm_delay", optional_json(open->confirm_delay)},
           {"closes_in", optional_json(open->closes_in)},
           {"hold", choice_hold.name(open->menu)}};
  if (const auto credits = credits_phase()) {
    const auto *about = neur::credits::about(*credits);
    row["kind"] = "ending-e";
    row["about"] = about ? about : "";
  }
  return row;
}

// Put the cursor on an option as the game's cursor function (977ee0) does. Only
// the highlight function the address table names for the window is called.
static void move_choice_cursor(const AskingWindow &asking, int32_t cursor, int32_t base) {
  using Highlight = void(WINAPI *)(void *, int32_t);
  constexpr uint32_t highlight_slot = 0xe8;
  const auto window = asking.address();
  uintptr_t vtable{}, function{};
  if (write_at(window + 0x168, cursor) && read_at(window, vtable) &&
      read_at(vtable + highlight_slot, function) &&
      function == exe_base + build->*asking.highlight)
    reinterpret_cast<Highlight>(function)(reinterpret_cast<void *>(window), cursor - base);
}

// Before the message windows run: who the choice belongs to in this frame.
static void run_choice() {
  const auto shown = choosing_window();
  if (!shown)
    return;
  const auto &[asking, window] = *shown;
  const auto address = asking.address();
  neur::ChoiceStep step;
  std::optional<int32_t> back_close;
  {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    choice_window = address;
    const auto open = choice_menu.observe(window);
    if (!open) {
      choice_hold.frame(open, false, false, {}, 0);
      return;
    }
    neur::ChoiceFacts facts;
    facts.hooked = enable_pod_control && asking.hold_ready.load();
    facts.read = read_at(exe_base + build->choice_recorder, facts.recorder) &&
                 read_at(exe_base + build->text_language, facts.language);
    const std::string before = choice_hold.name(open->menu);
    choice_hold.frame(open, neur::choice_holdable(facts),
                      (GetAsyncKeyState(VK_F8) & 0x8000) != 0, choice_lease, now_ms());
    if (const std::string after = choice_hold.name(open->menu); after != before)
      log_line("dialogue choice " + std::to_string(open->menu) + " " + after);
    int32_t value{};
    if (read_at(address + 0x35c, value))
      back_close = choice_hold.back_close(value);
    // Without a time limit the confirm check moves the cursor.
    if (window.closes_in >= 0)
      step = choice_hold.step(window, open->menu, now_ms());
  }
  // Outside the lock: the highlight function may draw text.
  if (back_close)
    write_at(address + 0x35c, *back_close);
  if (step.cursor)
    move_choice_cursor(asking, *step.cursor, window.base);
}

// A window's confirm check, after the game moved the cursor: nothing
// leaves the answer to the game, else the answer to give without asking it.
static std::optional<bool> answer_choice(const AskingWindow &asking) {
  const auto window = read_choice(asking);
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
    move_choice_cursor(asking, *step.cursor, window->base);
  if (back_close)
    write_at(asking.address() + 0x35c, *back_close);
  return step.confirm == neur::ChoiceStep::Confirm::accept;
}

// The message windows' choice-confirm check is true when the player confirms the
// option under the cursor. +170 is 5 while a window shows a choice, +160 holds the
// option count, +164 the base index and +168 the cursor (-1 before a move).
using ChoiceConfirm = uint64_t(WINAPI *)(void *);
static ChoiceConfirm original_choice_confirm{};
static uint64_t choice_confirm_unguarded(void *window, uint64_t &result_out, bool &called) {
  const auto *asking = asking_window(reinterpret_cast<uintptr_t>(window));
  const auto hers = asking ? answer_choice(*asking) : std::nullopt;
  const auto result = result_out = hers ? uint64_t{*hers} : original_choice_confirm(window);
  called = true;
  if (!result || !asking)
    return result;
  const auto shown = read_choice(*asking);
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
