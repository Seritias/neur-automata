#pragma once

#include <cstddef>
#include <string_view>

namespace neur {

// The letters that the game has an italic and a bold form of, in the order of its table,
// ExtraStyleFont.bxm in coreui.dat. For <i> and <b> in a text it draws those forms, which
// are characters of their own: italic ones from E400 on and bold ones from E600 on.
inline constexpr std::u16string_view styled_letters =
    u" !\"#$%&'()*+,,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`"
    u"abcdefghijklmnopqrstuvwxyz{|}~¡¢£¤¥¦§¨©ª«¬®¯°±²³´µ¶··¸¹º»¼½¾¿"
    u"ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖ×ØÙÚÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõö÷øùúûüýþÿ"
    u"ŒœŠšŸƒˆ˜–—‘“”„†‡•…‰‹›™";
static_assert(styled_letters.size() == 0xd5);

constexpr char16_t plain_letter(char16_t c) {
  for (const char16_t first : {u'\xe400', u'\xe600'})
    if (c >= first && static_cast<size_t>(c - first) < styled_letters.size())
      return styled_letters[c - first];
  return c;
}

// The longest text of one draw that the adapter reads. The longest page of the game's
// text screens has 798 characters, in French.
inline constexpr size_t drawn_text_limit = 1000;

} // namespace neur
