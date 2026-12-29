#pragma once

#include <array>
#include <cmath>
#include <cstdint>

#include "addresses.hpp"

namespace neur {

// While the camera is fixed to the side or looks down (739f80), the game drops every hit on a
// machine that stands too far outside the picture (58c560).
struct Picture {
  bool limits_hits{};
  std::array<float, 16> view{}, projection{};
  std::array<int32_t, 4> viewport{}; // x, y, width, height
  std::array<int32_t, 2> screen{};   // width, height
};

template <class Read>
Picture read_picture(uintptr_t image, const Addresses &build, Read read) {
  const auto camera = image + build.camera - 0x60;
  uint32_t side{}, above{}, other{}, tilts{};
  float pitch{};
  uintptr_t data{};
  Picture out;
  if (!read(camera + 0x4cc, side) || !read(camera + 0x4d4, above) ||
      !read(camera + 0x8564, other) || !read(camera + 0x740, tilts) ||
      !read(camera + 0x3f0, pitch) || !read(camera + 0x60, data) || !data ||
      !read(data, out.view) || !read(data + 0x40, out.projection) ||
      !read(data + 0x258, out.viewport) || !read(image + build.screen_size, out.screen))
    return {};
  out.limits_hits = side || above || other || (tilts && pitch < -0.6457718f);
  return out;
}

// The game's own projection (266190 and what 1841e0 calls) and its limit: 0.8 of the picture's
// width or height from the middle. What it cannot project counts as inside.
inline bool hits_dropped(const Picture &picture, const std::array<float, 4> &at) {
  if (!picture.limits_hits)
    return false;
  const auto times = [](const std::array<float, 16> &m, const std::array<float, 4> &v) {
    std::array<float, 4> out{};
    for (int i = 0; i < 4; ++i)
      out[i] = v[0] * m[i] + v[1] * m[4 + i] + v[2] * m[8 + i] + v[3] * m[12 + i];
    return out;
  };
  const auto seen = times(picture.view, {at[0], at[1], at[2], 1});
  const float away = -seen[2];
  if (std::abs(away) < 1e-6f)
    return false;
  const auto clip = times(picture.projection, seen);
  const float depth = clip[2] / away;
  if (!(depth >= 0 && depth <= 1))
    return false;
  const auto [x, y, width, height] = picture.viewport;
  const float right = (clip[0] / away + 1) * width * 0.5f + x;
  const float down = (1 - clip[1] / away) * height * 0.5f + y;
  const auto [across, tall] = picture.screen;
  return std::abs(right - across * 0.5f) > across * 0.8f ||
         std::abs(down - tall * 0.5f) > tall * 0.8f;
}

} // namespace neur
