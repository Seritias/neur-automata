#pragma once

#include "pod_lease.hpp"
#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>

namespace neur {

// How the partner android fights: the game's setting "Partner NPC Combat Style",
// one int that the save slot holds next to the difficulty. The names are the
// settings menu's own (CORE_AI_01 to CORE_AI_06), in the order of the values.
inline constexpr std::array partner_stances{"Balanced",   "Close-range", "Long-range",
                                            "Aggressive", "Cautious",    "Passive"};

// The menu's name for a value, or null for one the game does not have.
constexpr const char *partner_stance_name(int32_t raw) {
  return raw >= 0 && static_cast<size_t>(raw) < partner_stances.size() ? partner_stances[raw]
                                                                       : nullptr;
}
constexpr std::optional<int32_t> partner_stance_named(std::string_view name) {
  for (size_t i = 0; i < partner_stances.size(); ++i)
    if (name == partner_stances[i])
      return static_cast<int32_t>(i);
  return std::nullopt;
}

// What a caller of the setting's getter is told. The partner's own AI gets Neuro's
// stance while her lease holds in ordinary play. Every other caller gets the setting:
// the settings menu, and the AI of machines and androids that fight on the player's
// side. The setting itself is never written, so what the game saves is the human's.
constexpr int32_t partner_stance(const Order &order, uint64_t now, bool in_play,
                                 bool from_partner, int32_t setting) {
  return order.partner_stance && order.leased(now) && in_play && from_partner
             ? *order.partner_stance
             : setting;
}

} // namespace neur
