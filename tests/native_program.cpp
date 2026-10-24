#include "../native/program_state.hpp"
#include <cassert>
#include <cmath>

int main() {
  using namespace neur::program;
  Binding bound{7, 20, 41, 0x1000, 0x2000, 0x3000};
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
  changed.target++;
  assert(!same_queued_order(bound, changed)); // Focus cannot retarget request.
  changed = bound;
  changed.pod++;
  assert(!same_queued_order(bound, changed));

  changed = bound;
  changed.revision++;
  changed.nonce = 0;
  changed.target = 0;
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

  assert(!sent_timed_out(1800, 1000));
  assert(sent_timed_out(1801, 1000)); // Ignored edge terminates; no retry.
  assert(sent_decision(true, true, true, false, false, true) ==
         SentDecision::activated); // Game accepted before a later hold/target loss.
  assert(sent_decision(true, false, true, false, true, false) ==
         SentDecision::order_changed);
  assert(sent_decision(true, false, true, true, false, false) ==
         SentDecision::target_lost);
  assert(sent_decision(false, true, true, true, true, false) ==
         SentDecision::ownership_lost); // Never attribute another Pod's action.

  // One injected press follows the game's decrement; a new human press
  // cannot refresh it, and a game-side consume immediately ends it.
  auto buffer = natural_buffer(20, 20, 19);
  assert(buffer == 19);
  buffer = natural_buffer(buffer, 19, 18);
  assert(buffer == 18);
  buffer = natural_buffer(buffer, 18, 20);
  assert(buffer == 17);
  assert(natural_buffer(buffer, 0, 20) == 0); // Consumed, then human refresh.
  assert(natural_buffer(0, 20, 20) == 0);

  assert(defer_new_primary(true, false, true));  // Simultaneous new starts.
  assert(!defer_new_primary(true, true, true));  // Already firing is retained.
  assert(!defer_new_primary(true, false, false)); // Resume after result.
  assert(!defer_new_primary(false, false, true)); // Program without primary.
}
