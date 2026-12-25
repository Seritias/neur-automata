#pragma once

#include "location.hpp"
#include <cstdint>
#include <string>
#include <string_view>

namespace neur::documents {

// The window that shows a document the player finds, such as a memo or a report. The
// pause menu's archive shows the same documents through other code.
inline constexpr uintptr_t window_row = 0x320; // which row of the documents' table
inline constexpr uintptr_t row_size = 0x18;    // a row begins with a pointer to the id
inline constexpr int32_t row_limit = 60;

// The groups of the game's texts that hold the titles and the texts.
inline constexpr uint32_t title_group = 0x18, text_group = 0x1a;

// Characters of one text at most. The longest one in English has 2685.
inline constexpr size_t text_limit = 6000;

// Whether this is a document's id, such as "050_010".
constexpr bool valid_id(std::string_view id) {
  if (id.size() != 7 || id[3] != '_')
    return false;
  for (size_t i = 0; i < id.size(); ++i)
    if (i != 3 && (id[i] < '0' || id[i] > '9'))
      return false;
  return true;
}

// The game's key of a text (14c310): the CRC-32 of its lower-case name without the top bit.
inline uint32_t text_key(std::string name) {
  for (char &c : name)
    if (c >= 'A' && c <= 'Z')
      c += 'a' - 'A';
  return crc32(name) & 0x7fffffff;
}
// What the game says when the player has got the plug-in chips of an earlier body back.
inline constexpr char body_recovered_text[] = "HUD_CORP_DIALOG_05";
inline constexpr uint32_t body_recovered_group = 0x19;
inline uint32_t title_key(std::string_view id) {
  return text_key("CORE_ARCHIVE_" + std::string(id));
}
inline uint32_t body_key(std::string_view id) {
  return text_key("PAUSE_ARCHIVE_" + std::string(id));
}

} // namespace neur::documents
