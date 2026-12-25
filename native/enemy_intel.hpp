#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>

namespace neur {

// The boss bar's own name choice (8a7740 via 89fa60) for models whose catalog
// label is ambiguous; the variant is EmBase +590.
constexpr const char *boss_name(uint32_t model, uint32_t variant) {
  switch (model) {
  case 0x25100:
    return "Adam";
  case 0x28000:
    return variant == 1 ? "Boku-Shi" : "So-Shi";
  case 0x28800:
    return variant == 1 ? "Emil" : "Hegel";
  default:
    return nullptr;
  }
}

// EmBase damage application (665e60) zeroes or restores damage under a
// barrier (+5fa8), flag 0x40000000 in +598, or actions 0x89 and 0x58 (+670).
// The hit-stun invincibility timer (+5f28) flickers in ordinary fights and
// is left out on purpose.
constexpr bool shielded(uint32_t barrier, uint32_t behavior_flags, uint32_t action) {
  return barrier != 0 || (behavior_flags & 0x40000000u) || action == 0x89 || action == 0x58;
}

constexpr std::optional<int> level(int32_t raw) {
  if (raw < 1 || raw > 99)
    return std::nullopt;
  return raw;
}

// Inventory slots are {item id, ?, count}. The game's item count takes the
// first slot holding the id; ids 0-3 are Small, Medium, Large, Full Recovery.
struct ItemSlot {
  int32_t id, unknown, count;
};
static_assert(sizeof(ItemSlot) == 12);

// Recovery items by id; nothing when a count is one the game cannot hold.
inline std::optional<std::array<int, 4>> recovery_items(std::span<const ItemSlot> slots) {
  std::array<bool, 4> seen{};
  std::array<int, 4> counts{};
  for (const auto &slot : slots) {
    if (slot.id < 0 || slot.id > 3 || seen[slot.id])
      continue;
    if (slot.count < 0 || slot.count >= 1000)
      return std::nullopt;
    seen[slot.id] = true;
    counts[slot.id] = slot.count;
  }
  return counts;
}

// A machine's taunt: EmBase +2bd08 seconds left of 15, +2bd0c the factor on the
// damage it deals and takes (1.5, more with the Taunt Up chip). Both are 0
// while it is not taunted. Nothing when the values are not a taunt's.
struct Taunt {
  float left{}, multiplier{};
};
inline std::optional<Taunt> taunt(float left, float multiplier) {
  if (!std::isfinite(left) || !std::isfinite(multiplier) || left > 60)
    return std::nullopt;
  if (left <= 0)
    return Taunt{};
  if (multiplier < 1 || multiplier > 10)
    return std::nullopt;
  return Taunt{left, multiplier};
}

} // namespace neur
