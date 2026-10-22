#include "game_ray.hpp"

#include <cassert>

int main() {
  // The game requires a 16-byte aligned `from`; the Hit buffer is 0x60 bytes.
  static_assert(alignof(neur::ray::Vec4) == 16);
  static_assert(alignof(neur::ray::Hit) == 16);
  assert(neur::ray::pod_bullet.include == 0xff000040u);
  assert(neur::ray::pieces(0) == 1);
  assert(neur::ray::pieces(8) == 1);
  assert(neur::ray::pieces(8.01f) == 2);
  assert(neur::ray::pieces(80) == 10);
  return 0;
}
