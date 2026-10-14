#pragma once

#include <cstddef>
#include <span>

namespace niero {

// Largest JSON line either side of the bridge socket accepts, newline included
// (the bridge reads with asyncio's limit=65536).
inline constexpr size_t frame_limit = 65536;

// How many of the newest rows fit a JSON array of at most `budget` bytes.
// `sizes` lists encoded row sizes oldest first; rows after the first cost one
// extra byte for the comma. Dropping oldest rows keeps the lines the bridge
// has had the fewest frames to see.
constexpr size_t newest_within(std::span<const size_t> sizes, size_t budget) {
  size_t kept = 0, used = 0;
  for (auto it = sizes.rbegin(); it != sizes.rend(); ++it) {
    const size_t cost = *it + (kept ? 1 : 0);
    if (cost > budget - used)
      break;
    used += cost;
    ++kept;
  }
  return kept;
}

} // namespace niero
