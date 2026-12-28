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
  assert(ready.shooting_section && ready.burst_ready && fire_allowed(ready));

  // Without a flight unit there is nothing to fire.
  auto p = flying();
  p.shooting_section = 0;
  assert(!has_guns(state(p)) && !state(p).burst_ready && !fire_allowed(state(p)));
  // Free flight has the guns, whatever the human does there, and no burst.
  p.free_flight = 1;
  p.action = 0x75;
  assert(has_guns(state(p)) && fire_allowed(state(p)) && !state(p).burst_open);

  // The burst needs the cooldown over and both of the game's locks clear.
  p = flying();
  p.cooled_down = false;
  assert(!state(p).burst_ready && state(p).burst_open && fire_allowed(state(p)));
  p = flying();
  p.program_blocker = 1;
  assert(!state(p).burst_ready);
  p = flying();
  p.burst_lock = 1;
  assert(!state(p).burst_ready && !state(p).burst_open);

  // Moving and already firing are fine; the human's melee (0x88) and evade
  // (0x87), and a running burst, are left alone in form 0. The burst stays
  // ready: a queued press waits for them to end.
  for (const int32_t action : {action_moving, action_firing}) {
    p = flying();
    p.action = action;
    assert(between_moves(action) && fire_allowed(state(p)));
  }
  for (const int32_t action : {0x87, 0x88, action_burst}) {
    p = flying();
    p.action = action;
    assert(!between_moves(action) && !fire_allowed(state(p)) && state(p).burst_ready);
  }
  // Form 1 fires without an action change, so a melee does not hold its fire.
  p = flying();
  p.form = 1;
  p.action = 0x88;
  assert(fire_allowed(state(p)));
  return 0;
}
