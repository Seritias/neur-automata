#include "self_destruct.hpp"
#include <cassert>
#include <initializer_list>
#include <string_view>

using namespace neur;
using Step = SelfDestruct::Step;

static SelfDestructFacts ready() {
  SelfDestructFacts f;
  f.hp = 1000;
  f.setting = true;
  return f;
}
template <class F> static SelfDestructFacts with(F change) {
  auto f = ready();
  change(f);
  return f;
}
static bool refused(const SelfDestructFacts &f, std::string_view reason) {
  const auto *no = self_destruct_refusal(f);
  return no && no == reason;
}
constexpr uint64_t frame_ms = 16;

static void refusals_name_what_no_wait_changes() {
  assert(!self_destruct_refusal(ready()) && self_destruct_open(ready()));
  assert(refused(with([](auto &f) { f.setting = false; }), "setting_off"));
  assert(refused(with([](auto &f) { f.hp = 1; }), "one_hp"));
  assert(refused(with([](auto &f) { f.berserk = 1; }), "already_berserk"));
  assert(refused(with([](auto &f) { f.action = action::self_destruct_2; }), "already_running"));
  // The setting does not bind A2.
  assert(self_destruct_open(with([](auto &f) { f.setting = false, f.a2 = true; })));
}

static void the_games_other_gates_are_waited_for() {
  const SelfDestructFacts busy[] = {
      with([](auto &f) { f.exploded = 1; }),     with([](auto &f) { f.controlling = 1; }),
      with([](auto &f) { f.state_12aa4 = 1; }),  with([](auto &f) { f.state_bc4 = 1; }),
      with([](auto &f) { f.state_1783c = 0.5f; }), with([](auto &f) { f.state_10620 = 0.5f; }),
      with([](auto &f) { f.limits = 0x40; }),    with([](auto &f) { f.action = 0x41; })};
  for (const auto &f : busy) {
    SelfDestruct run;
    run.begin(0);
    // Nothing is held while the game would not take it, and the request waits.
    assert(!run.step(0, true, f) && run.at == Step::starting);
    assert(run.step(frame_ms, true, ready()));
    // It does not wait for ever.
    SelfDestruct late;
    late.begin(0);
    assert(!late.step(SelfDestruct::start_ms, true, f) && late.at == Step::failed);
    assert(std::string_view(late.reason) == "android_busy");
  }
}

// Start one and bring it to its countdown; returns the time.
static uint64_t count_down(SelfDestruct &run) {
  run.begin(0);
  assert(run.step(0, true, ready()));
  assert(run.step(frame_ms, true, with([](auto &f) { f.action = action::self_destruct; })));
  assert(run.at == Step::countdown);
  return frame_ms;
}

static void the_sticks_are_held_until_the_countdown_ends() {
  SelfDestruct run;
  auto now = count_down(run);
  const auto counting = with([](auto &f) { f.action = action::self_destruct; });
  for (int i = 0; i < 118; ++i)
    assert(run.step(now += frame_ms, true, counting));
  const auto second = with([](auto &f) { f.action = action::self_destruct_2; });
  assert(!run.step(now += frame_ms, true, second) && run.at == Step::committed && run.pending());
  // A pause of any length does not end the wait for the explosion.
  assert(!run.step(now += 600000, false, second) && run.at == Step::committed);
  assert(!run.step(now += frame_ms, false,
                   with([](auto &f) { f.action = action::self_destruct_2, f.hp = 1, f.exploded = 1; })));
  assert(run.at == Step::went_off && !run.pending());
  assert(std::string_view(self_destruct_status(run.at)) == "activated");
  // One request starts one: with the android able again, nothing is held.
  assert(!run.step(now += 60000, true, ready()) && run.at == Step::went_off);
}

static void a2_goes_berserk_at_once() {
  SelfDestruct run;
  const auto now = count_down(run);
  assert(!run.step(now + frame_ms, true, with([](auto &f) { f.action = action::berserk; })));
  assert(run.at == Step::went_off);
}

static void a_lost_lease_lets_go_and_the_request_is_over() {
  SelfDestruct run;
  const auto now = count_down(run);
  const auto counting = with([](auto &f) { f.action = action::self_destruct; });
  assert(!run.step(now + frame_ms, false, counting) && run.at == Step::failed);
  assert(std::string_view(run.reason) == "ownership_lost");
  assert(!run.step(now + 2 * frame_ms, true, ready()) && run.at == Step::failed);
}

static void a_request_that_lost_the_lease_before_the_countdown_is_over() {
  const auto busy = with([](auto &f) { f.state_bc4 = 1; });
  for (const auto &f : {busy, ready()}) {
    SelfDestruct run;
    run.begin(0);
    run.step(0, true, f);
    assert(!run.step(frame_ms, false, f) && run.at == Step::failed);
    assert(std::string_view(run.reason) == "ownership_lost");
    assert(!run.step(2 * frame_ms, true, ready())); // and does not come back
  }
  // The press had already set it off, which counts whatever happened since.
  SelfDestruct run;
  run.begin(0);
  run.step(0, true, ready());
  run.step(frame_ms, false, with([](auto &f) { f.action = action::berserk; }));
  assert(run.at == Step::went_off);
}

static void a_countdown_that_stops_did_not_go_off() {
  SelfDestruct hit;
  auto now = count_down(hit);
  assert(!hit.step(now + frame_ms, true, ready()) && hit.at == Step::failed);
  assert(std::string_view(hit.reason) == "interrupted");
  // The game leaves the second phase without exploding.
  SelfDestruct late;
  now = count_down(late);
  assert(!late.step(now + frame_ms, true,
                    with([](auto &f) { f.action = action::self_destruct_2; })));
  assert(!late.step(now + 2 * frame_ms, true, ready()) && late.at == Step::failed);
}

static void only_its_own_explosion_is_its_own() {
  SelfDestruct run;
  auto now = count_down(run);
  assert(!run.exploding(action::self_destruct));
  const auto second = with([](auto &f) { f.action = action::self_destruct_2; });
  run.step(now += frame_ms, true, second);
  assert(run.exploding(action::self_destruct_2));
  run.step(now += frame_ms, true, with([](auto &f) {
             f.action = action::self_destruct_2;
             f.exploded = 1;
           }));
  assert(run.at == Step::went_off && run.exploding(action::self_destruct_2));
  // Back in play, and later the human sets one off.
  assert(!run.exploding(0) && !run.exploding(action::self_destruct_2));
  run.begin(now);
  assert(!run.exploding(action::self_destruct_2));
}

static void a_press_the_game_did_not_take_is_given_again() {
  SelfDestruct run;
  run.begin(0);
  bool held = false;
  int presses = 0;
  uint64_t now = 0;
  for (; run.pending(); now += frame_ms) {
    const bool next = run.step(now, true, ready());
    presses += next && !held;
    held = next;
  }
  assert(presses > 1 && !held && now <= SelfDestruct::start_ms + 2 * frame_ms);
  assert(run.at == Step::failed && std::string_view(run.reason) == "no_activation");
}

int main() {
  refusals_name_what_no_wait_changes();
  the_games_other_gates_are_waited_for();
  the_sticks_are_held_until_the_countdown_ends();
  a2_goes_berserk_at_once();
  a_lost_lease_lets_go_and_the_request_is_over();
  a_request_that_lost_the_lease_before_the_countdown_is_over();
  a_countdown_that_stops_did_not_go_off();
  a_press_the_game_did_not_take_is_given_again();
  only_its_own_explosion_is_its_own();
}
