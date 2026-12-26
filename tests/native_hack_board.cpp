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
}

// A name in the credits of ending E.
static uint64_t name(Memory &m, uint32_t i, int32_t type, Vec at, float width) {
  const auto body = object(m, i, model::name, at);
  m.put(body, 0x590, type);
  m.put(body, 0x670, int32_t{1});
  m.put(body, 0x858, int32_t{50});
  m.put(body, 0x10a8, width);
  return body;
}
static void test_names() {
  Memory m;
  m.block(table, 5 * 16);
  const auto headline = name(m, 0, 0, {0, 5}, 8);
  const auto job = name(m, 1, 1, {-4, 3}, 4);
  const auto staff = name(m, 2, 2, {4, 7.5f}, 6); // above the screen
  name(m, 3, 3, {0, 0}, 4);                       // of no known kind
  const auto bullet = object(m, 4, model::bullet, {1, 1});
  m.put(bullet, 0xdc0, int32_t{0x33});
  m.put(bullet, 0x674, int32_t{1});
  Objects objects;
  Scene scene;
  const auto &names = scene.board.enemies;
  assert(objects.frame(m.reader(), table, 5, 1.0, scene));
  assert(names.size() == 2 && scene.details.size() == 2 && scene.board.bullets.size() == 1);
  assert(names[0].kind == Kind::headline && names[0].open && names[0].life == 50);
  assert(names[0].radius == 0 && names[0].half.x == 5 && names[0].half.z == 0.3125f);
  assert(names[1].kind == Kind::job && names[1].half.x == 2 && names[1].half.z == 0.25f);
  assert(traits(names[0].kind, scene.details[0])[0] == std::string_view("shoots-all-around"));
  assert(traits(names[1].kind, scene.details[1])[0] == std::string_view("shoots"));

  // It comes in with its speed known, and takes no damage while it still flies in.
  m.put(staff, 0x58, 6.9f);
  m.put(staff, 0x670, int32_t{0});
  m.put(job, 0x670, int32_t{2}); // dies
  m.put(headline, 0x858, int32_t{0});
  assert(objects.frame(m.reader(), table, 5, 1.1, scene) && names.size() == 1);
  assert(names[0].kind == Kind::staff && !names[0].open);
  assert(std::abs(names[0].velocity.z + 6) < 0.01f);
  int seen = 0;
  objects.each(model::name, [&](uint32_t, uint64_t) { ++seen; });
  assert(seen == 4);
}

static void test_orders() {
  for (const auto kind : {Kind::headline, Kind::job, Kind::staff})
    assert(order("attack", kind_name(kind), "far")->kind == kind && can_be_attacked(kind));
  assert(order("attack", "missile-turret", "far")->kind == Kind::missile_turret);
  assert(order("attack", "core", "far")->far && !order("attack", "core", "close")->far);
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

  lease = {2000, 1, 4, {{true, Kind::infantry, {}, false}, {true, Kind::core, {}, false}}};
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

  // F8 gives the ship to the human for the rest of the hack, over its boards.
  flight.key(true);
  assert(!flight.frame(scene, later, lease) && flight.status().taken);
  flight.key(false);
  later.stage = 0xa23;
  assert(!flight.frame(scene, later, lease) && flight.status().taken);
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

int main() {
  test_objects();
  test_turning_wall();
  test_names();
  test_orders();
  test_flight();
  test_late_order();
  test_view();
  test_turning();
  test_arena();
}
