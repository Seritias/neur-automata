#pragma once

#include <algorithm>
#include <cstdint>
#include <string_view>

namespace neur {

// Some machines can have a second body, and the game shows one of the two at a time.
// The other one copies HP and position from it (574bd0, 574c70, 574d10, 574db0).
// Where a machine of this class keeps the handle of its other body, or 0.
constexpr uintptr_t other_body_field(std::string_view type) {
  if (type == ".?AVEm0040@@") // Medium Biped
    return 0x2c448;
  if (type == ".?AVEm0060@@" || type == ".?AVEm0061@@") // Medium Quadruped
    return 0x2c390;
  if (type == ".?AVEm0090@@") // Goliath Biped
    return 0x2c4c4;
  return 0;
}

struct Body {
  uint32_t handle{};
  bool shown{}; // bit 0 of +5c0
  bool gone{};  // its entity is switched off
};

// Whether `body` is the one of the two to leave out.
constexpr bool spare_body(const Body &body, const Body &other) {
  if (body.gone != other.gone)
    return body.gone;
  return body.shown == other.shown ? body.handle > other.handle : !body.shown;
}

// The handle that names the machine, whichever body is shown.
constexpr uint32_t machine_name(uint32_t body, uint32_t other) {
  return other ? std::min(body, other) : body;
}

} // namespace neur
