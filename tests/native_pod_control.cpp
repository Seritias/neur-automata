#include "pod_control.hpp"

#include <cassert>
#include <initializer_list>
#include <string_view>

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
  assert(!switch_open({.scanning = true}));
}

static void what_takes_no_program_at_all_has_a_name() {
  const auto is = [](const ProgramLock &f, std::string_view name) {
    const auto *lock = program_lock(f);
    return lock ? name == lock : name.empty();
  };
  assert(is({}, "") && is({.action = 0x10, .game = 0x100000, .limits = 0x40}, ""));
  assert(is({.action = 0x47, .riding = 1}, "riding") && is({.action = 0x41}, "fishing"));
  assert(is({.beside_person = true}, "person"));
  // The game's test for people answers yes to this flag, with nobody there.
  assert(is({.beside_person = true, .game = 4}, "other"));
  assert(is({.game = 0x80000}, "other"));
  assert(is({.limits = 0x20}, "other") && is({.off_for = 0.5f}, "other"));
}

using Press = PodPress::Step;

// Model of the game's press handling during the android's update:
// program_press, 524810, and then the handler of the android's action, which launches only
// while that action may be cancelled.
struct Game {
  bool latched{}, spared{}, launched{}, refused{};
  bool blocked{};       // +1784c: no press is noted, and one that is held is refused
  bool masked{};        // the game reads the button as up
  bool cancellable{true};
  int level{};
  void tick(bool button) {
    if (masked)
      button = false;
    if (button) {
      if (!latched && !refused && !blocked)
        latched = spared = true;
    } else if (latched && !spared) {
      latched = false;
    } else {
      spared = false;
    }
    refused = button && (refused || blocked);
    if (cancellable && latched && !button)
      launched = true, latched = false;
  }
};

// The input hook around a PodPress, at 60 ticks a second.
struct Request {
  Game game;
  PodPress press;
  PodPress::Facts facts{.others_ready = 2};
  uint64_t at{};
  bool button{true}, human{}; // hers, and the human's own
  Press last{Press::hold};
  explicit Request(int charge = 0) { press.charge = charge, press.pressed_at = now(); }
  uint64_t now() const { return 1000 + at * 1000 / 60; }
  bool over() const { return last > Press::wait; }
  void tick() {
    ++at;
    game.tick(button || (!facts.owned && human));
    if (over())
      return;
    facts.now = now();
    facts.launched = game.launched, facts.latched = game.latched, facts.refused = game.refused;
    facts.level = game.level;
    last = press.step(facts);
    button = last == Press::hold;
    if (last == Press::wait)
      game.spared = true;
    else if (over())
      game.latched = false; // clear_latch
  }
  Press run(int ticks) {
    while (ticks-- && !over())
      tick();
    return last;
  }
  // Whether anything goes off in the ten seconds after the request has ended.
  bool fires_late() {
    assert(over() && last != Press::launched && !game.launched);
    game.masked = game.blocked = false, game.cancellable = true;
    facts.owned = true;
    for (int i = 0; i < 600; ++i)
      tick();
    return game.launched;
  }
};

static void a_charge_is_released_at_the_level_asked_for() {
  Request two{2};
  assert(two.run(120) == Press::hold);
  two.game.level = 1;
  assert(two.run(120) == Press::hold);
  two.game.level = 2;
  assert(two.run(1) == Press::wait && two.press.reached == 2 && two.run(1) == Press::launched);
  // Only one other Pod is ready: level 1 is all there is.
  Request one{2};
  one.facts.others_ready = 1, one.game.level = 1;
  assert(one.run(1) == Press::wait && one.press.reached == 1);
  Request none{2}; // none is: it goes off uncharged
  none.facts.others_ready = 0;
  assert(none.run(1) == Press::wait && none.press.reached == 0);
}
static void a_program_launches_as_soon_as_the_action_allows_it() {
  // The android can act: it goes off on the first tick without the button.
  Request at_once;
  assert(at_once.run(2) == Press::launched && at_once.at == 2);
  for (const int charge : {0, 1}) {
    Request late{charge};
    late.game.cancellable = false, late.game.level = charge;
    assert(late.run(100) == Press::wait);
    late.game.cancellable = true; // one tick is enough of an opening
    assert(late.run(1) == Press::launched);
  }
  // An opening that never comes ends the wait.
  Request never;
  never.game.cancellable = false;
  assert(never.run(PodPress::wait_ticks) == Press::wait);
  assert(never.run(1) == Press::no_activation && !never.fires_late());
}
static void a_late_press_keeps_its_time_to_charge() {
  Request slow{2};
  slow.game.blocked = true;
  slow.run(270); // 4.5 s
  slow.game.blocked = false;
  assert(slow.run(590) == Press::hold && slow.press.latched_at);
  // The level never comes: it goes off at the one it has.
  slow.game.level = 1;
  assert(slow.run(20) == Press::launched && slow.press.reached == 1);
}

// Once Neuro has lost the button, for one tick or for a pause, the request is over.
static void an_interrupted_program_never_fires() {
  for (const int charge : {0, 2})
    for (const int before : {1, 60}) // while it charges, or while it waits for the action
      for (const int lost : {1, 250}) {
        Request request{charge};
        request.game.cancellable = false;
        request.run(before);
        assert(!request.over());
        request.facts.owned = false;
        assert(request.run(1) == Press::ownership_lost);
        for (int i = 1; i < lost; ++i)
          request.tick();
        assert(!request.fires_late());
      }
}
// The human's own button is down when hers is taken back: under the lease the game does not
// see it, and what it notes afterwards is the human's press.
static void a_program_taken_back_never_fires() {
  for (const bool human : {false, true})
    for (bool PodPress::Facts::*gone :
         {&PodPress::Facts::wanted, &PodPress::Facts::target_ok, &PodPress::Facts::same_program}) {
      Request request;
      request.human = human;
      request.game.cancellable = false;
      assert(request.run(30) == Press::wait);
      request.facts.*gone = false;
      request.run(1);
      assert(!request.fires_late());
    }
}
static void a_refused_press_is_let_go_of_and_made_again() {
  Request request;
  request.game.blocked = true;
  request.run(60);
  assert(!request.over() && !request.game.latched);
  request.game.blocked = false;
  assert(request.run(4) == Press::launched);
  // The flag stays while the button is down, so holding it alone would never do.
  Game held;
  held.blocked = true, held.tick(true), held.blocked = false;
  for (int i = 0; i < 300; ++i)
    held.tick(true);
  assert(!held.latched);
  Request never;
  never.game.blocked = true;
  assert(never.run(299) != Press::no_activation && never.run(2) == Press::no_activation);
  assert(!never.fires_late());
}
static void what_ends_a_request_has_an_order() {
  PodPress press;
  // The game took it before a later hold or the loss of the target.
  assert(press.step({.launched = true, .owned = false, .wanted = false, .target_ok = false}) ==
         Press::launched);
  // Another Pod's launch is not hers.
  assert(press.step({.same_program = false, .launched = true}) == Press::program_changed);
  assert(press.step({.latched = true, .dropped = true}) == Press::no_activation);
}
static void the_flight_units_burst_has_800_ms() {
  PodPress burst{.burst = true, .pressed_at = 1000};
  assert(burst.step({.now = 1800}) == Press::hold);
  assert(burst.step({.now = 1801}) == Press::no_activation);
  assert(burst.step({.now = 1016, .launched = true}) == Press::launched);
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

// How many frames from the start of a cycle the trigger is held, then released.
static void cycle(int level, uint32_t held, uint32_t released, float frame_time = 1,
                  PodType pod = PodType::gatling) {
  GunCadence cadence;
  for (int round = 0; round < 2; ++round) {
    for (uint32_t i = 0; i < held; ++i)
      assert(cadence.step(true, level, pod, frame_time));
    for (uint32_t i = 0; i < released; ++i)
      assert(!cadence.step(true, level, pod, frame_time));
  }
}
static void the_trigger_lets_the_charged_shot_go() {
  cycle(3, 150, 6);
  cycle(4, 200, 6);
  cycle(4, 100, 3, 2); // 30 frames a second
  cycle(3, 150, 90, 1, PodType::missiles);
  GunCadence plain; // levels 1 and 2 charge nothing
  for (int i = 0; i < 1000; ++i)
    assert(plain.step(true, i % 2 + 1, PodType::gatling, 1));
  assert(!plain.step(false, 4, PodType::gatling, 1));
}
static void a_cycle_starts_over_with_the_gun_and_with_the_pod() {
  GunCadence cadence;
  for (int i = 0; i < 202; ++i)
    cadence.step(true, 4, PodType::gatling, 1);
  assert(!cadence.step(true, 4, PodType::gatling, 1)); // released
  assert(cadence.step(true, 4, PodType::laser, 1)); // another Pod has charged nothing
  assert(!cadence.step(false, 4, PodType::laser, 1));
  for (int i = 0; i < 200; ++i)
    assert(cadence.step(true, 4, PodType::laser, 1));
  assert(!cadence.step(true, 4, PodType::laser, 1));
}

static void the_humans_weapon_change_outlasts_a_charge() {
  KeptSetChange kept;
  // With nothing of hers in the way the game takes the press itself.
  assert(!kept.step(1000, true, true, false, true, 0));
  assert(!kept.step(1016, true, false, false, true, 1));
  // Pressed while she charges: once, in the first frame that the game takes it.
  assert(!kept.step(2000, true, true, true, false, 1));
  assert(!kept.step(4000, true, false, true, false, 1));
  assert(kept.step(6000, true, false, false, true, 1));
  assert(!kept.step(6016, true, false, false, true, 1));
  // Pressed at the start of a full charge: 4 s, up to 2 s until the launch, 2 s of its gesture.
  assert(!kept.step(6100, true, true, true, false, 1));
  assert(!kept.step(14000, true, false, true, false, 1));
  assert(kept.step(14100, true, false, false, true, 1));
  // Never twice, never late, and never after the lease.
  assert(!kept.step(7000, true, true, true, false, 1));
  assert(!kept.step(7016, true, false, false, true, 0)); // the game took it after all
  assert(!kept.step(8000, true, true, true, false, 0));
  assert(!kept.step(8000 + KeptSetChange::limit_ms, true, false, false, true, 0));
  assert(!kept.step(20000, true, true, true, false, 0));
  assert(!kept.step(20016, false, false, false, true, 0));
  assert(!kept.step(20032, true, false, false, true, 0));
}

int main() {
  a_switch_presses_the_shorter_way_until_the_pod_is_out();
  a_switch_the_game_ignores_is_tried_three_times();
  a_switch_waits_two_seconds_for_the_game_to_be_open_to_it();
  the_games_own_gates_close_a_switch();
  what_takes_no_program_at_all_has_a_name();
  a_charge_is_released_at_the_level_asked_for();
  a_program_launches_as_soon_as_the_action_allows_it();
  a_late_press_keeps_its_time_to_charge();
  an_interrupted_program_never_fires();
  a_program_taken_back_never_fires();
  a_refused_press_is_let_go_of_and_made_again();
  what_ends_a_request_has_an_order();
  the_flight_units_burst_has_800_ms();
  a_program_waits_out_the_gesture_of_the_one_before();
  the_trigger_lets_the_charged_shot_go();
  a_cycle_starts_over_with_the_gun_and_with_the_pod();
  the_humans_weapon_change_outlasts_a_charge();
  assert(launch_action(0) && launch_action(0xa6) && !launch_action(0xa7) && !launch_action(0x37));
}
