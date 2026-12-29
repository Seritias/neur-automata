#pragma once

#include <string>
#include <string_view>

namespace neur {

// The text without this name, so that a recording does not hold it. Of ", <name>," one comma
// goes too. A name inside a longer word stays, and so does a single letter.
inline std::string without_name(std::string text, std::string_view name) {
  if (name.size() < 2)
    return text;
  const auto in_word = [](char c) {
    return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
  };
  size_t at = 0;
  while ((at = text.find(name, at)) != std::string::npos) {
    const size_t end = at + name.size();
    if ((at && in_word(text[at - 1])) || (end < text.size() && in_word(text[end]))) {
      ++at;
      continue;
    }
    size_t from = at;
    if (from && text[from - 1] == ' ')
      --from;
    if (from != at && from && text[from - 1] == ',' && end < text.size() && text[end] == ',')
      --from;
    text.erase(from, end - from);
    at = from;
  }
  return text;
}

} // namespace neur
