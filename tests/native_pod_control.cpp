#include "pod_control.hpp"

#include <cassert>
#include <initializer_list>

using namespace neur;
using Step = PodSwitch::Step;

static void a_switch_presses_the_shorter_way_until_the_pod_is_out() {
  PodSwitch to_c;
  assert(!to_c.begun());
  assert(to_c.step(1000, 2, 0, 0, true) == Step::press_previous && to_c.begun());
  assert(to_c.step(1016, 2, 0, 2, true) == Step::wait); // a press lasts one frame
  assert(to_c.step(1032, 2, 2, 2, true) == Step::done && to_c.presses == 1);
  PodSwitch to_b;
  assert(to_b.step(1000, 1, 0, 0, true) == Step::press_next);
  // The game's own switch leaves the requested index behind: 0 is active, and the
  // next press starts from 2.
  PodSwitch drift;
  assert(drift.step(1000, 0, 1, 2, true) == Step::press_next);
  // The Pod that is already out needs no press, whatever the game would take.
  PodSwitch there;
  assert(there.step(1000, 1, 1, 1, false) == Step::done && there.presses == 0);
}

static void a_switch_the_game_ignores_is_tried_three_times() {
  PodSwitch ignored; // the held lock-on button, which cannot be read
  uint32_t presses = 0;
  uint64_t now = 1000;
  for (; now < 5000; now += 16) {
    const auto step = ignored.step(now, 1, 0, 0, true);
    if (step == Step::failed)
      break;
    presses += step != Step::wait;
  }
  assert(presses == PodSwitch::max_presses && now - 1000 <= PodSwitch::limit_ms);
}

static void a_switch_waits_two_seconds_for_the_game_to_be_open_to_it() {
  PodSwitch late;
  for (uint64_t now = 1000; now < 2500; now += 100)
    assert(late.step(now, 1, 0, 0, false) == Step::wait);
  assert(late.step(2500, 1, 0, 0, true) == Step::press_next); // no press was spent on the wait
  assert(late.step(2516, 1, 1, 1, true) == Step::done);
  PodSwitch never;
  assert(never.step(1000, 1, 0, 0, false) == Step::wait);
  assert(never.step(2999, 1, 0, 0, false) == Step::wait);
  assert(never.step(3000, 1, 0, 0, true) == Step::failed && never.presses == 0);
}

static void the_games_own_gates_close_a_switch() {
  assert(switch_open({}));
  SwitchFacts f;
  f.latch = 1;
  assert(!switch_open(f)); // a program is charging
  for (const uint32_t action : {0x37u, 0x38u, 0x41u, 0x46u, 0x6bu, 0xc7u, 0xa6u, 0xabu})
    assert(!switch_open({.action = action}));
  assert(switch_open({.action = 0xa6, .action_flags = 1}));
  assert(!switch_open({.controlling = 1}) && !switch_open({.state_12aa4 = 1}));
  assert(!switch_open({.limits = 0x100}) && switch_open({.limits = 0x40}));
  assert(!switch_open({.sta = 0x2000}) && !switch_open({.sta = 0x40000000}));
  assert(!switch_open({.move_mode = 1}) && !switch_open({.pod_error = true}));
}

static void a_charge_is_released_at_the_level_asked_for() {
  const ProgramHold two{2, 1000};
  assert(!two.release(1016, 0, 2, false)); // pressed, not latched yet
  assert(!two.release(3000, 0, 2, true));
  assert(!two.release(3100, 1, 2, true));
  assert(two.release(5100, 2, 2, true));
  // Only one other Pod is ready: level 1 is all there is.
  assert(!two.release(1100, 0, 1, true) && two.release(3100, 1, 1, true));
  assert(two.release(1016, 0, 0, true)); // none is: it goes off uncharged
}

// On the tick after a Pod switch the game takes no press, so one without a charge stays
// down until the game has taken it too.
static void the_button_stays_down_until_the_game_takes_the_press() {
  for (const int level : {0, 2}) {
    const ProgramHold hold{level, 1000};
    assert(!hold.release(1016, 0, 0, false) && hold.release(1033, 0, 0, true));
  }
}

// The game's side of a press, as native-findings describes it: program_press, then the
// handler of the android's action, which launches only while that action may be cancelled.
struct Game {
  bool latched{}, spared{}, launched{};
  void tick(bool button, bool cancellable) {
    if (button) {
      if (!latched)
        latched = spared = true;
    } else if (latched && !spared) {
      latched = false;
    } else {
      spared = false;
    }
    if (cancellable && latched && !button)
      launched = true, latched = false;
  }
};

// Presses, holds the button for `held` ticks and waits. The action may be cancelled from
// tick `from` to tick `to`. Returns the tick of the launch, or -1.
static int launch_tick(int held, int from, int to, bool waits = true, bool owned = true) {
  Game game;
  LaunchWait wait;
  for (int tick = 0; tick < 2000; ++tick) {
    const bool button = tick < held;
    game.tick(button, tick >= from && tick < to);
    if (game.launched)
      return tick;
    if (button || !waits)
      continue;
    switch (wait.step(game.latched, owned)) {
    case LaunchWait::Step::keep: game.spared = true; break;
    case LaunchWait::Step::leave: break;
    case LaunchWait::Step::dropped:
    case LaunchWait::Step::over: game.spared = false; return -1;
    }
  }
  return -1;
}
static void a_program_launches_as_soon_as_the_action_allows_it() {
  // The android can act: it goes off on the first tick without the button.
  assert(launch_tick(1, 0, 2000) == 1 && launch_tick(1, 0, 2000, false) == 1);
  for (const int held : {1, 240}) { // uncharged, and charged for 4 s
    // Half a second into an attack or a stagger. Without the wait the press is lost.
    assert(launch_tick(held, held + 30, 2000, false) == -1);
    assert(launch_tick(held, held + 30, 2000) == held + 30);
    // One tick is enough of an opening.
    assert(launch_tick(held, held + 30, held + 31) == held + 30);
    // An opening during the hold does not count.
    assert(launch_tick(held, 0, held) == -1);
  }
}
static void the_wait_for_the_launch_ends() {
  constexpr int limit = LaunchWait::limit_ticks;
  assert(launch_tick(1, limit, 2000) == limit);
  assert(launch_tick(1, limit + 10, 2000) == -1);
  // The button is the human's again: the game drops the program after its own two ticks.
  assert(launch_tick(1, 30, 2000, true, false) == -1);
  LaunchWait wait;
  assert(wait.step(false, true) == LaunchWait::Step::dropped); // fishing, hacking
}

static void a_program_waits_out_the_gesture_of_the_one_before() {
  PressWait wait;
  wait.start(1000);
  assert(!wait.over(5999) && wait.over(6000));
  for (uint64_t now = 1000; now < 6700; now += 16) // 5.7 s of the gesture
    wait.extend(now), assert(!wait.over(now));
  assert(!wait.over(10999) && wait.over(11000)); // 10 s in all
  // An android that never leaves it does not keep the program waiting.
  for (uint64_t now = 6700; now < 60000; now += 16)
    wait.extend(now);
  assert(wait.over(1000 + PressWait::longest_ms));
}

static void a_press_does_not_hold_the_button_forever() {
  const ProgramHold one{1, 1000};
  // The game never took the press, or the level never came.
  const auto given_up = 1000 + ProgramHold::latch_ms;
  assert(!one.release(given_up - 1, 0, 2, false) && one.release(given_up, 0, 2, false));
  assert(!one.release(10999, 0, 2, true) && one.release(11000, 0, 2, true));
}

// How many frames from the start of a cycle the trigger is held, then released.
static void cycle(int level, uint32_t held, uint32_t released) {
  GunCadence cadence;
  for (int round = 0; round < 2; ++round) {
    for (uint32_t i = 0; i < held; ++i)
      assert(cadence.step(true, level, 0));
    for (uint32_t i = 0; i < released; ++i)
      assert(!cadence.step(true, level, 0));
  }
}
static void the_trigger_lets_the_charged_shot_go() {
  cycle(3, 150, 90);
  cycle(4, 200, 90);
  GunCadence plain; // levels 1 and 2 charge nothing
  for (int i = 0; i < 1000; ++i)
    assert(plain.step(true, i % 2 + 1, 0));
  assert(!plain.step(false, 4, 0));
}
static void a_cycle_starts_over_with_the_gun_and_with_the_pod() {
  GunCadence cadence;
  for (int i = 0; i < 210; ++i)
    cadence.step(true, 4, 0);
  assert(!cadence.step(true, 4, 0)); // released
  assert(cadence.step(true, 4, 1));  // another Pod has charged nothing
  assert(!cadence.step(false, 4, 1));
  for (int i = 0; i < 200; ++i)
    assert(cadence.step(true, 4, 1));
  assert(!cadence.step(true, 4, 1));
}

int main() {
  a_switch_presses_the_shorter_way_until_the_pod_is_out();
  a_switch_the_game_ignores_is_tried_three_times();
  a_switch_waits_two_seconds_for_the_game_to_be_open_to_it();
  the_games_own_gates_close_a_switch();
  a_charge_is_released_at_the_level_asked_for();
  the_button_stays_down_until_the_game_takes_the_press();
  a_program_launches_as_soon_as_the_action_allows_it();
  the_wait_for_the_launch_ends();
  a_program_waits_out_the_gesture_of_the_one_before();
  a_press_does_not_hold_the_button_forever();
  the_trigger_lets_the_charged_shot_go();
  a_cycle_starts_over_with_the_gun_and_with_the_pod();
  assert(launch_action(0) && launch_action(0xa6) && !launch_action(0xa7) && !launch_action(0x37));
}
