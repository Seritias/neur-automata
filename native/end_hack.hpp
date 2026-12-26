#pragma once

#include <cstdint>

// When a developer's DLL may end 9S's hacking minigame. Only the DLL of
// `build_native.py --move` does it; end_hack_hooks.hpp is its half that touches the
// game, and scripts/end_hack.py asks for it.
namespace neur::end_hack {

struct Minigame {
  uint32_t flags{};
  int32_t phase{}, story{};
  uint32_t action{}; // the player's
};
constexpr uint32_t started_by_player = 0x40000000, running = 0x08000000;
constexpr int32_t playing = 0, ending = 5; // phases; the first is also the one at rest
constexpr uint32_t ship = 0x42;            // the player's action while they steer the ship

// Why it cannot be ended now, or null.
constexpr const char *refusal(const Minigame &game) {
  if (!(game.flags & running))
    return "no hacking minigame is running";
  if (!(game.flags & started_by_player) || game.story != -1)
    return "this hack belongs to the story";
  if (game.phase != playing || game.action != ship)
    return "the minigame is starting or ending";
  return nullptr;
}

} // namespace neur::end_hack
