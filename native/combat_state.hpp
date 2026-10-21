#pragma once

#include <cstdint>
#include <string_view>

namespace neur {

enum class Aggression : int8_t {
  unknown = -1,
  passive = 0,
  aggressive = 1,
};

// EmBase fields only. The caller must verify the live class and executable build.
constexpr Aggression machine_aggression(uint32_t flags, uint32_t mode) {
  if (flags & 0x80000u)
    return Aggression::passive;
  if (mode == 0 && (flags & 0x800u))
    return Aggression::passive;
  if (mode == 2 && !(flags & 0xe00u))
    return Aggression::aggressive;
  return Aggression::unknown;
}

// Machines fighting for the player: allies (9S's ally hack, allied layout
// spawns and Em1080 all set +28228 in 6077a0; hacked allies also hold a list
// index at +2ad18, -1 otherwise) and the machine 9S is remote-controlling
// (+28254, or +2ad04 while control ends). The game's own lock-on (7e2c60)
// refuses all of them; Pod shots would still hurt them.
constexpr bool friendly_machine(uint32_t ally, int32_t ally_index, uint32_t controlled,
                                uint32_t returning) {
  return ally != 0 || ally_index >= 0 || controlled != 0 || returning != 0;
}

enum class Attacking : int8_t { unknown = -1, no = 0, yes = 1 };

// A machine's AI target defaults to the player even while it idles (mode 0)
// or is passive, so the target means an attack only once the AI is engaged.
constexpr Attacking attacking_player(Aggression aggression, uint32_t mode,
                                     bool target_known, bool targets_player) {
  if (aggression == Aggression::passive)
    return Attacking::no;
  if (!target_known)
    return Attacking::unknown;
  return mode != 0 && targets_player ? Attacking::yes : Attacking::no;
}

// Wildlife derives from BaAnimal, not EmBase, and has its own action state
// machine at +670. Field offsets differ per class, so the caller picks the
// layout by exact RTTI class.
enum class Animal : int8_t { none, moose, boar };

constexpr Animal animal_class(std::string_view rtti) {
  if (rtti == ".?AVBaa010@@")
    return Animal::moose;
  if (rtti == ".?AVBaa000@@")
    return Animal::boar;
  return Animal::none;
}

struct AnimalLayout {
  uint32_t target, counter;
};

// The target handle defaults to the player (or the partner when closer) even
// while the animal is calm; it means an attack only during an attack action.
constexpr AnimalLayout animal_layout(Animal animal) {
  return animal == Animal::moose ? AnimalLayout{0x2dd0, 0x2c6c} : AnimalLayout{0x2e20, 0x2c68};
}

struct AnimalState {
  uint32_t action{};     // +670
  int32_t hostile{};     // +2bec: spawned hostile (spawn types 2 and 3)
  int32_t rider{};       // +2be0
  int32_t counter{};     // layout.counter: a counter-charge is queued after a hit
  int32_t stopped{};     // boar +2d50: stopAttack, ignores hits
  bool targets_player{}; // layout.target is the local player's handle
};

struct AnimalCombat {
  Aggression aggression;
  Attacking attacking;
};

constexpr AnimalCombat animal_combat(Animal animal, const AnimalState &s) {
  constexpr AnimalCombat calm{Aggression::passive, Attacking::no};
  constexpr AnimalCombat squaring_up{Aggression::aggressive, Attacking::no};
  const bool moose = animal == Animal::moose;
  const uint32_t flinch = moose ? 0x11 : 0x12, dying = moose ? 0x12 : 0x13, standoff = 6;
  const auto a = s.action;
  if ((a >= dying && a <= 0x15) || a >= 0x17 || s.rider)
    return calm;
  if (!moose && (s.stopped || a == 0x10))
    return calm;
  if (moose ? a == 7 || a == 8 : a == 5)
    return {Aggression::aggressive, s.targets_player ? Attacking::yes : Attacking::no};
  if (a == standoff || (a == flinch && s.counter) || s.hostile)
    return squaring_up;
  // Wandering, walking away after a hit, or fleeing. The moose also idles in
  // 3 and 0x16 (seen live before any hit).
  const bool settled = moose ? a == 0 || a == 3 || a == 4 || a == 9 || a == 0xc || a == 0x16
                             : a == 0 || a == 7 || a == 10;
  return settled ? calm : AnimalCombat{Aggression::unknown, Attacking::unknown};
}

} // namespace neur
