#pragma once

#include "player_state.hpp"
#include <cstdint>

namespace neur {

// Neuro's self-destruct. No input bit starts one: the game asks a function
// whether both sticks are held (4985b0), and the adapter answers yes for the
// local player. The game counts the frames of that answer, starts the countdown
// (action 0x37) on the first one, and cancels it as soon as the answer is no.
// Nothing here touches the game, so all of it is tested without it. Function
// addresses in comments are build 7020666's, as elsewhere in native/.

struct SelfDestructFacts {
  uint32_t action{};   // +670
  int32_t hp{};        // +858
  bool a2{};           // models 10100 and 10101, which the setting does not bind
  bool setting{};      // the game's own switch for 2B and 9S
  uint32_t berserk{};  // +12ac4
  uint32_t exploded{}; // +16ee0, set with the explosion
  // What else the start (478120) and the countdown test.
  uint32_t controlling{}, state_12aa4{}, state_bc4{}; // +12a68 +12aa4 +bc4
  float state_1783c{}, state_10620{};                 // +1783c +10620
  uint32_t limits{};                                  // +16d18
};

constexpr bool self_destructing(uint32_t a) {
  return a == action::self_destruct || a == action::self_destruct_2 || a == action::berserk;
}
// Why the game will not start one until something changes that no wait brings
// about, or null.
constexpr const char *self_destruct_refusal(const SelfDestructFacts &f) {
  if (f.berserk || f.action == action::berserk)
    return "already_berserk";
  if (self_destructing(f.action))
    return "already_running";
  if (!f.a2 && !f.setting)
    return "setting_off";
  if (f.hp <= 1)
    return "one_hp";
  return nullptr;
}
// Whether the game would start one this frame, as far as memory shows it. While
// it would not, the answer stays no, because the same function is also read for
// a hacked machine, which has a self-destruct of its own.
constexpr bool self_destruct_open(const SelfDestructFacts &f) {
  return !self_destruct_refusal(f) && !f.exploded && !f.controlling && !f.state_12aa4 &&
         !f.state_bc4 && f.state_1783c <= 0 && f.state_10620 <= 0 && !(f.limits & 0x40) &&
         f.action != 0x41 && f.action != 0x46 && f.action != 0xc7 && f.action != 0xac &&
         f.action != 0xad;
}

// One request: the sticks are held until the countdown has run out. Once it has
// ended or failed it holds nothing again, so a request starts one at most.
struct SelfDestruct {
  enum class Step { idle, starting, countdown, committed, went_off, failed };
  // The game starts one only on the first frame of the answer, so a press it did
  // not take is let go of and given again.
  static constexpr uint32_t press_frames = 6, release_frames = 2;
  static constexpr uint64_t start_ms = 2000;
  // The countdown is 120 of the game's frames, longer in slow motion.
  static constexpr uint64_t countdown_ms = 10000;
  Step at{Step::idle};
  uint64_t since{};
  uint32_t frame{};
  bool pressed{}; // the game was given at least one press
  bool over{};    // the android has left the second phase
  const char *reason{""};

  constexpr bool pending() const {
    return at == Step::starting || at == Step::countdown || at == Step::committed;
  }
  // Whether the android is in the second phase of this request, by its action. A
  // later self-destruct is not this one's.
  constexpr bool exploding(uint32_t action) {
    if (at != Step::committed && at != Step::went_off)
      return false;
    over |= action != action::self_destruct_2;
    return !over;
  }
  constexpr void begin(uint64_t now) { *this = {.at = Step::starting, .since = now}; }

  // One input frame. `allowed` is whether the lease and the request still hold and
  // the android takes input. Returns whether the sticks are held this frame.
  constexpr bool step(uint64_t now, bool allowed, const SelfDestructFacts &f) {
    switch (at) {
    case Step::starting:
      if (pressed && commits(f)) // a countdown shorter than one input frame
        return commit(now, f);
      if (!allowed)
        return fail("ownership_lost");
      if (pressed && f.action == action::self_destruct) {
        enter(Step::countdown, now);
        return true;
      }
      if (const auto *no = self_destruct_refusal(f))
        return fail(no);
      if (now - since >= start_ms)
        return fail(pressed ? "no_activation" : "android_busy");
      if (!self_destruct_open(f)) {
        frame = 0;
        return false;
      }
      pressed = true;
      return frame++ % (press_frames + release_frames) < press_frames;
    case Step::countdown:
      if (commits(f))
        return commit(now, f);
      if (!allowed)
        return fail("ownership_lost");
      if (f.action != action::self_destruct || now - since >= countdown_ms)
        return fail("interrupted");
      return true;
    case Step::committed: // only the game can still stop it
      if (f.exploded || (f.hp == 1 && f.action == action::self_destruct_2))
        enter(Step::went_off, now);
      else if (f.action != action::self_destruct_2)
        return fail("interrupted");
      return false;
    default:
      return false;
    }
  }

private:
  static constexpr bool commits(const SelfDestructFacts &f) {
    return f.action == action::self_destruct_2 || f.action == action::berserk;
  }
  // Both take effect in the first frames of the second phase. The explosion is
  // waited for, because the game can still leave that phase before it.
  constexpr bool commit(uint64_t now, const SelfDestructFacts &f) {
    enter(f.action == action::berserk ? Step::went_off : Step::committed, now);
    return false;
  }
  constexpr void enter(Step next, uint64_t now) {
    at = next;
    since = now;
  }
  constexpr bool fail(const char *why) {
    at = Step::failed;
    reason = why;
    return false;
  }
};

constexpr const char *self_destruct_status(SelfDestruct::Step step) {
  switch (step) {
  case SelfDestruct::Step::starting: return "queued";
  case SelfDestruct::Step::countdown: return "countdown";
  case SelfDestruct::Step::committed: return "committed";
  case SelfDestruct::Step::went_off: return "activated";
  case SelfDestruct::Step::failed: return "rejected";
  default: return "idle";
  }
}

} // namespace neur
