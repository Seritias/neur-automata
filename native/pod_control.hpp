#pragma once

#include "programs.hpp"

#include <algorithm>
#include <array>
#include <cstdint>

namespace neur {

// How Neuro's Pod switches, charged programs and gun trigger become button
// presses. Nothing here touches the game, so all of it is tested without it.
// Function addresses in comments are build 7020666's, as elsewhere in native/.

// Player actions whose handler can launch a latched program (473620's callers), so the
// ones to press in. Most handlers do it only in the part of the action that a new one may
// cancel: PodPress waits for the rest.
constexpr bool launch_action(uint32_t a) {
  return a <= 0x08 || a == 0x0b || a == 0x0d || a == 0x0e || a == 0x10 ||
         (a >= 0x12 && a <= 0x15) || (a >= 0x1b && a <= 0x1f) || (a >= 0x21 && a <= 0x23) ||
         a == 0x26 || a == 0x27 || (a >= 0x2a && a <= 0x31) || a == 0x33 || a == 0x34 ||
         a == 0x39 || a == 0x3a || a == 0x3e || a == 0xa6 || a == 0xa9 || a == 0xaa ||
         a == 0xae || a == 0xaf;
}

// What keeps the game from taking any press of the program button, on whatever Pod: the
// player's update passes the button by (528c70), or the press is dropped (529080).
struct ProgramLock {
  uint32_t action{};      // +670
  uint32_t riding{};      // +12aec, on an animal
  bool beside_person{};   // the game's own test, person_near
  uint32_t game{};        // the game's GAME flags
  uint32_t limits{};      // +16d18
  float off_for{};        // +16600, a timer that keeps programs off
  uint32_t scripted{};    // +12aa4 or +165fc or +17678
};
// The snapshot's name for it, or null while the game takes one.
constexpr const char *program_lock(const ProgramLock &f) {
  if (f.riding)
    return "riding";
  if (f.action == 0x41)
    return "fishing";
  // GAME 4 silences the gun as well, and person_near answers yes to it. A script sets 80 or
  // 80000: with the second one the press is dropped with a sound of refusal.
  constexpr uint32_t no_programs = 0x80084;
  if ((f.game & no_programs) || (f.limits & 0x20) || f.off_for > 0 || f.scripted ||
      f.action == 0x46)
    return "other";
  return f.beside_person ? "person" : nullptr;
}

// The android's gesture as a program launches. It lasts 5.7 s while the player stands
// still, and the game takes no press of the program button in it.
inline constexpr uint32_t launch_gesture = 0xa6;

// The android's action while a story scene lets the human steer the Pod. The gun is the
// only thing the human has there.
inline constexpr uint32_t steering_the_pod = 0xc5;

// How long a program waits for its press: 5 s from the last moment that a Pod switch
// or the gesture of the program before it stood in the way.
struct PressWait {
  static constexpr uint64_t limit_ms = 5000, longest_ms = 10000;
  uint64_t started{}, until{};

  constexpr void start(uint64_t now) { *this = {now, now + limit_ms}; }
  constexpr void extend(uint64_t now) { until = std::min(now + limit_ms, started + longest_ms); }
  constexpr bool over(uint64_t now) const { return now >= until; }
};

// What the player update tests before it takes a Pod-switch press (43ecf0), as
// far as memory shows it. The held lock-on button blocks a switch too and is not
// readable: PodSwitch's further presses and its time limit cover that.
struct SwitchFacts {
  uint32_t latch{};                       // +15ea0, a program is pressed or charging
  uint32_t action{}, action_flags{};      // +670 +884
  uint32_t controlling{}, state_12aa4{};  // +12a68 +12aa4
  uint32_t limits{};                      // +16d18
  uint32_t sta{};                         // the game's STA flags
  uint32_t move_mode{};                   // the active Pod's +3dc0
  bool pod_error{};                       // an owned Pod's error timer (+1894) runs
  // The active Pod still runs a scan. The game would switch, but it ends a scan only on
  // the active Pod, some frames after the button is up. On another Pod the scan never ends.
  bool scanning{};
};
// A program is charging, waiting or being launched.
constexpr bool program_blocks(const SwitchFacts &f) {
  return f.latch || (f.action >= 0xa6 && f.action <= 0xab && !(f.action_flags & 1));
}
constexpr bool switch_open(const SwitchFacts &f) {
  const bool busy = f.action == 0x41 || f.action == 0x46 || f.action == 0x6b ||
                    f.action == 0xc7 || f.action == 0x37 || f.action == 0x38;
  return !program_blocks(f) && !busy && !f.controlling && !f.state_12aa4 &&
         !(f.limits & 0x100) && !(f.sta & (0x40000000u | 0x100000u | 0x8000u | 0x2000u)) &&
         !f.move_mode && !f.pod_error && !f.scanning;
}

// The human's press of the button that changes the weapon set. The game takes it under the
// same conditions as a Pod switch and forgets it otherwise, so a program that Neuro charges
// would swallow it. It is kept, and pressed again once the game is open to it.
struct KeptSetChange {
  // Two levels of charge take 4 s, the wait for the launch up to 2 s, and its gesture lets
  // the press through 2 s later.
  static constexpr uint64_t limit_ms = 10000;
  uint64_t until{}; // 0: none is kept
  uint32_t set{};   // the weapon set at the press

  // Whether to press the button this frame. `hers` is whether something of Neuro's keeps
  // the game from taking a press, `open` whether it takes one, `now_set` the set in use.
  constexpr bool step(uint64_t now, bool leased, bool pressed, bool hers, bool open,
                      uint32_t now_set) {
    if (leased && pressed && hers) {
      *this = {now + limit_ms, now_set};
      return false;
    }
    if (!leased || pressed || now >= until || now_set != set) {
      until = 0;
      return false;
    }
    if (!open)
      return false;
    until = 0;
    return true;
  }
};

// Makes one Pod the active one: one-frame presses of the game's "next Pod" or
// "previous Pod" input until the active index is the wanted one. The game steps
// from the requested index (+10824), which its own switch after a program leaves
// behind, so each press is chosen from that.
struct PodSwitch {
  enum class Step { wait, press_next, press_previous, done, failed };
  static constexpr uint32_t max_presses = 3;
  static constexpr uint64_t retry_ms = 600, limit_ms = 2000;
  uint64_t started{}, pressed_at{};
  uint32_t presses{};

  constexpr bool begun() const { return started != 0; }
  // `open` is whether the game would look at a press this frame.
  constexpr Step step(uint64_t now, uint32_t target, uint32_t active, uint32_t requested,
                      bool open) {
    if (active == target)
      return Step::done;
    if (!started)
      started = now;
    if (now - started >= limit_ms)
      return Step::failed;
    if (presses > 0 && now - pressed_at < retry_ms)
      return Step::wait;
    if (presses == max_presses)
      return Step::failed;
    if (!open)
      return Step::wait;
    ++presses;
    pressed_at = now;
    return (target + 3 - requested % 3) % 3 == 2 ? Step::press_previous : Step::press_next;
  }
};

// Her press of the program button, from the button going down to the launch: the one place
// that decides what the button does and when the request is over.
//
// The button stays down until the game has noted the press (the latch, +15ea0) and the Pod
// shows the wanted charge level, which rises every 2 s, up to the number of other Pods that
// are ready. The game takes no press on the tick after a Pod switch, nor while the android
// is close to a person with no enemy around. Once the button is up the game launches the
// program when the android's action allows it, and drops it on the second tick. The flag
// +15eac is what spares it on the first tick, so setting the flag again on every tick keeps
// the program, and its charge level, until the action allows the launch.
//
// Whatever ends the request ends it for good: the caller clears the latch, so that nothing
// goes off after she was told that it did not.
struct PodPress {
  enum class Step {
    hold,     // the button stays down
    lift,     // the button is up for this tick, and the request goes on
    wait,     // the button is up: set +15eac again
    launched, // the rest ends the request
    program_changed,
    ownership_lost,
    order_changed,
    target_lost,
    no_activation,
  };
  struct Facts {
    uint64_t now{};
    bool same_program{true}; // the Pod, its program and the android are those of the press
    bool launched{};
    bool owned{true};  // the program button is Neuro's
    bool wanted{true}; // the bridge still asks for it
    bool target_ok{true};
    bool latched{};
    bool dropped{}; // the game dropped it, by another sign than the latch
    bool refused{}; // +163e4
    int level{}, others_ready{};
    float frames{1}; // the game's frame time
  };
  // A press that the game has not noted by then is given up, and a charge that has not
  // reached its level goes off at the one it has.
  static constexpr uint64_t latch_ms = 5000, charge_ms = 10000;
  static constexpr uint64_t burst_ms = 800;
  // 2 s, counted in the frame time of the game's ticks, because a pause has none. The world
  // runs at half speed meanwhile, and a program that moves the android should go off where it
  // was asked for. Of 193 recorded launches 192 came within 90 ticks at 60 frames a second.
  static constexpr float wait_ticks = 120;

  int charge{};
  bool burst{}; // the flight unit's: it goes by the press buffer, without a latch
  uint64_t pressed_at{}, latched_at{};
  bool released{};
  int reached{}; // the charge level at the release
  float ticks{}; // since the release

  constexpr Step step(const Facts &f) {
    if (!f.same_program)
      return Step::program_changed;
    if (f.launched)
      return Step::launched;
    if (!f.owned)
      return Step::ownership_lost;
    if (!f.wanted)
      return Step::order_changed;
    if (!f.target_ok)
      return Step::target_lost;
    if (burst)
      return f.now - pressed_at > burst_ms ? Step::no_activation : Step::hold;
    if (f.dropped)
      return Step::no_activation;
    if (!f.latched) {
      if (latched_at || f.now - pressed_at >= latch_ms)
        return Step::no_activation;
      // While +163e4 is set the game notes no press, and only a button that is up clears it.
      return f.refused ? Step::lift : Step::hold;
    }
    if (!latched_at)
      latched_at = f.now;
    if (!released) {
      if (f.level < std::min(charge, f.others_ready) && f.now - latched_at < charge_ms)
        return Step::hold;
      released = true;
      reached = std::clamp(f.level, 0, 2);
    }
    const bool waits = ticks < wait_ticks;
    ticks += f.frames;
    return waits ? Step::wait : Step::no_activation;
  }
};

// The gun's trigger while it is on. From Pod level 3 a held trigger charges a
// large shot that goes off in the frame of the release, for all three Pod types
// (66e8f0 fills the timers, 484960 releases). The trigger is held for as long as
// the game's own Auto-Fire chip holds it, 150 frames. At level 4 the bigger shot
// needs about 180 frames, so it is held for 200. Below level 3 it stays held. The game's timers
// go by its frame time, so these are frames of a game that runs at 60, and `frames` is that time.
struct GunCadence {
  // The gun is silent meanwhile. One frame lets the charged shot go, and Pod B's
  // beam needs about three to end before it can start again. Pod C keeps the chip's pause:
  // without it, its missiles do 2.6 times the damage.
  static constexpr float release_frames(PodType pod) {
    return pod == PodType::missiles ? 90 : 6;
  }
  static constexpr float hold_frames(int level) { return level >= 4 ? 200 : 150; }
  float frame{};
  PodType pod{PodType::none};

  // Whether the trigger is held this frame. Another Pod starts from nothing.
  constexpr bool step(bool firing, int level, PodType active_pod, float frames) {
    if (!firing || level < 3 || active_pod != pod)
      frame = 0;
    pod = active_pod;
    if (!firing || level < 3)
      return firing;
    if (frame >= hold_frames(level) + release_frames(pod))
      frame = 0;
    const bool held = frame < hold_frames(level);
    frame += frames;
    return held;
  }
};

} // namespace neur
