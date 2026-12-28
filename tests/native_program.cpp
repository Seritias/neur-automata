#include "../native/program_state.hpp"
#include <cassert>
#include <cmath>
#include <initializer_list>

int main() {
  using namespace neur::program;
  Binding bound{7, 20, 41, 0x1000, 0x2000};
  assert(fresh_nonce(bound.nonce, 40));
  assert(!fresh_nonce(bound.nonce, 41)); // Repeated leased control cannot fire again.
  assert(!fresh_nonce(40, 41));          // Older nonce cannot replay.
  assert(admit(41, 40, false) == Admission::not_ready);
  assert(admit(41, 41, true) == Admission::duplicate);
  assert(admit(42, 41, true) == Admission::accept);
  // A not-ready request consumes nonce 41. Becoming ready later must not replay it.
  assert(admit(41, 41, true) == Admission::duplicate);

  assert(cooldown_ready(0, 0));
  assert(cooldown_ready(12, 0));
  assert(!cooldown_ready(12, 3));
  assert(!cooldown_ready(-1, 0));
  assert(!cooldown_ready(12, NAN));

  assert(same_queued_order(bound, bound));
  assert(queued_decision(bound, bound, true, true, true, true) ==
         QueuedDecision::keep);
  assert(queued_decision(bound, bound, true, true, true, false) ==
         QueuedDecision::not_ready);
  assert(queued_decision(bound, bound, true, true, false, true) ==
         QueuedDecision::target_lost);
  assert(queued_decision(bound, bound, false, true, true, true) ==
         QueuedDecision::order_changed);
  auto changed = bound;
  changed.nonce = 0;
  assert(!same_queued_order(bound, changed)); // Hold cancels queued work.
  changed = bound;
  changed.revision++;
  assert(!same_queued_order(bound, changed)); // New order cancels queued work.
  changed = bound;
  changed.pod++;
  assert(!same_queued_order(bound, changed));

  changed = bound;
  changed.revision++;
  changed.nonce = 0;
  assert(active_aim_binding(bound, changed)); // Ack clearing nonce keeps beam aim.
  changed.pod++;
  assert(!active_aim_binding(bound, changed));
  changed = bound;
  changed.epoch++;
  assert(!same_queued_order(bound, changed));
  assert(!active_aim_binding(bound, changed));
  assert(fresh_nonce(1, 0)); // New connection resets high water.
  assert(!same_epoch(7, 8)); // Prior-session feedback is not exposed.
  assert(same_epoch(8, 8));
  assert(!same_epoch(0, 8));

  // A Wire says at its catch that it pulls, and otherwise at its end that it has not.
  for (const bool caught : {false, true}) {
    WireThrow wire;
    wire.launch();
    assert(!wire.step(0xa6, 4) && !wire.step(0xa9, 0) && !wire.step(0xa9, 1));
    assert(caught ? wire.step(0xa9, 4) : wire.step(0, 1));
    assert(wire.result == (caught ? WireThrow::Result::pulled : WireThrow::Result::missed));
    assert(!wire.step(6, 0)); // it says so once
  }

  assert(defer_new_primary(true, false, true));  // Simultaneous new starts.
  assert(!defer_new_primary(true, true, true));  // Already firing is retained.
  assert(!defer_new_primary(true, false, false)); // Resume after result.
  assert(!defer_new_primary(false, false, true)); // Program without primary.
}
