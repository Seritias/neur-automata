#include "pod_lease.hpp"
#include <cassert>

using namespace neur;

static void the_humans_pod_buttons_are_cleared_and_the_others_kept() {
  constexpr uint32_t others = 0x8f; // attacks, jump, interact, evade
  const ButtonWords human{button::pod | others, button::pod | others};
  assert(button::pod == 0x650);
  auto words = leased_buttons(human, false, false);
  assert(words.held == others && words.pressed == others);
  // Each button alone.
  for (const auto bit : {button::program, button::fire, button::next_pod, button::previous_pod}) {
    words = leased_buttons({bit, bit}, false, false);
    assert(words.held == 0 && words.pressed == 0);
  }
}

static void neuros_own_input_passes_the_mask() {
  const ButtonWords human{0x8 | button::next_pod | button::program, button::next_pod};
  auto words = leased_buttons(human, true, false);
  assert(words.held == (0x8 | button::fire) && words.pressed == button::fire);
  words = leased_buttons(human, true, true); // held fire is pressed once
  assert(words.held == (0x8 | button::fire) && words.pressed == 0);
  constexpr ButtonWords press{button::program, button::program};
  words = leased_buttons(human, false, false, press);
  assert(words.held == (0x8 | button::program) && words.pressed == button::program);
  words = leased_buttons(human, true, true, press);
  assert(words.held == (0x8 | button::fire | button::program));
  assert(words.pressed == button::program);
  // A charging program is held down after its press.
  words = leased_buttons(human, false, false, {button::program, 0});
  assert(words.held == (0x8 | button::program) && words.pressed == 0);
  words = leased_buttons(human, false, false, {button::previous_pod, button::previous_pod});
  assert(words.held == (0x8 | button::previous_pod) && words.pressed == button::previous_pod);
}

static void only_neuros_press_counts_down() {
  assert(leased_program_buffer(true, 20, 19) == 19); // hers, counting down
  assert(leased_program_buffer(true, 19, 20) == 18); // hers, refilled by the human's press
  assert(leased_program_buffer(true, 18, 0) == 0);   // the game cleared it
  assert(leased_program_buffer(true, 0, 20) == 0);   // the human's press after that
  assert(leased_program_buffer(true, 1, 20) == 0);
  assert(leased_program_buffer(false, 0, 20) == 0);  // the human's new press
  assert(leased_program_buffer(false, 20, 19) == 0); // the human's, from before the lease
}

static void a_lost_press_counts_once() {
  LostPresses lost;
  const auto frames = [&](int count, ButtonWords human, bool leased = true) {
    while (count--)
      lost.step(human, leased);
  };
  // The press bit is there for one frame, the held bit for as long as it is down.
  frames(1, {button::program, button::program});
  frames(40, {button::program, 0});
  assert(lost.program == 1 && lost.fire == 0);
  // A tap that only shows as a press, and a press bit that lasts.
  frames(1, {});
  frames(5, {0, button::program});
  assert(lost.program == 2);
  // The two buttons are counted apart, also when one goes down during the other.
  frames(1, {});
  frames(3, {button::fire, 0});
  frames(3, {button::fire | button::program, 0});
  frames(3, {button::fire, 0});
  assert(lost.program == 3 && lost.fire == 1);
  // Hammering.
  for (int i = 0; i < 5; ++i) {
    frames(3, {});
    frames(3, {button::program, 0});
  }
  assert(lost.program == 8 && lost.fire == 1);
}

static void only_presses_that_the_lease_took_are_lost() {
  LostPresses lost;
  constexpr ButtonWords both{button::program | button::fire, 0};
  lost.step(both, false); // the buttons work
  assert(lost.program == 0 && lost.fire == 0);
  lost.step(both, true); // still the same press when the lease begins
  assert(lost.program == 0 && lost.fire == 0);
  lost.step({}, true);
  lost.step(both, true);
  assert(lost.program == 1 && lost.fire == 1);
  lost.step({}, false);
  lost.step(both, false); // the lease has ended
  assert(lost.program == 1 && lost.fire == 1);
  // The other buttons do nothing here.
  lost.step({}, true);
  lost.step({0x8f | button::next_pod | button::previous_pod, button::next_pod}, true);
  assert(lost.program == 1 && lost.fire == 1);
}

static void a_lost_target_keeps_the_lease() {
  const Order order{.expires = 2000, .target = 7, .fire = true, .epoch = 3, .revision = 9,
                    .program_nonce = 4, .light = true, .intercept = true};
  const auto silent = order.without_target();
  assert(silent.target == 0 && !silent.fire);
  assert(silent.expires == 2000 && silent.epoch == 3 && silent.revision == 9);
  assert(silent.program_nonce == 4 && silent.light == true && silent.intercept);
  // The buttons are still hers, and the gun is silent.
  assert(silent.leased(1999));
  const auto words = leased_buttons({button::pod, button::pod}, silent.fire, true);
  assert(words.held == 0 && words.pressed == 0);
}

static void a_lease_ends_by_itself() {
  const Order order{.expires = 2000};
  assert(order.leased(1999) && !order.leased(2000) && !order.leased(3000));
  assert(!Order{}.leased(0)); // a cleared order is no lease
}

static void the_light_stays_as_the_lease_found_it() {
  for (const uint32_t found : {0u, 1u, 2u}) { // 2 is the game's light indoors
    LightLock lock;
    const uint32_t toggled = found ? 0 : 1;
    assert(!lock.step(true, {}, found));
    assert(lock.step(true, {}, toggled) == found); // the human's button
    assert(!lock.step(true, {}, found));
  }
}

static void neuros_light_wins_over_the_button() {
  LightLock lock;
  assert(lock.step(true, true, 0) == 1u);
  assert(!lock.step(true, true, 1));
  assert(!lock.step(true, true, 2)); // on is on
  assert(lock.step(true, true, 0) == 1u);
  assert(lock.step(true, false, 1) == 0u);
  assert(!lock.step(true, false, 0));
  // A control without a light setting leaves the light as she last set it.
  assert(!lock.step(true, {}, 0));
  assert(lock.step(true, {}, 1) == 0u);
}

static void without_a_lease_the_light_is_the_humans() {
  LightLock lock;
  assert(lock.step(true, true, 0) == 1u);
  assert(!lock.step(false, true, 0)); // the button turned it off and it stays off
  assert(!lock.step(false, {}, 1));
  // The next lease starts from what it finds.
  assert(!lock.step(true, {}, 1));
  assert(lock.step(true, {}, 0) == 1u);
}

static void the_last_player_is_wound_up_while_no_snapshot_sees_them() {
  using Tend = TendedPlayer::Tend;
  TendedPlayer tended;
  assert(tended.step(0, 0) == Tend::no);
  assert(tended.step(0x1000, 0) == Tend::no); // never the local player
  assert(tended.step(0x1000, 0x1000) == Tend::play);
  assert(tended.step(0x2000, 0x1000) == Tend::no); // the partner
  assert(tended.step(0x1000, 0) == Tend::wind_up);
  assert(tended.step(0x2000, 0) == Tend::no);
  assert(tended.step(0x1000, 0x2000) == Tend::wind_up);
  assert(tended.step(0x2000, 0x2000) == Tend::play);
  assert(tended.step(0x1000, 0x2000) == Tend::no);
}

int main() {
  the_humans_pod_buttons_are_cleared_and_the_others_kept();
  neuros_own_input_passes_the_mask();
  only_neuros_press_counts_down();
  a_lost_press_counts_once();
  only_presses_that_the_lease_took_are_lost();
  a_lost_target_keeps_the_lease();
  a_lease_ends_by_itself();
  the_light_stays_as_the_lease_found_it();
  neuros_light_wins_over_the_button();
  without_a_lease_the_light_is_the_humans();
  the_last_player_is_wound_up_while_no_snapshot_sees_them();
}
