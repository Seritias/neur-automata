// Ending E's shooter for tests: keeps the game's network off, starts the shooter at any part,
// gives the ship invented helpers and records it frame by frame. Only `build_native.py --move`
// compiles this: the DLL that players get has no such code (scripts/check_wheel.py looks for
// `marker`). probe_hooks.hpp includes it inside probe_live, so all but the block of the
// network also needs `install --probe`.

namespace credits_lab {
namespace nh = neur::hack;
namespace nc = neur::credits;

static constexpr char marker[] = "neur-automata can start the credits of ending E";

// The game switches its network on when the offer to connect is accepted, and by itself when
// it loads a save in which that was done once. Both go through one function, and a No from it
// keeps the game offline.
static std::atomic<bool> blocked{};
static std::atomic<uint32_t> refused{};
static uint64_t(WINAPI *original_go_online)(){};
static uint64_t WINAPI go_online_hook() {
  log_line("the game's network stays off, refusal " + std::to_string(++refused));
  return 0;
}
template <class Install> static void block_network(Install install) {
  blocked = code_matches(build->*neur::code::go_online.site, neur::code::go_online.bytes) &&
            install(exe_base + build->go_online, reinterpret_cast<void *>(&go_online_hook),
                    reinterpret_cast<void **>(&original_go_online));
  log_line(blocked ? "the game's network is blocked" : "THE GAME'S NETWORK IS NOT BLOCKED");
}
static json network() {
  return {{"blocked", blocked.load()},
          {"refused", refused.load()},
          {"online", peek<int32_t>(exe_base + build->online, -1)},
          {"save_goes_online", peek<uint8_t>(exe_base + build->save_goes_online, 255)}};
}
static bool offline() { return blocked && !peek<int32_t>(exe_base + build->online, -1); }

static json state() {
  const auto phase = credits_phase();
  json out{{"phase", hex(peek<uint32_t>(exe_base + build->phase))}};
  if (!phase)
    return out;
  const auto deaths = exe_base + build->credits_deaths;
  out["state"] = phase->state;
  out["step"] = phase->step;
  out["offer"] = {phase->offers, phase->offer_step};
  out["next_line"] = peek<int32_t>(exe_base + build->credits_waves + 0xfd8);
  out["lost"] = peek<int32_t>(exe_base + build->credits_waves + 0x1004);
  out["cleared"] = peek<int32_t>(exe_base + build->credits_waves + 0x1008);
  out["deaths"] = peek<int32_t>(deaths);
  out["starts_at"] = peek<int32_t>(deaths + 4);
  out["help"] = peek<int32_t>(deaths + 8);
  out["until_offer"] = peek<int32_t>(deaths + 12);
  out["messages"] = peek<uint64_t>(exe_base + build->other_players + 8);
  return out;
}
// On the probe's thread, ten times a second.
static void watch() {
  static json last_network, last_state;
  if (auto now = network(); now != last_network) {
    log_line("network " + now.dump());
    note("network", now);
    last_network = std::move(now);
  }
  auto now = state();
  now.erase("next_line");
  if (now != last_state) {
    note("credits", now);
    last_state = std::move(now);
  }
}

static std::mutex mutex; // guards all below
struct Start {
  bool pods{};
  int32_t line{}, deaths{};
};
static std::optional<Start> wanted; // until a frame takes it
static json answer;
static bool recording{}, helping{};
static std::string lines;
static uint64_t frames{};

static json refuse(std::string why) { return {{"ok", false}, {"error", std::move(why)}}; }

// The player's own input frame, on the game's thread.
static void input_frame() {
  std::lock_guard<std::mutex> lock(mutex);
  if (!wanted)
    return;
  const auto start = *wanted;
  wanted.reset();
  if (!offline()) {
    answer = refuse("the game's network is not off");
  } else if (credits_phase() ||
             (peek<uint32_t>(exe_base + build->hacking_flags) & hack_board::running)) {
    answer = refuse("the credits or a hacking minigame run already");
  } else {
    // What the game keeps between the tries. "start" sets all of it to 0 by itself.
    write_at(exe_base + build->credits_deaths,
             std::array<int32_t, 5>{start.deaths, start.line, 0, 0, 0});
    using GoToPhase = void(WINAPI *)(void *, int32_t, const char *);
    game<GoToPhase>(build->go_to_phase)(reinterpret_cast<void *>(exe_base + build->phases),
                                        nc::phase, start.pods ? "start" : "shooting");
    note("credits-start", {{"pods", start.pods}, {"line", start.line}, {"deaths", start.deaths}});
    answer = {{"ok", true}};
  }
}
static json start(const json &request) {
  const auto part = request.value("part", 1), deaths = request.value("deaths", 0);
  if (part < 1 || part > static_cast<int>(nc::checkpoints.size()) || deaths < 0)
    return refuse("expected \"part\": 1 to 9, and \"deaths\": 0 or more");
  if (!code_matches(build->*neur::code::go_to_phase.site, neur::code::go_to_phase.bytes))
    return refuse("the game's code that starts a phase is not the expected one");
  {
    std::lock_guard<std::mutex> lock(mutex);
    wanted = {request.value("pods", false), nc::checkpoints[static_cast<size_t>(part - 1)], deaths};
  }
  for (const auto until = now_ms() + 1000; now_ms() < until; Sleep(10)) {
    std::lock_guard<std::mutex> lock(mutex);
    if (!wanted)
      return answer;
  }
  std::lock_guard<std::mutex> lock(mutex);
  if (!std::exchange(wanted, std::nullopt))
    return answer;
  return refuse("the player's input did not run for a second");
}

// The helpers fly along in every try until they are switched off.
static json switch_helpers(const json &request) {
  if (!offline())
    return refuse("the game's network is not off");
  std::lock_guard<std::mutex> lock(mutex);
  helping = request.value("on", false);
  return {{"ok", true}, {"helpers", helping}};
}
// Invented records in the game's own list, whose last one goes with each helper that is lost.
static bool invent_players() {
  const auto list = exe_base + build->other_players;
  const auto records = peek<uintptr_t>(list);
  constexpr uint32_t count = 20;
  if (!records || peek<uint64_t>(list + 16) < count)
    return false;
  const auto at = exe_base + build->other_players_lock;
  auto *section = peek<uint32_t>(at + 0x28) ? reinterpret_cast<CRITICAL_SECTION *>(at) : nullptr;
  if (section)
    EnterCriticalSection(section);
  bool good = true;
  for (uint32_t i = 0; i < count; ++i) {
    std::array<wchar_t, nc::Helpers::record_size / 2> record{}; // a name and a message
    swprintf(record.data(), nc::Helpers::name_length, L"Test pilot %u", count - i);
    good = good && write_at(records + i * nc::Helpers::record_size, record);
  }
  good = good && write_at(list + 8, uint64_t{count});
  if (section)
    LeaveCriticalSection(section);
  return good;
}
static void run_helpers(uintptr_t player) {
  static bool on{};
  const auto flag = player + nc::Helpers::on_at;
  if (helping && offline()) {
    if (!peek<uint64_t>(exe_base + build->other_players + 8) && !invent_players())
      return;
    if (!peek<int32_t>(flag))
      write_at(flag, int32_t{1});
    on = true;
  } else if (std::exchange(on, false)) {
    write_at(flag, int32_t{0});
  }
}

static void flush() {
  if (lines.empty())
    return;
  const auto path = module_dir() + L"\\neur-automata-ending-e.jsonl";
  if (FILE *out = _wfopen(path.c_str(), L"ab")) {
    fwrite(lines.data(), 1, lines.size(), out);
    fclose(out);
  }
  lines.clear();
}
static json record(const json &request) {
  std::lock_guard<std::mutex> lock(mutex);
  if (request.contains("on"))
    recording = request.value("on", false);
  if (!recording)
    flush();
  return {{"ok", true}, {"recording", recording}, {"frames", frames}};
}

static double round3(double value) { return std::round(value * 1000) / 1000; }

// After hack_board read the board, before the ship's update. Under hack_board::mutex.
static void frame(uintptr_t player, uint64_t microseconds,
                  const std::optional<nh::Control> &control) {
  std::lock_guard<std::mutex> lock(mutex);
  ++frames;
  run_helpers(player);
  if (!recording)
    return;
  const auto number = [](uintptr_t at) { return round3(peek<float>(at)); };
  const auto waves = exe_base + build->credits_waves;
  const auto body = behavior_for_handle(peek<uint32_t>(player + 0x174c4));
  json row{{"f", frames},
           {"ms", now_ms()},
           {"t", round3(hack_board::scene.board.now)},
           {"us", microseconds},
           {"try", hack_board::flight.status().number},
           {"phase", state()},
           {"all_sent", peek<int32_t>(waves + 4)},
           {"sent", peek<std::array<int32_t, 3>>(waves + 0xfdc)},
           {"timer", number(waves + 0xfe8)},
           {"timer_bits", peek<int32_t>(waves + 0xfe8)},
           {"places", peek<std::array<uint32_t, 12>>(waves + 8)}};
  row["ship"] = {{"x", number(player + 0x50)},
                 {"z", number(player + 0x58)},
                 {"body", {number(body + 0x50), number(body + 0x58)}},
                 {"yaw", number(body + 0x94)},
                 {"stick", number(player + 0x1434)},
                 {"stick_yaw", number(player + 0x143c)},
                 {"held", peek<uint32_t>(player + 0x13d8)},
                 {"target", peek<uint32_t>(player + 0x1ae0)},
                 {"lives", peek<int32_t>(player + 0x128ec)},
                 {"safe", number(player + 0x12908)},
                 {"wave", number(player + 0x1290c)},
                 {"dying", peek<int32_t>(player + 0x128f8)},
                 {"dying_for", peek<int32_t>(player + 0x128fc)}};
  if (control)
    row["control"] = {round3(control->stick.x), round3(control->stick.z), control->aim,
                      control->yaw ? json(round3(*control->yaw)) : json(nullptr), control->fire};
  json helpers = json::array();
  for (uint32_t i = 0; i < nc::Helpers::places; ++i) {
    const auto handle = peek<uint32_t>(player + nc::Helpers::ships_at + i * 4);
    if (const auto at = behavior_for_handle(handle))
      helpers.push_back({handle, number(at + 0x50), number(at + 0x58),
                         number(player + nc::Helpers::dying_at + i * 4)});
  }
  row["help"] = {peek<int32_t>(player + nc::Helpers::on_at), std::move(helpers)};
  json names = json::array();
  hack_board::objects.each(nh::model::name, [&](uint32_t handle, uint64_t object) {
    const auto at = static_cast<uintptr_t>(object);
    names.push_back({handle, number(at + 0x50), number(at + 0x58), peek<int32_t>(at + 0x590),
                     peek<int32_t>(at + 0x598), peek<int32_t>(at + 0x59c),
                     peek<int32_t>(at + 0x670), peek<int32_t>(at + 0x674),
                     peek<int32_t>(at + 0x858), number(at + 0x10a8), peek<int32_t>(at + 0x10e0),
                     number(at + 0x10bc), number(at + 0x10c0), peek<uint32_t>(at + 0x5c0) & 1});
  });
  row["names"] = std::move(names);
  auto text = row.dump();
  text.back() = ','; // goes on with the bullets, up to a thousand
  text += "\"bullets\":[";
  hack_board::objects.each(nh::model::bullet, [&](uint32_t handle, uint64_t object) {
    nh::Copy<0x50, 0xe5c> b;
    if (!read_bytes(static_cast<uintptr_t>(object) + 0x50, b.bytes.data(), b.bytes.size()) ||
        b.get<int32_t, 0x674>() != 1)
      return;
    char cells[256];
    const auto size = snprintf(
        cells, sizeof(cells), "%s[%u,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f]",
        text.back() == '[' ? "" : ",", handle, b.get<int32_t, 0xdc0>(), b.get<float, 0x50>(),
        b.get<float, 0x58>(), b.get<float, 0xdf0>(), b.get<float, 0xdf8>(), b.get<float, 0xe58>(),
        b.get<float, 0xde4>(), b.get<float, 0xe24>(), b.get<float, 0xe10>(),
        b.get<float, 0xe18>());
    if (size > 0 && static_cast<size_t>(size) < sizeof(cells))
      text += cells;
  });
  lines += text + "]}\n";
  if (lines.size() > 1 << 20)
    flush();
}

} // namespace credits_lab
