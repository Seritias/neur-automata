#include "enemy_intel.hpp"

#include <cassert>
#include <string_view>
#include <vector>

using neur::ItemSlot;

int main() {
  assert(std::string_view(neur::boss_name(0x25100, 0)) == "Adam");
  assert(std::string_view(neur::boss_name(0x28000, 1)) == "Boku-Shi");
  assert(std::string_view(neur::boss_name(0x28000, 0)) == "So-Shi");
  assert(std::string_view(neur::boss_name(0x28800, 1)) == "Emil");
  assert(std::string_view(neur::boss_name(0x28800, 2)) == "Hegel");
  assert(std::string_view(neur::boss_name(0x24010, 0)) == "Unidentified machine");
  assert(neur::boss_name(0x24000, 0) == nullptr);
  assert(std::string_view(neur::variant_name(0x20030, 0)) == "Small Flyer");
  assert(std::string_view(neur::variant_name(0x20036, 3)) == "Medium Flyer");
  assert(neur::variant_name(0x20030, 4) == nullptr);
  assert(std::string_view(neur::variant_name(0x21061, 7)) == "22B");
  assert(neur::adam_or_eve(0x25100) && neur::adam_or_eve(0x25000));
  assert(!neur::adam_or_eve(0x28000));
  // Two of the three bodies in Adam's last fight get up again; not the third one, the body of
  // his first fight, or the one in the arena.
  assert(neur::stands_up_again(0x26000, 2) && neur::stands_up_again(0x26000, 3));
  assert(!neur::stands_up_again(0x26000, 4) && !neur::stands_up_again(0x26400, 17));
  assert(!neur::stands_up_again(0x25100, 0) && !neur::stands_up_again(0x28000, 2));

  // Both of two bosses, before the bar is up and without it; not while they only stand there.
  using neur::Aggression;
  assert(neur::boss_without_bar(0x25000, Aggression::aggressive, false));
  assert(neur::boss_without_bar(0x26300, Aggression::aggressive, false));
  assert(!neur::boss_without_bar(0x26300, Aggression::unknown, true));
  assert(!neur::boss_without_bar(0x20050, Aggression::aggressive, true));
  assert(neur::boss_without_bar(0x24010, Aggression::unknown, true));
  assert(!neur::boss_without_bar(0x24010, Aggression::unknown, false));

  assert(!neur::shielded(0, 0x800, 2));
  assert(neur::shielded(1, 0, 0));
  assert(neur::shielded(0, 0x40000800, 0));
  assert(neur::shielded(0, 0, 0x89));
  assert(neur::shielded(0, 0, 0x58));

  // A Medium Biped with its shield, after it broke, and one without; a Goliath's armour is none.
  assert(neur::carries_shield(0x20010, 1, 4762));
  assert(!neur::carries_shield(0x20010, 0, 0) && !neur::carries_shield(0x20010, 1, 0));
  assert(!neur::carries_shield(0x20040, 0, 5000));

  assert(neur::broken_segment(0x28801, 1, 11538) && !neur::broken_segment(0x28801, 2, 11538));
  assert(!neur::broken_segment(0x28800, 1, 103842));
  // One of the big Emil's nine heads, and the last one as a bomb.
  assert(!neur::emil_bomb(200000, 1800000) && neur::emil_bomb(10000, 1800000));
  // A tank, one of its parts, an arm of Eve, and a segment of Hegel.
  assert(neur::creature_of_its_own(true, 0x20111));
  assert(!neur::creature_of_its_own(false, 0x20116) && !neur::creature_of_its_own(false, 0x25301));
  assert(neur::creature_of_its_own(false, 0x28801));

  assert(neur::level(45) == 45);
  // Eve, then a machine, in the arena's last rank.
  assert(neur::shown_level(99, 0x25600, true) == 140);
  assert(neur::shown_level(90, 0x20112, true) == 130 && neur::shown_level(90, 0x20112, false) == 90);
  assert(!neur::level(0) && !neur::level(100) && !neur::level(-1));

  // Two Small Recovery stacks: the game counts only the first.
  std::vector<ItemSlot> slots{{-1, 0, 0}, {0, 0, 5}, {1, 0, 2}, {0, 0, 9}, {90, 0, 3}, {3, 0, 1}};
  using Counts = std::array<int, 4>;
  assert((*neur::recovery_items(slots) == Counts{5, 2, 0, 1}));
  assert((*neur::recovery_items({}) == Counts{}));
  // A count the game cannot hold: the slots are not what they should be.
  for (const int count : {-1, 1000, 5000}) {
    const ItemSlot broken[] = {{0, 0, 5}, {2, 0, count}};
    assert(!neur::recovery_items(broken));
  }

  // Live pass 1: 15 s at 1.5 when it starts, both 0 without a taunt.
  assert(neur::taunt(15.0f, 1.5f)->left == 15.0f && neur::taunt(0.2f, 1.5f)->multiplier == 1.5f);
  assert(neur::taunt(0, 0)->left == 0 && neur::taunt(-0.01f, 1.5f)->left == 0);
  assert(!neur::taunt(15.0f, 0) && !neur::taunt(15.0f, 1e9f) && !neur::taunt(1e6f, 1.5f));
  assert(!neur::taunt(NAN, 1.5f) && !neur::taunt(15.0f, INFINITY));
  return 0;
}
