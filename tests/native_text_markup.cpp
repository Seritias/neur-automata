#include "text_markup.hpp"

#include <cassert>

int main() {
  using niero::only_markup;
  assert(only_markup(""));
  assert(only_markup("\n<br>  <col=1>"));
  assert(!only_markup("Pod 042: Proposal\n"));
  assert(!only_markup("<br>earlier line<br>"));
  assert(!only_markup("<unterminated"));
  return 0;
}
