#include "program_aim.hpp"
#include <cassert>

using namespace neur;

static bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

int main() {
  constexpr float pi = 3.14159265f;
  const std::array<float, 4> here{10, 5, 10, 1};
  assert(near(*yaw_to(here, {10, 0, 20, 1}), 0));
  assert(near(*yaw_to(here, {20, 9, 10, 1}), pi / 2));
  assert(near(*yaw_to(here, {0, 5, 10, 1}), -pi / 2));
  assert(!yaw_to(here, {10, 50, 10, 1}) && !yaw_to(here, {NAN, 0, 0, 1}));
  // Pairs point opposite ways, and every angle stays within half a turn.
  for (const float aim : {-3.0f, 0.0f, 1.0f, 3.1f}) {
    assert(near(std::sin(spear_yaw(aim, 0)), std::sin(aim)));
    assert(near(std::cos(spear_yaw(aim, 1)), -std::cos(aim)));
    for (int sword = 0; sword < spear_swords; ++sword)
      assert(std::fabs(spear_yaw(aim, sword)) <= pi + 1e-4f);
  }
  assert((direction(here, {11, 7, 13, 1}) == std::array<float, 4>{1, 2, 3, 0}));
}
