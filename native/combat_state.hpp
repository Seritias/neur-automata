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

enum class Attacking : int8_t { unknown = -1, no = 0, yes = 1 };

// A machine's AI target defaults to the player even while it idles (mode 0)
// or is passive, so the target means an attack only once the AI is engaged.
constexpr Attacking attacking_player(Aggression aggression, uint32_t mode,
                                     bool target_known, bool targets_player) {
  if (aggression == Aggression::passive)
    return Attacking::no;
  if (!target_known)
    return Attacking::unknown;
  return mode != 0 && targets_player ? Attacking::yes : Attacking::no;
}

} // namespace niero
