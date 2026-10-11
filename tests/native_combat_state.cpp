#include "combat_state.hpp"

#include <cassert>

using niero::Aggression;
using niero::Attacking;

int main() {
  // Observed live: a passive Small Stubby (flag 0x800, mode 0) and idle Medium
  // Bipeds (no flags, mode 0) all keep the player as their AI target.
  assert(niero::machine_aggression(0x800, 0) == Aggression::passive);
  assert(niero::machine_aggression(0, 0) == Aggression::unknown);
  assert(niero::machine_aggression(0, 2) == Aggression::aggressive);
  assert(niero::machine_aggression(0x80000, 2) == Aggression::passive);
  assert(niero::attacking_player(Aggression::passive, 0, true, true) == Attacking::no);
  assert(niero::attacking_player(Aggression::unknown, 0, true, true) == Attacking::no);
  // Engaged machines (mode 2 once they notice the player) are attacking.
  assert(niero::attacking_player(Aggression::aggressive, 2, true, true) == Attacking::yes);
  assert(niero::attacking_player(Aggression::unknown, 2, true, true) == Attacking::yes);
  assert(niero::attacking_player(Aggression::aggressive, 2, true, false) == Attacking::no);
  // Animals and unread machines: their AI target is unknown.
  assert(niero::attacking_player(Aggression::unknown, 0, false, false) == Attacking::unknown);
  return 0;
}
