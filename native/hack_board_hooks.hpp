// The half of hack_board.hpp and hack_flight.hpp that touches the running game: the ship's
// update. dinput8.cpp includes it once, after hacking_hooks.hpp.
#undef far // words of windows.h that hack_pilot.hpp uses as names
#undef near
#include "hack_flight.hpp"

#ifdef NEUR_PROBE_MOVE
namespace probe_live::hack_lab {
static void frame(uintptr_t player, uint64_t microseconds,
                  const std::optional<neur::hack::Control> &control);
static void after(uintptr_t player);
}
#endif

namespace hack_board {
namespace nh = neur::hack;

static std::atomic<bool> installed{};
static std::mutex mutex; // guards all below
static nh::Objects objects;
static nh::Scene scene;
static nh::Flight flight;
static nh::ShipLease lease;
static nh::View view;
static bool steerable{}; // seen from above, with the aim free
static uint64_t last_frame{}; // ms
static double clock{};        // s, the game's own time on the boards
static float height{};        // of the ship
static std::atomic<uint64_t> holds_until{}; // ms; she holds the interact button until then
static uint64_t met{};        // the board that `age` and `looks` count for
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
// Whether no hack runs. The end of one is noticed here, with a bridge or without, and so is F8
// while the ship stands still. Often enough that no short press is missed.
static bool over() {
  std::lock_guard<std::mutex> lock(mutex);
  flight.key(f8());
  const auto now = flags();
  if (now & running)
    return false;
  int32_t phase{};
  // The screen changes to the board for 0.6 s, in phase 2, before the hack runs. F8 counts.
  if ((now & started_by_player) && read_at(exe_base + build->hacking_phase, phase) && phase == 2)
    return true;
  flight.end();
  holds_until = 0;
  view = {};
  last_frame = 0; // the next hack has no board until its first frame
  return true;
}
static bool playing(uintptr_t player) {
  uint32_t action{};
  int32_t phase{};
  return (flags() & running) && read_at(exe_base + build->hacking_phase, phase) && phase == 0 &&
         read_at(player + 0x670, action) && action == 0x42;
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
static void notice_board() {
  const auto number = flight.status().number;
  if (met == number)
    return;
  met = number;
  age = 0;
  looks = 0;
  scene.board.low = scene.board.high = {};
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

// How far the camera is from the ship; 0 when it cannot be read.
static float camera_distance(const std::array<float, 4> &ship) {
  std::array<float, 3> at{}; // stands in front of the camera's data
  if (!read_at(exe_base + build->camera - 0x50, at))
    return 0;
  return std::hypot(at[0] - ship[0], at[1] - ship[1], at[2] - ship[2]);
}

// Whether the ship's body can go straight from one point to another, by the walls as they
// stand now: three rays side by side, where the game asks for the ship itself.
static bool way_free(nh::Vec from, nh::Vec to) {
  const auto cast = game_ray.load();
  constexpr float half = 0.28f; // m; the body has 0.3, and may touch a wall already
  const auto way = to - from;
  const auto aside = nh::unit({-way.z, way.x}) * half;
  const int pieces = neur::ray::pieces(nh::length(way));
  for (const float side : {0.f, 1.f, -1.f})
    for (int i = 0; i < pieces; ++i) {
      const auto a = from + way * (static_cast<float>(i) / pieces) + aside * side;
      const auto b = from + way * (static_cast<float>(i + 1) / pieces) + aside * side;
      const neur::ray::Vec4 start{a.x, height + 0.6f, a.z, 1}, end{b.x, height + 0.6f, b.z, 1};
      neur::ray::Hit hit{};
      if (cast(&hit, &start, &end, &neur::ray::hacking_ship))
        return false;
    }
  return true;
}

// What the ship is to do in this frame. Empty while the human flies.
static std::optional<nh::Control> frame(uintptr_t player) {
  float dt{};
  uint64_t table{};
  uint32_t count{};
  std::array<float, 4> at{};
  int32_t stage{}, dying{}, camera_aim{};
  if (!playing(player) || !read_at(exe_base + build->frame_time, dt) ||
      !read_at(entity_list_global, table) || !read_at(entity_count_global, count) ||
      !read_at(player + 0x50, at) || !read_at(exe_base + build->hacking_board, stage) ||
      !read_at(player + 0x128f8, dying) || !read_at(player + 0x12a40, camera_aim))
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
  const auto *map = nh::walk_map(stage, scene.board.ship);
  if (const auto axes = camera_axes())
    view.up = {axes->forward_x, axes->forward_z};
  steerable = installed.load() && enable_pod_control && !(flags() & side_view) && !camera_aim;
  height = at[1];
  const nh::Moment moment{now, stage, dying != 0, steerable, view,
                          game_ray.load() && collision_world_ready() ? nh::Walk::Line(way_free)
                                                                     : nh::Walk::Line(),
                          scene.board.ship};
  flight.key(f8());
  flight.meet(moment);
  notice_board();
  if (map)
    nh::add_walls(*map, scene.board);
  else
    measure_arena(at);
  if (age < settled && !(map && map->camera && camera_distance(at) > map->camera + 1.5f))
    ++age;
  const auto control = flight.frame(scene, moment, lease);
  holds_until = control && control->hold ? now + 100 : 0;
#ifdef NEUR_PROBE_MOVE
  QueryPerformanceCounter(&end);
  probe_live::hack_lab::frame(
      player,
      static_cast<uint64_t>((end.QuadPart - start.QuadPart) * 1000000 / frequency.QuadPart),
      control);
#endif
  return control;
}

using ShipUpdate = void(WINAPI *)(void *);
static ShipUpdate original{};

// Puts her input where the human's was. The game works it out anew in every frame. The ship
// points where the pilot says, so the game's own turning towards the human's stick or mouse
// is off for this one update.
static void fly(uintptr_t player, const nh::Control &control) {
  uint32_t body_handle{}, held{};
  float yaw{}, turn_rate{}, dt{};
  const float size = std::min(std::hypot(control.stick.x, control.stick.z), 1.0f);
  const auto body =
      read_at(player + 0x128d0, body_handle) ? behavior_for_handle(body_handle) : uintptr_t{};
  if (!body || !read_at(player + 0x13d8, held) || !read_at(body + 0x94, yaw) ||
      !read_at(player + 0x12884, turn_rate) || !read_at(exe_base + build->frame_time, dt)) {
    original(reinterpret_cast<void *>(player));
    return;
  }
  constexpr uint32_t fire = 0x40;
  write_at(player + 0x1434, size * 1000);
  if (size > 0)
    write_at(player + 0x143c, std::atan2(control.stick.x, control.stick.z));
  write_at(player + 0x13d0, int32_t{});
  write_at(player + 0x13d8, control.fire ? held | fire : held & ~fire);
  write_at(player + 0x12900, uint32_t{});
  if (control.yaw)
    write_at(body + 0x94, nh::turned(yaw, *control.yaw, dt));
  write_at(player + 0x12884, 0.0f);
  original(reinterpret_cast<void *>(player));
  write_at(player + 0x12884, turn_rate);
}
static void WINAPI hook(void *player) {
  std::optional<nh::Control> control;
  holds_until = 0;
  try {
    control = frame(reinterpret_cast<uintptr_t>(player));
  } catch (...) {
    note_hook_error("hacking ship");
  }
  if (control)
    fly(reinterpret_cast<uintptr_t>(player), *control);
  else
    original(player);
#ifdef NEUR_PROBE_MOVE
  probe_live::hack_lab::after(reinterpret_cast<uintptr_t>(player));
#endif
}

static bool text_open() { return novel_open() || pod_talk_open() || conversation_open(); }
// The game holds the ship like this from a moment after a node has opened until its text comes up.
static bool text_ahead() {
  uint32_t stop{};
  return read_at(exe_base + build->flags_stop, stop) && (stop & 0x1000);
}

// Holds the interact button on a node, while the hack runs and no window is open. The game fills in the buttons after the ship has moved
// and before the node asks for them, so this comes right after that.
static void hold_button(uintptr_t controller) {
  uint32_t swapped{}, held{};
  if (now_ms() < holds_until.load() && controller == local_behavior.load() + 0xca0 &&
      playing(controller - 0xca0) && !text_open() && read_at(controller + 0x72c, swapped) && read_at(controller + 0x738, held))
    write_at(controller + 0x738, held | (swapped ? 0x4u : 0x2u));
}

// The bridge's word on the ship. Without "hack" in the message the human flies.
static void take_lease(const json &control, uint32_t lease_ms) {
  nh::ShipLease next;
  const auto hack = control.value("hack", json());
  if (hack.is_object() && lease_ms) {
    next.expires = now_ms() + lease_ms;
    next.board = hack.at("number").get<uint64_t>();
    next.orders = hack.at("orders").get<uint64_t>();
    for (const auto &entry : hack.at("list")) {
      const auto what = entry.at("do").get<std::string>();
      if (what == "go")
        next.walk = nh::WalkOrder{false, entry.at("way").get<uint32_t>()};
      else if (what == "open")
        next.walk = nh::WalkOrder{true, entry.at("node").get<uint32_t>()};
      else if (const auto order = nh::order(what, entry.at("target").get<std::string>(),
                                            entry.value("distance", "")))
        next.list.push_back(*order);
    }
  }
  std::lock_guard<std::mutex> lock(mutex);
  lease = std::move(next);
}
static void clear_lease() {
  std::lock_guard<std::mutex> lock(mutex);
  lease = {};
  holds_until = 0;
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
static json walk_json(const std::optional<nh::WalkView> &walk, const nh::View &view,
                      bool decided) {
  if (!walk)
    return nullptr;
  constexpr std::array sides{"north", "northeast", "east", "southeast",
                             "south", "southwest", "west", "northwest"};
  constexpr std::array states{"new", "flown", "dead-end", "blocked"};
  const auto place = [&](nh::Vec at) {
    at = view.seen(at);
    return json{{"x", at.x}, {"z", at.z}};
  };
  json ways = json::array(), nodes = json::array(), red = json::array();
  for (const auto &way : walk->ways)
    ways.push_back({{"id", way.id},
                    {"side", sides[static_cast<size_t>(way.side)]},
                    {"state", states[static_cast<size_t>(way.state)]},
                    {"leads_on", way.leads_on},
                    {"can_open", way.can_open}});
  for (const auto &node : walk->nodes) {
    auto row = place(node.at);
    row["id"] = node.handle;
    row["in_sight"] = node.in_sight;
    row["in_reach"] = node.in_reach;
    nodes.push_back(std::move(row));
  }
  for (const auto at : walk->red)
    red.push_back(place(at));
  return {{"ways", std::move(ways)},
          {"fork", walk->fork ? place(*walk->fork) : json(nullptr)},
          {"nodes", std::move(nodes)},
          {"opened", walk->opened},
          {"red_blocks", std::move(red)},
          {"shut", walk->shut},
          {"arena", walk->arena},
          {"text_open", text_open() || text_ahead() || decided}};
}
static json board_json() {
  if (over())
    return nullptr;
  nh::Scene seen;
  nh::View view;
  nh::Status status;
  std::optional<nh::WalkView> walk;
  bool steerable{};
  {
    std::lock_guard<std::mutex> lock(mutex);
    if (now_ms() - last_frame > 500 || age < settled)
      return nullptr;
    steerable = hack_board::steerable;
    seen = scene;
    view = hack_board::view;
    status = flight.status();
    walk = flight.walk();
  }
  const bool decided = walk && nh::decided(status.stage, walk->opened, seen.board);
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
  std::erase_if(seen.board.walls, [](const nh::Wall &wall) { return wall.edge; });
  const auto &board = seen.board;
  nh::Walls walls;
  walls.read(board, 0);
  bool attackable = false;
  json enemies = json::array();
  for (size_t i = 0; i < board.enemies.size() && enemies.size() < 256; ++i) {
    const auto &enemy = board.enemies[i];
    if (walk && !walk->enemies.contains(enemy.handle))
      continue; // out of the picture
    const auto at = view.seen(enemy.at);
    attackable = attackable || nh::can_be_attacked(enemy.kind);
    enemies.push_back(
        {{"id", enemy.handle},
         {"kind", nh::kind_name(enemy.kind)},
         {"x", at.x},
         {"z", at.z},
         {"open", enemy.open},
         {"life", enemy.life},
         {"wall_between", walls.free(board.ship, enemy.at, 0, enemy.handle) < 1},
         {"traits", nh::traits(enemy.kind, seen.details[i])}});
  }
  const auto black = std::count_if(board.bullets.begin(), board.bullets.end(),
                                   [](const nh::Bullet &b) { return b.black; });
  const auto deadly = std::count_if(board.walls.begin(), board.walls.end(),
                                    [](const nh::Wall &w) { return w.deadly; });
  return {{"number", status.number},
          {"stage", hex(static_cast<uint32_t>(status.stage)).substr(2)},
          {"ship", place(board.ship)},
          {"lives", std::clamp(lives, 0, 99)},
          {"time_left", optional_json(time_left())},
          {"size", board.low.x < board.high.x ? half_size((board.high - board.low) * 0.5f)
                                              : json(nullptr)},
          {"enemies", std::move(enemies)},
          {"bullets", {{"red", board.bullets.size() - black}, {"black", black}}},
          {"walls", board.walls.size() - deadly},
          {"deadly_walls", deadly},
          {"flown_by", status.hers ? "neuro" : "human"},
          {"taken", status.taken},
          {"flyable", (attackable || walk) && steerable},
          {"walk", walk_json(walk, view, decided)},
          {"orders", optional_json(status.orders)},
          {"entry", optional_json(status.entry)},
          {"no_damage_for", optional_json(status.no_damage_for)}};
}
} // namespace hack_board
