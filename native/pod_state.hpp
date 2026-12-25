#pragma once

#include "location.hpp"
#include "program_state.hpp"
#include "programs.hpp"
#include "protocol.hpp"
#include <array>
#include <cstdint>
#include <optional>
#include <vector>

namespace neur {

// Where one Pod of the player's is.
struct PodSlot {
  uint32_t index{}; // 0-2, as the active-Pod index +10820 counts them
  uint32_t handle{};
  uintptr_t at{};
  PodType type{PodType::none};
};

// What the snapshot says about one Pod. A field that could not be read, or that
// holds a value the game never gives it, is empty.
struct OwnedPod {
  PodSlot slot;
  std::optional<uint32_t> equipped; // program id, 0 for none
  std::optional<double> cooldown_left; // seconds
  std::optional<int> charge; // level of the program being charged, 0-2
};

inline std::optional<double> cooldown_left(float total, float left) {
  if (program::cooldown_ready(total, left))
    return 0.0;
  return std::isfinite(total) && total > 0 && left > 0 ? tenths(left, 600) : std::nullopt;
}

// The scene flag that says the player has found this Pod, or 0 for Pod A, which is
// there from the start. The game goes by the same flags when it switches Pods.
constexpr uint32_t found_flag(PodType type) {
  return type == PodType::laser      ? crc32("own_podB")
         : type == PodType::missiles ? crc32("own_podC")
                                     : 0;
}

// The player's Pods, whose handles are at +10810. `resolve` gives the Pod behind
// a handle, or 0, and `found` tells whether the player has found this kind. The game
// creates all three from the start, each with the player as owner (+0c80).
// Nothing when the handles cannot be read.
template <class Read, class Resolve, class Found>
std::optional<std::vector<PodSlot>> pod_slots(uintptr_t player, uint32_t player_handle, Read read,
                                              Resolve resolve, Found found) {
  std::array<uint32_t, 3> handles{};
  if (!player || !player_handle || !read(player + 0x10810, handles))
    return std::nullopt;
  std::vector<PodSlot> slots;
  for (uint32_t i = 0; i < handles.size(); ++i) {
    const uintptr_t at = handles[i] ? resolve(handles[i]) : 0;
    uint32_t owner{}, type{};
    if (at && read(at + 0xc80, owner) && owner == player_handle && read(at + 0x187c, type) &&
        pod_type(type) != PodType::none && found(pod_type(type)))
      slots.push_back({i, handles[i], at, pod_type(type)});
  }
  return slots;
}

// The same Pods with a cooldown pair {total, left} for each at +16a30, and the
// equipped programs from a table by Pod type.
template <class Read, class Resolve, class Found>
std::optional<std::vector<OwnedPod>> read_pods(uintptr_t player, uint32_t player_handle,
                                               uintptr_t equipped_programs, Read read,
                                               Resolve resolve, Found found) {
  const auto slots = pod_slots(player, player_handle, read, resolve, found);
  if (!slots)
    return std::nullopt;
  std::vector<OwnedPod> pods;
  for (const auto &slot : *slots) {
    OwnedPod pod;
    pod.slot = slot;
    uint32_t equipped{};
    if (read(equipped_programs + static_cast<uint32_t>(slot.type) * 4ull, equipped))
      pod.equipped = equipped;
    std::array<float, 2> cooldown{};
    if (read(player + 0x16a30 + slot.index * 8ull, cooldown))
      pod.cooldown_left = cooldown_left(cooldown[0], cooldown[1]);
    int32_t charge{};
    if (read(slot.at + 0x3b70, charge) && charge >= 0 && charge <= 2)
      pod.charge = charge;
    pods.push_back(pod);
  }
  return pods;
}

} // namespace neur
