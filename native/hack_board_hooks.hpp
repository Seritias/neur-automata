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
static bool steerable{}; // seen from above, on flat ground, with the aim free
static bool halted{};    // the game itself holds the ship, for a moment of the story
static uint64_t last_frame{}; // ms
static double clock{};        // s, the game's own time on the boards
static std::atomic<uint64_t> holds_until{}; // ms; she holds the interact button until then
static uint64_t met{};        // the board that `age` and `looks` count for
static int age{};             // the frames of this board so far, up to `settled`
constexpr int settled = 6;    // the camera turns to a new board in its first frames
static int looks{};
static std::optional<std::pair<nh::Vec, nh::Vec>> measured; // the arena by rays, for this board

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
  holds_until = 0;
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

// Whether the human moves a stick or presses a button, or may do so when that cannot be read. The
// game clears and fills these words between two updates of the ship, so what fly() wrote is gone.
static bool touched(uintptr_t player) {
  float stick{}, aim{};
  uint32_t held{}, pressed{};
  constexpr float at_rest = 300; // of 1000, as in the game
  const bool known = read_at(player + 0x1434, stick) && read_at(player + 0xdb8, aim) &&
                     read_at(player + 0x13d8, held) && read_at(player + 0x13dc, pressed);
  return !known || stick > at_rest || aim > at_rest || held || pressed;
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
  measured.reset();
}
// Where Objects::arena knows none, once per board. The background may still be loading,
// so a miss is tried again. Many blocks in the way use a ray up.
static void measure_arena(const std::array<float, 4> &ship) {
  if (measured || looks >= 80 || looks++ % 8 || !game_ray.load() || !collision_world_ready())
    return;
  std::vector<nh::Vec> found;
  for (int k = 0; k < 16; ++k) {
    const auto at = edge(ship, static_cast<float>(k) * 0.3926991f);
    if (!at)
      return;
    found.push_back(*at);
  }
  looks = 80;
  measured = nh::arena(found);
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
  if (!pieces)
    return false;
  for (const float side : {0.f, 1.f, -1.f})
    for (int i = 0; i < pieces; ++i) {
      const auto a = from + way * (static_cast<float>(i) / pieces) + aside * side;
      const auto b = from + way * (static_cast<float>(i + 1) / pieces) + aside * side;
      const neur::ray::Vec4 start{a.x, scene.height + 0.6f, a.z, 1},
          end{b.x, scene.height + 0.6f, b.z, 1};
      neur::ray::Hit hit{};
      if (cast(&hit, &start, &end, &neur::ray::hacking_ship))
        return false;
    }
  return true;
}

static uintptr_t clock_at(uint32_t i) {
  return exe_base + build->board_timers + 8 + i * nh::Clock::size;
}
// Once in each hack that Neuro flies from its start.
static void add_time() {
  static uint64_t with_more_time{};
  if (const auto &status = flight.status(); status.hers && status.number != with_more_time)
    for (uint32_t i = 0; i < 6; ++i)
      if (nh::Clock hack; read_at(clock_at(i), hack) && hack.add_time()) {
        write_at(clock_at(i) + offsetof(nh::Clock, limit), std::array{hack.limit, hack.warns_at});
        with_more_time = status.number;
      }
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
  scene.height = at[1];
  scene.board.hurt_radius = nh::hurt_radius;
  if (!objects.frame(read, table, count, clock, scene))
    return std::nullopt;
  const auto *map = hacks ? nh::walk_map(stage, scene.board.ship) : nullptr;
  halted = map && neur::control_locked(read_game_flags());
  uintptr_t camera{};
  std::array<float, 12> axes{}; // to the right, up and backwards
  if (read_at(exe_base + build->camera, camera) && camera && read_at(camera + 0xc0, axes))
    if (const auto up = nh::up_screen({axes[4], axes[6]}, {-axes[8], -axes[10]}))
      view.up = *up;
  steerable = game.installed.load() && enable_pod_control && !halted &&
              (!hacks || (!(flags() & side_view) && !camera_aim && !objects.round_ground()));
  const nh::Moment moment{now, stage, dying != 0, steerable, view,
                          game_ray.load() && collision_world_ready() ? nh::Walk::Line(way_free)
                                                                     : nh::Walk::Line(),
                          scene.board.ship, touched(player)};
  flight.key(f8());
  flight.meet(moment);
  notice_board();
  if (map) {
    nh::add_walls(*map, scene.board);
  } else if (hacks) {
    auto arena = objects.arena(scene.board.ship);
    if (!arena)
      measure_arena(at), arena = measured;
    std::tie(scene.board.low, scene.board.high) = arena.value_or(std::pair<nh::Vec, nh::Vec>{});
  } else {
    scene.board.high = {nc::half_width, nc::half_height};
    scene.board.low = scene.board.high * -1;
    helpers.frame(
        player, exe_base + build->other_players,
        [](uintptr_t address, auto &value) { return read_at(address, value); },
        [](uint32_t handle) { return behavior_for_handle(handle) != 0; });
  }
  if (age < settled && !(map && map->camera && camera_distance(at) > map->camera + 1.5f))
    ++age;
  const auto control = flight.frame(scene, moment, lease);
  if (hacks)
    add_time();
  holds_until = control && control->hold ? now + 100 : 0;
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
  holds_until = 0;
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

static bool text_open() { return novel_open() || pod_talk_open() || conversation_open(); }
// The game holds the ship like this from a moment after a node has opened until its text comes up.
static bool text_ahead() {
  uint32_t stop{};
  return read_at(exe_base + build->flags_stop, stop) && (stop & 0x1000);
}

// Holds the interact button on a node, while the hack runs and no window is open. The game fills
// in the buttons after the ship has moved and before the node asks for them, so this comes right
// after that.
static void hold_button(uintptr_t controller) {
  uint32_t swapped{}, held{};
  if (now_ms() < holds_until.load() && controller == local_behavior.load() + 0xca0 &&
      playing(controller - 0xca0, hack_ship) && !text_open() &&
      read_at(controller + 0x72c, swapped) && read_at(controller + 0x738, held))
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
                                            entry.value("tactic", "")))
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

// Whether Neuro flies the ship right now: a hit costs it one life then, on Very Hard too.
static bool is_hers() {
  std::lock_guard<std::mutex> lock(mutex);
  return flight.status().hers;
}

static std::optional<float> time_left() {
  for (uint32_t i = 0; i < 6; ++i)
    if (nh::Clock hack; read_at(clock_at(i), hack) && hack.on())
      return hack.left();
  return std::nullopt;
}
static json walk_json(const std::optional<nh::WalkView> &walk, const nh::View &view, bool waits) {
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
                    {"can_open", way.can_open},
                    {"metres", optional_json(way.metres)},
                    {"fork", way.fork},
                    {"node", way.node ? json(way.node) : json(nullptr)}});
  for (const auto &node : walk->nodes) {
    auto row = place(node.at);
    row["id"] = node.handle;
    row["in_sight"] = node.in_sight;
    row["in_reach"] = node.in_reach;
    row["metres"] = optional_json(node.metres);
    nodes.push_back(std::move(row));
  }
  for (const auto at : walk->red)
    red.push_back(place(at));
  return {{"ways", std::move(ways)},
          {"fork", walk->fork ? place(*walk->fork) : json(nullptr)},
          {"to_fork", optional_json(walk->to_fork)},
          {"nodes", std::move(nodes)},
          {"node_here", walk->node_here},
          {"opened", walk->opened},
          {"red_blocks", std::move(red)},
          {"shut", walk->shut},
          {"arena", walk->arena},
          {"cores", walk->cores},
          {"arriving", walk->arriving},
          {"cut_short", walk->cut_short},
          {"text_open", text_open() || text_ahead() || waits}};
}
static json board_json() {
  if (over())
    return nullptr;
  const auto credits = waves();
  const bool cleared = credits && credits->cleared;
  nh::Scene seen;
  nh::View view;
  nh::Status status;
  std::optional<nh::WalkView> walk;
  nc::Helpers::Name lost_helper{};
  int helping{};
  bool steerable{}, halted{};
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
    halted = hack_board::halted;
    seen = scene;
    view = hack_board::view;
    status = flight.status();
    walk = flight.walk();
    helping = helpers.flying();
    lost_helper = helpers.lost();
  }
  const bool decided = walk && nh::decided(status.stage, walk->opened, seen.board);
  int32_t lives{}, difficulty{};
  const auto player = local_behavior.load(std::memory_order_acquire);
  if (player)
    read_at(player + 0x128ec, lives);
  // On Very Hard one hit takes all three, unless android::lift_ship_hit keeps them. The bridge
  // asks for the first order before the ship is hers, so only F8 counts here.
  if (read_at(exe_base + build->difficulty, difficulty) &&
      difficulty == neur::lock_on::very_hard && (status.taken || !android::ship_hit_checked))
    lives = std::min(lives, 1);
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
  json enemies = json::array();
  for (const size_t i : nh::blocks_last(board)) {
    if (enemies.size() == 256) // the bridge takes no more
      break;
    const auto &enemy = board.enemies[i];
    const bool in_sight = !walk || walk->enemies.contains(enemy.handle);
    if (!in_sight && !walk->remembered.contains(enemy.handle))
      continue;
    const auto known = in_sight ? enemy.at : walk->remembered.at(enemy.handle);
    const auto at = view.seen(known);
    // The credits have no walls, and names arrive from outside the edge of the board. Whether there
    // is a way round is looked for in single arenas only.
    const auto between = credits ? nh::Between::nothing
                                 : nh::between(board, walls, known, enemy.handle,
                                               !walk && enemy.kind != nh::Kind::block);
    enemies.push_back(
        {{"id", enemy.handle},
         {"kind", nh::kind_name(enemy.kind)},
         {"x", at.x},
         {"z", at.z},
         {"in_sight", in_sight},
         {"open", enemy.open},
         {"life", enemy.life},
         {"wall_between", between == nh::Between::wall},
         {"blocks_between", between == nh::Between::blocks},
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
          // In the credits names come one after the other.
          {"flyable", (nh::has_opponents(board) || credits || walk) && steerable},
          {"walk", walk_json(walk, view, halted || decided)},
          {"orders", optional_json(status.orders)},
          {"entry", optional_json(status.entry)},
          {"no_damage_for", optional_json(status.no_damage_for)}};
}
} // namespace hack_board
