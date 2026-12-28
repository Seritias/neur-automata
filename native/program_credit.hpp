#pragma once

#include <array>
#include <cstdint>

namespace neur {

// The last hit that EmBase keeps of a machine, as the attack wrote it.
struct HitRecord {
  uint32_t type{};   // +280a4
  uint32_t flags{};  // +280d0
  uint32_t hitbox{}; // +28104, the owner of the hitbox
  uint32_t direct{}; // +28108, whom the game holds responsible
  constexpr bool shot() const { return flags & 0x400; } // a bullet or a beam
};

// Mirage and Missile are moves of the android, and their attacks have the types of its
// ordinary ones. The human has no control during them, so such a hit from that time is
// the program's. Records are read about ten times a second and carry no time: a hit
// that is new in a sample fell into the move when the sample before it was in the move.
class MoveWatch {
public:
  static constexpr uint64_t gap_ms = 500;

  // The android's action (+670) in this sample.
  constexpr void sample(uint32_t action, uint64_t now) {
    since = now - at <= gap_ms ? move : 0;
    move = action == 0xa7 ? 2 : action == 0xaa ? 22 : 0;
    at = now;
  }
  // The program whose move the sample before was in, or 0.
  constexpr uint32_t program() const { return since; }

private:
  uint32_t move{}, since{};
  uint64_t at{};
};

// A shot of the flight unit: its guns, or its missile burst.
constexpr bool flight_unit_shot(const HitRecord &hit) {
  return hit.type == 0x24 || hit.type == 0x27;
}

// The program whose attack this is, or 0. Each of these programs gives its attack a
// type that no weapon, move or shot of the android has, and names the player, as the
// sword does. Machines use some of the types too and name themselves. `move` is what
// MoveWatch gives. Volt leaves no record.
constexpr uint32_t program_of(const HitRecord &hit, uint32_t player, uint32_t move) {
  if (!player || hit.direct != player)
    return 0;
  switch (hit.type) {
  case 8: return move == 2 && !hit.shot() ? 2 : 0;      // Mirage
  case 0xe: return move == 22 && !hit.shot() ? 22 : 0;  // Missile
  case 0x28: return 1;  // Laser
  case 0x29: return 5;  // Spear
  case 0x2a: return 3;  // Hammer
  case 0x2b: return 4;  // Blade
  case 0x2e: return 15; // Bomb
  case 0x4b: return 8;  // Wave
  default: return 0;
  }
}

// When Neuro last launched each program. A program that the human launched before she
// connected is not in here. The Pods that join a charge fire the same program.
class ProgramLaunches {
public:
  static constexpr uint64_t credit_ms = 8000;

  constexpr void launched(uint32_t program, uint64_t now) {
    if (program < at.size())
      at[program] = now;
  }
  // A Pod runs it now. The Blade turns for longer than the time below.
  constexpr void running(uint32_t program, uint64_t now) {
    if (recent(program, now))
      at[program] = now;
  }
  constexpr bool recent(uint32_t program, uint64_t now) const {
    return program < at.size() && at[program] && now - at[program] < credit_ms;
  }

private:
  std::array<uint64_t, 32> at{}; // by program id
};

// What the adapter knows about the shot in a record.
struct Shot {
  bool neuro_bullet{};   // a bullet she fired, or any shot of the flight unit while its guns are hers
  bool pod_beam{};       // the hitbox is the beam of one of the player's Pods
  bool neuro_firing{};   // her gun fires now
  bool bullets_known{};  // her bullets are being tracked
};

// Who landed a killing blow. `program` is one of Neuro's, or 0. The game names the
// player for the beam too, so only its hitbox tells it from other hits. `partner` is
// the android at the player's side, or 0.
constexpr const char *killer(const HitRecord &hit, uint32_t player, uint32_t partner,
                             uint32_t program, const Shot &shot) {
  if (program)
    return "neuro";
  if (hit.shot() && shot.pod_beam)
    return shot.neuro_firing ? "neuro" : "human";
  if (partner && partner != player && hit.direct == partner)
    return "partner";
  if (!player || hit.direct != player)
    return "other";
  if (shot.neuro_bullet)
    return "neuro";
  if (!hit.shot())
    return "human";
  return shot.bullets_known ? "human" : "other";
}

} // namespace neur
