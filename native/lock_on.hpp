#pragma once

#include <cstdint>
#include <optional>

// The lock-on on Hard. The player's lock-on update drops the lock when the
// difficulty is Hard or above: it calls the difficulty getter and compares the
// result with 2. Under the lease that 2 is 0x7f, which no difficulty reaches.
namespace neur::lock_on {

inline constexpr uint32_t level_offset = 13; // of the 2, from the call of the getter
inline constexpr uint8_t hard = 2, never = 0x7f;

// The byte to write, or nothing: when it is right already, and when it is
// neither of the two, because then something else has changed the code.
constexpr std::optional<uint8_t> change(bool lifted, uint8_t now) {
  const uint8_t wanted = lifted ? never : hard;
  if ((now != hard && now != never) || now == wanted)
    return std::nullopt;
  return wanted;
}

} // namespace neur::lock_on
