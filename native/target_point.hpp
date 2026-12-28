#pragma once

#include "addresses.hpp"
#include <array>
#include <cmath>
#include <cstdint>

namespace neur {

// The game's ExLockOn lookup (3fd850), or 0.
// Read-only so every existing aim hook can use it without calling engine code.
template <class Read>
uintptr_t find_lockon(uintptr_t image, const Addresses &build, uintptr_t entity, Read read) {
  uintptr_t container{}, table{}, component{}, vtable{};
  uint64_t count{};
  uint32_t type{};
  if (!entity || !read(image + build.lockon_type, type) ||
      !read(entity + 0x60, container) || !container ||
      !read(container + 0x6b8, table) || !table ||
      !read(container + 0x6c0, count) || count == 0 || count > 128)
    return 0;
  for (uint64_t i = 0; i < count; ++i) {
    uint32_t key{};
    if (!read(table + i * 16, key))
      return 0;
    if (key == type) {
      if (!read(table + i * 16 + 8, component))
        return 0;
      break;
    }
  }
  if (!component || !read(component, vtable) || vtable != image + build.lockon_vtable)
    return 0;
  return component;
}

// Whether the game refuses this one as a lock-on target. Its searches skip a component with
// 0 here (7e2c60), and the human's lock on it ends (507a90).
template <class Read>
bool lockon_refused(uintptr_t image, const Addresses &build, uintptr_t entity, Read read) {
  const auto component = find_lockon(image, build, entity, read);
  uint32_t allowed{};
  return component && read(component + 0x10, allowed) && allowed == 0;
}

// The game's point calculation (3fd8a0).
template <class Read>
bool read_lockon_point(uintptr_t image, const Addresses &build, uintptr_t entity,
                       std::array<float, 4> &output, Read read) {
  const auto component = find_lockon(image, build, entity, read);
  if (!component)
    return false;
  uint32_t cached{};
  std::array<float, 4> point{};
  if (!read(component + 0xc8, cached))
    return false;
  if (cached) {
    if (!read(component + 0xd0, point))
      return false;
  } else {
    uintptr_t link{}, model{}, matrix{};
    int32_t selector{};
    if (!read(component + 8, link) || !link || !read(link, model) || !model ||
        !read(component + 0x14, selector))
      return false;
    if (selector == -1) {
      matrix = model + 0x10;
    } else {
      uintptr_t lookup{}, nodes{};
      uint32_t node_count{};
      uint16_t index{};
      // The engine's 1925a0 maps the selector's three low nibbles to a node.
      // Its third level really compares against 0xfff, not 0xffff (1925e9).
      const auto id = static_cast<uint32_t>(selector);
      if (!read(model + 0x558, lookup) || !lookup ||
          !read(lookup + ((id >> 8) & 15) * 2, index) || index == 0xffff ||
          !read(lookup + (index + ((id >> 4) & 15)) * 2, index) || index == 0xffff ||
          !read(lookup + (index + (id & 15)) * 2, index) || index == 0xfff ||
          !read(model + 0x568, node_count) || index >= node_count ||
          !read(model + 0x560, nodes) || !nodes)
        return false;
      matrix = nodes + static_cast<uintptr_t>(index) * 0xb0;
    }
    std::array<float, 4> local{};
    std::array<float, 16> transform{};
    if (!read(component + 0x20, local) || !read(matrix, transform))
      return false;
    for (unsigned j = 0; j < 4; ++j) {
      point[j] = local[0] * transform[j] + local[1] * transform[4 + j] +
                 local[2] * transform[8 + j] + transform[12 + j];
    }
    if (!std::isfinite(point[3]) || std::abs(point[3]) < 0.000001f)
      return false;
    const float w = point[3];
    for (auto &value : point)
      value /= w;
  }
  for (float value : point)
    if (!std::isfinite(value))
      return false;
  if (std::abs(point[3] - 1.0f) > 0.001f)
    return false;
  output = point;
  return true;
}

} // namespace neur
