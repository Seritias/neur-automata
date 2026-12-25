#pragma once

#include "location.hpp"
#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace neur {

struct FailableQuest {
  std::string_view name;           // in English, like the notice
  std::array<uint32_t, 5> failed{}; // the scene flags that each say it has failed, then zeros
};

// Every quest whose scripts have a FAIL state. A quest has one state at a time, so the
// flag is gone again when the quest is taken up once more. Robo Dojo is five quests.
inline constexpr std::array failable_quests{
    FailableQuest{"Family Squabble", {crc32("q040/FAIL_1"), crc32("q040/FAIL_2")}},
    FailableQuest{"Robo Dojo",
                  {crc32("q100/FAIL_1"), crc32("q101/FAIL_1"), crc32("q102/FAIL_1"),
                   crc32("q103/FAIL_1"), crc32("q104/FAIL_1")}},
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

} // namespace neur
