#pragma once

#include <cstdint>

namespace niero {

enum class Aggression : int8_t {
  unknown = -1,
  passive = 0,
  aggressive = 1,
};

// EmBase fields only. The caller must verify the live class and executable build.
constexpr Aggression machine_aggression(uint32_t flags, uint32_t mode) {
  if (flags & 0x80000u)
    return Aggression::passive;
  if (mode == 0 && (flags & 0x800u))
    return Aggression::passive;
  if (mode == 2 && !(flags & 0xe00u))
    return Aggression::aggressive;
  return Aggression::unknown;
}

} // namespace niero
