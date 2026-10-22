#include "moments.hpp"

#include <cassert>

using neur::DodgeWatch;

int main() {
  // A perfect dodge seen directly, counted once while it lasts.
  DodgeWatch dodge;
  assert(!dodge.update(0x12));
  assert(dodge.update(0x13));
  assert(!dodge.update(0x13));
  assert(!dodge.update(0x24));
  assert(!dodge.update(0));
  // 0x13 missed between polls: the counter attack right after a dodge gives it away.
  assert(!dodge.update(0x12));
  assert(dodge.update(0x24));
  assert(!dodge.update(0));
  // Chained perfect dodges each count.
  assert(dodge.update(0x13));
  assert(!dodge.update(0x12));
  assert(dodge.update(0x13));
  assert(!dodge.update(0x24));
  assert(dodge.update(0x13));
  // An ordinary dodge alone is not news.
  assert(!dodge.update(0x12));
  assert(!dodge.update(0));
  return 0;
}
