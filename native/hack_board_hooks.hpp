// The half of hack_board.hpp and hack_flight.hpp that touches the running game: the ship's
// update, in the hacks and in the credits of ending E. dinput8.cpp includes it once, after
// hacking_hooks.hpp and credits_hooks.hpp.
#undef far // words of windows.h that hack_pilot.hpp uses as names
#undef near
#include "hack_flight.hpp"

#ifdef NEUR_PROBE_MOVE
namespace probe_live::hack_lab {
static void frame(uintptr_t player, uint64_t microseconds,
                  const std::optional<neur::hack::Control> &control);
static void after(uintptr_t player);
}
namespace probe_live::credits_lab {
static void frame(uintptr_t player, uint64_t microseconds,
                  const std::optional<neur::hack::Control> &control);
}
#endif

namespace hack_board {
namespace nh = neur::hack;
namespace nc = neur::credits;

// The two games that are flown with this ship. Each has its own action of the player, its own
// update and its own handles on the player.
using ShipUpdate = void(WINAPI *)(void *);
struct Game {
  uint32_t action;    // the player's +670
  uint32_t body_at;   // of the ship
  uint32_t target_at; // of what it turns to, 0 for one that is left alone
  ShipUpdate original{};
  std::atomic<bool> installed{};
};
static Game hack_ship{0x42, 0x128d0, 0x12900}, credits_ship{0x46, 0x174c4, 0};

static std::mutex mutex; // guards all below
static nh::Objects objects;
static nh::Scene scene;
static nh::Flight flight;
static nh::ShipLease lease;
static nc::Helpers helpers;
static nh::View view;
static bool steerable{}; // seen from above, with the aim free
static uint64_t last_frame{}; // ms
static double clock{};        // s, the game's own time on the boards
static uint64_t measured{};   // the number of the board that the two below belong to
static int age{};             // the frames of this board so far, up to `settled`
constexpr int settled = 6;    // the camera turns to a new board in its first frames
static int looks{};

static bool read(uint64_t address, void *target, size_t size) {
  return read_bytes(static_cast<uintptr_t>(address), target, size);
}
static uint32_t flags() {
  uint32_t flags{};
  if (build)
    read_at(exe_base + build->hacking_flags, flags);
  return flags;
}
constexpr uint32_t started_by_player = 0x40000000, running = 0x08000000, side_view = 0x02000000;
static bool f8() { return (GetAsyncKeyState(VK_F8) & 0x8000) != 0; }
// How a try of the shooter in the credits stands.
struct Waves {
  int32_t next_line{}, lost{}, cleared{}, deaths{};
};
static std::optional<Waves> waves() {
  const auto phase = credits_phase();
  if (!phase || (phase->state != nc::Phase::shooter && phase->state != nc::Phase::cleared))
    return std::nullopt;
  const auto at = exe_base + build->credits_waves;
  Waves w;
  if (!read_at(at + 0xfd8, w.next_line) || !read_at(at + 0x1004, w.lost) ||
      !read_at(at + 0x1008, w.cleared) || !read_at(exe_base + build->credits_deaths, w.deaths))
    return std::nullopt;
  return w;
}
// Whether neither a hack nor a try in the credits runs. The end of one is noticed here, with
// a bridge or without, and so is F8 while the ship stands still. Often enough that no short
// press is missed.
static bool over() {
  std::lock_guard<std::mutex> lock(mutex);
  flight.key(f8());
  const auto now = flags();
  if ((now & running) || (build && waves()))
    return false;
  int32_t phase{};
  // The screen changes to the board for 0.6 s, in phase 2, before the hack runs. F8 counts.
  if ((now & started_by_player) && read_at(exe_base + build->hacking_phase, phase) && phase == 2)
    return true;
  flight.end();
  view = {};
  helpers.end();
  last_frame = 0; // the next hack has no board until its first frame
  return true;
}
static bool playing(uintptr_t player, const Game &game) {
  uint32_t action{};
  int32_t phase{};
  if (!read_at(player + 0x670, action) || action != game.action)
    return false;
  if (&game == &hack_ship)
    return (flags() & running) && read_at(exe_base + build->hacking_phase, phase) && phase == 0;
  // A lost ship stays until the next try begins.
  const auto w = waves();
  return w && !w->lost;
}

// Where a ray from the ship meets the background's own edge, past all blocks.
static std::optional<nh::Vec> edge(const std::array<float, 4> &ship, float angle) {
  const auto cast = game_ray.load();
  const float dx = std::sin(angle), dz = std::cos(angle), y = ship[1] + 0.3f;
  neur::ray::Vec4 from{ship[0], y, ship[2], 1};
  for (int piece = 0; piece < 12; ++piece) {
    const neur::ray::Vec4 to{from.x + dx * 8, y, from.z + dz * 8, 1};
    neur::ray::Hit hit{};
    if (!cast(&hit, &from, &to, &neur::ray::pod_bullet)) {
      from = to;
      continue;
    }
    uint32_t owner{};
    if (hit.owner && read_at(reinterpret_cast<uintptr_t>(hit.owner), owner) &&
        (owner & 0xffffff00) == 0xc5000)
      return nh::Vec{hit.point.x, hit.point.z};
    from = {hit.point.x + dx * 0.05f, y, hit.point.z + dz * 0.05f, 1};
  }
  return std::nullopt;
}
// Once per board. The background may still be loading, so a miss is tried again.
static void measure_arena(const std::array<float, 4> &ship) {
  if (looks >= 80 || looks++ % 8 || scene.board.low.x < scene.board.high.x || !game_ray.load() ||
      !collision_world_ready())
    return;
  std::vector<nh::Vec> found;
  for (int k = 0; k < 16; ++k) {
    const auto at = edge(ship, static_cast<float>(k) * 0.3926991f);
    if (!at)
      return;
    found.push_back(*at);
  }
  looks = 80;
  if (const auto arena = nh::arena(found))
    std::tie(scene.board.low, scene.board.high) = *arena;
}

// What the ship is to do in this frame. Empty while the human flies.
static std::optional<nh::Control> frame(uintptr_t player, const Game &game) {
  const bool hacks = &game == &hack_ship;
  float dt{};
  uint64_t table{};
  uint32_t count{};
  std::array<float, 4> at{};
  int32_t stage{nc::phase}, dying{}, camera_aim{};
  if (!playing(player, game) || !read_at(exe_base + build->frame_time, dt) ||
      !read_at(entity_list_global, table) || !read_at(entity_count_global, count) ||
      !read_at(player + 0x50, at) ||
      (hacks && (!read_at(exe_base + build->hacking_board, stage) ||
                 !read_at(player + 0x128f8, dying) || !read_at(player + 0x12a40, camera_aim))))
    return std::nullopt;
  std::lock_guard<std::mutex> lock(mutex);
#ifdef NEUR_PROBE_MOVE
  LARGE_INTEGER frequency{}, start{}, end{};
  QueryPerformanceFrequency(&frequency);
  QueryPerformanceCounter(&start);
#endif
  const auto now = now_ms();
  last_frame = now;
  clock += std::clamp(dt, 0.0f, 6.0f) / 60;
  scene.board.now = clock;
  scene.board.ship = {at[0], at[2]};
  scene.board.hurt_radius = nh::hurt_radius;
  if (!objects.frame(read, table, count, clock, scene))
    return std::nullopt;
  uintptr_t camera{};
  std::array<float, 12> axes{}; // to the right, up and backwards
  if (read_at(exe_base + build->camera, camera) && camera && read_at(camera + 0xc0, axes))
    if (const auto up = nh::up_screen({axes[4], axes[6]}, {-axes[8], -axes[10]}))
      view.up = *up;
  steerable = game.installed.load() && enable_pod_control &&
              (!hacks || (!(flags() & side_view) && !camera_aim));
  const nh::Moment moment{now, stage, dying != 0, steerable, view};
  flight.key(f8());
  flight.meet(moment);
  if (measured != flight.status().number) {
    measured = flight.status().number;
    age = looks = 0;
    scene.board.low = scene.board.high = {};
  }
  if (hacks) {
    measure_arena(at);
  } else {
    scene.board.high = {nc::half_width, nc::half_height};
    scene.board.low = scene.board.high * -1;
    helpers.frame(
        player, exe_base + build->other_players,
        [](uintptr_t address, auto &value) { return read_at(address, value); },
        [](uint32_t handle) { return behavior_for_handle(handle) != 0; });
  }
  age = std::min(age + 1, settled);
  const auto control = flight.frame(scene, moment, lease);
#ifdef NEUR_PROBE_MOVE
  QueryPerformanceCounter(&end);
  (hacks ? probe_live::hack_lab::frame : probe_live::credits_lab::frame)(
      player,
      static_cast<uint64_t>((end.QuadPart - start.QuadPart) * 1000000 / frequency.QuadPart),
      control);
#endif
  return control;
}

// Puts her input where the human's was. The game works it out anew in every frame. The ship
// points where the pilot says, so the game's own turning towards the human's stick or mouse
// is off for this one update.
static void fly(uintptr_t player, const Game &game, const nh::Control &control) {
  uint32_t body_handle{}, held{};
  float yaw{}, turn_rate{}, dt{};
  const float size = std::min(std::hypot(control.stick.x, control.stick.z), 1.0f);
  const auto body =
      read_at(player + game.body_at, body_handle) ? behavior_for_handle(body_handle) : uintptr_t{};
  if (!body || !read_at(player + 0x13d8, held) || !read_at(body + 0x94, yaw) ||
      !read_at(player + 0x12884, turn_rate) || !read_at(exe_base + build->frame_time, dt)) {
    game.original(reinterpret_cast<void *>(player));
    return;
  }
  constexpr uint32_t fire = 0x40;
  write_at(player + 0x1434, size * 1000);
  if (size > 0)
    write_at(player + 0x143c, std::atan2(control.stick.x, control.stick.z));
  write_at(player + 0x13d0, int32_t{});
  write_at(player + 0x13d8, control.fire ? held | fire : held & ~fire);
  if (game.target_at)
    write_at(player + game.target_at, uint32_t{});
  if (control.yaw)
    write_at(body + 0x94, nh::turned(yaw, *control.yaw, dt));
  write_at(player + 0x12884, 0.0f);
  game.original(reinterpret_cast<void *>(player));
  write_at(player + 0x12884, turn_rate);
}
static void update(void *player, const Game &game) {
  std::optional<nh::Control> control;
  try {
    control = frame(reinterpret_cast<uintptr_t>(player), game);
  } catch (...) {
    note_hook_error("hacking ship");
  }
  if (control)
    fly(reinterpret_cast<uintptr_t>(player), game, *control);
  else
    game.original(player);
}
static void WINAPI hack_hook(void *player) {
  update(player, hack_ship);
#ifdef NEUR_PROBE_MOVE
  probe_live::hack_lab::after(reinterpret_cast<uintptr_t>(player));
#endif
}
static void WINAPI credits_hook(void *player) { update(player, credits_ship); }

// The bridge's word on the ship. Without "hack" in the message the human flies.
static void take_lease(const json &control, uint32_t lease_ms) {
  nh::ShipLease next;
  const auto hack = control.value("hack", json());
  if (hack.is_object() && lease_ms) {
    next.expires = now_ms() + lease_ms;
    next.board = hack.at("number").get<uint64_t>();
    next.orders = hack.at("orders").get<uint64_t>();
    for (const auto &entry : hack.at("list"))
      if (const auto order = nh::order(entry.at("do").get<std::string>(),
                                       entry.at("target").get<std::string>(),
                                       entry.value("distance", "")))
        next.list.push_back(*order);
  }
  std::lock_guard<std::mutex> lock(mutex);
  lease = std::move(next);
}
static void clear_lease() {
  std::lock_guard<std::mutex> lock(mutex);
  lease = {};
  flight.forget_orders();
}

static std::optional<float> time_left() {
  for (uint32_t i = 0; i < 6; ++i) {
    std::array<int32_t, 5> state{};
    std::array<float, 2> clock{};
    const auto at = exe_base + build->board_timers + 8 + i * 0x38;
    if (read_at(at, state) && state[0] == 1 && state[2] == 1 && read_at(at + 0x14, clock))
      return std::max(clock[1] - clock[0], 0.0f);
  }
  return std::nullopt;
}
static json board_json() {
  if (over())
    return nullptr;
  const auto credits = waves();
  const bool cleared = credits && credits->cleared;
  nh::Scene seen;
  nh::View view;
  nh::Status status;
  nc::Helpers::Name lost_helper{};
  int helping{};
  bool steerable{};
  {
    std::lock_guard<std::mutex> lock(mutex);
    const bool stopped = now_ms() - last_frame > 500;
    // The credits go on for two seconds after the last name, perhaps without the ship.
    if (!last_frame || age < settled || (stopped && !cleared))
      return nullptr;
    if (stopped) {
      scene.board.enemies.clear();
      scene.board.bullets.clear();
      scene.details.clear();
    }
    steerable = hack_board::steerable;
    seen = scene;
    view = hack_board::view;
    status = flight.status();
    helping = helpers.flying();
    lost_helper = helpers.lost();
  }
  int32_t lives{};
  const auto player = local_behavior.load(std::memory_order_acquire);
  if (player)
    read_at(player + 0x128ec, lives);
  const auto place = [&](nh::Vec at) {
    at = view.seen(at);
    return json{{"x", at.x}, {"z", at.z}};
  };
  const auto half_size = [&](nh::Vec half) {
    const float a = std::abs(view.up.z), b = std::abs(view.up.x);
    return json{{"x", half.x * a + half.z * b}, {"z", half.z * a + half.x * b}};
  };
  const auto &board = seen.board;
  nh::Walls walls;
  walls.read(board, 0);
  bool attackable = false;
  json enemies = json::array();
  for (size_t i = 0; i < std::min<size_t>(board.enemies.size(), 256); ++i) {
    const auto &enemy = board.enemies[i];
    const auto at = view.seen(enemy.at);
    attackable = attackable || nh::can_be_attacked(enemy.kind);
    enemies.push_back(
        {{"id", enemy.handle},
         {"kind", nh::kind_name(enemy.kind)},
         {"x", at.x},
         {"z", at.z},
         {"open", enemy.open},
         {"life", enemy.life},
         // The credits have no walls, and names arrive from outside the edge of the board.
         {"wall_between", !credits &&
                              walls.free(board.ship, enemy.at, 0, enemy.handle) < 1},
         {"traits", nh::traits(enemy.kind, seen.details[i])}});
  }
  const auto black = std::count_if(board.bullets.begin(), board.bullets.end(),
                                   [](const nh::Bullet &b) { return b.black; });
  const auto deadly = std::count_if(board.walls.begin(), board.walls.end(),
                                    [](const nh::Wall &w) { return w.deadly; });
  std::wstring lost_name(lost_helper.begin(), std::ranges::find(lost_helper, 0));
  return {{"number", status.number},
          {"stage", credits ? "ending-e" : hex(static_cast<uint32_t>(status.stage)).substr(2)},
          {"part", credits ? json(nc::part(credits->next_line)) : json(nullptr)},
          {"deaths", credits ? json(credits->deaths) : json(nullptr)},
          {"cleared", cleared},
          {"helpers", credits ? json(helping) : json(nullptr)},
          {"helper_lost", utf8(lost_name.data(), lost_name.size())},
          {"ship", place(board.ship)},
          {"lives", std::clamp(lives, 0, 99)},
          {"time_left", credits ? json(nullptr) : optional_json(time_left())},
          {"size", board.low.x < board.high.x ? half_size((board.high - board.low) * 0.5f)
                                              : json(nullptr)},
          {"enemies", std::move(enemies)},
          {"bullets", {{"red", board.bullets.size() - black}, {"black", black}}},
          {"walls", board.walls.size() - deadly},
          {"deadly_walls", deadly},
          {"flown_by", status.hers ? "neuro" : "human"},
          {"taken", status.taken},
          {"flyable", (attackable || credits) && steerable}, // names come one after the other
          {"orders", optional_json(status.orders)},
          {"entry", optional_json(status.entry)},
          {"no_damage_for", optional_json(status.no_damage_for)}};
}
} // namespace hack_board
