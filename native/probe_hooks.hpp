// The probe's half that reads and writes the running game. dinput8.cpp includes
// it once, after its memory helpers; probe.hpp holds what can be tested without
// the game. Nothing here runs unless the adapter was installed with
// `install --probe` and every code site in probe.hpp matched.
#include "probe.hpp"

namespace probe_live {
namespace np = neur::probe;

static const np::Addresses *table{};
static std::string unavailable{"the probe is starting"}; // why `active` is false
static std::atomic<bool> active{};
static FILE *file{};
static std::mutex file_mutex;
static std::atomic<uint64_t> frames{};     // input frames of the local player
static std::atomic<uint64_t> last_frame{}; // ms
static std::atomic<uintptr_t> player{};    // found by the scan, with or without a bridge
static std::atomic<uint32_t> player_handle{};

// One JSON line: tick, wall clock and frame, then the fields.
static void note(const char *kind, json fields = json::object()) {
  SYSTEMTIME now{};
  GetSystemTime(&now);
  char utc[40];
  snprintf(utc, sizeof(utc), "%04d-%02d-%02dT%02d:%02d:%02d.%03dZ", now.wYear, now.wMonth,
           now.wDay, now.wHour, now.wMinute, now.wSecond, now.wMilliseconds);
  json line{{"t", now_ms()}, {"utc", utc}, {"frame", frames.load()}, {"kind", kind}};
  line.update(fields);
  const auto text = line.dump(-1, ' ', false, json::error_handler_t::replace);
  std::lock_guard<std::mutex> lock(file_mutex);
  if (file) {
    fprintf(file, "%s\n", text.c_str());
    fflush(file);
  }
}

template <class T> static T peek(uintptr_t address, T fallback = {}) {
  T value{};
  return read_at(address, value) ? value : fallback;
}
// The dialogue window's offset in the message manager.
constexpr uintptr_t talk = 0x8;
static uintptr_t manager() { return exe_base + table->message_manager; }
static uintptr_t program_entry(uint32_t type) {
  return exe_base + build->equipped_programs + type * 4ull;
}

static thread_local uint32_t human_held{}, human_pressed{}; // set by human_input for frame

static np::Facts read_facts(uintptr_t owner) {
  np::Facts f;
  const auto handle = player_handle.load();
  f.active = peek<uint32_t>(owner + 0x10820, 3);
  f.requested = peek<uint32_t>(owner + 0x10824, 3);
  f.held = human_held;
  f.pressed = human_pressed;
  f.latch = peek<uint32_t>(owner + 0x15ea0);
  f.latched_id = peek<uint32_t>(owner + 0x15ea8);
  for (uint32_t i = 0; i < 3; ++i) {
    auto &pod = f.pods[i];
    const auto at = behavior_for_handle(peek<uint32_t>(owner + 0x10810 + i * 4ull));
    if (!at || !handle || peek<uint32_t>(at + 0xc80) != handle || !read_at(at + 0x187c, pod.type))
      continue;
    pod.present = true;
    pod.program = peek<int32_t>(at + 0x39b4, -1);
    pod.charge = peek<int32_t>(at + 0x3b70);
    pod.charge_time = peek<float>(at + 0x3b78);
    pod.charge_step = peek<float>(at + 0x3b7c);
    pod.assist = peek<int32_t>(at + 0x39bc);
    pod.gun_level = peek<int32_t>(at + 0x1b44);
    pod.shot3_full = peek<float>(at + 0x1b48);
    pod.shot3 = peek<float>(at + 0x1b4c);
    pod.shot4_full = peek<float>(at + 0x1b50);
    pod.shot4 = peek<float>(at + 0x1b54);
    pod.move_mode = peek<uint32_t>(at + 0x3dc0);
    pod.error_time = peek<float>(at + 0x1894);
    pod.cooldown = peek<float>(owner + 0x16a30 + i * 8ull);
    pod.cooldown_left = peek<float>(owner + 0x16a34 + i * 8ull);
    pod.equipped = pod.type < 3 ? peek<uint32_t>(program_entry(pod.type)) : 0;
  }
  f.action = peek<uint32_t>(owner + 0x670);
  f.phase = peek<uint32_t>(owner + 0x674);
  f.action_flags = peek<uint32_t>(owner + 0x884);
  f.self_destruct = peek<float>(owner + 0x1061c);
  f.self_destruct_held = peek<int32_t>(owner + 0x17854);
  f.exploded = peek<uint32_t>(owner + 0x16ee0);
  f.berserk = peek<uint32_t>(owner + 0x12ac4);
  f.petting = peek<float>(owner + 0x170ac);
  f.incoming = peek<float>(owner + 0x17590);
  f.hp = peek<int32_t>(owner + 0x858);
  f.max_hp = peek<int32_t>(owner + 0x85c);
  f.shown_hp = peek<int32_t>(owner + 0x10668);
  f.lock_target = peek<uint32_t>(owner + 0x1ae0);
  f.locked = peek<uint32_t>(owner + 0x1ae4);
  f.lock_state = peek<uint32_t>(owner + 0x16c80);
  f.light = peek<uint32_t>(owner + 0x174b0);
  f.light_block = peek<int32_t>(owner + 0x174b4);
  f.fired = peek<float>(owner + 0x177e4);
  f.controlling = peek<uint32_t>(owner + 0x12a68);
  f.state_12aa4 = peek<uint32_t>(owner + 0x12aa4);
  f.state_bc4 = peek<uint32_t>(owner + 0xbc4);
  f.state_1783c = peek<float>(owner + 0x1783c);
  f.state_10620 = peek<float>(owner + 0x10620);
  f.limits = peek<uint32_t>(owner + 0x16d18);
  f.model = peek<uint32_t>(owner + 0x5b8);
  f.local = peek<uint32_t>(owner + 0x10b64);
  f.flags = read_game_flags();
  f.sta2 = peek<uint32_t>(exe_base + build->flags_sta + 4); // STA2 follows STA
  f.difficulty = peek<int32_t>(exe_base + build->difficulty, -1);
  f.self_destruct_setting = peek<uint32_t>(exe_base + build->self_destruct_setting);
  read_at(exe_base + table->pet_counts, f.pets);
  f.conversation = conversation_open();
  return f;
}

static json pod_json(const np::Facts &f, uint32_t held, uint32_t pressed) {
  json pods = json::array();
  for (const auto &p : f.pods) {
    if (!p.present) {
      pods.push_back(nullptr);
      continue;
    }
    pods.push_back({{"type", p.type},
                    {"program", p.program},
                    {"equipped", p.equipped},
                    {"charge", p.charge},
                    {"charge_time", p.charge_time},
                    {"charge_step", p.charge_step},
                    {"assist", p.assist},
                    {"gun_level", p.gun_level},
                    {"shot3_time", p.shot3},
                    {"shot3_full", p.shot3_full},
                    {"shot4_time", p.shot4},
                    {"shot4_full", p.shot4_full},
                    {"move_mode", p.move_mode},
                    {"error_time", p.error_time},
                    {"cooldown", p.cooldown},
                    {"cooldown_left", p.cooldown_left}});
  }
  return {{"active", f.active},         {"requested", f.requested},
          {"human_held", hex(f.held)},  {"human_pressed", hex(f.pressed)},
          {"held", hex(held)},          {"pressed", hex(pressed)},
          {"latch", f.latch},           {"latched_id", f.latched_id},
          {"fired", f.fired},           {"pods", pods}};
}
static json player_json(const np::Facts &f) {
  return {{"action", hex(f.action)},
          {"phase", f.phase},
          {"action_flags", hex(f.action_flags)},
          {"self_destruct", f.self_destruct},
          {"self_destruct_held", f.self_destruct_held},
          {"exploded", f.exploded},
          {"berserk", f.berserk},
          {"petting", f.petting},
          {"pets", f.pets},
          {"incoming", f.incoming},
          {"hp", f.hp},
          {"max_hp", f.max_hp},
          {"shown_hp", f.shown_hp},
          {"lock_target", hex(f.lock_target)},
          {"locked", f.locked},
          {"lock_state", f.lock_state},
          {"light", f.light},
          {"light_block", f.light_block},
          {"difficulty", f.difficulty},
          {"model", hex(f.model)},
          {"limits", hex(f.limits)},
          {"sta", hex(f.flags.sta)},
          {"sta2", hex(f.sta2)},
          {"stop", hex(f.flags.stop)},
          {"stop2", hex(f.flags.stop2)},
          {"game", hex(f.flags.game)},
          {"game_mode", f.flags.game_mode},
          {"scene_state", f.flags.scene_state},
          {"conversation", f.conversation}};
}

// What a sampler compares: a float stands in steps, so a running timer gives
// one line a step and not one a frame.
struct Values {
  std::vector<int64_t> v;
  Values &i(int64_t value) {
    v.push_back(value);
    return *this;
  }
  Values &f(double value, double step) {
    v.push_back(np::quantise(value, step));
    return *this;
  }
};
constexpr uint64_t sample_interval = 100; // ms

static std::mutex state_mutex;
// Under state_mutex.
static np::Facts last_facts;
static uint32_t last_held{}, last_pressed{}; // the words the game went on to read
static np::ChangeGate open_gate;
// Read by hooks on other threads.
static std::atomic<bool> choice_hold{}, choice_confirm{};
// The held option was on the cursor in an earlier frame of the open menu.
static std::atomic<bool> choice_shown{};
static std::atomic<uint32_t> choice_writes{};
static std::atomic<int> choice_option{-1};

// The snapshot carries what live pass 1 confirmed. The probe logs what it did
// not: the pat, berserk, and the flag before a hit (R6), which never showed.
static void sample(const np::Facts &f) {
  Values open;
  open.i(f.action).i(f.berserk).f(f.petting, 10).i(f.pets[0]).i(f.pets[1]).i(f.pets[2])
      .f(f.incoming, 5).i(f.hp);
  if (open_gate.due(open.v, now_ms(), sample_interval))
    note("open", {{"action", hex(f.action)}, {"berserk", f.berserk}, {"petting", f.petting},
                  {"pets", f.pets}, {"incoming", f.incoming}, {"hp", f.hp}});
}

// Right after the game computed them, and before the adapter puts Neuro's input
// in: the words as the human gave them.
static void human_input(uintptr_t base) {
  human_held = human_pressed = 0;
  if (!active.load(std::memory_order_relaxed) || base - 0xca0 != player.load() || !player.load())
    return;
  read_at(base + 0x738, human_held);
  read_at(base + 0x73c, human_pressed);
}
// After the adapter's own input logic.
static void frame(uintptr_t base) {
  const auto owner = base - 0xca0;
  if (!active.load(std::memory_order_relaxed) || owner != player.load() || !owner)
    return;
  ++frames;
  last_frame = now_ms();
  auto f = read_facts(owner);
  uint32_t held{}, pressed{};
  if (!read_at(base + 0x738, held) || !read_at(base + 0x73c, pressed))
    return;
  // A press lasts one frame, which the samplers' rate limit can skip. `reached`
  // is what the lease left of it, with Neuro's own program press.
  constexpr uint32_t watched =
      neur::button::program | neur::button::next_pod | neur::button::previous_pod;
  if (human_pressed & watched)
    note("human_press", {{"pressed", hex(human_pressed & watched)},
                         {"reached", hex(pressed & watched)}});
  std::lock_guard<std::mutex> lock(state_mutex);
  sample(f);
  last_facts = f;
  last_held = held;
  last_pressed = pressed;
}

static neur::ChoiceWindow choice_window() {
  return neur::read_choice_window(manager() + talk, [](uintptr_t address, auto &value) {
           return read_at(address, value);
         }).value_or(neur::ChoiceWindow{});
}
// A confirm is armed for the menu that was open: once that menu is gone it must
// not take the next one.
static void choice_closed() {
  choice_confirm = false;
  choice_shown = false;
}
// Draw the highlight on an option, as the game's cursor function (977ee0) does
// after each cursor write. Only the function the probe's table names is called.
using ChoiceHighlight = void(WINAPI *)(void *, int32_t);
static bool highlight_choice(uintptr_t window, int32_t option) {
  uintptr_t vtable{}, function{};
  if (!read_at(window, vtable) || !read_at(vtable + np::choice_highlight_slot, function) ||
      function != exe_base + table->choice_highlight)
    return false;
  reinterpret_cast<ChoiceHighlight>(function)(reinterpret_cast<void *>(window), option);
  return true;
}

// The message windows' confirm check for the dialogue window: nullopt leaves
// the answer to the game, else the answer to give without calling it.
static std::optional<bool> choice(uintptr_t window) {
  if (!active.load(std::memory_order_relaxed) || !choice_hold.load() ||
      window != manager() + talk)
    return std::nullopt;
  const auto w = choice_window();
  if (!w.choosing()) {
    choice_closed();
    return std::nullopt;
  }
  const np::ChoiceHold hold{true, choice_option.load(), choice_confirm.load(),
                            choice_shown.load()};
  const auto step =
      np::choice_step(w, hold, peek<uint32_t>(exe_base + table->choice_recorder, 1) != 0);
  if (step.confirm == np::ChoiceStep::Confirm::game)
    return std::nullopt;
  json fields{{"count", w.count}, {"base", w.base}, {"cursor", w.cursor},
              {"option", hold.option}, {"confirm_delay", w.confirm_delay}};
  if (step.cursor) {
    const bool written = write_at(window + 0x168, *step.cursor);
    const bool drawn = written && highlight_choice(window, hold.option);
    // The pointer on another option means a write every frame: log the first.
    if (choice_writes++ == 0 || !hold.shown) {
      fields["written"] = written;
      fields["highlight_drawn"] = drawn;
      note("choice_cursor", fields);
    }
  }
  if (hold.option >= 0)
    choice_shown = true;
  if (step.confirm != np::ChoiceStep::Confirm::accept)
    return false;
  fields["cursor_writes"] = choice_writes.load();
  choice_hold = false;
  choice_closed();
  note("choice_accept", fields);
  return true;
}

// Runs in the adapter's UI-step hook.
static void ui_step() {
  if (!active.load(std::memory_order_relaxed))
    return;
  if (!choice_window().choosing())
    choice_closed();
}

// Every 100 ms on the probe's own thread: the local player.
static void scan() {
  struct Descriptor {
    uint32_t handle, pad;
    uintptr_t entity;
  };
  uintptr_t list{}, found{};
  uint32_t count{}, found_handle{};
  if (read_at(entity_list_global, list) && read_at(entity_count_global, count) && list &&
      count > 0 && count <= 65536) {
    std::vector<Descriptor> descriptors(count);
    if (read_bytes(list, descriptors.data(), count * sizeof(Descriptor)))
      for (const auto &d : descriptors) {
        std::array<uint8_t, 0x50> data{};
        if (!d.entity || !read_bytes(d.entity, data.data(), data.size()))
          continue;
        uintptr_t behavior{};
        uint32_t handle{}, entity_flags{};
        memcpy(&behavior, data.data() + 0x48, 8);
        memcpy(&handle, data.data() + 0x30, 4);
        memcpy(&entity_flags, data.data() + 0x2c, 4);
        if (!behavior || ((handle ^ d.handle) & 0xffffff00))
          continue;
        const auto *name = reinterpret_cast<const char *>(data.data() + 8);
        if (strncmp(name, "Player", 32))
          continue;
        const auto hp = peek<int32_t>(behavior + 0x858, -1);
        if (!(entity_flags & 3) && hp >= 0 && hp <= 10000000 && is_pl0000(behavior)) {
          found = behavior;
          found_handle = handle;
        }
      }
  }
  player_handle = found_handle;
  player = found;
}

static json toggles() {
  return {{"choice_hold", choice_hold.load()},
          {"choice_option", choice_option.load()},
          {"choice_confirm", choice_confirm.load()},
          {"choice_cursor_writes", choice_writes.load()}};
}

static json command(const std::string &line) {
  const auto request = json::parse(line, nullptr, false);
  if (!request.is_object() || !request.value("cmd", json()).is_string())
    return {{"ok", false}, {"error", "expected {\"cmd\": \"...\", \"args\": [...]}"}};
  const auto verb = request["cmd"].get<std::string>();
  std::vector<std::string> args;
  for (const auto &arg : request.value("args", json::array()))
    if (arg.is_string())
      args.push_back(arg.get<std::string>());
  std::string error;
  const auto parsed = np::parse(verb, args, error);
  if (!parsed)
    return {{"ok", false}, {"error", error}};
  if (!active)
    return {{"ok", false}, {"error", unavailable}};
  const auto &c = *parsed;
  std::string label = verb;
  for (const auto &arg : args)
    label += " " + arg;
  std::lock_guard<std::mutex> lock(state_mutex);
  if (c.verb != np::Verb::state)
    note("command", {{"line", label}});
  switch (c.verb) {
  case np::Verb::state: {
    const auto age = now_ms() - last_frame.load();
    json out{{"ok", true},
             {"frame", frames.load()},
             {"player_found", player.load() != 0},
             {"toggles", toggles()}};
    if (frames.load()) {
      out["frame_age_ms"] = age;
      out["pod"] = pod_json(last_facts, last_held, last_pressed);
      out["player"] = player_json(last_facts);
    }
    return out;
  }
  case np::Verb::stop:
    choice_hold = false;
    choice_confirm = false;
    return {{"ok", true}, {"toggles", toggles()}};
  case np::Verb::choice: {
    // Holding or confirming an option needs the menu that has it. A hold
    // without an option only keeps back the human's confirm, at any time.
    const auto window = choice_window();
    const auto refused = [&](int32_t option) -> std::optional<json> {
      const auto *why = np::choice_refusal(window, option);
      if (!why)
        return std::nullopt;
      return json{{"ok", false}, {"error", why}, {"window_state", window.state},
                  {"count", window.count}, {"option", option}};
    };
    if (c.mode == "hold") {
      if (const auto no = c.value >= 0 ? refused(c.value) : std::nullopt)
        return *no;
      choice_option = c.value;
      choice_confirm = false;
      choice_shown = false;
      choice_writes = 0;
      choice_hold = true;
    } else if (c.mode == "release") {
      choice_hold = false;
      choice_closed();
    } else if (!choice_hold.load() || choice_option.load() < 0) {
      return {{"ok", false}, {"error", "hold an option first: `poke choice hold <k>`"}};
    } else if (const auto no = refused(choice_option.load())) {
      return *no;
    } else {
      choice_confirm = true;
    }
    return {{"ok", true}, {"toggles", toggles()}};
  }
  }
  return {{"ok", false}, {"error", "unknown command"}};
}

static void serve(SOCKET client) {
  if (client == INVALID_SOCKET)
    return;
  DWORD timeout = 2000;
  setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char *>(&timeout),
             sizeof(timeout));
  std::string line;
  char block[1024];
  while (line.find('\n') == std::string::npos && line.size() < 65536) {
    const int got = recv(client, block, sizeof(block), 0);
    if (got <= 0)
      break;
    line.append(block, static_cast<size_t>(got));
  }
  json reply;
  try {
    reply = command(line.substr(0, line.find('\n')));
  } catch (...) {
    reply = {{"ok", false}, {"error", "the probe failed on this command"}};
  }
  const auto text = reply.dump(-1, ' ', false, json::error_handler_t::replace) + "\n";
  send(client, text.data(), static_cast<int>(text.size()), 0);
  closesocket(client);
}
// `neur-automata poke` connects here; the bridge keeps its own socket.
static DWORD WINAPI server(void *) {
  WSADATA ws{};
  if (WSAStartup(MAKEWORD(2, 2), &ws))
    return 0;
  const SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(np::port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  if (listener == INVALID_SOCKET ||
      bind(listener, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) == SOCKET_ERROR ||
      listen(listener, 4) == SOCKET_ERROR) {
    note("server", {{"listening", false}, {"error", WSAGetLastError()}});
    return 0;
  }
  note("server", {{"listening", true}, {"port", np::port}});
  uint64_t next_scan{};
  while (running) {
    fd_set readable;
    FD_ZERO(&readable);
    FD_SET(listener, &readable);
    timeval wait{0, 50000};
    if (select(0, &readable, nullptr, nullptr, &wait) > 0)
      serve(accept(listener, nullptr, nullptr));
    if (active && now_ms() >= next_scan) {
      next_scan = now_ms() + 100;
      try {
        scan();
      } catch (...) {
        note_hook_error("probe scan");
      }
    }
  }
  closesocket(listener);
  return 0;
}

// Check every site. Any mismatch leaves the whole probe off.
static void install() {
  const auto path = module_dir() + L"\\neur-automata-probe.log";
  file = _wfopen(path.c_str(), L"a");
  table = np::addresses_for(build);
  const auto refuse = [](std::string why) {
    unavailable = "the probe is off: " + why;
    note("start", {{"ready", false}, {"reason", why}});
    log_line("probe off: " + why);
  };
  if (!table)
    return refuse("this build has no probe addresses");
  if (!input_hook_installed || !original_choice_confirm || !original_ui_step)
    return refuse("the adapter's input, dialogue or UI-step hook is not installed");
  for (size_t i = 0; i < std::size(np::sites); ++i)
    if (!code_matches(table->*np::sites[i].site, np::sites[i].pattern))
      return refuse("unexpected code at site " + std::to_string(i) + " (" +
                    hex(table->*np::sites[i].site) + ")");
  active = true;
  note("start", {{"ready", true}, {"build", "26534214"}});
  log_line("probe on; poke port " + std::to_string(np::port));
}

} // namespace probe_live
