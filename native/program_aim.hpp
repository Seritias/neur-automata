#pragma once

#include <array>
#include <cmath>
#include <cstdint>
#include <optional>

namespace neur {

// The yaw that faces one point from another, as the game counts it (494450): 0 along
// +z, a quarter turn along +x. Nothing when the two are above each other.
inline std::optional<float> yaw_to(const std::array<float, 4> &from,
                                   const std::array<float, 4> &to) {
  const float x = to[0] - from[0], z = to[2] - from[2];
  if (!std::isfinite(x) || !std::isfinite(z) || std::hypot(x, z) < 0.01f)
    return std::nullopt;
  return std::atan2(x, z);
}

// Spear's spears run out from the Pod along up to eight swords: the first along the
// aim, the others at these angles from it (6e8c70).
inline constexpr int spear_swords = 8;
inline float spear_yaw(float aim, int sword) {
  constexpr float pi = 3.14159265f;
  constexpr float turns[spear_swords] = {0,      pi,      pi / 2,     -pi / 2,
                                         pi / 4, -pi / 4, 3 * pi / 4, -3 * pi / 4};
  return std::remainder(aim + turns[sword], 2 * pi);
}

// The direction from one point to another, for a search around it.
inline std::array<float, 4> direction(const std::array<float, 4> &from,
                                      const std::array<float, 4> &to) {
  return {to[0] - from[0], to[1] - from[1], to[2] - from[2], 0};
}

} // namespace neur
