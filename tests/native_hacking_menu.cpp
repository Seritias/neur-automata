#include "hacking_menu.hpp"

#include <cassert>
#include <cstring>
#include <string_view>
#include <vector>

using namespace neur;
using namespace neur::hacking;

// The menu in memory, and what the game does with it in a frame.
struct Game {
  static constexpr uintptr_t base = 0x10000;
  std::vector<uint8_t> memory = std::vector<uint8_t>(0x300);
  MenuChoice choice;
  uint64_t numbers = 40, now = 1000;
  bool confirm{}, any_button{}, f8{}, writable = true;
  uint32_t refused{}; // the one field that cannot be written

  int32_t &field(uint32_t at) { return *reinterpret_cast<int32_t *>(&memory[at]); }
  explicit Game(std::vector<int32_t> kinds) {
    field(Menu::flags_at) = Menu::shown;
    field(Menu::step_at) = Menu::running;
    field(Menu::count_at) = static_cast<int32_t>(kinds.size());
    for (uint32_t i = 0; i < 3; ++i)
      field(Menu::kind_at + i * Menu::option_size) = i < kinds.size() ? kinds[i] : -1;
  }
  // One frame, 100 ms long. Returns whether the game looked at the human's buttons.
  bool frame(const ChoiceLease &lease = {}, bool holdable = true) {
    now += 100;
    auto read = [&](uintptr_t at, auto &value) {
      std::memcpy(&value, &memory[at - base], sizeof(value));
      return true;
    };
    auto write = [&](uintptr_t at, const auto &value) {
      if (!writable || at - base == refused)
        return false;
      std::memcpy(&memory[at - base], &value, sizeof(value));
      return true;
    };
    if (choice.run(base, read, write, [&] { return ++numbers; }, holdable, f8, lease, now))
      return false;
    if (field(Menu::stage_at) == Menu::any_button && any_button)
      field(Menu::stage_at) = Menu::choosing, highlight(0) = 1;
    else if (field(Menu::stage_at) == Menu::choosing && confirm) {
      field(Menu::stage_at) = Menu::done;
      field(Menu::flags_at) |= Menu::decided;
    }
    return true;
  }
  ChoiceLease lease(uint64_t menu, std::optional<int> option = {}) const {
    return {now + 1100, menu, option};
  }
  int32_t &highlight(uint32_t option) {
    return field(Menu::highlight_at + option * Menu::option_size);
  }
  bool decided() { return field(Menu::flags_at) & Menu::decided; }
  uint64_t menu() const { return choice.open(now)->menu; }
};

static void the_human_has_it_without_neuro() {
  Game game({0, 1, 2});
  assert(!game.choice.open(game.now));
  assert(game.frame());
  const auto open = game.choice.open(game.now);
  assert(open && open->menu == 41 && !open->cursor);
  assert((open->options == std::vector<std::string>{"Detonate", "Subjugate", "Remote Control"}));
  assert(game.choice.hold() == std::string_view("free"));
  game.any_button = game.confirm = true;
  assert(game.frame() && game.frame());
  assert(game.decided() && game.choice.open(game.now)->menu == 41);
  assert(game.frame() && !game.choice.open(game.now));
}

static void her_answer_is_marked_for_a_second_and_then_decided() {
  Game game({0, 2});
  game.frame();
  game.confirm = game.any_button = true;
  for (int i = 0; i < 50; ++i) // she takes her time, and no button of the human counts
    assert(!game.frame(game.lease(41)));
  assert(!game.decided() && game.choice.hold() == std::string_view("held"));
  for (int i = 0; i < 10; ++i) {
    assert(!game.frame(game.lease(41, 1)) && !game.decided());
    assert(game.highlight(1) == 1 && game.highlight(0) == 0);
    assert(game.field(Menu::cursor_at) == 1 && game.choice.open(game.now)->cursor == 1);
  }
  assert(!game.frame(game.lease(41, 1)) && game.decided());
  assert(game.field(Menu::cursor_at) == 1 && game.field(Menu::stage_at) == Menu::done);
  assert(!game.choice.open(game.now));
  assert(game.frame(game.lease(41, 1))); // closing is the game's
}

static void the_first_option_is_marked_too() {
  Game game({0, 1});
  game.frame();
  assert(!game.frame(game.lease(41, 0)));
  assert(game.highlight(0) == 1 && game.field(Menu::stage_at) == Menu::choosing);
}

static void a_mark_of_the_humans_goes_away() {
  Game game({0, 1, 2});
  game.any_button = true;
  assert(game.frame() && game.highlight(0) == 1);
  assert(!game.frame(game.lease(41, 2)));
  assert(game.highlight(0) == 0 && game.highlight(2) == 1);
}

static void the_human_is_never_stuck() {
  // F8, for good.
  Game taken({0, 1});
  taken.frame();
  assert(!taken.frame(taken.lease(41)));
  taken.f8 = true;
  assert(taken.frame(taken.lease(41)) && taken.choice.hold() == std::string_view("taken"));
  taken.f8 = false;
  assert(taken.frame(taken.lease(41, 1)));
  // The bridge is gone: its lease ends within the second.
  Game gone({0, 1});
  gone.frame();
  const auto last = gone.lease(41);
  for (int i = 0; i < 10; ++i)
    assert(!gone.frame(last));
  assert(gone.frame(last));
  // Memory that cannot be written.
  Game broken({0, 1});
  broken.frame();
  broken.writable = false;
  assert(broken.frame(broken.lease(41, 1)));
  // Her answer cannot be handed over: the menu is the human's, and still takes a button.
  Game unanswered({0, 1});
  unanswered.frame();
  unanswered.refused = Menu::flags_at;
  while (!unanswered.frame(unanswered.lease(41, 1)))
    assert(unanswered.now < 10000);
  assert(!unanswered.decided() && unanswered.field(Menu::stage_at) == Menu::choosing);
  unanswered.refused = 0, unanswered.confirm = true;
  assert(unanswered.frame() && unanswered.decided());
  // The flag alone is enough for the game.
  Game half({0, 1});
  half.frame();
  for (int i = 0; i < 10; ++i)
    assert(!half.frame(half.lease(41, 1)));
  half.refused = Menu::stage_at;
  half.frame(half.lease(41, 1));
  assert(half.decided() && half.field(Menu::cursor_at) == 1);
  // An adapter that must not act.
  Game watching({0, 1});
  watching.frame({}, false);
  assert(watching.frame(watching.lease(41), false) &&
         watching.choice.hold() == std::string_view("unavailable"));
}

static void only_a_menu_with_a_choice_counts() {
  Game one({0});
  assert(one.frame(one.lease(41, 0)) && !one.choice.open(one.now) && one.numbers == 40);
  Game unknown({0, 7});
  assert(unknown.frame() && !unknown.choice.open(unknown.now));
  Game opening({0, 1});
  opening.field(Menu::step_at) = 1;
  assert(opening.frame() && !opening.choice.open(opening.now));
}

static void every_menu_has_its_own_number() {
  Game game({0, 1});
  game.any_button = true;
  game.frame();
  assert(game.menu() == 41);
  game.frame();
  game.field(Menu::stage_at) = Menu::any_button; // another one in the same place
  game.frame();
  assert(game.menu() == 42);
  // One that was taken away before the first button, and another one in its place. It is
  // hers again, whatever became of the first.
  Game next({0, 1});
  next.frame();
  next.f8 = true;
  assert(next.frame(next.lease(41)));
  next.f8 = false;
  next.now += MenuChoice::gone_ms;
  assert(!next.choice.open(next.now));
  assert(!next.frame(next.lease(42)) && next.menu() == 42);
  assert(next.choice.hold() == std::string_view("held"));
}

int main() {
  the_human_has_it_without_neuro();
  her_answer_is_marked_for_a_second_and_then_decided();
  the_first_option_is_marked_too();
  a_mark_of_the_humans_goes_away();
  the_human_is_never_stuck();
  only_a_menu_with_a_choice_counts();
  every_menu_has_its_own_number();
}
