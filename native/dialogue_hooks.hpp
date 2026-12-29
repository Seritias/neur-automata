// The text that the game draws: its lines, who speaks them, and the lookup of a text in the
// game's language. dinput8.cpp includes it once, after control_hooks.hpp.

using neur::TextChannel;
static std::string utf8(const wchar_t *drawn, size_t length) {
  if (length && drawn[length - 1] >= 0xd800 && drawn[length - 1] <= 0xdbff)
    --length;
  std::wstring text(drawn, length);
  for (auto &c : text)
    c = static_cast<wchar_t>(neur::plain_letter(static_cast<char16_t>(c)));
  std::string out(length * 3, '\0');
  const int size = length ? WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(),
                                                static_cast<int>(length), out.data(),
                                                static_cast<int>(out.size()), nullptr, nullptr)
                          : 0;
  out.resize(std::max(size, 0));
  return out;
}
static std::string speaker_suffix(const std::string &id) {
  const auto at = id.find_last_of('_');
  return at == std::string::npos ? std::string() : id.substr(at + 1, 24);
}
// Cutscene and movie lines are SMD records: wchar id[0x40] at +0, index at
// +0x80, text at +0x88. The renderer gets record+0x88. The id ends in the
// speaker code (M1040_S0500_H0030_001_op60 -> op60).
static std::string event_subtitle_speaker(uintptr_t text) {
  const auto manager = exe_base + build->subtitle_manager;
  const auto record = text - 0x88;
  int32_t slot{};
  uint32_t count{};
  if (!read_at(manager + 0x2d50, slot) || slot < 0 || slot >= 10 ||
      !read_at(manager + 0x488ull * slot + 0x480, count) || !count || count > 128)
    return {};
  bool listed = false;
  for (uint32_t i = 0; i < count && !listed; ++i) {
    uintptr_t entry{};
    listed = read_at(manager + 0x488ull * slot + 0x80 + 8ull * i, entry) && entry == record;
  }
  wchar_t id[0x41]{};
  if (!listed || !read_bytes(record, id, 0x80))
    return {};
  const auto code = speaker_suffix(utf8(id, wcsnlen(id, 0x40)));
  return hidden_speaker(code) ? std::string() : code;
}
// A NUL-terminated string from game memory, read in small steps so the read
// never runs past the end of its allocation's page.
static bool read_cstr(uintptr_t address, char *out, size_t capacity) {
  size_t length = 0;
  while (address && length + 1 < capacity) {
    char chunk[16];
    const auto step = std::min(sizeof(chunk), 16 - (address + length) % 16);
    if (!read_bytes(address + length, chunk, step))
      return false;
    for (size_t i = 0; i < step && length + 1 < capacity; ++i) {
      out[length] = chunk[i];
      if (!chunk[i])
        return true;
      ++length;
    }
  }
  out[length] = '\0';
  return length > 0;
}
// The access point being travelled to. The menu stores the name that was picked, and
// FastTravel.travel (352bd0) the name of the trip, which stays there.
static std::string fast_travel_target(const neur::GameFlags &flags, bool loading) {
  static neur::TripWatch watch;
  if (!flags.read)
    return {};
  uintptr_t pick{}, node{}, text{};
  char picked[33]{}, last[33]{};
  if (!read_at(exe_base + build->fast_travel_pick, pick) ||
      !read_cstr(pick, picked, sizeof(picked)))
    picked[0] = '\0';
  if (!read_at(exe_base + build->fast_travel_destination, node) || !node ||
      !read_at(node + 0x28, text) || !read_cstr(text, last, sizeof(last)))
    last[0] = '\0';
  const auto target = std::string(watch.step(
      {picked, last, (flags.sta & neur::flags::sta_fast_travel) != 0, loading,
       (flags.sta & neur::flags::sta_continue) != 0 || flags.continue_state != 0},
      now_ms()));
  static std::string logged;
  if (const auto state = std::string("fast travel picked=") + neur::printable(picked, 32) +
                         " last=" + neur::printable(last, 32) + " loading to=" + target;
      std::exchange(logged, state) != state)
    log_line(state);
  return target;
}
// Whether a scene flag of the story is set, or nothing when that cannot be read.
// Entry +10 of hap::SceneState's vector points to the flag's interned name, whose hash is at +20.
static std::optional<bool> scene_flag(uint32_t flag) {
  uintptr_t begin{};
  uint64_t count{};
  if (!build || !read_at(exe_base + build->scene_flags, begin) ||
      !read_at(exe_base + build->scene_flag_count, count) ||
      count > 0x10000 || (count && !begin))
    return std::nullopt;
  return neur::scene_flag_set(count, flag, [&](uint64_t i) -> std::optional<uint32_t> {
    uintptr_t node{};
    uint32_t hash{};
    if (!read_at(begin + i * 0x20 + 0x10, node))
      return std::nullopt;
    if (!node)
      return 0u;
    return read_at(node + 0x20, hash) ? std::optional<uint32_t>(hash) : std::nullopt;
  });
}
// Whether the story has named Pascal's Village yet.
static json pascal_named() {
  const auto named = scene_flag(neur::pascal_named_flag);
  return named ? json(*named) : json(nullptr);
}
// The rule of the arena fight that runs or is about to begin.
static json arena_trial() {
  for (const auto &trial : neur::arena_trials)
    if (scene_flag(trial.flag).value_or(false))
      return trial.name;
  return nullptr;
}
// The game's own English name for a speaker code: CharName table,
// language slot 1 (English) whatever the game language. Entries are 16
// bytes {u32 hash, u64 name handle} sorted by hash; the text is at handle+28.
static std::string charname_english(const std::string &code) {
  const auto slot = exe_base + build->charname_table + 0x30;
  const auto hash = neur::charname_hash(code);
  uintptr_t data{};
  uint64_t count{};
  if (!hash || !read_at(slot + 0x08, data) || !data || !read_at(slot + 0x10, count) ||
      !count || count > 4096)
    return {};
  struct Entry {
    uint32_t hash, pad;
    uintptr_t name;
  };
  std::vector<Entry> entries(count);
  if (!read_bytes(data, entries.data(), count * sizeof(Entry)))
    return {};
  const auto found = std::lower_bound(entries.begin(), entries.end(), hash,
                                      [](const Entry &e, uint32_t h) { return e.hash < h; });
  uintptr_t text{};
  char name[96]{};
  if (found == entries.end() || found->hash != hash || !found->name ||
      !read_at(found->name + 0x28, text) || !read_cstr(text, name, sizeof(name)))
    return {};
  return name;
}
// Radio and banter windows: the composer hook records who speaks each
// message; see compose_hook.
static std::mutex speaker_mutex;
static std::array<neur::SpeakerLog, 2> speaker_logs;
static int speaker_window(uintptr_t window) {
  return window == exe_base + build->text_windows[0]   ? 0
         : window == exe_base + build->text_windows[1] ? 1
                                                       : -1;
}
// Offset of the window's raw buffer end; some reads give an end pointer. A
// window that has not composed anything yet has no buffer: offset 0.
static bool raw_buffer(uintptr_t window, uintptr_t &data, uint64_t &size) {
  if (!read_at(window + 0x28, data) || !read_at(window + 0x30, size))
    return false;
  if (!data) {
    size = 0;
    return true;
  }
  if (size > data)
    size -= data;
  return size <= 16384;
}
// Opts values (8b8320): a string is char* [[[entry+10]]+28] under the
// sys::String descriptor; a bool (type 1) is the byte at +10.
static bool opt_string(uintptr_t entry, char *out, size_t capacity) {
  uintptr_t descriptor{}, vtable{}, cell{}, handle{}, chars{};
  return read_at(entry + 0x08, descriptor) && read_at(descriptor, vtable) &&
         vtable == exe_base + build->string_vtable && read_at(entry + 0x10, cell) && cell &&
         read_at(cell, handle) && handle && read_at(handle + 0x28, chars) &&
         read_cstr(chars, out, capacity);
}
static bool opt_true(uintptr_t entry) {
  uintptr_t descriptor{};
  uint32_t type{};
  uint8_t value{};
  return read_at(entry + 0x08, descriptor) && read_at(descriptor + 0x08, type) &&
         type == 1 && read_at(entry + 0x10, value) && value;
}
using Compose = void(WINAPI *)(void *, void *, void *, int);
static Compose original_compose{};
static void WINAPI compose_hook(void *window, void *text, void *opts, int append) {
  const auto w = reinterpret_cast<uintptr_t>(window);
  int slot = -1;
  uint64_t before{};
  neur::SpeakerRecord record;
  try {
    slot = speaker_window(w);
    uintptr_t data{}, entries{};
    uint64_t count{};
    if (slot >= 0 && raw_buffer(w, data, before) &&
        read_at(reinterpret_cast<uintptr_t>(opts) + 0x08, entries) &&
        read_at(reinterpret_cast<uintptr_t>(opts) + 0x10, count) && count <= 64) {
      char id[96]{}, xti[48]{};
      for (uint64_t i = 0; i < count; ++i) {
        const uintptr_t entry = entries + 0x18 * i;
        uintptr_t key{}, key_text{};
        char name[8]{};
        if (!read_at(entry, key) || !key || !read_at(key + 0x28, key_text) ||
            !read_cstr(key_text, name, sizeof(name)))
          continue;
        if (!strcmp(name, "id"))
          record.has_id = opt_string(entry, id, sizeof(id));
        else if (!strcmp(name, "xti"))
          opt_string(entry, xti, sizeof(xti));
        else if (!strcmp(name, "mask"))
          record.masked = opt_true(entry);
      }
      // The composer consults xti only for messages with an id.
      if (record.has_id) {
        record.code = neur::speaker_code(id, xti);
        record.masked = record.masked || hidden_speaker(record.code);
        if (!record.masked)
          record.name = charname_english(std::string(neur::english_code(record.code)));
      }
    } else
      slot = -1;
  } catch (...) {
    note_hook_error("compose");
    slot = -1;
  }
  original_compose(window, text, opts, append);
  if (slot < 0)
    return;
  try {
    uintptr_t data{};
    uint64_t after{};
    if (!raw_buffer(w, data, after) || after <= before)
      return;
    record.from = before;
    record.to = after;
    if (record_observations)
      log_line("compose window=" + std::to_string(slot) + " bytes=" + std::to_string(before) +
               ".." + std::to_string(after) + " code=" + record.code +
               " name=" + record.name + " masked=" + std::to_string(record.masked));
    std::lock_guard<std::mutex> lock(speaker_mutex);
    speaker_logs[slot].add(std::move(record));
  } catch (...) {
    note_hook_error("compose");
  }
}
// The part of a message window's buffer that it shows now.
struct Page {
  uint32_t start{}, end{};
  uint64_t size{}; // of the whole buffer
};
// The page of this window, if it holds the line.
static std::optional<Page> page_with(uintptr_t window, const std::string &line) {
  uintptr_t data{};
  Page page;
  if (!raw_buffer(window, data, page.size) || !data || !read_at(window + 0x13c, page.start) ||
      !read_at(window + 0x140, page.end) || page.start >= page.end || page.end > page.size)
    return std::nullopt;
  std::string text(page.end - page.start, '\0');
  if (!read_bytes(data + page.start, text.data(), text.size()) ||
      text.find(line.substr(0, std::min<size_t>(line.size(), 24))) == std::string::npos)
    return std::nullopt;
  return page;
}
// Whether the window that shows this line has another page after it. The game puts all
// lines of a call into the buffer before it shows the first, and the last page ends where
// the buffer does.
static bool more_pages(std::span<const uint32_t> windows, const std::string &line) {
  for (const auto window : windows)
    if (const auto page = page_with(exe_base + window, line))
      return page->end < page->size;
  return false;
}
// The speaker of the page a radio or banter window is drawing. With the
// composer hook, an unmatched line names nobody rather than falling back to
// the voice tag, which spells out speakers the game hides.
static std::string recorded_speaker(const std::string &line) {
  for (const auto window_rva : build->text_windows) {
    const auto window = exe_base + window_rva;
    const auto page = page_with(window, line);
    if (!page)
      continue;
    std::lock_guard<std::mutex> lock(speaker_mutex);
    if (const auto *record = speaker_logs[speaker_window(window)].find(page->start))
      return neur::spoken_speaker(*record);
  }
  return {};
}
// Radio and banter windows keep their raw tagged message, where each line's
// voice tag <VO_M1040_S0038_G0030_001_a9s> names the speaker.
static std::string radio_speaker(const std::string &line) {
  if (speaker_hook_installed)
    return recorded_speaker(line);
  for (const auto window_rva : build->text_windows) {
    const auto window = exe_base + window_rva;
    uintptr_t data{};
    uint64_t size{};
    if (!raw_buffer(window, data, size) || !data || !size)
      continue;
    std::string buffer(size, '\0');
    if (!read_bytes(data, buffer.data(), size)) continue;
    auto at = buffer.find(line.substr(0, std::min<size_t>(line.size(), 24)));
    if (at == std::string::npos) continue;
    auto speaker = neur::voice_speaker(buffer, at);
    if (speaker.empty() && record_observations) {
      // Unvoiced, or a tag format not seen yet; keep the evidence.
      const auto from = at > 160 ? at - 160 : 0;
      log_line("radio speaker unknown before=" +
               json(neur::printable(buffer.substr(from, at - from), 160)).dump() +
               " line=" + json(neur::printable(line, 40)).dump());
    }
    if (speaker.empty()) continue;
    return speaker;
  }
  return {};
}
static void push_dialogue(const char *prefix, const std::string &speaker,
                          const std::string &text, std::string &dialogue_id,
                          uint64_t menu = 0, bool more = false) {
  dialogue_id = prefix + std::to_string(++dialogue_counter);
  dialogue_events.push_back({dialogue_id, text, speaker, now_ms(), menu, false, more});
  if (dialogue_events.size() > 32)
    dialogue_events.pop_front();
  log_line("dialogue " + dialogue_id + (more ? " more" : "") + " speaker=" + speaker +
           " text=" + text);
}
static std::string without_player_name(std::string text) {
  for (const auto &[rva, limit] : {std::pair{build->player_name, size_t{17}},
                                   std::pair{build->typed_name, size_t{64}}}) {
    const auto *name = reinterpret_cast<const wchar_t *>(exe_base + rva);
    text = neur::without_name(std::move(text), utf8(name, wcsnlen(name, limit)));
  }
  return text;
}
static uint64_t bodies_recovered{};      // under dialogue_mutex
static std::string body_recovered_line; // what the game says then, also under dialogue_mutex
static uintptr_t render_text_unguarded(void *parts, const wchar_t *text, uint32_t flags,
                                       const void *position, uintptr_t caller,
                                       uintptr_t &result_out, bool &called) {
  const auto result = result_out = original_render_text(parts, text, flags, position);
  called = true;
  const auto callsite = static_cast<uint32_t>(caller - exe_base);
  const auto channel = neur::text_channel(*build, callsite);
  if (channel == TextChannel::none && !observe_ui_text && !record_observations)
    return result;
  // Names of players stay out of recordings and logs.
  const auto &names = build->name_callers;
  if (std::find(names.begin(), names.end(), callsite) != names.end())
    return result;
  wchar_t line[neur::drawn_text_limit + 1]{};
  MEMORY_BASIC_INFORMATION region{};
  const auto address = reinterpret_cast<uintptr_t>(text);
  if (!address || !VirtualQuery(text, &region, sizeof(region))) {
    ++render_read_failures;
    return result;
  }
  const auto end =
      reinterpret_cast<uintptr_t>(region.BaseAddress) + region.RegionSize;
  const auto bytes =
      std::min(sizeof(line) - 2, static_cast<size_t>(end - address));
  if (!read_bytes(address, line, bytes)) {
    ++render_read_failures;
    return result;
  }
  const size_t length = wcsnlen(line, neur::drawn_text_limit);
  if (!length)
    return result;
  std::string value = utf8(line, length);
  if (value.empty()) {
    ++render_utf8_failures;
    return result;
  }
  // Of the lines that are told, only two after the credits hold the player's name. In any
  // other a player called "Pascal" would lose the one of the story.
  uint32_t phase{};
  if (channel == TextChannel::none || channel == TextChannel::dialog ||
      (read_at(exe_base + build->phase, phase) && phase == neur::endings::credits_phase))
    value = without_player_name(std::move(value));
  if (value.empty())
    return result;
  const char *outcome = "unknown_caller";
  std::string dialogue_id;
  if (channel != TextChannel::none) {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    const auto now = now_ms();
    // One remembered line per channel suppresses re-renders of the same text.
    constexpr auto channels = static_cast<size_t>(TextChannel::count);
    static std::string last_text[channels];
    static uint64_t last_seen[channels]{};
    const auto index = static_cast<size_t>(channel);
    const bool blank = value.find_first_not_of(" \t\r\n") == std::string::npos;
    // A pickup popup is drawn once, so two identical lines are two pickups;
    // other channels redraw the same text every frame.
    const uint64_t window =
        channel == TextChannel::pickup || channel == TextChannel::quest ? 100 : 1500;
    const bool repeat = value == last_text[index] &&
                        (now - last_seen[index] <= window ||
                         (channel == TextChannel::npc_body && open_dialogue.since_last_text()));
    if (channel == TextChannel::npc_body)
      open_dialogue.drawn();
    const std::string before = std::exchange(last_text[index], value);
    last_seen[index] = now;
    outcome = repeat ? "duplicate" : blank ? "blank" : "promoted";
    if (channel == TextChannel::npc_body && !blank)
      choice_menu.ask(value, now);
    if (channel == TextChannel::novel && !blank)
      novel_text.drawn(value);
    std::vector<neur::PodLine> pod_lines;
    if (channel == TextChannel::pod_talk && !blank) {
      pod_lines = neur::new_pod_lines(before, value);
      pod_text.drawn(pod_lines.back().text);
    }
    switch (channel) {
    case TextChannel::objective:
      observed_objective = value.substr(0, utf8_prefix(value, 240));
      outcome = "objective";
      break;
    case TextChannel::novel_choice:
    case TextChannel::pod_choice:
      choice_menu.ask((channel == TextChannel::pod_choice ? pod_text : novel_text).text(), now);
      [[fallthrough]];
    case TextChannel::choice:
      choice_menu.add(value.substr(0, utf8_prefix(value, 240)), now);
      outcome = "choice";
      break;
    case TextChannel::choice_copy:
      outcome = "choice";
      break;
    case TextChannel::dialog:
      outcome = "dialog";
      if (!repeat && value == body_recovered_line) {
        ++bodies_recovered;
        outcome = "body_recovered";
        log_line("body recovered, count=" + std::to_string(bodies_recovered));
      }
      break;
    case TextChannel::npc_speaker:
    case TextChannel::radio_speaker: {
      const char *prefix = channel == TextChannel::npc_speaker ? "npc-" : "say-";
      outcome = "speaker_unattached";
      if (!dialogue_events.empty()) {
        auto &event = dialogue_events.back();
        if (event.id.starts_with(prefix) && now - event.created < 1000 &&
            value.size() <= 80) {
          event.speaker = value;
          dialogue_id = event.id;
          outcome = "speaker_attached";
        }
      }
      break;
    }
    default:
      if (repeat || blank)
        break;
      if (channel == TextChannel::npc_body)
        push_dialogue("npc-", "", value, dialogue_id, 0,
                      more_pages(std::array{build->message_manager}, value));
      else if (channel == TextChannel::cutscene)
        push_dialogue("sub-", event_subtitle_speaker(address), value, dialogue_id);
      else if (channel == TextChannel::radio)
        push_dialogue("say-", radio_speaker(value), value, dialogue_id, 0,
                      more_pages(build->text_windows, value));
      else if (channel == TextChannel::pod_talk)
        for (const auto &line : pod_lines)
          push_dialogue("pod-", line.speaker, line.text, dialogue_id);
      else if (channel == TextChannel::quest) {
        const auto end = value.find_last_not_of(" \t\r\n");
        const auto line = end == std::string::npos ? std::string() : value.substr(0, end + 1);
        if (quest_notice(line)) {
          dialogue_id = "qst-" + std::to_string(++dialogue_counter);
          // Read now, because a script can leave the FAIL state a moment later.
          const bool failed = neur::quest_failed(
              line, [](uint32_t flag) { return scene_flag(flag).value_or(false); });
          quest_events.push_back(
              {dialogue_id, line.substr(0, utf8_prefix(line, 200)), "", now_ms(), 0, failed});
          if (quest_events.size() > 8)
            quest_events.pop_front();
        }
      } else if (channel == TextChannel::pickup) {
        // The same popup also says "<item> used." and "<item> capacity full.".
        if (value.ends_with(" obtained.")) {
          dialogue_id = "get-" + std::to_string(++dialogue_counter);
          pickup_events.push_back(
              {dialogue_id, value.substr(0, utf8_prefix(value, 200)), "", now_ms()});
          if (pickup_events.size() > 16)
            pickup_events.pop_front();
        }
      }
      else
        push_dialogue("nov-", "", value, dialogue_id);
    }
  }
  observe_text(callsite, value, outcome, dialogue_id);
  if (!observe_ui_text)
    return result;
  static std::mutex mutex;
  static std::deque<std::pair<uintptr_t, std::string>> recent;
  std::lock_guard<std::mutex> lock(mutex);
  for (const auto &seen : recent)
    if (seen.first == caller && seen.second == value)
      return result;
  recent.push_back({caller, value});
  if (recent.size() > 256)
    recent.pop_front();
  log_line("UI text caller=" + hex(caller - exe_base) + " text=" + value);
  return result;
}
static uintptr_t WINAPI render_text_hook(void *parts, const wchar_t *text,
                                         uint32_t flags, const void *position) {
  const auto caller = reinterpret_cast<uintptr_t>(__builtin_return_address(0));
  uintptr_t result{};
  bool called = false;
  try {
    return render_text_unguarded(parts, text, flags, position, caller, result, called);
  } catch (...) {
    note_hook_error("UI text");
  }
  return called ? result : original_render_text(parts, text, flags, position);
}
// A text in the game's memory, up to its zero.
static std::string wide_text(uintptr_t address) {
  std::wstring text;
  // In steps that end where a page can end, like read_cstr.
  while (address && text.size() < neur::documents::text_limit) {
    wchar_t chunk[128];
    const auto count = (sizeof(chunk) - address % sizeof(chunk)) / sizeof(wchar_t);
    if (!count || !read_bytes(address, chunk, count * sizeof(wchar_t)))
      return {};
    const auto length = wcsnlen(chunk, count);
    text.append(chunk, length);
    if (length < count)
      break;
    address += count * sizeof(wchar_t);
  }
  return utf8(text.data(), std::min(text.size(), neur::documents::text_limit));
}
// A text of the game in its own language. Only on the game's thread: the lookup writes
// the text to a buffer that the game reads.
static std::string game_text(uint32_t key, uint32_t group) {
  using GameText = uintptr_t(WINAPI *)(void *, uint32_t, uint32_t);
  return wide_text(reinterpret_cast<GameText>(exe_base + build->game_text)(
      reinterpret_cast<void *>(exe_base + build->text_groups), key, group));
}
