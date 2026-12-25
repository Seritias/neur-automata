#pragma once

#include "program_state.hpp"
#include "programs.hpp"
#include "protocol.hpp"
#include <array>
#include <cstdint>
#include <optional>
#include <vector>

namespace neur {

// One Pod the player owns. A field that could not be read, or that holds a
// value the game never gives it, is empty.
struct OwnedPod {
  PodType type{PodType::none};
  std::optional<uint32_t> equipped; // program id, 0 for none
  std::optional<double> cooldown_left; // seconds
  std::optional<int> charge; // level of the program being charged, 0-2
};

inline std::optional<double> cooldown_left(float total, float left) {
  if (program::cooldown_ready(total, left))
    return 0.0;
  return std::isfinite(total) && total > 0 && left > 0 ? tenths(left, 600) : std::nullopt;
}

// The player's Pods. The three handles are at +10810, a cooldown pair {total,
// left} for each at +16a30, and the equipped programs in a table by Pod type.
// `resolve` gives the Pod behind a handle, or 0. A Pod counts as owned when its
// handle resolves and it names the player as owner (+0c80). Nothing when the
// handles cannot be read.
template <class Read, class Resolve>
std::optional<std::vector<OwnedPod>> read_pods(uintptr_t player, uint32_t player_handle,
                                               uintptr_t equipped_programs, Read read,
                                               Resolve resolve) {
  std::array<uint32_t, 3> handles{};
  if (!player || !player_handle || !read(player + 0x10810, handles))
    return std::nullopt;
  std::vector<OwnedPod> pods;
  for (size_t i = 0; i < handles.size(); ++i) {
    const uintptr_t at = handles[i] ? resolve(handles[i]) : 0;
    uint32_t owner{}, type{};
    if (!at || !read(at + 0xc80, owner) || owner != player_handle || !read(at + 0x187c, type) ||
        pod_type(type) == PodType::none)
      continue;
    OwnedPod pod;
    pod.type = pod_type(type);
    uint32_t equipped{};
    if (read(equipped_programs + type * 4ull, equipped))
      pod.equipped = equipped;
    std::array<float, 2> cooldown{};
    if (read(player + 0x16a30 + i * 8, cooldown))
      pod.cooldown_left = cooldown_left(cooldown[0], cooldown[1]);
    int32_t charge{};
    if (read(at + 0x3b70, charge) && charge >= 0 && charge <= 2)
      pod.charge = charge;
    pods.push_back(pod);
  }
  return pods;
}

} // namespace neur
