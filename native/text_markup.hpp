#pragma once

#include <string>
#include <string_view>

namespace niero {

// True when `text` holds nothing but <...> tags, whitespace and control bytes.
// (Live: a voiced radio line is stored as "<VO_..._pod042>\x07Text".)
constexpr bool only_markup(std::string_view text) {
  bool in_tag = false;
  for (const char c : text) {
    if (in_tag) {
      in_tag = c != '>';
    } else if (c == '<') {
      in_tag = true;
    } else if (c != ' ' && static_cast<unsigned char>(c) >= 0x20) {
      return false;
    }
  }
  return !in_tag;
}

// ASCII-only rendering of raw bytes for diagnostics: other bytes become \xNN.
inline std::string printable(std::string_view text, size_t limit) {
  static constexpr char hex[] = "0123456789abcdef";
  std::string out;
  for (const char c : text.substr(0, limit)) {
    const auto byte = static_cast<unsigned char>(c);
    if (byte >= 0x20 && byte < 0x7f && byte != '\\') {
      out += c;
    } else {
      out += "\\x";
      out += hex[byte >> 4];
      out += hex[byte & 15];
    }
  }
  return out;
}

} // namespace niero
