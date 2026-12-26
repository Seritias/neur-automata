#include "hacking.hpp"

#include <cassert>
#include <string_view>

using namespace neur::hacking;

int main() {
  constexpr uint32_t running = 0xc8000000; // at rest, started by the player, minigame ran
  const Hack failed{running, 6, -1, 0, -1, 0x1234, true};
  assert(counts(failed));
  auto outcome = [](Hack hack, Effect effect) { return std::string_view(result(hack, effect).outcome); };
  // An HP the machine lost meanwhile does not make a failure a success.
  assert(outcome(failed, {100, 40}) == "failed");

  // Not a machine that 9S hacked: Simone's hack, the story's, a stage that did not load,
  // and one after which the game leaves the machine alone.
  auto other = failed;
  other.flags &= ~started_by_player;
  assert(!counts(other));
  other = failed, other.story = 4;
  assert(!counts(other));
  // A locked chest, 9S himself, or a door, which leaves no target.
  other = failed, other.em_base = false;
  assert(!counts(other));
  other = failed, other.phase = 3;
  assert(!counts(other));
  other = failed, other.sta2 = sta2_no_effect;
  assert(!counts(other));

  Hack won{running | succeeded, 6, -1, 0, detonate, 0x1234, true};
  assert(counts(won));
  assert(outcome(won, {100, 40}) == "detonated" && !result(won, {100, 40}).destroyed);
  assert(outcome(won, {100, -20}) == "detonated" && result(won, {100, -20}).destroyed);
  assert(outcome(won, {100, 100}) == "succeeded");
  assert(outcome(won, {}) == "succeeded" && !result(won, {}).destroyed);
  won.option = subjugate; // which gives it its HP back
  assert(outcome(won, {40, 100, true, false}) == "subjugated");
  assert(outcome(won, {40, 40}) == "succeeded");
  won.option = remote_control;
  assert(outcome(won, {100, 500, false, true}) == "controlled");
  assert(outcome(won, {100, 100}) == "succeeded");
  won.option = -1;
  assert(outcome(won, {100, 0}) == "succeeded" && result(won, {100, 0}).destroyed);
}
