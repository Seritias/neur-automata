#pragma once

#include "game_mode.hpp"
#include "player_state.hpp"
#include <array>
#include <cstdint>
#include <string_view>

namespace neur {

// The game's item ids 0-3, by the size the bridge names.
inline constexpr std::array recovery_sizes{"small", "medium", "large", "full"};
constexpr int recovery_item(std::string_view size) {
  for (int id = 0; id < static_cast<int>(recovery_sizes.size()); ++id)
    if (size == recovery_sizes[id])
      return id;
  return -1;
}

// The items that restore HP: the four above and the one that also cures (item_recAll).
constexpr bool restores_hp(int item) { return (item >= 0 && item <= 3) || item == 0x5a; }

// What one input frame shows of whether an item can be used now.
struct ItemFacts {
  GameFlags flags;
  uint32_t sta2{};      // the flag word after STA
  bool conversation{};  // the dialogue panel is open
  bool controlling{};   // 9S remote-controls a machine
  uint32_t local{};     // +10b64, the player the human controls
  uint32_t action{};    // +670
  int32_t hp{}, shown_hp{}; // +858 +10668
  int32_t max_hp{};     // +85c plus the chips' bonus at +16948
};

// Whether the human could use an item now. The game closes its own menus in all of
// these, the pause menu in 839390 and the quick menu in 7f51b0. A script that has
// locked the human's buttons, as at the start of a fast travel, counts as well.
constexpr bool items_open(const ItemFacts &f) {
  // 0x40000 is the game's own test for items and 0x20 the HUD's test for talk.
  // 0x100000 and 0x2 are script events that leave the player in control.
  // STA2 0x2000000 is no test: a choice sets it to show the mouse pointer, and the
  // game clears it only while a mouse or keyboard is in use (86c310).
  constexpr uint32_t closed = flags::sta_soft_event | 0x140022u;
  constexpr uint32_t closed2 = 0x2u;
  return gameplay_flags(f.flags) && !control_locked(f.flags) && !flying(f.flags) &&
         !(f.flags.sta & closed) &&
         !(f.sta2 & closed2) && !f.conversation && !f.controlling && f.local &&
         // The explosion takes all HP but one, so an item would be lost.
         f.action != action::self_destruct && f.action != action::self_destruct_2;
}

// Why the item must not be used, or null. The game's item function checks none of
// this: on a dead android or one at full HP it spends the item for nothing, and
// without stock it heals for free. The stock is read with a game call after this.
constexpr const char *item_refusal(const ItemFacts &f, int item) {
  if (item < 0 || item >= static_cast<int>(recovery_sizes.size()))
    return "unknown_item";
  if (!items_open(f))
    return "not_in_play";
  if (f.hp <= 0 || f.shown_hp <= 0)
    return "dead";
  if (f.max_hp > 0 && f.hp >= f.max_hp)
    return "full_hp";
  return nullptr;
}

// Lets each numbered request through once. A connection has its own numbers, and
// nothing of an earlier connection is let through after a later one has begun.
struct OnceGate {
  uint64_t epoch{}, high_water{};
  constexpr bool take(uint64_t from, uint64_t nonce) {
    if (from < epoch)
      return false;
    if (from > epoch) {
      epoch = from;
      high_water = 0;
    }
    if (nonce <= high_water)
      return false;
    high_water = nonce;
    return true;
  }
};

} // namespace neur
