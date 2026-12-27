#include "lock_on.hpp"
#include <cassert>

using namespace neur::lock_on;

static void the_level_changes_only_between_its_two_values() {
  assert(change(true, hard) == never);
  assert(change(false, never) == hard);
  assert(!change(true, never) && !change(false, hard)); // right already
  assert(change(true, very_hard, very_hard) == never);
  assert(change(false, never, very_hard) == very_hard);
  // No difficulty of the game (0 to 3) reaches the lifted level.
  static_assert(never > 3);
}

static void a_byte_somebody_else_wrote_is_left_alone() {
  for (int byte = 0; byte < 256; ++byte)
    if (byte != hard && byte != never)
      assert(!change(true, static_cast<uint8_t>(byte)) &&
             !change(false, static_cast<uint8_t>(byte)));
}

static void only_a_lease_on_hard_or_very_hard_lifts_it() {
  for (int32_t difficulty = 0; difficulty <= 3; ++difficulty) {
    assert(lift(true, difficulty) == (difficulty >= 2));
    assert(!lift(false, difficulty));
  }
  assert(!lift(true, std::nullopt) && !lift(true, -1) && !lift(true, 4));
}

int main() {
  only_a_lease_on_hard_or_very_hard_lifts_it();
  the_level_changes_only_between_its_two_values();
  a_byte_somebody_else_wrote_is_left_alone();
}
