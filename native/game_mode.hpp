#pragma once

#include <cstdint>

namespace neur {

// Bits of the global flag words. The exe's own flag table at 0xf65590 names the
// words STA, STOP and GAME; flag index i is 0x80000000 >> (i & 31).
namespace flags {
constexpr uint32_t sta_pause = 0x80000000, sta_event = 0x40000000,
                   sta_soft_event = 0x20000000, sta_continue = 0x02000000,
                   sta_hacking_transition = 0x8000, sta_fast_travel = 0x80,
                   // Recomputed every frame from the player's vehicle attachments
                   // (+15b60 flight unit, +16a50 e.g. the prologue flight unit).
                   sta_shooting = 0x1000,
                   // Stops the flight unit's whole fire and burst state machine.
                   sta_shooting_lock = 0x2000,
                   sta_movie = 0x1;
constexpr uint32_t stop_player_key = 0x200000, stop2_hap_player_key = 0x20000000;
constexpr uint32_t game_stop_pod_gun = 0x100000, game_hacking = 0x4000;
} // namespace flags

enum class GameMode { world, menu, paused, cutscene, loading, hacking, controlling, flight, dead };

struct GameFlags {
  bool read{};
  uint32_t sta{}, stop{}, stop2{}, game{}, game_mode{}, scene_state{}, continue_state{};
  int32_t area{-1};
};

// How long ago the player's last input frame was. The game's thread notes that time and
// may do so after another thread has read the clock, so `last` can be the later one.
constexpr uint64_t input_age(uint64_t now, uint64_t last) { return now > last ? now - last : 0; }
constexpr bool input_recent(uint64_t now, uint64_t last) { return input_age(now, last) < 250; }

struct ModeInputs {
  GameFlags flags;
  bool player_valid{}, player_alive{}, conversation{}, input_recent{}, flight{};
  // 9S is remote-controlling a hacked machine (Pl0000 +12a68). The game runs neither the
  // Pod's gun (42ff30) nor its programs (528c70) meanwhile.
  bool controlling_machine{};
  // A text screen of the story, a talk of the Pods, or an ending's credits.
  bool text_screen{};
  // Ending E: the shooter in its credits, and the questions before and in it.
  bool ending_e{};
};

// The game's own gate in front of Pod fire (0x523afd..0x523b15): no scripted
// player-key lock and no "Pod gun prohibited" flag.
constexpr bool control_locked(const GameFlags &f) {
  return (f.stop & flags::stop_player_key) || (f.stop2 & flags::stop2_hap_player_key);
}
constexpr bool pod_gun_allowed(const GameFlags &f) {
  return f.read && !control_locked(f) && !(f.game & flags::game_stop_pod_gun);
}

// Everything classify() treats as non-gameplay that the flags alone reveal.
// Cheap enough for the per-frame input hook, between 100 ms snapshots.
constexpr bool gameplay_flags(const GameFlags &f) {
  constexpr uint32_t blocking = flags::sta_pause | flags::sta_event | flags::sta_movie |
                                flags::sta_continue | flags::sta_fast_travel |
                                flags::sta_hacking_transition;
  return f.read && f.scene_state == 1 && f.continue_state == 0 && !(f.sta & blocking) &&
         !(f.game_mode >= 2 && f.game_mode <= 7) && !(f.game & flags::game_hacking) &&
         !((f.sta & flags::sta_soft_event) && control_locked(f));
}
constexpr bool flying(const GameFlags &f) { return f.read && (f.sta & flags::sta_shooting); }
// The adapter may supply input only in gameplay the game itself would let fire:
// the Pod on foot, or the flight unit's guns in flight.
constexpr bool injection_allowed(const GameFlags &f) {
  return gameplay_flags(f) && pod_gun_allowed(f) &&
         !(flying(f) && (f.sta & flags::sta_shooting_lock));
}

constexpr const char *mode_name(GameMode mode) {
  switch (mode) {
  case GameMode::world: return "world";
  case GameMode::menu: return "menu";
  case GameMode::paused: return "paused";
  case GameMode::cutscene: return "cutscene";
  case GameMode::hacking: return "hacking";
  case GameMode::controlling: return "controlling";
  case GameMode::flight: return "flight";
  case GameMode::dead: return "dead";
  default: return "loading";
  }
}

// Precedence: loading > game over > pause > cutscene > hacking > remote control >
// flight > conversation > world. Without readable flags, fall back to the older
// player/input/conversation evidence alone.
constexpr GameMode classify(const ModeInputs &in) {
  const auto &f = in.flags;
  if (!in.player_valid)
    return GameMode::loading;
  if (f.read) {
    if (f.scene_state != 1 || (f.sta & flags::sta_fast_travel))
      return GameMode::loading;
    if ((f.sta & flags::sta_continue) || f.continue_state != 0)
      return GameMode::dead;
    if ((f.sta & flags::sta_pause) || (f.game_mode >= 2 && f.game_mode <= 7))
      return GameMode::paused;
    // Realtime "soft" events often leave the player in control; only treat
    // them as cutscenes while the player is locked out.
    if ((f.sta & (flags::sta_event | flags::sta_movie)) ||
        ((f.sta & flags::sta_soft_event) && control_locked(f)))
      return GameMode::cutscene;
    if ((f.game & flags::game_hacking) || (f.sta & flags::sta_hacking_transition))
      return GameMode::hacking;
  }
  if (in.ending_e)
    return GameMode::cutscene;
  if (in.controlling_machine)
    return GameMode::controlling;
  if (!in.player_alive)
    return GameMode::dead;
  if (in.flight || flying(f))
    return GameMode::flight;
  if (in.conversation)
    return GameMode::menu;
  if (in.input_recent)
    return GameMode::world;
  // The player stands still on the story's text screens too, and nobody paused.
  return in.text_screen ? GameMode::cutscene : GameMode::paused;
}

} // namespace neur
