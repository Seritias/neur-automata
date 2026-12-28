// The probe's half that reads the running game. dinput8.cpp includes it once,
// after its memory helpers; probe.hpp holds what can be tested without the game.
// Nothing here runs unless the adapter was installed with `install --probe`.
#include "probe.hpp"
#ifdef NEUR_PROBE_MOVE
#include "end_hack.hpp"
#include "move.hpp"
#endif

namespace probe_live {
namespace np = neur::probe;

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
// The snapshot carries what live pass 1 confirmed. The probe logs what it did
// not: the pat, berserk, and the flag before a hit (R6), which never showed.
static void sample(const np::Facts &f) {
  Values open;
  open.i(f.action).i(f.berserk).f(f.petting, 10).f(f.incoming, 5).i(f.hp);
  if (open_gate.due(open.v, now_ms(), sample_interval))
    note("open", {{"action", hex(f.action)}, {"berserk", f.berserk}, {"petting", f.petting},
                  {"incoming", f.incoming}, {"hp", f.hp}});
}

#ifdef NEUR_PROBE_MOVE
#include "end_hack_hooks.hpp"
#include "hack_lab_hooks.hpp"
#include "credits_lab_hooks.hpp"
#include "move_hooks.hpp"
#endif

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
  {
    std::lock_guard<std::mutex> lock(state_mutex);
    sample(f);
    last_facts = f;
    last_held = held;
    last_pressed = pressed;
  }
#ifdef NEUR_PROBE_MOVE
  mover::frame(owner);
  hack_ender::frame(owner);
  hack_lab::input_frame();
  credits_lab::input_frame();
#endif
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
  // A script can hand the human the other android, which has another name.
  if (const auto played = played_handle())
    if (const auto behavior = behavior_for_handle(played); behavior && is_pl0000(behavior)) {
      found = behavior;
      found_handle = played;
    }
  player_handle = found_handle;
  player = found;
}

static json command(const std::string &line) {
  const auto request = json::parse(line, nullptr, false);
  if (!request.is_object() || !request.value("cmd", json()).is_string())
    return {{"ok", false}, {"error", "expected {\"cmd\": \"...\"}"}};
  const auto cmd = request["cmd"].get<std::string>();
#ifdef NEUR_PROBE_MOVE
  const bool developers = cmd == "move" || cmd == "move-state" || cmd == "hack-end" ||
                          cmd == "hack-start" || cmd == "hack-record" ||
                          cmd == "credits-start" || cmd == "credits-helpers" ||
                          cmd == "credits-record";
#else
  constexpr bool developers = false;
#endif
  if (cmd != "state" && !developers)
    return {{"ok", false}, {"error", "unknown command"}};
  if (!active)
    return {{"ok", false}, {"error", unavailable}};
#ifdef NEUR_PROBE_MOVE
  if (cmd == "hack-end")
    return hack_ender::end(request);
  if (cmd == "hack-start")
    return hack_lab::start(request);
  if (cmd == "hack-record")
    return hack_lab::record(request);
  if (cmd == "credits-start")
    return credits_lab::start(request);
  if (cmd == "credits-helpers")
    return credits_lab::switch_helpers(request);
  if (cmd == "credits-record")
    return credits_lab::record(request);
  if (developers)
    return cmd == "move" ? mover::start(request) : mover::state();
#endif
  std::lock_guard<std::mutex> lock(state_mutex);
  json out{{"ok", true}, {"frame", frames.load()}, {"player_found", player.load() != 0}};
  if (frames.load()) {
    out["frame_age_ms"] = now_ms() - last_frame.load();
    out["pod"] = pod_json(last_facts, last_held, last_pressed);
    out["player"] = player_json(last_facts);
  }
#ifdef NEUR_PROBE_MOVE
  out["network"] = credits_lab::network();
  out["credits"] = credits_lab::state();
#endif
  return out;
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
#ifdef NEUR_PROBE_MOVE
        credits_lab::watch();
#endif
      } catch (...) {
        note_hook_error("probe scan");
      }
    }
  }
  closesocket(listener);
  return 0;
}

// Start sampling. On another build, or without the input hook, the probe stays off.
static void install() {
  const auto path = module_dir() + L"\\neur-automata-probe.log";
  file = _wfopen(path.c_str(), L"a");
  const auto refuse = [](std::string why) {
    unavailable = "the probe is off: " + why;
    note("start", {{"ready", false}, {"reason", why}});
    log_line("probe off: " + why);
  };
  if (!input_hook_installed)
    return refuse("the adapter's input hook is not installed");
  active = true;
  note("start", {{"ready", true}});
#ifdef NEUR_PROBE_MOVE
  log_line(mover::marker);
  log_line(hack_ender::marker);
  log_line(hack_lab::marker);
  log_line(credits_lab::marker);
#endif
  log_line("probe on; poke port " + std::to_string(np::port));
}

} // namespace probe_live
