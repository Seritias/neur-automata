#include "program_kit.hpp"

#include <array>
#include <cassert>
#include <optional>

using namespace neur;

constexpr uint32_t laser = 1, mirage = 2, shield = 6, bomb = 15;
constexpr uintptr_t android = 0x1000, other_android = 0x2000;

// The game's half, as far as a program press goes, and the adapter's input hook. A
// frame runs program_press, then program_launch, then the input hook, whose buttons
// the next frame reads.
struct Game {
  std::array<uint32_t, 3> table{laser, 0, 3};
  bool writable{true}, readable{true};
  uint32_t pod{}; // the selected Pod's type
  bool button{};
  bool may_launch{true}; // the android's action launches a latched press
  ProgramLatch noted;
  bool just_pressed{};
  uint32_t launched{}; // the last launch, and how many there were
  int launches{}, launches_before{};
  bool sound_stopped{};
  int calls{};

  KitPress press;
  enum class Hers { none, in_flight, fired, told_not } hers{};
  uint32_t kit{};

  std::optional<uint32_t> read(uint32_t type) const {
    return readable ? std::optional(table[type]) : std::nullopt;
  }
  bool write(uint32_t type, uint32_t id) {
    if (writable)
      table[type] = id;
    return writable;
  }
  ProgramLatch latch(uintptr_t) const { return noted; }
  uint32_t selected(uintptr_t) const { return pod; }
  void let_go(uintptr_t) { button = false; }
  void clear_latch(uintptr_t) { noted = {}, sound_stopped = true; }

  void program_press(uintptr_t player = android) {
    press.press(*this, player, [&] {
      ++calls;
      if (!noted.set && button && table[pod])
        noted = {1, table[pod]}, just_pressed = true;
      else if (noted.set && !button && noted.id == table[pod]) {
        if (!just_pressed)
          noted = {};
        just_pressed = false;
      }
    });
  }
  void program_launch(uintptr_t player = android) {
    press.launch(*this, player, [&]() -> uint64_t {
      ++calls;
      if (!noted.set || button || !may_launch || noted.id != table[pod])
        return 0;
      launched = noted.id;
      ++launches;
      noted = {};
      return 1;
    });
  }

  void ask(uint32_t type, uint32_t id) {
    press.begin(android, type, id);
    kit = id, hers = Hers::in_flight, button = true, launches_before = launches;
  }
  void input(bool hold = false, bool give_up = false) {
    press.frame(*this, android);
    if (hers == Hers::in_flight) {
      if (launches > launches_before && launched == kit)
        hers = Hers::fired;
      else if (!press.open() || give_up)
        hers = Hers::told_not;
    }
    if (hers != Hers::in_flight)
      press.give_up(*this, android);
    button = hold && hers == Hers::in_flight;
  }
  // What a save copies, wherever between two calls it comes.
  void save() const { assert(table == loadout); }
  std::array<uint32_t, 3> loadout{table};

  void frame(bool hold = false, bool give_up = false) {
    program_press(), save();
    program_launch(), save();
    input(hold, give_up), save();
  }
};
using Hers = Game::Hers;

static void a_kit_program_launches_and_the_loadout_never_shows_it() {
  Game game;
  game.ask(0, bomb);
  game.save();
  for (int i = 0; i < 4; ++i)
    game.frame();
  assert(game.launched == bomb && game.hers == Hers::fired);
  assert(!game.noted.set && !game.press.open() && !game.sound_stopped);
  // The human's own press fires the human's program.
  game.launched = 0, game.button = true;
  game.program_press(), game.button = false;
  game.program_press(), game.program_launch();
  assert(game.launched == laser);
}

static void a_charge_holds_the_press_until_the_button_is_let_go() {
  Game game;
  game.ask(0, shield);
  for (int i = 0; i < 600; ++i) {
    game.frame(true);
    assert(game.noted.id == shield && !game.launched);
  }
  for (int i = 0; i < 3; ++i)
    game.frame();
  assert(game.launched == shield && game.hers == Hers::fired);
}

// A hitch, a menu or a script that saves can come between the input hook and the
// next call of the game. The press goes by no clock, and by what the Pod carries then.
static void what_happens_before_the_game_takes_the_press_does_not_matter() {
  for (const uint32_t chosen : {laser, mirage, bomb, 0u}) {
    Game game;
    game.ask(0, bomb);
    game.table[0] = chosen, game.loadout = game.table;
    for (int i = 0; i < 4; ++i)
      game.frame();
    // An empty entry is not lent: the story takes the programs away.
    assert(game.launched == (chosen ? bomb : 0));
  }
}

static void her_press_never_latches_the_human_s_program() {
  const auto never = [](Game &game) {
    for (int i = 0; i < 4; ++i) {
      game.frame(true);
      assert(!game.noted.set && !game.launched);
    }
    game.input(false, true);
    game.frame();
    assert(game.hers == Hers::told_not && !game.launched && !game.press.open());
  };
  {
    Game game; // another Pod is the selected one by then
    game.table = game.loadout = {laser, mirage, 3};
    game.ask(0, bomb);
    game.pod = 1;
    never(game);
  }
  {
    Game game;
    game.ask(0, bomb);
    game.writable = false;
    never(game);
  }
  {
    Game game;
    game.ask(0, bomb);
    game.readable = false;
    never(game);
  }
}

static void a_press_the_game_drops_is_over() {
  Game game;
  game.ask(0, bomb);
  game.may_launch = false;
  for (int i = 0; i < 4; ++i)
    game.frame();
  assert(!game.launched && !game.noted.set && game.hers == Hers::told_not);
  // Dropped with the button still down, which must not begin another press.
  Game held;
  held.ask(0, bomb);
  held.frame(true);
  held.noted = {};
  held.program_press();
  assert(!held.noted.set && !held.button);
}

static void nothing_fires_once_she_was_told_that_it_did_not() {
  for (const uint32_t chosen : {laser, bomb}) {
    Game game;
    game.ask(0, bomb);
    game.frame(true);
    assert(game.noted.set);
    game.table[0] = chosen, game.loadout = game.table;
    game.input(false, true); // the time limit, or a flight unit boarded
    assert(game.hers == Hers::told_not && !game.noted.set && game.sound_stopped);
    game.may_launch = true;
    for (int i = 0; i < 100; ++i)
      game.frame();
    assert(!game.launched);
  }
}

static void a_latched_press_is_launched_by_its_own_pod_only() {
  Game game;
  game.table = game.loadout = {laser, bomb, 3};
  game.ask(0, bomb);
  game.frame(true);
  game.pod = 1; // carries the same program as the human's own
  game.button = false;
  game.program_launch();
  assert(!game.launched && game.noted.set);
}

static void other_players_and_other_presses_are_left_alone() {
  Game game;
  game.ask(0, bomb);
  game.program_press(other_android); // the press counts for one android only
  assert(game.noted.id == laser);
  game.noted = {};
  // A new player object: the old one's latch is not touched.
  game.noted = {1, bomb};
  game.press.give_up(game, other_android);
  assert(game.noted.set && !game.sound_stopped && !game.press.open());
}

static void the_snapshot_reads_the_human_s_program_during_the_loan() {
  Game game;
  game.ask(0, bomb);
  bool seen = false;
  game.press.press(game, android, [&] {
    assert(game.table[0] == bomb && game.press.equipped(game, 0) == laser);
    assert(game.press.equipped(game, 2) == 3u);
    seen = true;
  });
  assert(seen && game.table[0] == laser && game.press.equipped(game, 0) == laser);
  game.table[0] = bomb; // the human equips it: now it is theirs
  assert(game.press.equipped(game, 0) == bomb);
}

static void an_entry_that_could_not_be_given_back_is_owed() {
  Game game;
  game.ask(0, bomb);
  game.press.press(game, android, [&] { game.writable = false; });
  assert(game.table[0] == bomb && game.press.equipped(game, 0) == laser);
  game.writable = true;
  game.press.frame(game, android);
  game.save();
  // Also when the press is over by then.
  game.ask(0, bomb);
  game.press.press(game, android, [&] { game.writable = false; });
  game.press.give_up(game, android);
  game.writable = true;
  game.program_launch();
  game.save();
}

static void overlapping_calls_give_back_what_the_entry_held() {
  Game game;
  game.table = game.loadout = {laser, shield, 3};
  game.ask(0, bomb);
  game.press.press(game, android, [&] {
    game.program_press(), game.program_launch();
    assert(game.table[0] == bomb);
    game.press.begin(android, 1, 12); // the next request, for another Pod
  });
  game.save();
  struct Thrown {};
  game.pod = 1;
  try {
    game.press.press(game, android, [&] {
      assert(game.table[1] == 12);
      throw Thrown{};
    });
  } catch (Thrown) {
  }
  game.save();
}

static void the_game_s_functions_always_run_without_a_press() {
  Game game;
  game.program_press(), game.program_launch();
  assert(game.calls == 2);
}

// Spear and the Scanner look into the table while their Pod runs them.
static void a_held_program_finds_itself_equipped_while_it_runs() {
  constexpr uint32_t scanner = 24;
  Game game;
  const auto seen = [&](uint32_t program) {
    const auto entry = game.press.running(game, program, [&] { return game.table[0]; });
    game.save();
    return entry;
  };
  assert(seen(scanner) == laser); // no press of hers
  game.ask(0, scanner);
  assert(seen(scanner) == laser); // the game has not taken it yet
  game.frame(true);
  for (int i = 0; i < 600; ++i) {
    game.frame(true);
    assert(seen(scanner) == scanner);
    assert(seen(mirage) == laser && seen(0) == laser); // what other Pods do
  }
  game.table[0] = game.loadout[0] = 0; // the story takes the programs away
  assert(seen(scanner) == 0);
  game.table[0] = game.loadout[0] = bomb; // the menu changed it
  assert(seen(scanner) == scanner);
  game.input(false, true);
  assert(seen(scanner) == bomb && !game.noted.set);
}

static void a_running_program_leaves_a_table_it_cannot_write() {
  Game game;
  game.ask(0, bomb);
  game.frame(true);
  game.writable = false;
  assert(game.press.running(game, bomb, [&] { return game.table[0]; }) == laser);
  game.writable = true;
  struct Thrown {};
  try {
    game.press.running(game, bomb, [&] {
      assert(game.table[0] == bomb && game.press.equipped(game, 0) == laser);
      throw Thrown{};
    });
  } catch (Thrown) {
  }
  game.save();
}

int main() {
  a_kit_program_launches_and_the_loadout_never_shows_it();
  a_charge_holds_the_press_until_the_button_is_let_go();
  what_happens_before_the_game_takes_the_press_does_not_matter();
  her_press_never_latches_the_human_s_program();
  a_press_the_game_drops_is_over();
  nothing_fires_once_she_was_told_that_it_did_not();
  a_latched_press_is_launched_by_its_own_pod_only();
  other_players_and_other_presses_are_left_alone();
  the_snapshot_reads_the_human_s_program_during_the_loan();
  an_entry_that_could_not_be_given_back_is_owed();
  overlapping_calls_give_back_what_the_entry_held();
  the_game_s_functions_always_run_without_a_press();
  a_held_program_finds_itself_equipped_while_it_runs();
  a_running_program_leaves_a_table_it_cannot_write();
}
