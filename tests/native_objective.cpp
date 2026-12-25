#include "objective.hpp"
#include <cassert>

using namespace neur::objective;

int main() {
  assert(!shown(-1) && !shown(0) && shown(1) && !shown(10000));
  // Lower case and four digits, as the game hashes the name.
  assert(text_key(40) == (neur::crc32("core_main_scenario_text_0040") & 0x7fffffff));
  assert(text_group(40) == 0 && text_group(90) == 0);
  assert(text_group(41) == 0x18 && text_group(100) == 0x18);
}
