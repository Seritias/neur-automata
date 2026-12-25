#include "probe.hpp"
#include <cassert>

using namespace neur::probe;

static void change_gate() {
  // A timer is compared in steps, so one line a step.
  assert(quantise(1.49, 0.5) == 2 && quantise(1.5, 0.5) == 3 && quantise(-0.1, 0.5) == -1);
  assert(quantise(0.3, 0.1) == 3);
  assert(quantise(std::nan(""), 1) == quantise(INFINITY, 1));
  ChangeGate gate;
  assert(gate.due({1, 2}, 1000, 100));
  assert(!gate.due({1, 2}, 5000, 100)); // unchanged
  assert(gate.due({1, 3}, 5000, 100));
  assert(!gate.due({1, 4}, 5050, 100) && !gate.due({1, 4}, 5099, 100)); // too soon
  assert(gate.due({1, 4}, 5100, 100)); // the change that waited is reported
}

int main() {
  change_gate();
}
