#include "program_aim.hpp"
#include <cassert>
#include <random>

using namespace neur;

static bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

// As the game does it, in single precision: normalise both lines, then the dot product.
static std::array<float, 3> normal(const std::array<float, 3> &v) {
  const float length = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
  return {v[0] / length, v[1] / length, v[2] / length};
}
static float dot(const std::array<float, 3> &a, const std::array<float, 3> &b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void a_search_line_never_equals_the_line_to_the_target() {
  std::minstd_rand random(7);
  std::uniform_real_distribution<float> spread(-20, 20);
  int over = 0;
  for (int i = 0; i < 200000; ++i) {
    const std::array<float, 3> camera{spread(random) * 50, spread(random), spread(random) * 50};
    std::array<float, 4> target{camera[0] + spread(random), camera[1] + spread(random),
                                camera[2] + spread(random), 1};
    if (i % 100 == 0) // straight above or below
      target[0] = camera[0], target[2] = camera[2];
    const std::array<float, 3> exact{target[0] - camera[0], target[1] - camera[1],
                                     target[2] - camera[2]};
    if (std::hypot(exact[0], exact[1], exact[2]) < 0.5f)
      continue;
    over += dot(normal(exact), normal(exact)) > 1;
    const auto line = search_line(camera, target);
    const float found = dot(normal({line[0], line[1], line[2]}), normal(exact));
    assert(found < 1 && std::acos(found) < search_angle);
  }
  assert(over > 0); // what the tilt is for
}

int main() {
  a_search_line_never_equals_the_line_to_the_target();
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
}
