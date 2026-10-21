#include "navigation.hpp"

#include <cassert>
#include <cmath>
#include <vector>

using neur::MarkerRecord;

static bool near(float a, float b) { return std::abs(a - b) < 1e-3f; }

int main() {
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
