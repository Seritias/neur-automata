#pragma once

#include <cstdint>

namespace neur::flight {

// Creature rows the adapter reports. Flight-unit fights (Goliaths, Engels,
// flyer waves) happen much farther from the player than fights on foot.
constexpr float world_creature_range = 80, flight_creature_range = 200;

// Player actions (+670) of a shooting section (handlers 4d8560, 4d8850, 4d8b70).
constexpr int32_t action_flying = 0x84, action_moving = 0x86, action_burst = 0x8b,
                  action_firing = 0x8d;

// The raw player fields behind FlightState.
struct PlayerFields {
  uint32_t shooting_section{}; // +16a50
  uint32_t free_flight{};      // +15b60, where the human turns and flies as they like
  int32_t action{};            // +670
  int32_t form{};              // +16a70
  uint32_t program_blocker{};  // +1784c
  uint32_t burst_lock{};       // +1752c, set by the story for a whole flight
  bool cooled_down{};          // the Pod program cooldown pair +16a30/+16a34
};

struct FlightState {
  bool shooting_section{};
  bool free_flight{};
  int32_t action{};
  int32_t form{};
  bool burst_open{}; // the story lets the unit have its burst
  bool burst_ready{};
};

// The burst's own gates (4d8560): a shooting section, the program cooldown
// over and both locks clear.
constexpr FlightState state(const PlayerFields &p) {
  const bool section = p.shooting_section != 0;
  const bool open = section && p.burst_lock == 0;
  return {section, !section && p.free_flight != 0, p.action, p.form, open,
          open && p.program_blocker == 0 && p.cooled_down};
}

// The guns read the Pod's fire button in both kinds of flight (5285b0, 517370).
constexpr bool has_guns(const FlightState &s) { return s.shooting_section || s.free_flight; }

// Neuro's input waits while the human melees or evades: the game turns held
// fire (form 0) or a burst press into a new action, cancelling the human's.
constexpr bool between_moves(int32_t action) {
  return action == action_flying || action == action_moving || action == action_firing;
}

// Form 1 and free flight fire without changing the action, so only form 0 needs the wait.
constexpr bool fire_allowed(const FlightState &s) {
  return s.free_flight || (s.shooting_section && (s.form != 0 || between_moves(s.action)));
}

} // namespace neur::flight
