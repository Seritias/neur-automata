#include "program_kit.hpp"

#include <array>
#include <cassert>
#include <optional>

using namespace neur;

constexpr uint32_t laser = 1, shield = 6, bomb = 15;

struct Table {
  std::array<uint32_t, 3> ids{laser, 0, 3};
  bool writable{true}, readable{true};
  std::optional<uint32_t> read(uint32_t type) const {
    return readable ? std::optional(ids[type]) : std::nullopt;
  }
  bool write(uint32_t type, uint32_t id) {
    if (writable)
      ids[type] = id;
    return writable;
  }
};

// The game's half: the press latches what the table holds, and the released button
// clears the latch after a frame, only while the table still holds that id.
struct Game {
  Table table;
  KitSwap swap;
  uint64_t now{1000};
  bool playing{true}, wanted{true}, button{};
  uint32_t latch{}, latched_id{}, launched{};
  bool released{};
  bool cleared_by_hand{};
  bool told{}; // she hears that the program did not fire
  bool stuck{}; // an action in which the game leaves the latch alone

  bool press(uint32_t id) {
    button = swap.begin(table, 0, id, now);
    return button;
  }
  void player_update() {
    if (!latch && button) {
      latch = 1, latched_id = table.ids[0], released = false;
    } else if (latch && !button && !stuck && table.ids[0] == latched_id) {
      if (released)
        launched = latched_id, latch = 0;
      released = true;
    }
  }
  // One frame: the adapter in the input hook, then the player's update.
  void frame(bool held = false) {
    now += 16;
    if (swap.frame(table, {playing, wanted, latch, latched_id}, now)) {
      cleared_by_hand = true;
      told = wanted, wanted = false;
      latch = latched_id = 0;
    }
    button = held;
    player_update();
  }
  void run(int frames) {
    while (frames--)
      frame();
  }
};

static void a_launch_gives_the_entry_back() {
  Game game;
  assert(game.press(bomb) && game.table.ids[0] == bomb);
  // The human's loadout as the snapshot reports it.
  assert(game.swap.equipped(0, bomb) == laser && game.swap.equipped(2, 3) == 3);
  game.player_update();
  game.frame();
  assert(game.latch && game.table.ids[0] == bomb);
  game.run(3);
  assert(game.launched == bomb && game.table.ids[0] == laser && !game.swap.open());
  assert(!game.cleared_by_hand);
  // The human equips the Bomb: now it is theirs.
  assert(game.swap.equipped(0, bomb) == bomb);
}

static void a_charge_keeps_the_entry_until_the_button_is_let_go() {
  Game game;
  assert(game.press(shield));
  game.player_update();
  for (int i = 0; i < 600; ++i) {
    game.frame(true);
    assert(game.table.ids[0] == shield && game.latch);
  }
  game.run(4);
  assert(game.launched == shield && game.table.ids[0] == laser);
}

static void a_press_the_game_ignores_gives_the_entry_back() {
  Game game;
  assert(game.press(bomb)); // no player update takes it
  game.run(2);
  assert(game.table.ids[0] == bomb); // still in flight
  game.wanted = false;               // the end of the lease, or the time limit
  game.frame();
  assert(game.table.ids[0] == laser && !game.swap.open() && !game.latch);
}

static void the_end_of_the_lease_launches_first() {
  Game game;
  assert(game.press(bomb));
  game.player_update();
  game.run(1);
  game.wanted = false;
  game.run(3);
  assert(game.launched == bomb && !game.latch && game.table.ids[0] == laser);
}

static void a_menu_gets_the_human_s_loadout_and_ends_the_press() {
  for (const bool frames_stop : {true, false}) {
    for (const bool charging : {true, false}) {
      // In the menu the human may put another program on the Pod, or the same one.
      for (const uint32_t chosen : {laser, 12u, bomb}) {
        Game game;
        assert(game.press(bomb));
        game.player_update();
        game.frame(charging);
        assert(game.latch);
        if (frames_stop) {
          // The menu pauses the player: only the watcher runs.
          game.swap.watch(game.table, true, game.now + KitSwap::stale_ms);
          assert(game.table.ids[0] == bomb); // a slow frame is no menu
          game.swap.watch(game.table, true, game.now + KitSwap::stale_ms + 1);
        } else {
          game.playing = false; // a conversation: input frames go on
          game.frame();
        }
        assert(game.table.ids[0] == laser && !game.swap.holding());
        game.table.ids[0] = chosen;
        game.now += 60000;
        game.playing = true;
        game.run(100);
        assert(!game.launched && !game.latch && game.cleared_by_hand && game.told);
        assert(game.table.ids[0] == chosen && !game.swap.open());
      }
    }
  }
}

static void the_watcher_acts_at_once_when_play_stops() {
  Game game;
  assert(game.press(bomb));
  game.swap.watch(game.table, false, game.now);
  assert(game.table.ids[0] == laser);
  // Nothing was latched, so nothing is lent again.
  game.frame();
  assert(game.table.ids[0] == laser && !game.swap.open());
}

static void a_load_forgets_the_swap() {
  Game game;
  assert(game.press(bomb));
  game.player_update();
  game.swap.watch(game.table, false, game.now);
  game.latch = game.latched_id = 0; // a new player object
  game.table.ids[0] = shield;       // the loaded save's loadout
  game.run(2);
  assert(game.table.ids[0] == shield && !game.swap.open());
}

static void what_the_game_writes_meanwhile_stays() {
  Game game;
  assert(game.press(bomb));
  game.table.ids[0] = 0; // the story takes the Pod's program away
  game.frame();
  assert(game.table.ids[0] == 0 && !game.swap.open());
  assert(game.press(bomb) == false); // and an empty entry is not lent
  assert(game.table.ids[0] == 0);
}

static void a_latch_the_game_never_clears_is_cleared_by_hand() {
  Game game;
  assert(game.press(bomb));
  game.player_update();
  game.wanted = false, game.stuck = true;
  int frames = 0;
  while (game.swap.open() && frames < 1000)
    game.frame(), ++frames;
  assert(game.cleared_by_hand && !game.latch && game.table.ids[0] == laser);
  assert(frames * 16 <= static_cast<int>(KitSwap::stuck_ms) + 32);
}

static void an_entry_that_cannot_be_written_is_not_lent() {
  Game game;
  game.table.writable = false;
  assert(!game.press(bomb) && !game.swap.open());
  // A failed write on the way back is tried again.
  game.table.writable = true;
  assert(game.press(bomb));
  game.wanted = false, game.table.writable = false;
  game.frame();
  assert(game.swap.holding());
  game.table.writable = true;
  game.frame();
  assert(game.table.ids[0] == laser && !game.swap.open());
}

static void a_failed_read_does_not_end_the_swap() {
  // On the way back, in the frame and in the watcher.
  for (const bool watched : {true, false}) {
    Game game;
    assert(game.press(bomb));
    game.wanted = false, game.table.readable = false;
    if (watched)
      game.swap.watch(game.table, false, game.now);
    else
      game.frame();
    game.table.readable = true;
    if (watched)
      game.swap.watch(game.table, false, game.now);
    else
      game.frame();
    assert(game.table.ids[0] == laser);
  }
  // While she charges: it goes on.
  Game game;
  assert(game.press(bomb));
  game.player_update();
  game.table.readable = false;
  game.frame(true);
  game.table.readable = true;
  assert(game.swap.holding() && game.latch);
  game.run(4);
  assert(game.launched == bomb && game.table.ids[0] == laser);
}

static void one_swap_at_a_time() {
  Game game;
  assert(game.press(bomb) && !game.swap.begin(game.table, 2, shield, game.now));
  assert(game.table.ids[2] == 3);
}

static void the_kit_holds_named_programs_only() {
  for (uint32_t id = 0; id < 64; ++id)
    assert(!in_kit(id) || program_info(id));
  for (const auto *name : {"Mirage", "Wave", "Wire", "Missile", "Scanner"})
    assert(!in_kit(program_named(name)->id));
}

int main() {
  a_launch_gives_the_entry_back();
  a_charge_keeps_the_entry_until_the_button_is_let_go();
  a_press_the_game_ignores_gives_the_entry_back();
  the_end_of_the_lease_launches_first();
  a_menu_gets_the_human_s_loadout_and_ends_the_press();
  the_watcher_acts_at_once_when_play_stops();
  a_load_forgets_the_swap();
  what_the_game_writes_meanwhile_stays();
  a_latch_the_game_never_clears_is_cleared_by_hand();
  an_entry_that_cannot_be_written_is_not_lent();
  a_failed_read_does_not_end_the_swap();
  one_swap_at_a_time();
  the_kit_holds_named_programs_only();
}
