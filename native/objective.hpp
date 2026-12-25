#pragma once

#include "documents.hpp"
#include <cstdint>
#include <cstdio>
#include <string>

// The current objective of the main scenario. The game keeps its number with the save, so
// a retry from a checkpoint brings back the checkpoint's. The pause menu shows the text of
// that number (921da0), and so does the HUD when the number changes (9aa030).
namespace neur::objective {

// Whether the game shows a text for this number.
constexpr bool shown(int32_t id) { return id > 0 && id <= 9999; }

inline uint32_t text_key(int32_t id) {
  char name[40];
  snprintf(name, sizeof(name), "CORE_MAIN_SCENARIO_TEXT_%04d", static_cast<int>(id));
  return documents::text_key(name);
}

// The group of the game's texts that holds it (86f7d0).
constexpr uint32_t text_group(int32_t id) {
  switch (id) {
  case 40: case 50: case 60: case 70: case 80: case 90: return 0;
  default: return 0x18;
  }
}

} // namespace neur::objective
