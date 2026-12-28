#pragma once

#include <cstdint>

namespace neur::flight {

// Creature rows the adapter reports. Flight-unit fights (Goliaths, Engels,
// flyer waves) happen much farther from the player than fights on foot.
constexpr float world_creature_range = 80, flight_creature_range = 200;

// Player actions (+670) of a shooting section (handlers 4d8560, 4d8850, 4d8b70).
constexpr int32_t action_flying = 0x84, action_moving = 0x86, action_strike = 0x88,
                  action_strike_heavy = 0x8a, action_burst = 0x8b, action_firing = 0x8d;

// The raw player fields behind FlightState.
struct PlayerFields {
  uint32_t shooting_section{}; // +16a50
  uint32_t free_flight{};      // +15b60, where the human turns and flies as they like
  int32_t action{};            // +670
  uint32_t program_blocker{};  // +1784c
  uint32_t burst_lock{};       // +1752c, set by the story for a whole flight
  bool cooled_down{};          // the Pod program cooldown pair +16a30/+16a34
};

struct FlightState {
  bool shooting_section{};
  bool free_flight{};
  int32_t action{};
  bool burst_open{}; // the story lets the unit have its burst
  bool burst_ready{};
};

// The burst's own gates (4d8560): a shooting section, the program cooldown
// over and both locks clear.
constexpr FlightState state(const PlayerFields &p) {
  const bool section = p.shooting_section != 0;
  const bool open = section && p.burst_lock == 0;
  return {section, !section && p.free_flight != 0, p.action, open,
          open && p.program_blocker == 0 && p.cooled_down};
}

// The guns read the Pod's fire button in both kinds of flight (5285b0, 517370), whatever the
// human does. Held fire ends neither a strike nor an evade (4de1e0, 4de3a0).
constexpr bool has_guns(const FlightState &s) { return s.shooting_section || s.free_flight; }

// The game takes a burst press between the human's moves, and ignores one during a strike.
constexpr bool between_moves(int32_t action) {
  return action == action_flying || action == action_moving || action == action_firing;
}

// Whether a burst press would be taken now. An evade pressed during a strike stays buffered
// and goes before the burst when the strike ends, and the press runs out before the evade does.
constexpr bool takes_burst(int32_t action, uint32_t evade_buffer) {
  return between_moves(action) && evade_buffer == 0;
}

// Whether the human's next strike waits while a burst of hers does. The game takes a buffered
// strike before a burst, and one strike leads to the next with a single frame between them or
// none, so a human who strikes on would never let one through. The strike that runs ends as
// ever. An evade can last as long as the button is held, so nothing waits during one.
constexpr bool burst_before_strike(int32_t action) {
  return between_moves(action) || (action >= action_strike && action <= action_strike_heavy);
}

} // namespace neur::flight
