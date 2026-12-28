#include "flight.hpp"

#include <cassert>
#include <initializer_list>

using namespace neur::flight;

static PlayerFields flying() {
  PlayerFields p;
  p.shooting_section = 1;
  p.action = action_flying;
  p.cooled_down = true;
  return p;
}

int main() {
  const auto ready = state(flying());
  assert(ready.shooting_section && ready.burst_ready);

  // Without a flight unit there is nothing to fire.
  auto p = flying();
  p.shooting_section = 0;
  assert(!has_guns(state(p)) && !state(p).burst_ready);
  // Free flight has the guns and no burst.
  p.free_flight = 1;
  assert(has_guns(state(p)) && !state(p).burst_open);

  // The burst needs the cooldown over and both of the game's locks clear.
  p = flying();
  p.cooled_down = false;
  assert(!state(p).burst_ready && state(p).burst_open && has_guns(state(p)));
  p = flying();
  p.program_blocker = 1;
  assert(!state(p).burst_ready);
  p = flying();
  p.burst_lock = 1;
  assert(!state(p).burst_ready && !state(p).burst_open);

  // A press of the burst goes between the human's moves. Their next strike waits for it and
  // an evade does not, and the guns fire on through both.
  for (const int32_t action : {action_flying, action_moving, action_firing})
    assert(between_moves(action) && burst_before_strike(action));
  // An evade that the human pressed during a strike goes first.
  assert(takes_burst(action_flying, 0) && !takes_burst(action_flying, 1));
  for (const int32_t action : {0x88, 0x89, 0x8a})
    assert(!between_moves(action) && burst_before_strike(action));
  for (const int32_t action : {0x87, action_burst})
    assert(!between_moves(action) && !burst_before_strike(action));
  return 0;
}
