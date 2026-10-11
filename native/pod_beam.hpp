#pragma once

#include <cmath>

namespace niero {

// Pod B's beam runs from `start` (on the Pod) to a raw end the game derives from
// the Pod's facing, clamped where it hits geometry. Point it at `target` instead,
// ending just past it so it can't reach far beyond. `pod` checks that `start`
// really is the beam origin (it is read from a fixed offset in the game's frame).
inline bool aim_beam(const float start[3], float end[3], const float target[3],
                     const float pod[3]) {
  float to[3], len2 = 0, off2 = 0;
  for (int i = 0; i < 3; ++i) {
    to[i] = target[i] - start[i];
    len2 += to[i] * to[i];
    const float off = start[i] - pod[i];
    off2 += off * off;
  }
  if (!std::isfinite(len2) || !std::isfinite(off2) || off2 > 3.0f * 3.0f ||
      len2 < 0.5f * 0.5f || len2 > 200.0f * 200.0f)
    return false;
  const float len = std::sqrt(len2);
  const float scale = (len + 2.0f) / len;
  for (int i = 0; i < 3; ++i)
    end[i] = start[i] + to[i] * scale;
  return true;
}

} // namespace niero
