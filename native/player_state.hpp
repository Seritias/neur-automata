#pragma once

#include <cstdint>

namespace neur {

// Player actions (Pl0000 +670) that the bridge is told about. berserk and
// petting come from reading the code and were never seen in the game.
namespace action {
inline constexpr uint32_t self_destruct = 0x37,   // the 2 s countdown, which can be cancelled
                          self_destruct_2 = 0x38, // the explosion, and about 10 s on the ground
                          berserk = 0x39,         // A2's second phase in place of the explosion
                          petting = 0xd1;
}

// The snapshot's name for the action, empty for every other action. The
// petting timer (+170ac) is no substitute: it also moves in ordinary play.
constexpr const char *player_action_name(uint32_t id) {
  switch (id) {
  case action::self_destruct: return "self_destruct";
  case action::self_destruct_2: return "self_destruct_final";
  case action::berserk: return "berserk";
  case action::petting: return "pat";
  default: return "";
  }
}

// The game's difficulty setting, or null for a value it does not have.
constexpr const char *difficulty_name(int32_t raw) {
  switch (raw) {
  case 0: return "easy";
  case 1: return "normal";
  case 2: return "hard";
  case 3: return "very_hard";
  default: return nullptr;
  }
}

} // namespace neur
