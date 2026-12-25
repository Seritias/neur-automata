#include "move.hpp"
#include <cassert>
#include <vector>

using namespace neur::move;

// A flat floor at y = 0 and solid boxes, as the game's ray sees them: a box
// stops a ray that enters it and lets one out that starts inside.
struct World {
  struct Box {
    Point lo, hi;
  };
  std::vector<Box> boxes;
  bool floor{true};
  std::optional<Point> operator()(Point a, Point b) const {
    float best = 2;
    if (floor && a.y > 0 && b.y <= 0)
      best = a.y / (a.y - b.y);
    for (const auto &box : boxes) {
      float in = 0, out = 1;
      bool inside = true;
      const float from[]{a.x, a.y, a.z}, to[]{b.x, b.y, b.z};
      const float lo[]{box.lo.x, box.lo.y, box.lo.z}, hi[]{box.hi.x, box.hi.y, box.hi.z};
      for (int i = 0; i < 3; ++i) {
        inside &= from[i] > lo[i] && from[i] < hi[i];
        const float d = to[i] - from[i];
        if (d == 0) {
          if (from[i] <= lo[i] || from[i] >= hi[i])
            in = 2;
          continue;
        }
        const float t0 = (lo[i] - from[i]) / d, t1 = (hi[i] - from[i]) / d;
        in = std::max(in, std::min(t0, t1));
        out = std::min(out, std::max(t0, t1));
      }
      if (!inside && in <= out)
        best = std::min(best, in);
    }
    if (best > 1)
      return std::nullopt;
    return Point{a.x + (b.x - a.x) * best, a.y + (b.y - a.y) * best, a.z + (b.z - a.z) * best};
  }
};

static bool near(float a, float b) { return std::abs(a - b) < 0.05f; }

static void stops_short_on_the_players_side() {
  const auto spot = choose(World{}, {{0, 1.5f, 0}, 8}, {0, 0, 100});
  assert(spot && spot->clear_way);
  assert(near(spot->at.x, 0) && near(spot->at.y, 0) && near(spot->at.z, 8));
  assert(near(std::abs(spot->yaw), 3.14159f)); // looks back along -z, at the target
}

static void stands_beside_what_is_in_the_way() {
  // A house on the player's side of the target, around the first choice.
  const World house{{{{-3, 0, 5}, {3, 6, 12}}}};
  const auto spot = choose(house, {{0, 0, 0}, 8}, {0, 0, 100});
  assert(spot && spot->clear_way && near(across(spot->at, {}), 8) && near(spot->at.y, 0));
  assert(std::abs(spot->at.x) > 3.7f); // room for the body beside the wall
  // A wall around the target: no clear way from anywhere, but still a place.
  const World walls{{{{-5, 0, 4}, {5, 6, 5}}, {{-5, 0, -5}, {5, 6, -4}},
                     {{-5, 0, -5}, {-4, 6, 5}}, {{4, 0, -5}, {5, 6, 5}}}};
  const auto outside = choose(walls, {{0, 0, 0}, 12}, {0, 0, 100});
  assert(outside && !outside->clear_way);
}

static void only_ground_as_high_as_the_target() {
  const World roof{{{{-20, 0, 4}, {20, 6.5f, 20}}}}; // the player's side is a roof 6.5 m up
  const auto spot = choose(roof, {{0, 0, 0}, 8}, {0, 0, 100});
  assert(spot && near(spot->at.y, 0) && spot->at.z < 4);
  World nothing;
  nothing.floor = false;
  assert(!choose(nothing, {{0, 0, 0}, 8}, {0, 0, 100}));
  assert(!choose(nothing, {{0, 0, 0}, 0}, {0, 0, 100}));
}

static void near_target_takes_one_placement() {
  Move move;
  move.start({{0, 0, 0}, 8}, {0, 0, 60});
  const auto spot = move.step(World{}, {0, 0, 60}, true);
  assert(spot && near(spot->at.z, 8) && move.phase == Phase::placed && !move.travelled);
  assert(!move.step(World{}, {0, 0, 60}, true)); // once only
}

static void far_target_waits_for_its_ground() {
  Move move;
  World world;
  world.floor = false;
  move.start({{0, 0, 0}, 8}, {0, 0, 900});
  const auto rough = move.step(world, {0, 0, 900}, false);
  assert(rough && near(rough->at.z, 8) && move.phase == Phase::loading);
  // She falls while nothing is there, and is held.
  assert(!move.step(world, {0, 0, 8}, false));
  assert(move.step(world, {0, -2, 8}, false));
  // The cell is reported loaded before its floor is solid.
  for (int i = 0; i < 40; ++i)
    assert(!move.step(world, rough->at, true));
  world.floor = true;
  int frames = 1;
  while (!move.step(world, rough->at, true))
    ++frames;
  assert(frames == Move::settled && move.phase == Phase::placed && near(move.spot->at.y, 0));
}

static void without_ground_she_is_taken_back() {
  World nothing;
  nothing.floor = false;
  Move move;
  move.start({{0, 0, 0}, 8}, {0, 3, 900});
  auto at = move.step(nothing, {0, 3, 900}, false)->at;
  std::optional<Spot> last;
  for (int i = 0; i < Move::patience; ++i)
    last = move.step(nothing, at, true);
  assert(move.phase == Phase::failed && last && near(last->at.z, 900) && near(last->at.y, 3));
  // Near by, she never left.
  move.start({{0, 0, 0}, 8}, {0, 0, 60});
  for (int i = 0; i < Move::patience; ++i)
    assert(!move.step(nothing, {0, 0, 60}, true));
  assert(move.phase == Phase::failed && move.places == 0);
}

int main() {
  stops_short_on_the_players_side();
  stands_beside_what_is_in_the_way();
  only_ground_as_high_as_the_target();
  near_target_takes_one_placement();
  far_target_waits_for_its_ground();
  without_ground_she_is_taken_back();
}
