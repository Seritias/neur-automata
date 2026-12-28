#pragma once

#include <array>
#include <cstdint>

namespace neur {

struct PodInputSources {
  bool primary{};
  bool program{};
};

// Set while the android works a cannon that stands there (action 0xae). The player update
// (42ff30) then leaves out the Pod's fire routine, and the fire button shoots the cannon.
inline constexpr uintptr_t fixed_gun = 0x16998;

// Outer source-enable branches in current-build ProcessButtons (524040).
// These are permissions to supply a button, not button states or mode labels.
template <class Read>
PodInputSources read_pod_input_sources(uintptr_t player, Read read) {
  std::array<uint32_t, 3> sources{};
  uint32_t at_fixed_gun{};
  if (!player || !read(player + 0xca0 + 0x720, sources) ||
      !read(player + fixed_gun, at_fixed_gun) || at_fixed_gun)
    return {};
  return {sources[0] != 0 || sources[1] != 0 || sources[2] != 0,
          sources[0] != 0 || sources[2] != 0};
}

} // namespace neur
