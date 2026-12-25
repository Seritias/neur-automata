#include "quests.hpp"

#include <cassert>
#include <set>

static bool failed(std::string_view notice, std::set<uint32_t> set) {
  return neur::quest_failed(notice, [&](uint32_t flag) { return set.contains(flag); });
}

int main() {
  // The state in a save that was made after the parade had failed.
  constexpr auto parade = neur::crc32("q680/FAIL_2");
  static_assert(parade == 0xceed5de2u);
  assert(failed("\"Parade Escort\" updated!", {parade}));
  assert(!failed("\"Parade Escort\" updated!", {neur::crc32("q680/RUN_1")}));
  assert(!failed("\"Parade Escort\" accepted.", {parade}));
  assert(!failed("\"Parade Escort\" complete.", {parade}));
  assert(!failed("Reported \"Parade Escort\".", {parade}));
  assert(!failed("\"The Wandering Couple\" updated!", {parade}));
  assert(!failed("\" updated!", {parade}));
  // The notice as the game writes it.
  assert(failed("\"Robo Dojo—Red and White Belt\" updated!", {neur::crc32("q103/FAIL_1")}));
  assert(failed("\"Robo Dojo—Brown Belt\" updated!", {neur::crc32("q101/FAIL_1")}));
  assert(!failed("\"Robo Dojo—Red Belt\" updated!", {neur::crc32("q103/FAIL_1")}));
  return 0;
}
