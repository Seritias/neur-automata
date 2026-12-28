#include "speakers.hpp"

#include <cassert>

using neur::SpeakerLog;
using neur::SpeakerRecord;

int main() {
  // zlib.crc32(code.lower()) & 0x7fffffff
  assert(neur::charname_hash("a9s") == 0x71dcd539u);
  assert(neur::charname_hash("A9S") == 0x71dcd539u);
  assert(neur::charname_hash("pascal") == 0x154bff01u);
  assert(neur::charname_hash(std::string(0x80, 'a')) == 0);

  assert(neur::speaker_code("M1050_S0197_G0010_300_n02", "") == "n02");
  assert(neur::speaker_code("M1050_S0197_G0010_300_n02", "villager") == "villager");
  assert(neur::speaker_code("plain", "") == "");

  // The Prologue's first Pod line hides its speaker.
  SpeakerRecord pod{0, 40, true, true, "(pod042)", ""};
  assert(neur::spoken_speaker(pod) == "");
  SpeakerRecord nines{40, 90, true, false, "a9s", "9S"};
  assert(neur::spoken_speaker(nines) == "9S");
  SpeakerRecord machine{90, 120, true, false, "n02", ""};
  assert(neur::spoken_speaker(machine) == "n02");
  SpeakerRecord nobody{90, 120, true, false, "unknown", "-"};
  assert(neur::spoken_speaker(nobody) == "");
  assert(neur::english_code("vw") == "simone" && neur::english_code("a9s") == "a9s");
  SpeakerRecord literal{120, 150, false, false, "", ""};
  assert(neur::spoken_speaker(literal) == "");
  SpeakerRecord hidden_code{150, 170, true, false, "(adam)", ""};
  assert(neur::spoken_speaker(hidden_code) == "");

  SpeakerLog log;
  log.add(pod);
  log.add(nines);
  // A long message spans pages: every page cursor inside it finds it.
  assert(log.find(0)->code == "(pod042)");
  assert(log.find(39)->code == "(pod042)");
  assert(log.find(60)->name == "9S");
  assert(log.find(90) == nullptr);
  // The window's buffer was reset: older records no longer apply.
  log.add({0, 30, true, false, "a2", "A2"});
  assert(log.find(35) == nullptr);
  assert(log.find(10)->name == "A2");
  return 0;
}
