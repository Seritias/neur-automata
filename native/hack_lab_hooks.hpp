// Starts any board of the hacking minigame and records boards frame by frame, for tests.
// Only `build_native.py --move` compiles this: the DLL that players get has no such code
// (scripts/check_wheel.py looks for `marker`). probe_hooks.hpp includes it inside probe_live,
// so it also needs `install --probe`.

namespace hack_lab {
namespace nh = neur::hack;

static constexpr char marker[] = "neur-automata can start a hacking minigame";

static std::mutex mutex; // guards all below
static std::optional<int32_t> wanted; // the board to start, until a frame takes it
static json answer;
static bool recording{}, endless{}; // `endless`: a hit costs no life
static std::string lines;
static uint64_t frames{};

static json refuse(std::string why) { return {{"ok", false}, {"error", std::move(why)}}; }

// 808990 (board, whether the player started it): the start behind the story's own hacks.
using StartHack = void(WINAPI *)(int32_t, int32_t);

// The player's own input frame, on the game's thread.
static void input_frame() {
  int32_t board{};
  {
    std::lock_guard<std::mutex> lock(mutex);
    if (!wanted)
      return;
    board = *wanted;
  }
  json reply;
  if (peek<int32_t>(exe_base + build->hacking_phase, -1) ||
      (peek<uint32_t>(exe_base + build->hacking_flags) & hack_board::running)) {
    reply = refuse("a hacking minigame is running");
  } else {
    game<StartHack>(build->start_hack)(board, 1);
    const auto after = peek<int32_t>(exe_base + build->hacking_phase, -1);
    const auto loaded = peek<int32_t>(exe_base + build->hacking_board, -1);
    reply = after == 2 ? json{{"ok", true}, {"board", hex(static_cast<uint32_t>(loaded))}}
                       : refuse("the game did not start it");
    note("hack-start", {{"board", hex(static_cast<uint32_t>(board))}, {"phase", after}});
  }
  std::lock_guard<std::mutex> lock(mutex);
  answer = std::move(reply);
  wanted.reset();
}
static json start(const json &request) {
  const auto board = request.value("board", json());
  // The difficulty in force, 0 Easy to 3 Very Hard. The game saves it with everything else.
  const auto difficulty = request.value("difficulty", json());
  if (!board.is_number_integer())
    return refuse("expected \"board\": its number, 2593 for qa21");
  if (!code_matches(build->*neur::code::start_hack.site, neur::code::start_hack.bytes))
    return refuse("the game's code that starts the minigame is not the expected one");
  if (difficulty.is_number_integer() && difficulty >= 0 && difficulty <= 3)
    write_at(exe_base + build->difficulty, difficulty.get<int32_t>());
  {
    std::lock_guard<std::mutex> lock(mutex);
    wanted = board.get<int32_t>();
  }
  for (const auto until = now_ms() + 1000; now_ms() < until; Sleep(10)) {
    std::lock_guard<std::mutex> lock(mutex);
    if (!wanted)
      return answer;
  }
  std::lock_guard<std::mutex> lock(mutex);
  if (!wanted)
    return answer;
  wanted.reset();
  return refuse("the player's input did not run for a second");
}

static void flush() {
  if (lines.empty())
    return;
  const auto path = module_dir() + L"\\neur-automata-hack.jsonl";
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
  if (request.contains("endless"))
    endless = request.value("endless", false);
  if (!recording)
    flush();
  return {{"ok", true}, {"recording", recording}, {"frames", frames}};
}

static double round3(double value) { return std::round(value * 1000) / 1000; }

// What rays from a point run into, all around.
static json rays(float x, float y, float z) {
  json out = json::array();
  const auto cast = game_ray.load();
  if (!cast || !collision_world_ready())
    return out;
  for (int k = 0; k < 24; ++k) {
    const float angle = static_cast<float>(k) * 0.2617994f;
    const float dx = std::sin(angle), dz = std::cos(angle);
    neur::ray::Vec4 from{x, y, z, 1};
    for (int hits = 0, piece = 0; piece < 8 && hits < 3; ++piece) {
      const neur::ray::Vec4 to{from.x + dx * 8, y, from.z + dz * 8, 1};
      neur::ray::Hit hit{};
      if (!cast(&hit, &from, &to, &neur::ray::pod_bullet)) {
        from = to;
        continue;
      }
      ++hits;
      uint32_t owner{};
      if (hit.owner)
        read_at(reinterpret_cast<uintptr_t>(hit.owner), owner);
      out.push_back({k * 15, round3(hit.point.x), round3(hit.point.z), hex(owner),
                     round3(hit.normal.x), round3(hit.normal.z)});
      from = {hit.point.x + dx * 0.05f, y, hit.point.z + dz * 0.05f, 1};
    }
  }
  return out;
}

// After hack_board read the board, before the ship's update. Under hack_board::mutex.
static void frame(uintptr_t player, uint64_t microseconds,
                  const std::optional<nh::Control> &control) {
  std::lock_guard<std::mutex> lock(mutex);
  ++frames;
  if (endless)
    write_at(player + 0x128ec, int32_t{3});
  if (!recording)
    return;
  const auto &scene = hack_board::scene;
  json row{{"f", frames}, {"t", round3(scene.board.now)}, {"us", microseconds}};
  row["board"] = hex(static_cast<uint32_t>(peek<int32_t>(exe_base + build->hacking_board)));
  const auto body = behavior_for_handle(peek<uint32_t>(player + 0x128d0));
  row["ship"] = {{"x", round3(peek<float>(player + 0x50))},
                 {"y", round3(peek<float>(player + 0x54))},
                 {"z", round3(peek<float>(player + 0x58))},
                 {"x40", round3(peek<float>(player + 0x40))},
                 {"yaw", round3(peek<float>(player + 0x94))},
                 {"aim", round3(peek<float>(body + 0x94))},
                 {"stick", round3(peek<float>(player + 0x1434))},
                 {"stick_yaw", round3(peek<float>(player + 0x143c))},
                 {"held", peek<uint32_t>(player + 0x13d8)},
                 {"target", peek<uint32_t>(player + 0x12900)},
                 {"lives", peek<int32_t>(player + 0x128ec)},
                 {"safe", round3(peek<float>(player + 0x12908))},
                 {"wave", round3(peek<float>(player + 0x1290c))},
                 {"dying", peek<int32_t>(player + 0x128f8)}};
  if (control)
    row["control"] = {round3(control->stick.x), round3(control->stick.z), control->aim,
                      control->yaw ? json(round3(*control->yaw)) : json(nullptr), control->fire};
  json timers = json::array();
  for (uint32_t i = 0; i < 6; ++i) {
    const auto at = exe_base + build->board_timers + 8 + i * 0x38;
    if (peek<int32_t>(at) == 1)
      timers.push_back({i, peek<int32_t>(at + 8), peek<int32_t>(at + 0x10),
                        round3(peek<float>(at + 0x14)), round3(peek<float>(at + 0x18))});
  }
  row["timers"] = timers;
  json enemies = json::array();
  for (size_t i = 0; i < scene.board.enemies.size(); ++i) {
    const auto &e = scene.board.enemies[i];
    const auto &d = scene.details[i];
    enemies.push_back({e.handle, hex(d.model), d.variant, d.state, round3(e.at.x), round3(e.at.z),
                       round3(e.yaw), e.life, d.shield, e.open, round3(e.radius), d.move, d.gun,
                       d.pattern, d.aim, round3(d.reload), round3(d.shot_speed), d.contact});
  }
  row["enemies"] = enemies;
  json bullets = json::array();
  for (const auto &b : scene.board.bullets)
    bullets.push_back({round3(b.at.x), round3(b.at.z), round3(b.velocity.x), round3(b.velocity.z),
                       round3(b.radius), b.black});
  row["bullets"] = bullets;
  static size_t walls{};
  static int64_t last_board{};
  static double last_time{};
  const auto board = peek<int32_t>(exe_base + build->hacking_board);
  if (scene.board.walls.size() != walls || board != last_board || frames % 120 == 0) {
    json list = json::array();
    for (const auto &w : scene.board.walls)
      list.push_back({round3(w.at.x), round3(w.at.z), round3(w.half.x), round3(w.half.z),
                      round3(w.yaw), w.deadly});
    row["walls"] = list;
    walls = scene.board.walls.size();
  }
  static int until_rays{};
  if (board != last_board || scene.board.now - last_time > 0.2)
    until_rays = 30;
  last_board = board;
  last_time = scene.board.now;
  if (until_rays && !--until_rays)
    row["rays"] = rays(peek<float>(player + 0x50), peek<float>(player + 0x54) + 0.3f,
                       peek<float>(player + 0x58));
  row["difficulty"] = peek<int32_t>(exe_base + build->difficulty);
  lines += row.dump() + "\n";
  if (lines.size() > 1 << 20)
    flush();
}

// After the ship's update: what hit it, when a hit was counted in this frame.
static void after(uintptr_t player) {
  std::lock_guard<std::mutex> lock(mutex);
  static int32_t lives{};
  const auto now = peek<int32_t>(player + 0x128ec);
  if (!recording || now >= std::exchange(lives, now))
    return;
  json records = json::array();
  const auto receiver = player + 0x10120;
  const auto list = peek<uint64_t>(receiver + 0x48);
  for (uint32_t i = 0; i < std::min<uint32_t>(peek<uint32_t>(receiver + 0x70), 8); ++i) {
    const auto record = list + i * 0xc0;
    const auto by = peek<uint32_t>(record + 0x68);
    const auto body = behavior_for_handle(by);
    records.push_back(
        {{"kind", peek<int32_t>(record + 4)},
         {"at", {round3(peek<float>(record + 0x40)), round3(peek<float>(record + 0x44)), round3(peek<float>(record + 0x48))}},
         {"by", hex(by)},
         {"model", hex(peek<uint32_t>(body + 0x5b8))},
         {"shot", peek<int32_t>(body + 0xdc0)},
         {"state", peek<int32_t>(body + 0x674)},
         {"by_at", {round3(peek<float>(body + 0x50)), round3(peek<float>(body + 0x58))}},
         {"v", {round3(peek<float>(body + 0xdf0)), round3(peek<float>(body + 0xdf8))}},
         {"from", hex(peek<uint32_t>(body + 0xda0))}});
  }
  lines += json{{"hit", records}, {"f", frames}, {"lives", now},
                {"ship", {round3(peek<float>(player + 0x50)), round3(peek<float>(player + 0x58))}}}.dump() + "\n";
}

} // namespace hack_lab
