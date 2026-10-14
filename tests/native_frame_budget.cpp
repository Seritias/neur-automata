#include "frame_budget.hpp"

#include <cassert>
#include <vector>

int main() {
  using niero::newest_within;
  assert(newest_within({}, 100) == 0);
  const std::vector<size_t> three{10, 20, 30};
  assert(newest_within(three, 62) == 3); // 10 + 20 + 30 plus two commas
  assert(newest_within(three, 61) == 2);
  assert(newest_within(three, 30) == 1);
  assert(newest_within(three, 29) == 0);
  assert(newest_within(three, 0) == 0);
  const std::vector<size_t> old_line_is_huge{5000, 10, 10};
  assert(newest_within(old_line_is_huge, 25) == 2); // the oldest row goes first
  // Worst case from the live caps: 32 lines of 500 wide characters, each up
  // to 1500 bytes of UTF-8 plus id and speaker, against what 128 enemy rows
  // and the fixed fields leave of the 64 KiB frame.
  const std::vector<size_t> worst(32, 1566);
  const size_t budget = niero::frame_limit - 128 * 261 - 3072;
  const size_t kept = newest_within(worst, budget);
  assert(kept > 0 && kept < 32);
  assert(kept * 1566 + kept - 1 <= budget);
  assert((kept + 1) * 1566 + kept > budget);
  return 0;
}
