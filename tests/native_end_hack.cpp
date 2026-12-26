#include "end_hack.hpp"

#include <cassert>

using namespace neur::end_hack;

int main() {
  constexpr Minigame played{started_by_player | running, playing, -1, ship};
  static_assert(!refusal(played));

  // At rest the phase is the same as during play.
  assert(refusal({0, playing, -1, ship}));
  // The ship is not there yet, or the end has begun.
  assert(refusal({started_by_player | running, playing, -1, 0}));
  assert(refusal({started_by_player | running, ending, -1, ship}));
  // The story's hacking, and Simone's.
  assert(refusal({started_by_player | running, playing, 4, ship}));
  assert(refusal({running, playing, -1, ship}));
}
