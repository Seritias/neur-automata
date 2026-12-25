#include "documents.hpp"

#include <cassert>

int main() {
  using namespace neur::documents;
  // What the game's own hash function returns for these names, run in an emulator.
  assert(title_key("050_010") == 0x07c4ba69u);
  assert(body_key("050_010") == 0x2a137eb9u);
  assert(text_key("q680/FAIL_2") == 0x10ff9e0eu);

  static_assert(valid_id("050_010"));
  static_assert(!valid_id(""));
  static_assert(!valid_id("050-010"));
  static_assert(!valid_id("050_0100"));
  static_assert(!valid_id("05a_010"));
  return 0;
}
