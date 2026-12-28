#pragma once

#include "navigation.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <vector>

namespace neur {

// The Scanner runs for as long as its button is held, and stops when it is let go,
// with no cooldown (seen live). One request of Neuro's therefore holds the button
// for the whole search.
struct ScanHold {
  static constexpr uint64_t limit_ms = 20000;
  struct Facts {
    bool owned{};    // the lease holds and the Scanner's Pod is still the active one
    // No program, Pod switch, rejection or weapon change of the human's has taken its place.
    bool wanted{};
    bool gun{};      // the gun is on and has a target
  };
  uint64_t nonce{}, started{}; // nonce 0: no scan
  bool gun{};

  constexpr void start(uint64_t request, uint64_t now, bool gun_has_target) {
    *this = {request, now, gun_has_target};
  }
  // Whether the button stays down this frame. A gun that was shooting when the scan
  // began waits for it; one that gets a target during the scan ends it, because the
  // gun cannot fire while a program runs.
  constexpr bool step(uint64_t now, const Facts &f) {
    if (!nonce)
      return false;
    if (!f.owned || !f.wanted || (f.gun && !gun) || now - started >= limit_ms)
      *this = {};
    else
      gun = f.gun;
    return nonce != 0;
  }
};

struct HiddenItems {
  uint32_t count{};
  std::optional<std::array<float, 3>> nearest;
};
// The game's limit on how far the Scanner reaches, in metres (6f36d0).
inline constexpr float scanner_range = 5000;
// More nodes than this means the list changed under the reader.
inline constexpr int hidden_item_limit = 1024;

// What the Scanner searches: a linked list of entity handles, {u32 handle, previous
// at +8, next at +10}. `list` holds the first node and `list + 8` the end node. An
// item leaves it when it is taken; a node whose entity is gone is skipped, as the
// game does. `position_of(handle)` gives an entity's position while it is there.
// Nothing when the list cannot be read.
template <class Read, class PositionOf>
std::optional<HiddenItems> hidden_items(uintptr_t list, const std::array<float, 3> &from,
                                        Read read, PositionOf position_of) {
  uintptr_t node{}, end{};
  if (!read(list, node) || !read(list + 8, end) || !node || !end)
    return std::nullopt;
  HiddenItems found;
  float best = scanner_range;
  std::vector<uint32_t> seen;
  for (int nodes = 0; node != end; ++nodes) {
    uint32_t handle{};
    uintptr_t next{};
    if (nodes == hidden_item_limit || !read(node, handle) || !read(node + 0x10, next) || !next)
      return std::nullopt;
    node = next;
    if (std::find(seen.begin(), seen.end(), handle) != seen.end())
      continue;
    seen.push_back(handle);
    const std::optional<std::array<float, 3>> at = position_of(handle);
    if (!at)
      continue;
    const float distance =
        std::hypot((*at)[0] - from[0], (*at)[1] - from[1], (*at)[2] - from[2]);
    if (!(distance < scanner_range))
      continue;
    ++found.count;
    if (distance < best) {
      best = distance;
      found.nearest = at;
    }
  }
  return found;
}

// A spot as the snapshot describes the objective: from the player and the camera.
inline std::optional<GoalView> view_of(const std::array<float, 3> &spot,
                                       const std::array<float, 3> &player,
                                       std::optional<CameraAxes> camera) {
  MarkerRecord marker{};
  marker.x = spot[0], marker.y = spot[1], marker.z = spot[2], marker.visible = 1;
  return nearest_goal({&marker, 1}, false, player, camera);
}

} // namespace neur
