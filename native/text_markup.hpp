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

// The speaker code of the voice tag right before the line at `line_at` in a
// radio window buffer. Live: "<VO_..._pod042>\x07Thirty seconds have passed.\r
// <VOIN_010_M3010_S0020_G0220_001_pod042>\x07Proposal: ..." gives "pod042" for
// both lines. An unvoiced line gets "" rather than an earlier line's speaker.
inline std::string voice_speaker(std::string_view buffer, size_t line_at) {
  const auto tag = buffer.rfind("<VO", line_at);
  if (tag == std::string_view::npos)
    return {};
  const auto end = buffer.find('>', tag);
  if (end == std::string_view::npos || end > line_at || end - tag > 80 ||
      !only_markup(buffer.substr(end + 1, line_at - end - 1)))
    return {};
  const auto id = buffer.substr(tag + 1, end - tag - 1);
  const auto last = id.find_last_of('_');
  return last == std::string_view::npos ? std::string() : std::string(id.substr(last + 1, 24));
}

} // namespace niero
