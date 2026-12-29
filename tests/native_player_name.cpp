#include "addresses.hpp"
#include "player_name.hpp"
#include <algorithm>
#include <cassert>

int main() {
  using neur::without_name;
  // The game's texts that hold the player's name.
  assert(without_name("Testname", "Testname").empty());
  assert(without_name("Start with the name \"Testname\"?", "Testname") ==
         "Start with the name \"\"?");
  assert(without_name("Do you, faithful player Testname,", "Testname") ==
         "Do you, faithful player,");
  assert(without_name("You, Testname, faithful player of this title,", "Testname") ==
         "You, faithful player of this title,");
  // Any other text stays as it is.
  assert(without_name("Load this save file?", "ad") == "Load this save file?");
  assert(without_name("Load this save file?", "") == "Load this save file?");
  // No text that the adapter reads comes from a place that it skips.
  for (const auto caller : neur::build_26534214.name_callers)
    assert(neur::text_channel(neur::build_26534214, caller) == neur::TextChannel::none);
}
