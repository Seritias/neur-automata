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
      if (free(next, next))
        scene.board.ship = next;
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

int main() {
  test_ways_and_nodes();
  test_from_elsewhere();
}
