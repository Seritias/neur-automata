#include "pod_beam.hpp"

#include <cassert>
#include <cmath>

static bool close_to(float a, float b) { return std::fabs(a - b) < 1e-3f; }

int main() {
  const float pod[3] = {1, 2, 3};
  const float start[3] = {1, 2.1f, 3.25f};
  // Live: the raw end was clamped by a wall 30 m along the human's aim.
  float end[3] = {-22, 9, -16};
  const float target[3] = {11, 2.1f, 3.25f};  // 10 m along +x
  assert(niero::aim_beam(start, end, target, pod));
  assert(close_to(end[0], 13) && close_to(end[1], 2.1f) && close_to(end[2], 3.25f));
  // The start must be the beam origin on the Pod.
  float kept[3] = {5, 5, 5};
  const float elsewhere[3] = {50, 2, 3};
  assert(!niero::aim_beam(start, kept, target, elsewhere) && kept[0] == 5);
  // A target on top of the Pod, out of range, or non-finite is ignored.
  const float on_pod[3] = {1.1f, 2.1f, 3.25f};
  const float far_away[3] = {500, 2, 3};
  const float bad[3] = {NAN, 0, 0};
  assert(!niero::aim_beam(start, kept, on_pod, pod));
  assert(!niero::aim_beam(start, kept, far_away, pod));
  assert(!niero::aim_beam(start, kept, bad, pod));
  return 0;
}
