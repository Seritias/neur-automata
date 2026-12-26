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

// The line for a search around a target. The game takes the arc cosine of the dot
// product of this line and the one to each entity, both normalised. For two equal lines
// that product can round to more than 1, and the search then takes the NaN for a match
// and every later entity in range for a better one (7ebed0). So the line passes the
// target at a small angle, inside the angle that is searched.
inline constexpr float search_tilt = 0.002f, search_angle = 0.02f;
inline std::array<float, 4> search_line(const std::array<float, 3> &from,
                                        const std::array<float, 4> &to) {
  const float x = to[0] - from[0], y = to[1] - from[1], z = to[2] - from[2];
  const float flat = std::hypot(x, z), aside = std::hypot(flat, y) * search_tilt;
  // Sideways of the line, and along x for one that is about vertical.
  if (flat < 0.1f * std::abs(y))
    return {x + aside, y, z, 0};
  return {x + z / flat * aside, y, z - x / flat * aside, 0};
}

} // namespace neur
