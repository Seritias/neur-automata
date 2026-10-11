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
  // Captured live from the radio window (A2 and Pod 042 banter).
  const std::string radio =
      "<VO_M3010_S0020_G0210_001_pod042>\x07Thirty seconds have passed.\r"
      "<VOIN_010_M3010_S0020_G0220_001_pod042>\x07Proposal: Unit A2 should state her "
      "intentions.\r<VO_M3010_S0020_G0230_001_a2>\x07" "Damn it, stop!\rMy king... My king...";
  assert(niero::voice_speaker(radio, radio.find("Thirty")) == "pod042");
  assert(niero::voice_speaker(radio, radio.find("Proposal")) == "pod042");
  assert(niero::voice_speaker(radio, radio.find("Damn")) == "a2");
  assert(niero::voice_speaker(radio, radio.find("My king")).empty());
  assert(niero::voice_speaker("no tags here", 3).empty());
  return 0;
}
