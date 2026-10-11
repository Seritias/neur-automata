#pragma once

#include <string_view>

namespace niero {

// True when `text` holds nothing but <...> tags and whitespace.
constexpr bool only_markup(std::string_view text) {
  bool in_tag = false;
  for (const char c : text) {
    if (in_tag) {
      in_tag = c != '>';
    } else if (c == '<') {
      in_tag = true;
    } else if (c != ' ' && c != '\t' && c != '\r' && c != '\n') {
      return false;
    }
  }
  return !in_tag;
}

} // namespace niero
