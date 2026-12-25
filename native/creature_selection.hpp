#pragma once

#include "combat_state.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <numeric>
#include <span>
#include <vector>

namespace neur {

// Only x, y and z of a stored position mean anything. The game leaves whatever was
// there in the fourth number, so w can be NaN on a live machine (seen on Flyers).
inline bool usable_position(std::array<float, 4> &position) {
  position[3] = 1.0f;
  return std::all_of(position.begin(), position.end(),
                     [](float v) { return std::isfinite(v) && std::abs(v) < 1000000; });
}

struct CreatureCandidate {
  uint32_t handle;
  int32_t health;
  float distance;
  Aggression aggression;
  bool attacking_player;
};

// Candidates have already passed the alive, distance, and unique-handle checks.
// Pins reserve Neuro focus, human lock and each standing-order winner.
inline std::vector<size_t> select_creatures(std::span<const CreatureCandidate> candidates,
                                            uint32_t focus, size_t limit = 128,
                                            uint32_t human_lock = 0) {
  const size_t absent = candidates.size();
  size_t focused = absent, human = absent, nearest = absent, weakest = absent;
  size_t protect = absent, passive = absent, unknown = absent;
  auto closer = [&](size_t a, size_t b) {
    return b == absent || candidates[a].distance < candidates[b].distance ||
           (candidates[a].distance == candidates[b].distance &&
            candidates[a].handle < candidates[b].handle);
  };
  for (size_t i = 0; i < candidates.size(); ++i) {
    const auto &candidate = candidates[i];
    if (focus && candidate.handle == focus) focused = i;
    if (human_lock && candidate.handle == human_lock) human = i;
    if (candidate.aggression == Aggression::aggressive) {
      if (closer(i, nearest)) nearest = i;
      if (weakest == absent || candidate.health < candidates[weakest].health ||
          (candidate.health == candidates[weakest].health && closer(i, weakest)))
        weakest = i;
      if (candidate.attacking_player && closer(i, protect)) protect = i;
    } else if (candidate.aggression == Aggression::passive) {
      if (closer(i, passive)) passive = i;
    } else if (closer(i, unknown)) {
      unknown = i;
    }
  }

  std::vector<int> priority(candidates.size(), 7);
  const size_t pins[] = {focused, human, nearest, weakest, protect, passive, unknown};
  for (int rank = 0; rank < 7; ++rank)
    if (pins[rank] != absent)
      priority[pins[rank]] = std::min(priority[pins[rank]], rank);

  std::vector<size_t> result(candidates.size());
  std::iota(result.begin(), result.end(), size_t{0});
  std::sort(result.begin(), result.end(), [&](size_t a, size_t b) {
    if (priority[a] != priority[b]) return priority[a] < priority[b];
    const bool aa = candidates[a].aggression == Aggression::aggressive;
    const bool ba = candidates[b].aggression == Aggression::aggressive;
    if (aa != ba) return aa;
    if (candidates[a].distance != candidates[b].distance)
      return candidates[a].distance < candidates[b].distance;
    return candidates[a].handle < candidates[b].handle;
  });
  result.resize(std::min(limit, result.size()));
  return result;
}

} // namespace neur
