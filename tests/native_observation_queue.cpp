#include "observation_queue.hpp"
#include <cassert>
#include <cstring>

int main() {
  niero::ObservationQueue queue;
  niero::Observation row;
  row.tick_ms = 100;
  row.caller_rva = 42;
  std::strcpy(row.text, "hello");
  std::strcpy(row.outcome, "unknown_caller");
  assert(queue.try_push(row));
  row.tick_ms = 300;
  assert(queue.try_push(row));
  assert(queue.deduped() == 1);
  niero::Observation out;
  assert(queue.try_pop(out));
  assert(out.repeat_count == 2 && out.first_tick_ms == 100 && out.tick_ms == 300);
  row.tick_ms = 500;
  assert(queue.try_push(row)); // Recent cache survives drain.
  assert(!queue.try_pop(out));
  assert(queue.deduped() == 2);
  for (size_t i = 0; i < niero::ObservationQueue::low_capacity; ++i) {
    row.tick_ms = 3000;
    row.caller_rva = static_cast<uint32_t>(i + 1);
    assert(queue.try_push(row));
  }
  row.caller_rva = 999;
  assert(!queue.try_push(row));
  assert(queue.dropped() == 1);
  std::strcpy(row.outcome, "promoted");
  assert(queue.try_push(row)); // Reserved high-priority space.
  assert(queue.try_pop(out) && std::strcmp(out.outcome, "promoted") == 0);
}
