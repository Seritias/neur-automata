#pragma once

#include <array>
#include <cstdint>
#include <cstring>
#include <optional>
#include <string>
#include <string_view>

#include "documents.hpp"

namespace neur::endings {

// Endings by index: 0 is A, 25 is Z.
inline constexpr int32_t count = 26;
constexpr char letter(int32_t index) { return static_cast<char>('A' + index); }

// The card with the title of an ending.
inline constexpr uintptr_t card_index = 0x90;

// The phase of the credits of A to D, how its object stores the route, and where the
// request that starts it holds the name of the subphase.
inline constexpr uint32_t credits_phase = 0xf10, title_screen_phase = 0xf00;
inline constexpr uintptr_t credits_route = 0x140, credits_subphase = 8;

// The phases of the screens after an ending. D's credits also ran in the last one, and
// F to Z have the one between.
constexpr bool shows_ending(uint32_t phase) {
  return phase == credits_phase || phase == 0xf30 || phase == 0xf31;
}

// The ending whose credits begin, or nothing. The other subphases are screens after the
// credits. A save made there starts in the phase again, straight from the title screen.
constexpr std::optional<int32_t> credited(std::string_view subphase, int32_t route,
                                          uint32_t phase_before) {
  if (!phase_before || phase_before == title_screen_phase)
    return std::nullopt;
  if ((subphase == "EndRoll_A" && route == 0) || (subphase == "BackTitle_B" && route == 1) ||
      (subphase == "EndRoll_CD" && (route == 2 || route == 3)))
    return route;
  return std::nullopt;
}

// What shows that the game reached an ending.
enum class Sign { card, credits };
constexpr const char *name(Sign sign) { return sign == Sign::card ? "card" : "credits"; }

struct Seen {
  int32_t index;
  Sign sign;
  uint64_t at; // in milliseconds
};

// Whether a sign belongs to the ending that the other sign has shown already. The same
// sign a second time is the ending reached again.
constexpr bool repeats(const std::optional<Seen> &last, const Seen &now) {
  return last && last->index == now.index && last->sign != now.sign &&
         now.at - last->at < 10 * 60 * 1000;
}

// The texts of the ending screens: the resource's number and its pointer to the file.
inline constexpr uint32_t resource = 0xd;
inline constexpr uintptr_t resource_messages = 0x10;

// The name of a title among those texts, which count from 1.
inline std::string title_name(int32_t index) {
  const int number = index + 1;
  return std::string("CREDIT_END_TITLE_") + static_cast<char>('0' + number / 10) +
         static_cast<char>('0' + number % 10);
}

// A text of an MCD file in memory: the game's format for texts drawn with their own
// glyphs. Every offset counts from the start of the file. `read` copies bytes from an
// address and says whether it could. Lines are joined with a space.
template <class Read>
std::optional<std::u16string> mcd_text(uintptr_t file, uint32_t key, Read read) {
  struct List {
    uint32_t offset, count;
  };
  struct Header {
    List messages, symbols, glyphs, fonts, events;
  };
  struct Event {
    uint32_t key, message;
    char name[32];
  };
  struct Message {
    List texts;
    uint32_t sequence, key;
  };
  struct Text {
    List lines;
    uint32_t vertical, horizontal, font;
  };
  struct Line {
    uint32_t content, padding, length, unknown;
    float below, horizontal;
  };
  struct Symbol {
    uint16_t font;
    char16_t character;
    uint32_t glyph;
  };
  static_assert(sizeof(Header) == 40 && sizeof(Event) == 40 && sizeof(Message) == 16 &&
                sizeof(Text) == 20 && sizeof(Line) == 24 && sizeof(Symbol) == 8);
  constexpr uint32_t list_limit = 4096, content_limit = 512;
  constexpr uint16_t glyph_end = 0x8000, space = 0x8001;
  const auto entry = [&](const List &list, uint32_t index, auto &out) {
    return index < list.count &&
           read(file + list.offset + uintptr_t{index} * sizeof(out), &out, sizeof(out));
  };
  Header header{};
  if (!file || !read(file, &header, sizeof(header)) || header.events.count > list_limit ||
      header.symbols.count > list_limit)
    return std::nullopt;
  Event event{};
  for (uint32_t i = 0;; ++i) {
    if (!entry(header.events, i, event))
      return std::nullopt;
    if (event.key == key)
      break;
  }
  Message message{};
  Text text{};
  if (!entry(header.messages, event.message, message) || !entry(message.texts, 0, text) ||
      text.lines.count > 8)
    return std::nullopt;
  std::u16string result;
  for (uint32_t i = 0; i < text.lines.count; ++i) {
    Line line{};
    std::array<uint16_t, content_limit> content{};
    if (!entry(text.lines, i, line) || !line.length || line.length > content.size() ||
        !read(file + line.content, content.data(), line.length * sizeof(content[0])))
      return std::nullopt;
    if (!result.empty())
      result += u' ';
    // Each glyph is followed by its kerning, and a space by the font.
    for (uint32_t at = 0; at < line.length && content[at] != glyph_end; at += 2) {
      if (content[at] == space) {
        result += u' ';
        continue;
      }
      Symbol symbol{};
      for (uint32_t s = 0;; ++s) {
        if (!entry(header.symbols, s, symbol))
          return std::nullopt;
        if (symbol.glyph == content[at])
          break;
      }
      result += symbol.character;
    }
  }
  if (result.empty())
    return std::nullopt;
  return result;
}

} // namespace neur::endings
