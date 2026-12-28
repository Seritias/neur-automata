#include "two_bodies.hpp"
#include <cassert>

using namespace neur;

static void a_machine_with_two_bodies_is_one_machine() {
  for (const bool first : {false, true})
    for (const bool second : {false, true}) {
      const Body a{0x100, first}, b{0x200, second};
      assert(spare_body(a, b) != spare_body(b, a));
      if (first != second)
        assert(spare_body(a, b) == second); // the shown one stays
    }
  assert(spare_body({0x100, true, true}, {0x200, false, false}));
}

static void it_keeps_its_name_when_the_bodies_change_places() {
  assert(machine_name(0x100, 0x200) == machine_name(0x200, 0x100));
  assert(machine_name(0x300, 0) == 0x300);
}

static void a_boss_is_one_in_either_body() {
  for (const uint32_t body : {0x100, 0x200})
    assert(on_boss_bar(body, {0x100, 0}, {0x200, 0}));
  assert(!on_boss_bar(0x300, {0x100, 0}, {0x200, 0}));
  assert(!on_boss_bar(0, {0x100, 0}, {0, 0}));
}

int main() {
  a_boss_is_one_in_either_body();
  a_machine_with_two_bodies_is_one_machine();
  it_keeps_its_name_when_the_bodies_change_places();
}
