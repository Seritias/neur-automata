#include "fishing.hpp"

#include <cassert>
#include <string>

using namespace neur::fishing;
using Step = Reel::Step;

static Line line(int32_t state, float left = 0, bool missed = false, uint32_t step = listening) {
  return {player_action, step, state, left, missed};
}
static bool is(const Line &at, const char *phase) { return std::string(name(at.phase())) == phase; }

static void the_phase_follows_the_line_from_the_chair_to_the_catch() {
  assert(is(line(0, 0, false, 3), "seated") && is(line(3, 40, false, 5), "seated"));
  assert(is(line(6), "out") && is(line(7), "out") && is(line(0xb), "out"));
  // The frame before a bite still has the last timer, and a press there loses the fish.
  assert(is(line(0x14, 0), "out") && is(line(0x15, 60), "bite"));
  assert(is(line(0x17, 180), "bite") && is(line(0x19, 1), "bite") && is(line(0x19, 0), "out"));
  assert(is(line(7, 0, true), "spent"));
  assert(is(line(0x1f, 80, false, 9), "hooked") && is(line(0x34, 0, false, 9), "hooked"));
  assert(is(line(0x35, 60, false, 9), "landed"));
  assert(is(line(0x3d, 80, false, 9), "returning"));
  // Getting up, with and without something on the line; and any other action.
  assert(is(line(0, 0, false, 0x14), "") && is(line(0x1f, 80, false, 0x13), "hooked"));
  auto standing = line(7);
  standing.action = 0;
  assert(is(standing, ""));
}

static void a_catch_is_named_by_its_model() {
  assert(std::string(catch_name(0x4f000)) == "fish" && std::string(catch_name(0x4f034)) == "fish");
  assert(std::string(catch_name(0x4f040)) == "pod_b" && std::string(catch_name(0x4f042)) == "iron_pipe");
  assert(!catch_name(0) && !catch_name(0x4f035) && !catch_name(0x4f100));
}

static void a_request_waits_for_the_bite_and_presses_until_the_game_takes_it() {
  Reel reel;
  assert(reel.step(1000, line(0, 0, false, 3), true) == Step::wait);
  assert(reel.step(9000, line(7), true) == Step::wait);
  assert(reel.step(9100, line(0xb, 8), true) == Step::wait); // a nibble has nothing on it
  assert(reel.step(9200, line(0x14, 0), true) == Step::wait);
  assert(reel.step(9216, line(0x15, 59), true) == Step::press);
  assert(reel.step(9232, line(0x15, 58), true) == Step::press);
  assert(reel.step(9248, line(0x1f, 119, false, 8), true) == Step::reeled);
}

static void a_press_never_comes_at_the_very_end_of_a_bite_nor_without_the_lease() {
  Reel reel;
  assert(reel.step(1000, line(0x15, 2), true) == Step::wait);
  assert(reel.step(1000, line(0x17, 100), false) == Step::wait);
  // Not yet listening: the throw is just over.
  assert(reel.step(1000, line(0x17, 100, false, 6), true) == Step::wait);
  assert(reel.step(1016, line(0x17, 99), true) == Step::press);
  assert(reel.step(1032, line(0x17, 98), false) == Step::wait);
}

static void a_line_on_which_nothing_bites_comes_in_at_once() {
  Reel reel;
  assert(reel.step(1000, line(7, 0, true), true) == Step::press);
}

static void a_request_ends_when_the_human_reels_or_gets_up() {
  Reel human;
  assert(human.step(1000, line(7), true) == Step::wait);
  assert(human.step(1016, line(0x3d, 80, false, 9), true) == Step::wait); // an empty line
  assert(human.step(5000, line(0x1f, 100, false, 9), true) == Step::human_reeled);
  // Asked for while a fish is coming in: it is for the next line.
  Reel next;
  assert(next.step(1000, line(0x1f, 100, false, 9), true) == Step::wait);
  assert(next.step(6000, line(0x35, 60, false, 9), true) == Step::wait);
  assert(next.step(9000, line(0x15, 50), true) == Step::press);
  Reel up;
  assert(up.step(1000, line(0, 0, false, 0x14), true) == Step::not_fishing);
}

static void a_press_the_game_ignores_is_given_up_after_a_second() {
  Reel ignored;
  assert(ignored.step(1000, line(0x17, 180), true) == Step::press);
  assert(ignored.step(2000, line(0x17, 120), true) == Step::press);
  assert(ignored.step(2001, line(0x17, 119), true) == Step::no_activation);
}

int main() {
  the_phase_follows_the_line_from_the_chair_to_the_catch();
  a_catch_is_named_by_its_model();
  a_request_waits_for_the_bite_and_presses_until_the_game_takes_it();
  a_press_never_comes_at_the_very_end_of_a_bite_nor_without_the_lease();
  a_line_on_which_nothing_bites_comes_in_at_once();
  a_request_ends_when_the_human_reels_or_gets_up();
  a_press_the_game_ignores_is_given_up_after_a_second();
}
