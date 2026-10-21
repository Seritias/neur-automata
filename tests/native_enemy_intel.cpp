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
  assert(neur::boss_name(0x21100, 0) == nullptr);

  assert(!neur::shielded(0, 0x800, 2));
  assert(neur::shielded(1, 0, 0));
  assert(neur::shielded(0, 0x40000800, 0));
  assert(neur::shielded(0, 0, 0x89));
  assert(neur::shielded(0, 0, 0x58));

  assert(neur::level(45) == 45);
  assert(!neur::level(0) && !neur::level(100) && !neur::level(-1));

  // Two Small Recovery stacks: the game counts only the first.
  std::vector<ItemSlot> slots{{-1, 0, 0}, {0, 0, 5}, {1, 0, 2}, {0, 0, 9}, {90, 0, 3}, {3, 0, 1}};
  assert(neur::recovery_items(slots) == 8);
  assert(neur::recovery_items({}) == 0);
  return 0;
}
