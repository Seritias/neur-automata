#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace neur {

// How Neuro's Pod switches, charged programs and gun trigger become button
// presses. Nothing here touches the game, so all of it is tested without it.
// Function addresses in comments are build 7020666's, as elsewhere in native/.

// Player actions whose handler can launch a latched program (473620's callers), so the
// ones to press in. Most handlers do it only in the part of the action that a new one may
// cancel: LaunchWait covers the rest.
constexpr bool launch_action(uint32_t a) {
  return a <= 0x08 || a == 0x0b || a == 0x0d || a == 0x0e || a == 0x10 ||
         (a >= 0x12 && a <= 0x15) || (a >= 0x1b && a <= 0x1f) || (a >= 0x21 && a <= 0x23) ||
         a == 0x26 || a == 0x27 || (a >= 0x2a && a <= 0x31) || a == 0x33 || a == 0x34 ||
         a == 0x39 || a == 0x3a || a == 0x3e || a == 0xa6 || a == 0xa9 || a == 0xaa ||
         a == 0xae || a == 0xaf;
}

// The android's gesture as a program launches. It lasts 5.7 s while the player stands
// still, and the game takes no press of the program button in it.
inline constexpr uint32_t launch_gesture = 0xa6;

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
};
constexpr bool switch_open(const SwitchFacts &f) {
  const bool launching = f.action >= 0xa6 && f.action <= 0xab && !(f.action_flags & 1);
  const bool busy = f.action == 0x41 || f.action == 0x46 || f.action == 0x6b ||
                    f.action == 0xc7 || f.action == 0x37 || f.action == 0x38;
  return !f.latch && !launching && !busy && !f.controlling && !f.state_12aa4 &&
         !(f.limits & 0x100) && !(f.sta & (0x40000000u | 0x100000u | 0x8000u | 0x2000u)) &&
         !f.move_mode && !f.pod_error;
}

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

// Holds the program button until the game has taken the press (latched) and the Pod
// shows the wanted charge level. The game looks at the button on every tick, and takes
// no press on the tick after a Pod switch, nor while the android is close to a person
// with no enemy around. The level rises every 2 s, up to the number of other Pods that
// are ready.
struct ProgramHold {
  static constexpr uint64_t limit_ms = 10000;
  // A press that the game has not taken by then is given up.
  static constexpr uint64_t latch_ms = 5000;
  int level{};
  uint64_t pressed_at{};

  constexpr bool release(uint64_t now, int charge, int others_ready, bool latched) const {
    const auto held = now - pressed_at;
    return latched ? held >= limit_ms || charge >= std::min(level, others_ready)
                   : held >= latch_ms;
  }
};

// From the button's release to the launch. The game launches a latched program when the
// android's action allows it, and drops it on the second tick without the button. The
// flag +15eac is what spares it on the first tick, so setting the flag again on every
// tick keeps the program, and its charge level, until the action allows the launch.
struct LaunchWait {
  enum class Step {
    keep,    // set the flag again
    leave,   // the button is not Neuro's now: the game launches or drops it
    dropped, // the latch is gone without a launch
    over,
  };
  // 5 s at the game's 60 ticks. Ticks, because a pause has none.
  static constexpr uint32_t limit_ticks = 300;
  uint32_t ticks{};

  constexpr Step step(bool latched, bool owned) {
    if (!latched)
      return Step::dropped;
    if (!owned)
      return Step::leave;
    return ticks++ < limit_ticks ? Step::keep : Step::over;
  }
};

// The gun's trigger while it is on. From Pod level 3 a held trigger charges a
// large shot that goes off on release, for all three Pod types (66e8f0 fills the
// timers, 484960 releases). The cadence is the game's own Auto-Fire chip's, 150
// frames held and 90 released. At level 4 the bigger shot needs about 180
// frames, so the trigger is held for 200. Below level 3 it stays held.
struct GunCadence {
  static constexpr uint32_t release_frames = 90;
  static constexpr uint32_t hold_frames(int level) { return level >= 4 ? 200 : 150; }
  uint32_t frame{}, pod{};

  // Whether the trigger is held this frame. Another Pod starts from nothing.
  constexpr bool step(bool firing, int level, uint32_t active_pod) {
    if (!firing || level < 3 || active_pod != pod)
      frame = 0;
    pod = active_pod;
    if (!firing || level < 3)
      return firing;
    return frame++ % (hold_frames(level) + release_frames) < hold_frames(level);
  }
};

} // namespace neur
