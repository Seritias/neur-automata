#include "hack_flight.hpp"

#include <cassert>

using namespace neur::hack;

// The machine network with walls half a metre from every line of its map, seen from the side
// that the game shows it from.
struct Network {
  const WalkMap &map = *walk_map(0xab5);
  Scene scene;
  Flight flight;
  ShipLease lease{1000000, 1, 0, {}, {}};
  float held{}; // s on a node
  std::pair<Vec, float> blocked{{99, 99}, 0}; // where the ship cannot get to, unlike it looks
  bool fired{};

  Network() {
    scene.board.now = 1;
    scene.board.ship = {-1.9f, 1.1f};
    scene.nodes = {{7, {-2, 18.4f}, true}, {8, {-22.2f, 37.1f}, false}, {9, {-23.7f, -2.9f}, false}};
  }
  bool free(Vec a, Vec b) const {
    const int steps = static_cast<int>(length(b - a) / 0.2f) + 1;
    for (int i = 0; i <= steps; ++i) {
      const Vec p = a + (b - a) * (static_cast<float>(i) / static_cast<float>(steps));
      const bool inside = std::ranges::any_of(map.edges, [&](const auto &edge) {
        const Vec from = map.points[edge[0]].at, way = map.points[edge[1]].at - from;
        const float part = std::clamp(dot(p - from, way) / dot(way, way), 0.f, 1.f);
        return length(p - from - way * part) < 0.5f;
      });
      if (!inside)
        return false;
    }
    return true;
  }
  void order(WalkOrder order) { lease.walk = order, ++lease.orders; }
  // Flies until the order is done, 60 s at most, and returns the seconds.
  float fly(float most = 60) {
    const float frame = 1 / 60.f;
    for (float t = 0; t < most; t += frame) {
      scene.board.now += frame;
      const auto control = flight.frame(
          scene,
          {1, 0xab5, false, true, {{0.7071f, 0.7071f}}, [this](Vec a, Vec b) { return free(a, b); }},
          lease);
      assert(control);
      const Vec next = scene.board.ship + control->stick * (ship_speed * frame);
      if (free(next, next) && length(next - blocked.first) > blocked.second)
        scene.board.ship = next;
      fired = control->fire;
      held = control->hold ? held + frame : 0;
      for (auto &node : scene.nodes)
        if (node.waiting && length(node.at - scene.board.ship) < 0.5f && held > 1)
          node.waiting = false;
      if (!flight.status().entry)
        return t;
    }
    return most;
  }
  WalkView view() const { return *flight.walk(); }
  WalkView::Exit way(int side) const {
    for (const auto &way : view().ways)
      if (way.side == side)
        return way;
    assert(false);
    return {};
  }
};
enum Side { north, northeast, east, southeast, south, southwest, west, northwest };
using State = WalkView::State;

static void test_ways_and_nodes() {
  Network n;
  n.fly(0.1f);
  assert(n.view().ways.size() == 1 && n.view().nodes.empty());

  // The way ends at the first fork, which has the node in it.
  n.order({false, n.way(northeast).id});
  n.fly(1.2f);
  assert(n.view().fork && n.view().nodes.size() == 1 && n.view().ways.size() == 3);
  assert(n.fly() < 5 && length(n.scene.board.ship - Vec{-2.4f, 21.9f}) < 0.5f);
  n.order({true, n.view().nodes[0].handle});
  assert(n.fly() < 3 && n.view().opened == 1 && n.view().nodes.empty());
  assert(n.view().ways.size() == 3 && n.way(southwest).state == State::dead_end);

  // A dead end, and back.
  n.order({false, n.way(northwest).id});
  assert(n.fly() < 5 && n.view().ways.size() == 1);
  n.order({false, n.view().ways[0].id});
  n.fly();
  assert(n.way(northwest).state == State::dead_end && n.way(east).state == State::fresh);

  // It flies through a room with nothing to decide, and stops in it for a node.
  const auto on = n.way(east).id;
  n.order({false, on});
  assert(n.fly() > 10 && length(n.scene.board.ship - Vec{-24, -3.5f}) < 0.5f);
  assert(n.view().ways.size() == 3 && n.way(northeast).state == State::flown);
  assert(!n.way(northeast).leads_on);
  n.scene.nodes[1].waiting = true;
  n.order({false, n.way(northeast).id});
  assert(n.fly() < 10 && length(n.scene.board.ship - Vec{-23.9f, 37.1f}) < 0.5f);
  assert(n.way(southwest).leads_on);

  // She turns round halfway. An order for something that is not there is over at once.
  n.order({false, n.way(southwest).id});
  n.fly(2.5f);
  assert(!n.view().fork && n.view().ways.size() == 2);
  n.order({false, n.way(northeast).id});
  assert(n.fly() < 4 && length(n.scene.board.ship - Vec{-23.9f, 37.1f}) < 0.5f);
  n.order({true, 99});
  assert(n.fly() < 0.1f);
  n.order({false, 99});
  assert(n.fly() < 0.1f);
}

// How long a way is and what is at its end is told only when the picture has shown all of it, and
// then it is what the ship flies.
static void test_lengths() {
  Network n;
  n.scene.nodes.clear();
  n.fly(0.1f);
  assert(!n.view().ways.at(0).metres);
  n.scene.nodes = {{7, {24.4f, 16.4f}, true}};
  n.scene.board.ship = {25.4f, 10.9f};
  n.fly(0.1f);
  const float metres = n.view().nodes.at(0).metres.value();
  assert(metres > length(n.scene.nodes[0].at - n.scene.board.ship) + 5); // round a corner
  n.scene.board.walls = {Wall{{27, 11}, {0.5f, 1}}}; // a gate on the line that the ship is on
  n.fly(0.1f);
  assert(!n.view().nodes[0].metres);
  n.scene.board.walls.clear();
  n.fly(0.1f);
  n.order({true, 7});
  const float flown = (n.fly() - 1) * ship_speed;
  assert(std::abs(flown - metres) < 2);

  // The dead end in the arm of the hall, from the fork: only once its far wall was in the picture.
  Walk walk(*walk_map(0xac8));
  Scene scene;
  const auto arm = [&](float x) {
    scene.board.ship = {x, 0.9f};
    walk.look(scene, {});
    std::vector<WalkView::Exit> out;
    for (const auto &way : walk.view().ways)
      if (way.side == west && way.state == State::dead_end)
        out.push_back(way);
    return out;
  };
  assert(arm(0).empty());
  arm(7);
  assert(arm(0).size() == 1 && std::abs(*arm(0)[0].metres - 7) < 0.1f);

  // One of two nodes in the arm is open, and the other waits farther in.
  scene.nodes = {{5, {-6.3f, 2.1f}, true}, {6, {-11.8f, 2.1f}, true}};
  arm(-7);
  scene.nodes[0].waiting = false;
  arm(-7);
  assert(walk.view().ways.size() == 1 && walk.view().node_here);
  arm(0);
  assert(walk.view().nodes.size() == 1 && !walk.view().node_here);
  arm(-7);
  scene.nodes.clear();
  arm(-7);
  assert(!walk.view().node_here);

  // Seen from the next fork, blocks that shut off a dead end are something new on the way back.
  const auto fly = [&](std::initializer_list<Vec> stops) {
    for (const Vec to : stops)
      while (length(to - scene.board.ship) > 0.1f) {
        const Vec way = to - scene.board.ship;
        scene.board.ship = scene.board.ship + way * std::min(1.f, 0.5f / length(way));
        walk.look(scene, {});
      }
    return std::ranges::any_of(walk.view().ways, [](const auto &way) {
      return way.side == south && way.leads_on;
    });
  };
  fly({{-17, 0.9f}, {0, 0.9f}, {0, -14.2f}, {-17, -14.2f}, {17, -14.2f}, {0, -14.2f}});
  assert(!fly({{0, 0.9f}, {0, 16.1f}}));
  scene.board.enemies = {{50, Kind::block, {5, 0.9f}, {}, 0, 0.5f, true, 2}};
  assert(fly({{0, 0.9f}, {0, 16.1f}}));
}

// Whoever flew the ship meanwhile, wherever to: it finds back, past the walls.
static void test_from_elsewhere() {
  Network n;
  n.scene.nodes[2].waiting = true;
  n.scene.board.ship = {-24, 0};
  n.fly(0.1f);
  const auto node = n.view().nodes.at(0).handle;
  for (const auto &point : n.map.points) {
    n.scene.board.ship = point.at;
    n.scene.nodes[2].waiting = true;
    n.order({true, node});
    n.fly(1);
    n.scene.board.ship = point.at;
    n.flight.frame(n.scene, {1, 0xab5, false, false, {}, {}}, n.lease); // the human's for a frame
    assert(n.fly() < 40 && !n.scene.nodes[2].waiting);
    n.scene.board.ship = {-24, 0}; // where it is in sight again
    n.scene.nodes[2].waiting = true;
    n.fly(0.1f);
  }
}

// What holds the ship short of the node does not make it let go of the button. In a fight it finds
// back to its way after it was driven behind a corner.
static void test_held_and_driven_off() {
  Network n;
  n.scene.board.ship = {-2.4f, 21.9f};
  n.fly(0.1f);
  n.order({true, n.view().nodes[0].handle});
  n.blocked = {n.scene.nodes[0].at, 0.3f};
  assert(n.fly(8) < 6);

  Network f;
  f.scene.board.ship = {-2.4f, 21.9f};
  f.fly(0.1f);
  f.order({false, f.way(east).id});
  f.fly(1);
  f.scene.board.bullets.push_back({}); // far off, but it makes a fight
  f.scene.board.bullets[0].at = {90, 90};
  f.scene.board.ship = {30.4f, 16.4f}; // round some corners from there
  assert(f.fly() < 40);
}

// In the hall she attacks what the picture shows, and flies a way under fire past an enemy that
// stands in the middle of the fork.
static void test_a_fight_in_the_hall() {
  Scene scene;
  Flight flight;
  ShipLease lease{1000000, 1, 0, {}, {}};
  Walls walls;
  scene.board.now = 1;
  scene.board.ship = {0, -12};
  const auto enemy = [](uint32_t handle, Kind kind, Vec at) {
    return Enemy{handle, kind, at, {}, 0, 0.5f, kind != Kind::core, 4};
  };
  scene.board.enemies = {enemy(1, Kind::core, {0, 1}), enemy(2, Kind::infantry, {16, 1})};
  bool fired{};
  const auto fly = [&](bool dying = false) {
    fired = false;
    const float frame = 1 / 60.f;
    for (float t = 0; t < 8; t += frame) {
      scene.board.now += frame;
      scene.board.walls.clear();
      add_walls(*walk_map(0xaea), scene.board);
      walls.read(scene.board, 0);
      const auto line = [&](Vec a, Vec b) { return walls.clear(a, b, 0.28f); };
      const auto control = *flight.frame(scene, {1, 0xaea, dying, true, {}, line}, lease);
      const Vec next = scene.board.ship + control.stick * (ship_speed * frame);
      if (walls.clear(scene.board.ship, next, 0.29f))
        scene.board.ship = next;
      if (dying || !flight.status().entry)
        break;
      fired |= control.fire;
    }
  };
  const auto ways = [&] { return flight.walk()->ways; };
  const auto go = [&](Side side) {
    for (const auto &way : ways())
      if (way.side == side)
        lease.walk = WalkOrder{false, way.id};
    ++lease.orders;
  };
  fly();
  assert(flight.walk()->enemies.empty() && ways().size() == 3);

  // Nothing to attack is in the picture.
  lease.list = {{true, Kind::infantry}}, ++lease.orders;
  fly();
  assert(!flight.status().entry && length(scene.board.ship - Vec{0, -12}) < 0.1f);

  lease.list.clear();
  go(north);
  fly();
  assert(flight.walk()->enemies == std::set<uint32_t>{1} && scene.board.ship.z > -3);
  go(west); // +x is on the left of the screen
  fly();
  assert(fired && scene.board.ship.x > 5 && flight.walk()->enemies.contains(2));

  // The core is open now, but nobody has ordered to attack it.
  scene.board.enemies.pop_back();
  scene.board.enemies[0].open = true;
  scene.board.ship = {0, 5};
  fly();
  go(north);
  fly();
  assert(!fired && scene.board.ship.z > 10);

  // The ship is destroyed and put back. The ways that it knows stay known.
  fly(true);
  scene.board.ship = {0, -11};
  fly();
  assert(flight.status().number == 2 && !flight.status().entry);
  for (const auto &way : ways())
    assert((way.side == north) == (way.state == State::flown));
}

// Shut in with an enemy that is out of the picture, the ship still flies where she sends it.
static void test_an_enemy_out_of_the_picture() {
  Scene scene;
  Flight flight;
  const ShipLease lease{1000000, 1, 1, {{false, {}, {0, 0.6f}}}, {}};
  Walls walls;
  scene.board.ship = {4.7f, 35.3f};
  scene.board.enemies = {{1, Kind::eve, {-0.2f, 50.3f}, {}, 0, 0.5f, true, 31}};
  const auto line = [&](Vec a, Vec b) { return walls.clear(a, b, 0.28f); };
  for (int i = 0; i < 90; ++i) {
    scene.board.now += 1 / 60.;
    scene.board.walls = {{{0, 28}, {20, 1}, 0}, {{0, 53}, {20, 1}, 0}};
    walls.read(scene.board, 0);
    const auto control = *flight.frame(scene, {1, 0xabd, false, true, {}, line}, lease);
    scene.board.ship = scene.board.ship + control.stick * (ship_speed / 60);
    assert(flight.walk()->arena);
  }
  assert(scene.board.ship.z > 38);
  // Once seen it stays known in there, at the place where the picture showed it.
  assert(flight.walk()->enemies.contains(1));
  scene.board.ship.z = 33;
  flight.frame(scene, {1, 0xabd, false, true, {}, line}, lease);
  scene.board.enemies[0].at.z = 50;
  flight.frame(scene, {1, 0xabd, false, true, {}, line}, lease);
  assert(flight.walk()->enemies.empty() && flight.walk()->remembered.at(1).z == 50.3f);
}

// An order that comes while the ship still flies into a new room does not take it out of the room
// before the fight there starts. The scene could not end then.
static void test_an_order_out_of_a_new_room() {
  Scene scene;
  Flight flight;
  scene.board.ship = {9.5f, 72.4f};
  const auto fly = [&](float most) {
    for (float t = 0; t < most; t += 1 / 60.f) {
      scene.board.now += 1 / 60.;
      const auto control = *flight.frame(
          scene, {1, 0xabd, false, true, {}, [](Vec, Vec) { return true; }},
          {1000000, 1, 1, {}, WalkOrder{false, 7}});
      scene.board.ship = scene.board.ship + control.stick * (ship_speed / 60);
    }
  };
  fly(2.5f);
  assert(length(scene.board.ship - Vec{0.1f, 74.8f}) < 1);
  fly(2);
  assert(scene.board.ship.z > 80);
}

// Something closes a way, and it opens again.
static void test_a_blocked_way() {
  Network n;
  n.fly(0.1f);
  n.order({false, n.view().ways.at(0).id});
  n.fly();
  const std::array gates{Wall{{-7, 23.5f}, {1.5f, 1.5f}}, Wall{{2, 21.9f}, {1, 1}},
                         Wall{{-1, 10.5f}, {1, 1}}};
  const auto blocked = [&] {
    std::vector<WalkView::Exit> out;
    for (const auto &way : n.view().ways)
      if (way.state == State::blocked)
        out.push_back(way);
    return out;
  };
  n.scene.board.walls = {gates[0]};
  n.fly(0.1f);
  assert(blocked().size() == 1 && !blocked()[0].can_open && !n.view().shut);
  const auto way = blocked()[0].id;
  n.order({false, way});
  assert(n.fly() < 0.1f && n.view().cut_short);
  n.scene.board.walls.assign(gates.begin(), gates.end());
  n.fly(0.1f);
  assert(blocked().size() == 3 && n.view().shut);

  // The ship shoots a block away that can be destroyed, and flies on.
  n.scene.board.walls.clear();
  const std::vector<Enemy> blocks{{50, Kind::block, {-7, 23.5f}, {}, 0, 0.5f, true, 2},
                                  {51, Kind::block, {-7, 26.1f}, {}, 0, 0.5f, true, 2},
                                  {52, Kind::block, {-13.2f, 37.9f}, {}, 0, 0.5f, true, 2}};
  n.scene.board.enemies = blocks;
  Network other; // at the other end of the way
  other.scene.board.enemies = blocks;
  other.scene.board.ship = {-20.4f, 35.1f};
  other.fly(0.1f);
  assert(std::ranges::any_of(other.view().ways, &WalkView::Exit::can_open));
  n.fly(0.1f);
  assert(blocked().size() == 1 && blocked()[0].id == way && blocked()[0].can_open);
  assert(!n.view().shut);
  n.scene.board.enemies = {blocks[2]}; // the picture has not shown this one
  n.fly(0.1f);
  assert(blocked().empty());
  n.scene.board.enemies = blocks;
  n.fly(0.1f);
  n.order({false, way});
  for (int i = 0; i < 600 && !n.fired; ++i)
    n.fly(0.02f);
  assert(n.fired);
  n.scene.board.enemies.clear();
  assert(n.fly() > 5 && length(n.scene.board.ship - Vec{-24, -3.5f}) < 0.5f);
}

// The first gate of the factory: every way is closed while enemies are in the room and until its
// node is opened. She has to know that node, or she could order nothing any more.
static void test_shut_in_at_a_gate() {
  Scene scene;
  Flight flight;
  scene.board.now = 1;
  const auto look = [&](Vec ship, bool dying = false) {
    scene.board.now += 1 / 60.f;
    scene.board.ship = ship;
    scene.board.walls = {{{-1.7f, 73.3f}, {1.5f, 1.5f}}, {{-27.5f, 47.7f}, {1.5f, 1.5f}},
                         {{-1.7f, 23.9f}, {1.5f, 1.5f}}, {{-1.7f, 362}, {1.5f, 1.5f}}};
    add_walls(*walk_map(0xaba), scene.board);
    flight.frame(scene, {1, 0xaba, dying, true, {{0.64f, 0.77f}},
                         [](Vec, Vec) { return true; }, ship}, {});
    return *flight.walk();
  };
  scene.board.enemies = {{1, Kind::infantry, {-8, 50}, {}, 0, 0.5f, true, 1}};
  look({-1.7f, 44});
  const auto view = look({-1.7f, 44});
  assert(view.shut && view.arena);
  scene.board.enemies.clear();
  scene.nodes = {{9, {-4, 40}, true}};
  look({2, 55});
  const auto won = look({2, 55});
  assert(won.shut && !won.arena && won.nodes.size() == 1 && won.nodes[0].in_reach);

  // Put back in the same room, she still knows of an enemy that is out of the picture there.
  scene.board.enemies = {{2, Kind::turret, {-1.7f, 420}, {}, 0, 0.5f, true, 1}};
  look({-1.7f, 400});
  look({-1.7f, 400});
  assert(flight.walk()->enemies.contains(2));
  look({-1.7f, 400}, true);
  const auto back = look({-1.7f, 375.7f});
  assert(back.arena && !back.enemies.contains(2) && back.remembered.contains(2));
}

// A shut door leaves no way, and with nothing to order the ship is the human's. A fight far from
// the map is an arena.
static void test_what_stands_in_the_way() {
  Scene scene;
  Flight flight;
  ShipLease lease{1000000, 1, 0, {}, {}};
  scene.board.now = 1;
  scene.board.ship = {0, 31.5f};
  std::vector<float> doors{28.9f, 38.8f};
  const auto line = [&](Vec a, Vec b) {
    return std::ranges::none_of(doors, [&](float z) { return (a.z < z) != (b.z < z); });
  };
  const auto fly = [&](float seconds) {
    const float frame = 1 / 60.f;
    for (float t = 0; t < seconds; t += frame) {
      scene.board.now += frame;
      const auto control =
          flight.frame(scene, {1, 0xab6, false, true, {}, line, scene.board.ship}, lease);
      if (control && scene.board.ship.z < 60)
        scene.board.ship = scene.board.ship + control->stick * (ship_speed * frame);
    }
  };
  fly(1);
  assert(flight.walk()->shut && !flight.status().hers && !flight.status().taken);
  doors.pop_back();
  fly(1);
  const auto ways = flight.walk()->ways;
  const auto north = std::ranges::find(ways, State::fresh, &WalkView::Exit::state);
  assert(north != ways.end() && flight.status().hers);

  lease.walk = WalkOrder{false, north->id}, ++lease.orders;
  fly(9);
  assert(scene.board.ship.z >= 60);

  scene.board.ship = {0.5f, -503.5f};
  fly(0.1f);
  assert(!flight.walk() && flight.status().number == 2 && flight.status().hers);
}

int main() {
  test_shut_in_at_a_gate();
  test_ways_and_nodes();
  test_lengths();
  test_a_blocked_way();
  test_a_fight_in_the_hall();
  test_an_enemy_out_of_the_picture();
  test_an_order_out_of_a_new_room();
  test_held_and_driven_off();
  test_from_elsewhere();
  test_what_stands_in_the_way();
}
