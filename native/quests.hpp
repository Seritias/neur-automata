#pragma once

#include "documents.hpp"
#include <array>
#include <cstdint>
#include <cstdio>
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

// A row of the game's list of quests. The state of each stands in the save's data, in the same
// order, and changes with the scene flags: with "q680/RUN_1", for example, the parade is
// accepted (function 3f1c60). A save, a load and a new game carry it along.
struct QuestRow {
  int32_t id{};
  char flag[28]{}; // "q680"
  int32_t kind{};
  int32_t done_notice{}; // what the game says when it is done: 1 "complete", 2 "Reported"
  int32_t finished_notice{};
  int32_t story{}; // a part of the main story, which has no notices
  int32_t unused{};
};
static_assert(sizeof(QuestRow) == 0x34);
inline constexpr uintptr_t quest_rows = 68;
constexpr uintptr_t quest_state_at(uintptr_t row) {
  return (row < 66 ? 0x38400 : 0x3856c) + row * sizeof(int32_t);
}

// The key of its name in English, the language of the notices. One quest has a name of its
// own there (8c9ce0).
inline uint32_t quest_name_key(int32_t id) {
  char name[32];
  snprintf(name, sizeof(name), "PAUSE_QUEST_NAME_q%03d%s", static_cast<int>(id),
           id == 20 ? "_US" : "");
  return documents::text_key(name);
}
inline constexpr uint32_t quest_name_group = 0x18;

// What has become of a quest in this save, in the words of the notices, or null when it was
// never accepted. The states: 1 CLR, 2 DONE, 3 END, 4 FIN, 100 + n RUN_n, 200 + n FAIL_n.
constexpr const char *quest_status(const QuestRow &quest, int32_t state) {
  if (state > 200)
    return "failed";
  if (state == 4 || (state == 2 && quest.done_notice == 1))
    return "complete";
  return state == 1 || state == 2 || state > 100 ? "accepted" : nullptr;
}

} // namespace neur
