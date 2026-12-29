#include "hack_flight.hpp"

#include <cassert>
#include <map>
#include <string>
#include <string_view>

using namespace neur::hack;

// The game's memory: blocks by address.
struct Memory {
  std::map<uint64_t, std::vector<uint8_t>> blocks;
  std::vector<uint8_t> &block(uint64_t at, size_t size) {
    auto &bytes = blocks[at];
    bytes.resize(size);
    return bytes;
  }
  template <class T> void put(uint64_t at, uint32_t offset, T value) {
    memcpy(blocks.at(at).data() + offset, &value, sizeof(T));
  }
  auto reader() const {
    return [this](uint64_t address, void *target, size_t size) {
      auto after = blocks.upper_bound(address);
      if (after == blocks.begin())
        return false;
      const auto &[at, bytes] = *--after;
      if (address + size > at + bytes.size())
        return false;
      memcpy(target, bytes.data() + (address - at), size);
      return true;
    };
  }
};
constexpr uint64_t table = 0x1000, entities = 0x100000, bodies = 0x1000000;

// Object i of the table, with what every object has.
static uint64_t object(Memory &m, uint32_t i, uint32_t model, Vec at) {
  const uint64_t entity = entities + i * 0x100, body = bodies + i * 0x10000;
  const uint32_t handle = (0x100 + i) << 8;
  m.block(entity, 0x50);
  m.put(entity, 0x30, handle);
  m.put(entity, 0x48, body);
  m.block(body, 0x4000);
  m.put(body, 0x5b8, model);
  m.put(body, 0x5c0, uint32_t{1});
  m.put(body, 0x50, at.x);
  m.put(body, 0x58, at.z);
  m.put(body, 0x70, 1.0f);
  m.put(body, 0x78, 1.0f);
  m.put(table, i * 16, handle);
  m.put(table, i * 16 + 8, entity);
  return body;
}

// A wall that stands still is read once in eight frames. One that turns is noticed then.
static void test_turning_wall() {
  Memory m;
  m.block(table, 16);
  const auto wall = object(m, 0, 0xf5100, {5, 5});
  Objects objects;
  Scene scene;
  for (int i = 0; i < 20; ++i) {
    const float yaw = i * 0.01f;
    m.put(wall, 0x94, yaw);
    assert(objects.frame(m.reader(), table, 1, 1 + i / 60.0, scene) &&
           scene.board.walls.size() == 1);
    assert(i < 9 || scene.board.walls[0].yaw == yaw);
  }
}

static void test_objects() {
  Memory m;
  m.block(table, 6 * 16);
  const auto infantry = object(m, 1, 0x40013, {1, 2});
  m.put(infantry, 0x858, int32_t{3});
  m.put(infantry, 0x670, int32_t{2});
  m.put(infantry, 0x3690, int32_t{6}); // chases
  m.put(infantry, 0x36e8, int32_t{1});
  m.put(infantry, 0x36ec, int32_t{2}); // a cross
  const auto bullet = object(m, 2, 0x40002, {3, 0});
  m.put(bullet, 0xdc0, int32_t{0x3d});
  m.put(bullet, 0x674, int32_t{1});
  m.put(bullet, 0xde4, 0.2f);
  m.put(bullet, 0xdf0, 1.0f);
  m.put(bullet, 0xe58, 0.1f);
  const auto own = object(m, 3, 0x40002, {0, 0});
  m.put(own, 0xdc0, int32_t{100});
  m.put(own, 0x674, int32_t{1});
  const auto wall = object(m, 4, 0xf5101, {5, 5});
  m.put(wall, 0x70, 3.0f);
  object(m, 5, 0x10200, {0, 0}); // 9S

  Objects objects;
  Scene scene;
  assert(objects.frame(m.reader(), table, 6, 1.0, scene));
  const auto &board = scene.board;
  assert(board.enemies.size() == 1 && scene.details.size() == 1);
  assert(board.enemies[0].kind == Kind::infantry && board.enemies[0].open);
  assert(board.enemies[0].life == 3 && board.enemies[0].radius == 0.5f);
  const auto what = traits(Kind::infantry, scene.details[0]);
  assert(what.size() == 2 && what[0] == std::string_view("follows") &&
         what[1] == std::string_view("shoots-four-ways"));
  assert(board.bullets.size() == 1 && board.bullets[0].black);
  assert(std::abs(board.bullets[0].velocity.x - 6) < 1e-3f);
  assert(board.walls.size() == 1 && board.walls[0].deadly && std::abs(board.walls[0].half.x - 1.61f) < 1e-4f);

  // Its speed comes from two frames. Behind a shield it is not open.
  m.put(infantry, 0x50, 1.1f);
  m.put(infantry, 0x3fa0, int32_t{1});
  assert(objects.frame(m.reader(), table, 6, 1.1, scene));
  assert(std::abs(board.enemies[0].velocity.x - 1) < 1e-2f && !board.enemies[0].open);

  // A deadly wall is read in every frame.
  for (float yaw = 0.1f; yaw < 0.35f; yaw += 0.1f) {
    m.put(wall, 0x94, yaw);
    assert(objects.frame(m.reader(), table, 6, 1.1 + yaw / 10, scene) &&
           board.walls[0].yaw == yaw);
  }

  // Dying, or on a board that ended: gone, and no read beyond.
  m.put(infantry, 0x670, int32_t{4});
  assert(objects.frame(m.reader(), table, 6, 1.2, scene) && board.enemies.empty());
  m.blocks.erase(bullet);
  m.blocks.erase(wall);
  assert(objects.frame(m.reader(), table, 6, 1.3, scene) && board.bullets.empty());
  m.blocks.erase(table);
  assert(!objects.frame(m.reader(), table, 6, 1.4, scene));

  // The row is another object now.
  Memory next;
  next.block(table, 2 * 16);
  const auto core = object(next, 1, 0x4002a, {0, 4});
  next.put(core, 0x858, int32_t{4});
  next.put(core, 0x670, int32_t{2});
  next.put(entities + 0x100, 0x30, uint32_t{0x55500});
  next.put(table, 16, uint32_t{0x55500});
  assert(objects.frame(next.reader(), table, 2, 1.5, scene));
  assert(board.enemies.size() == 1 && board.enemies[0].kind == Kind::core);

  // Two blocks at the same place are both left out, the one beside them is not.
  Memory pair;
  pair.block(table, 4 * 16);
  for (int i = 1; i < 4; ++i) {
    const auto block = object(pair, i, 0x4002d, {i == 3 ? 1.0f : 0.0f, 4});
    pair.put(block, 0x858, int32_t{2});
    pair.put(block, 0x670, int32_t{2});
  }
  assert(objects.frame(pair.reader(), table, 4, 1.6, scene));
  assert(board.enemies.size() == 1 && board.enemies[0].at.x == 1 && scene.details.size() == 1);

  // A block that rises away from the board is gone.
  Memory above;
  above.block(table, 2 * 16);
  const auto block = object(above, 1, 0x4002d, {0, 4});
  above.put(block, 0x858, int32_t{4});
  above.put(block, 0x670, int32_t{2});
  assert(objects.frame(above.reader(), table, 2, 1.6, scene) && board.enemies.size() == 1);
  above.put(block, 0x54, 2.5f);
  assert(objects.frame(above.reader(), table, 2, 1.7, scene) && board.enemies.empty());
}

static void test_orders() {
  assert(order("attack", "missile-turret", "far")->kind == Kind::missile_turret);
  assert(order("attack", "core", "far")->tactic == Tactic::far &&
         order("attack", "core", "flank")->tactic == Tactic::flank);
  assert(!order("attack", "missile", "far") && !order("dance", "core", "far"));
  const auto corner = order("move", "southwest", "");
  assert(!corner->attack && corner->place.x < 0 && corner->place.z < 0);
  const auto north = order("move", "north", "");
  assert(north->place.x == 0 && north->place.z > 0);
  const auto center = order("move", "center", "");
  assert(center->place.x == 0 && center->place.z == 0);
}

static Scene scene_with(Kind kind) {
  Scene scene;
  scene.board.now = 1;
  scene.board.enemies.push_back({7, kind, {0, 5}, {}, 0, 0.6f, true, 4});
  scene.details.resize(1);
  return scene;
}
static void test_flight() {
  Flight flight;
  auto scene = scene_with(Kind::core);
  const Moment moment{1000, 0xa21, false, true};
  ShipLease lease;

  // Without a lease the human flies, but the board counts.
  assert(!flight.frame(scene, moment, lease));
  assert(flight.status().number == 1 && !flight.status().hers);

  lease = {2000, 1, 4, {{true, Kind::infantry}, {true, Kind::core}}};
  auto control = flight.frame(scene, moment, lease);
  assert(control && control->fire && control->aim == 7);
  assert(flight.status().hers && flight.status().orders == 4 && flight.status().entry == 1);

  // The lease ends: the human has the ship. It comes back: the list still stands.
  auto later = moment;
  later.now = 2000;
  assert(!flight.frame(scene, later, lease) && !flight.status().hers && !flight.status().entry);
  lease.expires = 9000;
  assert(flight.frame(scene, later, lease) && flight.status().entry == 1);

  // Not where the ship is steered another way.
  auto side = later;
  side.steerable = false;
  assert(!flight.frame(scene, side, lease));

  // A board that starts again, and the next stage, are new boards. The list was for the
  // one before.
  auto dying = later;
  dying.dying = true;
  flight.frame(scene, dying, lease);
  assert(flight.status().number == 1);
  control = flight.frame(scene, later, lease);
  assert(control && flight.status().number == 2 && !flight.status().entry);
  lease.board = 2, lease.orders = 5;
  assert(flight.frame(scene, later, lease) && flight.status().entry == 1);
  later.stage = 0xa22;
  assert(flight.frame(scene, later, lease) && flight.status().number == 3);
  assert(!flight.status().entry);

  // A new list with a lower number, from a bridge that started again.
  lease.orders = 0;
  lease.list.clear();
  control = flight.frame(scene, later, lease);
  assert(control && !control->fire && flight.status().orders == 0 && !flight.status().entry);

  // F8 gives the ship to the human, over the boards of the hack, until it is pressed again.
  flight.key(true);
  assert(!flight.frame(scene, later, lease) && flight.status().taken);
  flight.key(false);
  later.stage = 0xa23;
  assert(!flight.frame(scene, later, lease) && flight.status().taken);
  flight.key(true);
  assert(flight.frame(scene, later, lease) && !flight.status().taken);
  flight.key(false);
  flight.key(true);
  flight.key(false);
  flight.end();
  assert(!flight.status().taken);
  assert(flight.frame(scene, later, lease) && flight.status().number == 5);

  // Also before the first frame of a hack.
  flight.end();
  flight.key(true);
  flight.key(false);
  assert(!flight.frame(scene, later, lease) && flight.status().taken);

  // But not a key that is still down from before the hack.
  flight.key(true);
  flight.end();
  flight.key(true);
  assert(flight.frame(scene, later, lease) && !flight.status().taken);
}

// The bridge gives the ship back when the last core is gone, with bullets still in the air.
static void test_after_the_last_core() {
  const ShipLease lease{2000, 1, 1, {{true, Kind::core}}};
  const auto fly = [&](Flight &flight, bool leased) {
    auto scene = scene_with(Kind::core);
    scene.board.low = {-8, -7}, scene.board.high = {8, 7};
    flight.frame(scene, {1000, 0xa21, false, true}, leased ? lease : ShipLease{});
    scene.board.enemies.clear(), scene.details.clear();
    return scene;
  };
  Moment after{1100, 0xa21, false, true};

  Flight flight;
  auto scene = fly(flight, true);
  auto &board = scene.board;
  board.bullets.push_back({{0.1f, 5}, {0, -6}, 0.3f, true});
  for (int i = 0; i < 180; ++i) {
    board.now += 1 / 60.;
    const auto control = flight.frame(scene, after, {});
    assert(control && !control->fire && !control->aim && flight.status().hers);
    board.ship = board.ship + control->stick * ship_step;
    auto &bullet = board.bullets.front();
    bullet.at = bullet.at + bullet.velocity * (1 / 60.f);
    assert(length(bullet.at - board.ship) > bullet.radius + board.hurt_radius);
    if (i > 120)
      assert(length(control->stick) == 0);
  }
  // The human touches the controls, and lets go of them again.
  after.touched = true;
  assert(!flight.frame(scene, after, {}) && !flight.status().hers);
  after.touched = false;
  assert(!flight.frame(scene, after, {}));

  // F8, and a core that the human has destroyed.
  Flight taken;
  scene = fly(taken, true);
  taken.key(true);
  assert(!taken.frame(scene, after, {}));
  Flight human;
  scene = fly(human, false);
  assert(!human.frame(scene, after, {}));
}

// A lane whose gate goes a second after the last core: the hack goes on behind it.
static void test_on_through_the_gate() {
  Scene scene = scene_with(Kind::core);
  auto &board = scene.board;
  board.low = {-8, -7}, board.high = {8, 23};
  board.walls = {{{-5, 8}, {4, 2}}, {{5, 8}, {4, 2}}, {{0, 8}, {1, 0.5f}}};
  Flight flight;
  flight.frame(scene, {1000, 0xa21, false, true}, {2000, 1, 1, {{true, Kind::core}}});
  board.enemies.clear(), scene.details.clear();
  Moment after{1100, 0xa21, false, true};
  const auto fly = [&](int frames) {
    for (int i = 0; i < frames; ++i) {
      board.now += 1 / 60.;
      const auto control = flight.frame(scene, after, {});
      assert(control);
      board.ship = board.ship + control->stick * ship_step;
    }
  };
  fly(60);
  assert(length(board.ship) < 1);
  board.walls.pop_back();
  fly(400);
  assert(board.ship.z > 14 && !flight.status().entry);
  after.touched = true;
  assert(!flight.frame(scene, after, {}));
}

// An order counts on the board it was given for.
static void test_late_order() {
  auto scene = scene_with(Kind::infantry);
  scene.board.low = {-8, -7}, scene.board.high = {8, 7};
  const Moment moment{1000, 0xa21, false, true};
  const std::vector<Order> list{*order("move", "north", ""), *order("attack", "infantry", "far")};
  Flight here;
  here.frame(scene, moment, {});
  here.frame(scene, moment, {2000, 1, 1, list});
  assert(here.status().entry == 0);
  Flight there;
  there.frame(scene, moment, {});
  assert(there.frame(scene, moment, {2000, 9, 1, list}) && !there.status().entry);
}

// North is up the screen and east to the right, from whichever side the board is seen.
static void test_view() {
  const View usual{{0, 1}}, behind{{0, -1}};
  assert(usual.seen({2, 3}).x == -2 && usual.seen({2, 3}).z == 3);
  assert(behind.seen({2, 3}).x == 2 && behind.seen({2, 3}).z == -3);
  const View slanted{{0.6f, 0.8f}};
  const auto back = slanted.on_board(slanted.seen({2, 3}));
  assert(std::abs(back.x - 2) < 1e-5f && std::abs(back.z - 3) < 1e-5f);

  auto scene = scene_with(Kind::core);
  scene.board.low = {-8, -7}, scene.board.high = {8, 7};
  Flight flight;
  Moment moment{1000, 0xa23, false, true, behind};
  flight.frame(scene, moment, {});
  const auto control = flight.frame(scene, moment, {2000, 1, 1, {*order("move", "north", "")}});
  assert(control && control->stick.z < 0);
  // Seen from straight above, where the camera looks a hair to the other side.
  const auto up = up_screen({0, -1}, {0, 0.02f});
  assert(up && up->x == 0 && up->z == -1);
}

static void test_turning() {
  constexpr float pi = std::numbers::pi_v<float>;
  assert(std::abs(turned(0, 0.1f, 1) - 0.05f) < 1e-5f);
  assert(std::abs(turned(0, 2, 1) - pi / 12) < 1e-5f);
  assert(turned(3, -3, 1) > 3 || turned(3, -3, 1) < -3); // the short way round
  assert(std::abs(turned(0, 0.1f, 4) - 0.1f) < 1e-5f);
}

static void test_arena() {
  const auto found = arena({{0, 7}, {8.5f, 0}, {0, -7}, {-8.5f, 0}, {8.5f, 3}});
  assert(found && found->first.x == -8.5f && found->second.z == 7);
  assert(!arena({{0, 7}, {8.5f, 0}, {0, -7}, {-8.5f, 0}, {3, 3}}));
  assert(!arena({{0, 7}}));
}

// Eve is an ordinary machine of the game. She is beaten with HP left, and stays on the board.
static void test_eve() {
  Memory m;
  m.block(table, 16);
  const auto eve = object(m, 0, 0x25000, {1, 6});
  m.block(eve, 0x33a40);
  m.put(eve, 0x590, int32_t{12});
  m.put(eve, 0x858, int32_t{100});
  m.put(eve, 0x33a34, int32_t{39}); // the floor of this fight
  m.put(eve, 0x5f28, 2.0f);
  Objects objects;
  Scene scene;
  const auto &enemies = scene.board.enemies;
  assert(objects.frame(m.reader(), table, 1, 1.0, scene) && enemies.size() == 1);
  assert(enemies[0].kind == Kind::eve && enemies[0].open && enemies[0].life == 31);
  m.put(eve, 0x2c0c8, int32_t{1});
  assert(objects.frame(m.reader(), table, 1, 1.1, scene) && !enemies[0].open);
  m.put(eve, 0x858, int32_t{39}); // it still shoots
  assert(objects.frame(m.reader(), table, 1, 1.15, scene) && enemies.size() == 1);
  m.put(eve, 0x670, int32_t{0x400});
  assert(objects.frame(m.reader(), table, 1, 1.2, scene) && enemies.empty());
}

// The ship is Neuro's only where there is something to fight. One board has 287 blocks before its
// first core.
static void test_opponents() {
  Board board;
  assert(!has_opponents(board));
  board.enemies.assign(287, {1, Kind::block, {}, {}});
  assert(!has_opponents(board));
  board.enemies.push_back({2, Kind::core, {}, {}});
  assert(has_opponents(board));
}

static void test_a_raised_piece_of_the_ground_is_a_wall() {
  Memory m;
  m.block(table, 32);
  const auto piece = object(m, 0, 0xc5103, {8, 40});
  m.put(piece, 0x70, 0.5f);
  m.put(piece, 0x78, 2.0f);
  m.put(piece, 0x54, 0.5f);
  object(m, 1, 0xc5103, {}); // the floor below the ship
  Objects objects;
  Scene scene;
  assert(objects.frame(m.reader(), table, 2, 1, scene) && scene.board.walls.size() == 1);
  assert(scene.board.walls[0].half.x == 4.25f && scene.board.walls[0].half.z == 14);
}

// A corridor whose blocks use up every ray along it.
static void test_the_floor_gives_the_arena() {
  Memory m;
  m.block(table, 32);
  const auto floor = object(m, 0, 0xc500a, {0, 17});
  m.put(floor, 0x70, 0.5f);
  m.put(floor, 0x78, 2.0f);
  Objects objects;
  Scene scene;
  assert(objects.frame(m.reader(), table, 1, 1, scene));
  const auto arena = objects.arena({0, 4});
  assert(arena && arena->first.x == -4.25f && arena->second.x == 4.25f);
  assert(arena->first.z == 3 && arena->second.z == 31);
  assert(!objects.arena({5, 4})); // the ship flies on something else
  object(m, 1, 0xc5001, {0, 17});
  assert(objects.frame(m.reader(), table, 2, 2, scene) && !objects.arena({0, 4}));
}

static void test_round_ground() {
  for (const auto &[model, round] :
       {std::pair{0xc5002u, true}, {0xc5005u, true}, {0xc5001u, false}}) {
    Memory m;
    m.block(table, 16);
    object(m, 0, model, {});
    Objects objects;
    Scene scene;
    assert(objects.frame(m.reader(), table, 1, 1, scene) && objects.round_ground() == round);
  }
}

static void test_blocks_come_after_the_core() {
  Board board;
  for (const float z : {9.f, 3.f, 6.f})
    board.enemies.push_back({1, Kind::block, {0, z}, {}, 0, 0.5f, true, 4});
  board.enemies.push_back({2, Kind::core, {0, 20}, {}, 0, 0.5f, true, 4});
  assert((blocks_last(board) == std::vector<size_t>{3, 1, 2, 0}));
}

int main() {
  test_objects();
  test_a_raised_piece_of_the_ground_is_a_wall();
  test_the_floor_gives_the_arena();
  test_round_ground();
  test_blocks_come_after_the_core();
  test_eve();
  test_turning_wall();
  test_orders();
  test_flight();
  test_after_the_last_core();
  test_on_through_the_gate();
  test_late_order();
  test_view();
  test_turning();
  test_arena();
  test_opponents();
}
