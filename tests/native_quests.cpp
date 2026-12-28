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

  // What the game's list of quests says, by the state in the save.
  const neur::QuestRow girl{.id = 110, .flag = "q110", .done_notice = 1},
      parade_row{.id = 680, .flag = "q680", .done_notice = 2, .finished_notice = 1};
  const auto status = [](const neur::QuestRow &row, int32_t state) {
    const char *text = neur::quest_status(row, state);
    return std::string(text ? text : "");
  };
  assert(status(girl, -1).empty() && status(girl, 101) == "accepted");
  assert(status(girl, 201) == "failed" && status(girl, 2) == "complete");
  // Done, but it is only complete once it has been reported.
  assert(status(parade_row, 2) == "accepted" && status(parade_row, 4) == "complete");
  assert(neur::quest_state_at(65) == 0x38504 && neur::quest_state_at(66) == 0x38674);
  return 0;
}
