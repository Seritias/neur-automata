#include "probe.hpp"
#include <algorithm>
#include <bit>
#include <cassert>
#include <initializer_list>
#include <sstream>

using namespace neur;
using namespace neur::probe;

using Words = std::array<uint32_t, sizeof(probe::Addresses) / sizeof(uint32_t)>;
constexpr bool every_address_set_once(const probe::Addresses &build) {
  auto words = std::bit_cast<Words>(build);
  std::sort(words.begin(), words.end());
  return words.front() != 0 && std::adjacent_find(words.begin(), words.end()) == words.end();
}
static_assert(every_address_set_once(probe::build_26534214));
static_assert(probe::addresses_for(&neur::build_26534214) == &probe::build_26534214);
static_assert(!probe::addresses_for(nullptr));

static void every_site_has_a_pattern() {
  for (const auto &site : sites) {
    std::istringstream bytes(site.pattern);
    std::vector<std::string> pattern;
    for (std::string byte; bytes >> byte;)
      pattern.push_back(byte);
    assert(pattern.size() >= 16 && pattern.front() != "?");
  }
}

static void choice_holds_the_cursor_and_the_confirm() {
  using Confirm = ChoiceStep::Confirm;
  const ChoiceWindow open{5, 3, 4, 4, 0.0f};
  // No hold, another window state or the game's recorder: untouched.
  for (const auto &step : {choice_step(open, {}, false),
                           choice_step({2, 3, 4, 4, 0.0f}, {true, 1, true}, false),
                           choice_step(open, {true, 1, true}, true)})
    assert(!step.cursor && step.confirm == Confirm::game);
  // Hold back the confirm only.
  auto step = choice_step(open, {true, -1, false}, false);
  assert(!step.cursor && step.confirm == Confirm::refuse);
  // Hold option 2: the cursor is an index from the base.
  step = choice_step(open, {true, 2, false}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 6, 0.0f}, {true, 2, false}, false);
  assert(!step.cursor && step.confirm == Confirm::refuse);
  // Confirm waits for the window's delay.
  step = choice_step({5, 3, 4, 6, 0.3f}, {true, 2, true}, false);
  assert(step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 6, 0.0f}, {true, 2, true}, false);
  assert(!step.cursor && step.confirm == Confirm::accept);
  // The first cursor write of a menu shows for a frame before any confirm.
  step = choice_step({5, 3, 4, -1, 0.0f}, {true, 2, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  // The mouse pointer on option 0 puts the cursor back every frame: once the
  // option has shown, the frame that rewrites the cursor also takes the confirm.
  step = choice_step(open, {true, 2, true, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::accept);
  step = choice_step(open, {true, 2, false, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 4, 0.3f}, {true, 2, true, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  // An option the menu does not have leaves the menu to the human.
  for (const int option : {3, 8})
    assert(!choice_step(open, {true, option, true, true}, false).cursor &&
           choice_step(open, {true, option, true, true}, false).confirm == Confirm::game);
  // Without an option there is nothing to confirm.
  assert(choice_step(open, {true, -1, true, true}, false).confirm == Confirm::refuse);

  // `poke choice` holds or confirms only an option of the open menu.
  assert(!choice_refusal(open, 0) && !choice_refusal(open, 2));
  assert(choice_refusal(open, 3) == std::string_view("the menu has fewer options"));
  for (const int state : {0, 2, 4, 6})
    assert(choice_refusal({state, 3, 4, 4, 0.0f}, 1) == std::string_view("no choice is open"));
}

static void change_gate() {
  // A timer is compared in steps, so one line a step.
  assert(quantise(1.49, 0.5) == 2 && quantise(1.5, 0.5) == 3 && quantise(-0.1, 0.5) == -1);
  assert(quantise(0.3, 0.1) == 3);
  assert(quantise(std::nan(""), 1) == quantise(INFINITY, 1));
  ChangeGate gate;
  assert(gate.due({1, 2}, 1000, 100));
  assert(!gate.due({1, 2}, 5000, 100)); // unchanged
  assert(gate.due({1, 3}, 5000, 100));
  assert(!gate.due({1, 4}, 5050, 100) && !gate.due({1, 4}, 5099, 100)); // too soon
  assert(gate.due({1, 4}, 5100, 100)); // the change that waited is reported
}

static void commands() {
  using Args = std::vector<std::string>;
  std::string error;
  const auto ok = [&](const char *verb, Args args) {
    const auto command = parse(verb, args, error);
    assert(command);
    return *command;
  };
  const auto bad = [&](const char *verb, Args args) {
    error.clear();
    assert(!parse(verb, args, error) && !error.empty());
  };
  assert(ok("state", {}).verb == Verb::state && ok("stop", {}).verb == Verb::stop);
  assert(ok("choice", {"hold"}).value == -1 && ok("choice", {"hold", "1"}).value == 1);
  assert(ok("choice", {"confirm"}).mode == "confirm" && ok("choice", {"release"}).mode == "release");

  // What the adapter does itself is no command of the probe any more.
  bad("lock-on-hard", {"on"}), bad("self-destruct", {}), bad("status", {});
  bad("choice", {}), bad("choice", {"hold", "9"}), bad("choice", {"pick"});
  bad("dance", {}), bad("state", {"1"});
}

int main() {
  every_site_has_a_pattern();
  choice_holds_the_cursor_and_the_confirm();
  change_gate();
  commands();
}
