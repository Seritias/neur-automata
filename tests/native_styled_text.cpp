#include "styled_text.hpp"

#include <cassert>
#include <string>

static std::u16string plain(std::u16string text) {
  for (auto &c : text)
    c = neur::plain_letter(c);
  return text;
}

int main() {
  // As recorded on the text screens of ending D, 26-12.
  assert(plain(u"It fires an \xe442\xe453\xe44c.") == u"It fires an ark.");
  assert(plain(u"Who have I been \xe44d\xe44a\xe457\xe44a\xe44f\xe448 for?") ==
         u"Who have I been living for?");
  assert(plain(u"It's so \xe458\xe442\xe453\xe44e.") == u"It's so warm.");
  // The ends of the table, in italics and in bold, and one of the letters after ASCII.
  assert(plain(u"\xe400\xe422\xe4a8\xe4d4") == u" Aé™" && plain(u"\xe600\xe622\xe6d4") == u" A™");
  // Pictures, such as the one of a body on the map, and what is garbled on purpose stay.
  for (const auto *text : {u"a corpse \xe0eb.", u"\xe3ff\xe4d5\xe5ff\xe6d5", u"the □◆£ ¢%th one"})
    assert(plain(text) == text);
}
