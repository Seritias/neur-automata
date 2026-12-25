#include "fishing.hpp"

#include <cassert>
#include <string>

using namespace neur::fishing;

static Line line(int32_t state, float left = 0, bool missed = false, uint32_t step = 7) {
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

int main() {
  the_phase_follows_the_line_from_the_chair_to_the_catch();
  a_catch_is_named_by_its_model();
}
