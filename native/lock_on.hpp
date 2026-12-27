#pragma once

#include <cstdint>
#include <optional>

// The lock-on on Hard. The player's lock-on update drops the lock when the
// difficulty is Hard or above: it calls the difficulty getter and compares the
// result with 2. Under the lease that 2 is 0x7f, which no difficulty reaches.
// A hit on the ship of a hack compares with 3 the same way: Very Hard takes all its lives.
namespace neur::lock_on {

inline constexpr uint32_t level_offset = 13; // of the 2, from the call of the getter
inline constexpr uint32_t hit_level_offset = 7; // of the 3, from that call
inline constexpr uint8_t hard = 2, very_hard = 3, never = 0x7f;

// Whether the test has to change: only under a lease, and only on a difficulty that
// drops the lock. A difficulty that could not be read, or is none, leaves it alone.
constexpr bool lift(bool leased, std::optional<int32_t> difficulty) {
  return leased && difficulty && *difficulty >= hard && *difficulty <= 3;
}

// The byte to write for a test against `level`, or nothing: when it is right already, and
// when it is neither of the two, because then something else has changed the code.
constexpr std::optional<uint8_t> change(bool lifted, uint8_t now, uint8_t level = hard) {
  const uint8_t wanted = lifted ? never : level;
  if ((now != level && now != never) || now == wanted)
    return std::nullopt;
  return wanted;
}

} // namespace neur::lock_on
