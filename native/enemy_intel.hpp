#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>

#include "combat_state.hpp"
#include "location.hpp"

namespace neur {

// The boss bar's own name choice (8a7740 via 89fa60) for models whose catalog
// label is ambiguous; the variant is EmBase +590.
constexpr const char *boss_name(uint32_t model, uint32_t variant) {
  switch (model) {
  case 0x24010: // Gruen before its boss bar comes up: until then the game never names it
    return "Unidentified machine";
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

// Creatures of one object id that the game's own list tells apart by the variant.
constexpr const char *variant_name(uint32_t object_id, uint32_t variant) {
  switch (object_id) {
  case 0x20030:
  case 0x20032:
  case 0x20033:
  case 0x20036:
    return variant == 0 ? "Small Flyer" : variant <= 3 ? "Medium Flyer" : nullptr;
  case 0x21061:
    return variant == 7 ? "22B" : variant == 8 ? "64B" : "8B";
  default:
    return nullptr;
  }
}

// The weapon on Gruen that sends out the EMP blasts. The Pod calls it the EMP generator. It is no
// EmBase: its level, a copy of its body's, is at +30c4 (450370), and it keeps no record of hits.
inline constexpr uint32_t emp_generator = 0x31700;
inline constexpr uint32_t emp_generator_level = 0x30c4;

// The scene flag under which the game hides who Adam and Eve are: it masks their names on
// the boss bar and in subtitles until they introduce themselves.
inline constexpr uint32_t adam_eve_hidden_flag = crc32("hidename_adam_eve");

// The models it hides (list in 8a87a0).
constexpr bool adam_or_eve(uint32_t model) {
  switch (model) {
  case 0x25000:
  case 0x25100:
  case 0x25200:
  case 0x25400:
  case 0x25401:
  case 0x25500:
  case 0x26000:
  case 0x26200:
  case 0x26300:
    return true;
  default:
    return false;
  }
}

// Whether a body at 0 HP lies down and stands up again with full HP, as Adam and Eve do between
// the parts of their fights (58c560 picks the action, 5c30b0 runs it). The other variants stay
// down until the story goes on (4, 6, 10), belong to a hack (12 to 14) or fall for good (17 to
// 19). Variant 0 is Adam's first fight, which the story ends as soon as he falls.
constexpr bool stands_up_again(uint32_t model, uint32_t variant) {
  switch (variant) {
  case 0: case 4: case 6: case 10: case 12: case 13: case 14: case 17: case 18: case 19:
    return false;
  default:
    return adam_or_eve(model);
  }
}

// Three models as big as a boss that never get the game's boss bar: the first one of
// Gruen, and the machine ball and snake.
constexpr bool barless_boss(uint32_t model) {
  return model == 0x24010 || model == 0x29000 || model == 0x29010;
}

// The bar comes up late in many fights, and only for one of two bosses. So a creature
// that fights counts as a boss without it if its model is one of those that get the bar
// (list in 8700d0). Goliath Tanks (20110) and Engels (21100, 21101) are left to the bar:
// they and their arms also stand in ordinary fights. The AI of the barless ones may never
// say that it fights, so there the first damage tells.
constexpr bool boss_without_bar(uint32_t model, Aggression aggression, bool damaged) {
  if (barless_boss(model))
    return aggression == Aggression::aggressive || (aggression == Aggression::unknown && damaged);
  if (aggression != Aggression::aggressive)
    return false;
  switch (model) {
  case 0x20111: case 0x20112: case 0x20120:
  case 0x21000: case 0x21010: case 0x21030: case 0x21040: case 0x21074:
  case 0x22100: case 0x23000: case 0x23010: case 0x24000:
  case 0x25000: case 0x25100: case 0x25200: case 0x25400: case 0x25401: case 0x25500:
  case 0x25600: case 0x2560d: case 0x26000: case 0x26200: case 0x26300: case 0x26400:
  case 0x28000: case 0x28002: case 0x28010: case 0x28020: case 0x28030: case 0x28800:
    return true;
  default:
    return false;
  }
}

// EmBase damage application (665e60) zeroes or restores damage under a
// barrier (+5fa8), flag 0x40000000 in +598, or actions 0x89 and 0x58 (+670).
// The hit-stun invincibility timer (+5f28) flickers in ordinary fights and
// is left out on purpose.
constexpr bool shielded(uint32_t barrier, uint32_t behavior_flags, uint32_t action) {
  return barrier != 0 || (behavior_flags & 0x40000000u) || action == 0x89 || action == 0x58;
}

// Whether something with an enemy's class name is a creature of its own. The parts of a body (a
// tank's, Eve's arms) are not built on the enemy base class, and the game's search for what the
// android attacks (7ec810) skips them, except for these: the segments of Hegel and the heads of
// the Emil fight, and Grün's guns and core.
constexpr bool creature_of_its_own(bool em_base, uint32_t object_id) {
  return em_base || object_id == 0x28801 || object_id == 0x28802 || object_id == 0x31600 ||
         object_id == 0x31601 || object_id == emp_generator;
}
// The segments and heads hold the HP of their boss between them. The game keeps a broken one at
// 1 HP (66d1f0), where nobody can lock on to it, until the boss falls.
constexpr bool broken_segment(uint32_t object_id, int32_t hp, int32_t max_hp) {
  return (object_id == 0x28801 || object_id == 0x28802) && hp <= 1 && max_hp > 1;
}
// In the last phase (63bac0) the game empties all heads of the big Emil but one and leaves his own
// HP as they are. The last head becomes a bomb with a twentieth of a head's maximum HP (5c6de0). He
// is beaten with it, and the scene takes him away. Until then the fight can be lost, also when all
// heads broke before and he stands at 1 HP.
inline constexpr uint32_t emil_heads = 0x2c390; // the handles of the nine
constexpr bool emil_bomb(int32_t max_hp, int32_t body_max_hp) {
  return max_hp > 0 && max_hp < body_max_hp / 100;
}
// In a part: the handle of the body that it hangs on (5f8730).
inline constexpr uint32_t part_of = 0xc50;

// Two species may hold a shield of their own (59f150), which stops every shot that lands on it.
// The flag at +2775c is cleared when the shield breaks or is knocked off (58c080), and its own HP
// at +28038 also counts the armour of other species, so the model (+2819c) has to match.
constexpr bool carries_shield(uint32_t species, uint32_t carried, int32_t shield_hp) {
  return (species == 0x20000 || species == 0x20010) && carried == 1 && shield_hp > 0;
}

constexpr std::optional<int> level(int32_t raw) {
  if (raw < 1 || raw > 99)
    return std::nullopt;
  return raw;
}

// In the last rank of the Gambler's Colosseum the plate over an enemy shows 40 levels more
// than its stats have, and one more for Adam and Eve (97ac20).
inline constexpr uint32_t raised_levels_flag = crc32("q091_trial/EX");
constexpr int shown_level(int level, uint32_t model, bool raised) {
  if (!raised)
    return level;
  return level + (model == 0x25600 || model == 0x26400 ? 41 : 40);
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
