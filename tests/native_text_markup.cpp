#include "text_markup.hpp"

#include <cassert>
#include <string>

int main() {
  using niero::only_markup;
  assert(only_markup(""));
  assert(only_markup("\n<br>  <col=1>"));
  assert(only_markup("\x07")); // the separator after a voice tag, seen live
  assert(!only_markup("Pod 042: Proposal\n"));
  assert(!only_markup("<br>earlier line<br>"));
  assert(!only_markup("<unterminated"));
  assert(niero::printable(std::string("a\0b\n\xe2\\", 6), 10) == "a\\x00b\\x0a\\xe2\\x5c");
  assert(niero::printable("abcdef", 3) == "abc");
  return 0;
}
