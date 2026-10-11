#pragma once

#include <array>
#include <cstdint>

namespace niero {

struct PodInputSources {
  bool primary{};
  bool program{};
};

// Outer source-enable branches in current-build ProcessButtons (524040).
// These are permissions to supply a button, not button states or mode labels.
template <class Read>
PodInputSources read_pod_input_sources(uintptr_t controller, Read read) {
  std::array<uint32_t, 3> sources{};
  if (!controller || !read(controller + 0x720, sources))
    return {};
  return {sources[0] != 0 || sources[1] != 0 || sources[2] != 0,
          sources[0] != 0 || sources[2] != 0};
}

} // namespace niero
