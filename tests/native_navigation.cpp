#include "navigation.hpp"

#include <cassert>
#include <cmath>
#include <vector>

using neur::MarkerRecord;

static bool near(float a, float b) { return std::abs(a - b) < 1e-3f; }

static MarkerRecord marker(float x, float y) { return {x, y, 0, 1, 0, 0, 0, 1, -1, 0, 0}; }

static void one_far_below_is_not_the_nearest() {
  // Horizontally the first is nearer, but it is 60 m down.
  const std::vector<MarkerRecord> markers{marker(5, -60), marker(30, 2)};
  const auto nearest = neur::nearest_goal(markers, false, {0, 0, 0}, std::nullopt);
  assert(nearest && near(nearest->distance, 30) && near(nearest->up, 2));
}

static void a_pool_that_is_being_filled_keeps_its_records_for_two_reads() {
  neur::MarkerPool pool;
  const std::vector<MarkerRecord> full{marker(5, 0), marker(30, 0)};
  assert(pool.settle(full, 1000).size() == 2);
  assert(pool.settle({}, 1100).size() == 2);
  assert(pool.settle({marker(30, 0)}, 1200).size() == 2);
  assert(pool.settle(full, 1300).size() == 2);
  // The count starts afresh, and fewer records that stay are true.
  assert(pool.settle({}, 1400).size() == 2 && pool.settle({}, 1500).size() == 2);
  assert(pool.settle({}, 1600).empty());
  // Nothing is kept over a load.
  assert(pool.settle(full, 1700).size() == 2);
  assert(pool.settle({marker(30, 0)}, 9000).size() == 1);
}

int main() {
  one_far_below_is_not_the_nearest();
  a_pool_that_is_being_filled_keeps_its_records_for_two_reads();
  std::vector<MarkerRecord> goals(3);
  goals[0] = {100, 20, 0, 1, 0, 0, 0, 1, -1, 0, 0};  // 100 m along +x, 20 m up
  goals[1] = {0, 0, -30, 1, 0, 0, 0, 0, -1, 0, 0};   // hidden
  goals[2] = {0, 0, 50, 1, 0, 0, 0, 1, 15, 0, 1};    // special world only
  const std::array<float, 3> player{0, 0, 0};

  // The human looks along +x; screen right is +z.
  auto camera = neur::ground_axes(2, 0, 0, 1);
  auto goal = neur::nearest_goal(goals, false, player, camera);
  assert(goal && near(goal->distance, 100) && near(goal->up, 20) && goal->radius == 0);
  assert(near(*goal->ahead, 100) && near(*goal->right, 0));

  // In the special world only the third marker shows: an area goal to the right.
  goal = neur::nearest_goal(goals, true, player, camera);
  assert(goal && near(goal->distance, 50) && near(goal->radius, 15) && near(*goal->right, 50));

  // Looking straight down: no direction, distance only.
  assert(!neur::ground_axes(0.05f, 0, 0.05f, 0));
  goal = neur::nearest_goal(goals, false, player, std::nullopt);
  assert(goal && !goal->ahead && !goal->right);

  // Nothing shown, or garbage positions.
  std::vector<MarkerRecord> none{{NAN, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0},
                                 {10, 0, 0, 1, 0, 0, 0, 1, INFINITY, 0, 0},
                                 {10, 0, 0, 1, 0, 0, 0, 1, 2e4f, 0, 0},
                                 {9e4f, 0, 9e4f, 1, 0, 0, 0, 1, -1, 0, 0}};
  assert(!neur::nearest_goal(none, false, player, camera));
  // A player position that failed to read sensibly yields nothing either.
  assert(!neur::nearest_goal(goals, false, {NAN, 0, 0}, camera));
  return 0;
}
