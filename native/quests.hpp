#pragma once

#include "location.hpp"
#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace neur {

struct FailableQuest {
  std::string_view name;           // in English, like the notice
  std::array<uint32_t, 4> failed{}; // the scene flags that each say it has failed, then zeros
};

// Every quest whose scripts have a FAIL state. A quest has one state at a time, so the
// flag is gone again when the quest is taken up once more.
inline constexpr std::array failable_quests{
    FailableQuest{"Family Squabble", {crc32("q040/FAIL_1"), crc32("q040/FAIL_2")}},
    // The names have an em dash.
    FailableQuest{"Robo Dojo\xe2\x80\x94" "White Belt", {crc32("q100/FAIL_1")}},
    FailableQuest{"Robo Dojo\xe2\x80\x94" "Brown Belt", {crc32("q101/FAIL_1")}},
    FailableQuest{"Robo Dojo\xe2\x80\x94" "Black Belt", {crc32("q102/FAIL_1")}},
    FailableQuest{"Robo Dojo\xe2\x80\x94" "Red and White Belt", {crc32("q103/FAIL_1")}},
    FailableQuest{"Robo Dojo\xe2\x80\x94" "Red Belt", {crc32("q104/FAIL_1")}},
    FailableQuest{"Lost Girl", {crc32("q110/FAIL_1")}},
    FailableQuest{"Resistance Disappearance", {crc32("q140/FAIL_2")}},
    FailableQuest{"Jackass's Research",
                  {crc32("q150/FAIL_3"), crc32("q150/FAIL_7"), crc32("q150/FAIL_11"),
                   crc32("q150/FAIL_15")}},
    FailableQuest{"Parade Escort", {crc32("q680/FAIL_2")}},
};

// Whether the quest of this notice has failed. The game's own notice then says no more
// than "updated!". is_set(flag) reads one scene flag.
template <class IsSet> bool quest_failed(std::string_view notice, IsSet is_set) {
  for (const auto &quest : failable_quests)
    if (notice == '"' + std::string(quest.name) + "\" updated!")
      for (const uint32_t flag : quest.failed)
        if (flag && is_set(flag))
          return true;
  return false;
}

// The fights of the desert arena that have a rule of their own. The arena's script sets the
// flag before the fight and takes it back after it.
struct ArenaTrial {
  std::string_view name; // as in the snapshot
  uint32_t flag;
};
inline constexpr std::array arena_trials{
    ArenaTrial{"no_pod", crc32("q092_trial/1")},    ArenaTrial{"no_dodge", crc32("q092_trial/2")},
    ArenaTrial{"in_time", crc32("q092_trial/3")},   ArenaTrial{"dark", crc32("q092_trial/4")},
    ArenaTrial{"off_ground", crc32("q092_trial/5")}, ArenaTrial{"unhurt", crc32("q092_trial/6")},
    ArenaTrial{"count", crc32("q092_trial/EX")},
};

} // namespace neur
