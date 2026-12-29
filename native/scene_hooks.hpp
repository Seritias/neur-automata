// Documents, endings and the objective, and the UI step that runs once a frame.
// dinput8.cpp includes it once, after choice_hooks.hpp and credits_hooks.hpp.

// The window of a document opens: this fills it, on the game's thread. The low half of
// the result says whether it did, and the game shows the window only then.
using DocumentOpen = uintptr_t(WINAPI *)(void *);
static DocumentOpen original_document_open{};
static void document_opened(uintptr_t window) {
  using namespace neur::documents;
  int32_t row{};
  uintptr_t name{};
  char id[8]{};
  if (!read_at(window + window_row, row) || row < 0 || row >= row_limit ||
      !read_at(exe_base + build->documents + row * row_size, name) ||
      !read_cstr(name, id, sizeof(id)) || !valid_id(id)) {
    log_line("a document opened that could not be read, row " + std::to_string(row));
    return;
  }
  DocumentEvent event{"", game_text(title_key(id), title_group),
                      game_text(body_key(id), text_group), now_ms()};
  log_line("document " + std::string(id) + " \"" + event.title + "\", " +
           std::to_string(event.text.size()) + " bytes");
  if (event.text.empty())
    return;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  event.id = "doc-" + std::to_string(++dialogue_counter);
  document_event = std::move(event);
}
static uintptr_t WINAPI document_open_hook(void *window) {
  const auto filled = original_document_open(window);
  try {
    if (static_cast<uint32_t>(filled))
      document_opened(reinterpret_cast<uintptr_t>(window));
  } catch (...) {
    note_hook_error("document");
  }
  return filled;
}
// The title of an ending in the game's language, or nothing while its texts are not
// loaded. Only on the game's thread: the lookup walks the game's list of resources.
static std::string ending_title(int32_t index) {
  using UiResource = uintptr_t(WINAPI *)(uint32_t);
  const auto resource =
      reinterpret_cast<UiResource>(exe_base + build->ui_resource)(neur::endings::resource);
  uintptr_t file{};
  if (!resource || !read_at(resource + neur::endings::resource_messages, file))
    return {};
  const auto text = neur::endings::mcd_text(
      file, neur::documents::text_key(neur::endings::title_name(index)), read_bytes);
  if (!text)
    return {};
  const std::wstring wide(text->begin(), text->end());
  return utf8(wide.data(), std::min<size_t>(wide.size(), 60));
}
static void ending_reached(int32_t index, neur::endings::Sign sign) {
  static std::optional<neur::endings::Seen> last; // on the game's thread
  const neur::endings::Seen seen{index, sign, now_ms()};
  const bool repeated = neur::endings::repeats(last, seen);
  EndingEvent event{"", ending_title(index), index, seen.at};
  log_line(std::string("ending ") + neur::endings::letter(index) + " by its " +
           neur::endings::name(sign) + (repeated ? ", known already" : "") +
           " title=" + event.title);
  if (repeated)
    return;
  last = seen;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  event.id = "ending-" + std::to_string(++dialogue_counter);
  ending_event = std::move(event);
}
// The credits can begin before their texts are loaded.
static bool awaits_title(const EndingEvent &event) {
  return event.title.empty() && now_ms() - event.created < 2000;
}
static void watch_ending_title() {
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  if (ending_event && awaits_title(*ending_event))
    ending_event->title = ending_title(ending_event->index);
}
// The card with the title of an ending. The game calls this until its picture is loaded,
// and shows the card from then on. Calls that go on after that are the same card.
using EndingCard = uintptr_t(WINAPI *)(void *);
static EndingCard original_ending_card{};
static uintptr_t WINAPI ending_card_hook(void *card) {
  const auto started = original_ending_card(card);
  try {
    static uint64_t last_started{};
    int32_t index{};
    if (static_cast<uint32_t>(started)) {
      const bool same = last_started && now_ms() - last_started < 1000;
      last_started = now_ms();
      if (!same && read_at(reinterpret_cast<uintptr_t>(card) + neur::endings::card_index, index) &&
          index >= 0 && index < neur::endings::count)
        ending_reached(index, neur::endings::Sign::card);
    }
  } catch (...) {
    note_hook_error("ending card");
  }
  return started;
}
// The phase with the credits of A to D. They can begin without a card.
using EndingCredits = uintptr_t(WINAPI *)(void *, void *);
static EndingCredits original_ending_credits{};
static uintptr_t WINAPI ending_credits_hook(void *phase, void *request) {
  char subphase[33]{};
  read_bytes(reinterpret_cast<uintptr_t>(request) + neur::endings::credits_subphase, subphase, 32);
  const auto result = original_ending_credits(phase, request);
  try {
    int32_t route = -1;
    read_at(reinterpret_cast<uintptr_t>(phase) + neur::endings::credits_route, route);
    const auto before = phase_before_credits.load();
    log_line("credits phase subphase=" + std::string(subphase) + " route=" +
             std::to_string(route) + " after=" + hex(before));
    if (const auto index = neur::endings::credited(subphase, route, before))
      ending_reached(*index, neur::endings::Sign::credits);
  } catch (...) {
    note_hook_error("ending credits");
  }
  return result;
}
// The message windows' update runs once a frame in the UI step, the one place
// from which a window may be written.
using UiStep = uintptr_t(WINAPI *)(void *);
static UiStep original_ui_step{};
static std::atomic<bool> ui_step_hook_installed{};
static uintptr_t message_windows() { return exe_base + build->message_manager - 8; }
// Look up the text of the current objective when its number changes. The HUD draws it only
// then, and not again after a retry that brings back an older one.
static void watch_objective() {
  static int32_t known_id{-2}, known_language{-2};
  static uint64_t next_try{};
  int32_t id{}, language{};
  if (!read_at(exe_base + build->objective, id) ||
      !read_at(exe_base + build->text_language, language))
    return;
  const auto now = now_ms();
  const bool changed = id != known_id || language != known_language;
  if (!changed && (!next_try || now < next_try))
    return;
  known_id = id;
  known_language = language;
  next_try = 0;
  std::optional<std::string> text = "";
  if (neur::objective::shown(id)) {
    text = game_text(neur::objective::text_key(id), neur::objective::text_group(id));
    text->resize(utf8_prefix(*text, 240));
    if (text->empty()) { // not loaded, perhaps not yet
      text.reset();
      next_try = now + 1000;
    }
  }
  if (changed || text)
    log_line("objective " + std::to_string(id) + " text=" + text.value_or("(none found)"));
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  game_objective = std::move(text);
}
// Look up the text that says that the chips of an earlier body are back. Here and not while
// a box is drawn, because the lookup could write over the text of that box.
static void watch_body_text() {
  static int32_t known_language{-2};
  static uint64_t next_try{};
  int32_t language{};
  const auto now = now_ms();
  if (!read_at(exe_base + build->text_language, language) ||
      (language == known_language && (!next_try || now < next_try)))
    return;
  known_language = language;
  auto text = game_text(neur::documents::text_key(neur::documents::body_recovered_text),
                        neur::documents::body_recovered_group);
  next_try = text.empty() ? now + 1000 : 0; // not loaded, perhaps not yet
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  body_recovered_line = std::move(text);
}
static uintptr_t WINAPI ui_step_hook(void *self) {
  try {
    run_choice();
  } catch (...) {
    note_hook_error("dialogue choice");
    release_choice();
  }
  const auto result = original_ui_step(self);
  try {
    if (reinterpret_cast<uintptr_t>(self) == message_windows()) {
      {
        std::lock_guard<std::mutex> lock(dialogue_mutex);
        open_dialogue.observe(conversation_open());
        novel_text.observe(novel_open());
        pod_text.observe(pod_talk_open());
      }
      if (game_text_ready.load()) {
        watch_objective();
        watch_body_text();
      }
      watch_ending_title();
    }
  } catch (...) {
    note_hook_error("UI step");
  }
  return result;
}
