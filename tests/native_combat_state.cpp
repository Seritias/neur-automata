#include "combat_state.hpp"

#include <cassert>

using neur::Aggression;
using neur::Attacking;

int main() {
  // Observed live: a passive Small Stubby (flag 0x800, mode 0) and idle Medium
  // Bipeds (no flags, mode 0) all keep the player as their AI target.
  assert(neur::machine_aggression(0x800, 0) == Aggression::passive);
  assert(neur::machine_aggression(0, 0) == Aggression::unknown);
  assert(neur::machine_aggression(0, 2) == Aggression::aggressive);
  assert(neur::machine_aggression(0x80000, 2) == Aggression::passive);
  assert(neur::attacking_player(Aggression::passive, 0, true, true) == Attacking::no);
  assert(neur::attacking_player(Aggression::unknown, 0, true, true) == Attacking::no);
  // Engaged machines (mode 2 once they notice the player) are attacking.
  assert(neur::attacking_player(Aggression::aggressive, 2, true, true) == Attacking::yes);
  assert(neur::attacking_player(Aggression::unknown, 2, true, true) == Attacking::yes);
  assert(neur::attacking_player(Aggression::aggressive, 2, true, false) == Attacking::no);
  // Animals and unread machines: their AI target is unknown.
  assert(neur::attacking_player(Aggression::unknown, 0, false, false) == Attacking::unknown);

  // A hacked Small Stubby picks enemies to fight: its AI mode 2 reads as
  // aggressive, so the ally flag must win.
  assert(neur::friendly_machine(1, -1, 0, 0));
  assert(neur::friendly_machine(0, 3, 0, 0));
  assert(neur::friendly_machine(0, -1, 1, 0));
  assert(neur::friendly_machine(0, -1, 0, 1));
  assert(!neur::friendly_machine(0, -1, 0, 0));

  using neur::Animal;
  using neur::AnimalState;
  assert(neur::animal_class(".?AVBaa010@@") == Animal::moose);
  assert(neur::animal_class(".?AVBaa000@@") == Animal::boar);
  assert(neur::animal_class(".?AVBaAnimal@@") == Animal::none);
  assert(neur::animal_layout(Animal::moose).target == 0x2dd0);
  assert(neur::animal_layout(Animal::boar).counter == 0x2c68);
  auto moose = [](AnimalState s) { return neur::animal_combat(Animal::moose, s); };
  auto boar = [](AnimalState s) { return neur::animal_combat(Animal::boar, s); };
  // Observed live: a calm moose walks in 0xc and 4 with the player as its target.
  assert(moose({.action = 0xc, .targets_player = true}).aggression == Aggression::passive);
  assert(moose({.action = 4, .targets_player = true}).attacking == Attacking::no);
  // Live 2026-10-22: idle moose in 3 and 0x16 before Neuro's Pod engaged them.
  assert(moose({.action = 3}).aggression == Aggression::passive);
  assert(moose({.action = 0x16}).aggression == Aggression::passive);
  // Charging (7) or kicking (8) the player.
  assert(moose({.action = 7, .targets_player = true}).attacking == Attacking::yes);
  assert(moose({.action = 8, .targets_player = true}).aggression == Aggression::aggressive);
  // Charging the partner instead.
  assert(moose({.action = 7}).attacking == Attacking::no);
  assert(moose({.action = 7}).aggression == Aggression::aggressive);
  // Stand-off, a queued counter-charge after a hit, and hostile spawns.
  assert(moose({.action = 6}).aggression == Aggression::aggressive);
  assert(moose({.action = 0x11, .counter = 1}).aggression == Aggression::aggressive);
  assert(moose({.action = 0x11}).aggression == Aggression::unknown);
  assert(moose({.action = 0, .hostile = 1}).aggression == Aggression::aggressive);
  // Dying, ridden and fleeing animals are no threat.
  assert(moose({.action = 0x12, .hostile = 1}).aggression == Aggression::passive);
  assert(moose({.action = 0x18}).aggression == Aggression::passive);
  assert(moose({.action = 0, .rider = 1}).aggression == Aggression::passive);
  assert(moose({.action = 9}).aggression == Aggression::passive);
  // Unread states stay unknown rather than passive.
  assert(moose({.action = 0xf}).aggression == Aggression::unknown);
  // The boar charges in 5; its flinch is 0x12 and 0x13 is dying.
  assert(boar({.action = 5, .targets_player = true}).attacking == Attacking::yes);
  assert(boar({.action = 7}).aggression == Aggression::passive);
  assert(boar({.action = 0x12, .counter = 1}).aggression == Aggression::aggressive);
  assert(boar({.action = 0x13, .counter = 1}).aggression == Aggression::passive);
  assert(boar({.action = 6, .stopped = 1}).aggression == Aggression::passive);
  assert(boar({.action = 0x10}).aggression == Aggression::passive);
  return 0;
}
