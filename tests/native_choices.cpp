#include "choices.hpp"

#include <cassert>
#include <cmath>

using neur::ChoiceMenu;

using neur::ChoiceWindow;

static ChoiceWindow at(int count, int base, int cursor, float delay = 0) {
  return {5, count, base, cursor, delay};
}
static const ChoiceWindow closed{2, 2, 0, 1, 0};

static void the_open_menu_is_reported_until_it_is_answered() {
  using Options = std::vector<std::string>;
  // Live pass 1, 17-09: the cursor is -1 until the first move and the delay falls from 0.4.
  ChoiceMenu menu;
  assert(!menu.observe(closed));
  menu.add("9S", 1000);
  menu.add("A2", 1000);
  auto open = menu.observe(at(2, 0, -1, 0.4f));
  assert(open && (open->options == Options{"9S", "A2"}) && !open->cursor);
  assert(open->confirm_delay == 0.4);
  const auto first = open->menu;
  open = menu.observe(at(2, 0, 1));
  assert(open->menu == first && open->cursor == 1 && open->confirm_delay == 0.0);
  assert(*menu.take(at(2, 0, 1)) == "A2");
  assert(!menu.observe(at(2, 0, 1))); // answered, not closed yet
  assert(!menu.observe(closed));

  // "Are you sure?" follows, then the first prompt again: three menus.
  menu.add("Yes", 1100);
  menu.add("No", 1100);
  open = menu.observe(at(2, 3, 4));
  assert(open->menu == first + 1 && open->cursor == 1 && open->options[1] == "No");
  assert(!menu.observe(closed)); // closed without a confirm
  menu.add("9S", 1150);          // inside the gap that splits menus
  menu.add("A2", 1150);
  open = menu.observe(at(2, 0, -1));
  assert(open->menu == first + 2 && (open->options == Options{"9S", "A2"}));
}

static void unknown_parts_are_empty() {
  ChoiceMenu menu;
  menu.add("Yes", 1000);
  menu.add("No", 1000);
  // Fields that no menu has.
  for (const auto &window : {at(3, 0, 0), at(0, 0, 0), at(-1, 0, 0), at(70000, 0, 0)})
    assert(menu.observe(window)->options.empty());
  assert(!menu.observe(at(2, 0, 2))->cursor && !menu.observe(at(2, 5, 4))->cursor);
  assert(!menu.observe(at(2, 0, 0, NAN))->confirm_delay);
  assert(!menu.observe(at(2, 0, 0, -1))->confirm_delay);
  const auto before = menu.observe(at(2, 0, 0))->menu;
  assert(!menu.observe(closed));
  // A new menu whose texts have not come: never the last menu's options.
  const auto open = menu.observe(at(2, 0, 0));
  assert(open->options.empty() && open->menu == before + 1);
  menu.add("Buy", 5000);
  menu.add("Sell", 5000);
  assert(menu.observe(at(2, 0, 0))->menu == open->menu);
  // Nor when such a menu is confirmed.
  assert(!menu.observe(closed));
  assert(!menu.take(at(2, 0, 0)));
}

static void the_window_is_read_whole_or_not_at_all() {
  const auto read = [](uintptr_t address, auto &value) {
    if constexpr (sizeof(value) == 20) {
      assert(address == 0x10160);
      value = {2, 1, 2, 99, 5};
    } else {
      assert(address == 0x102ec);
      value = 0.3f;
    }
    return true;
  };
  const auto window = neur::read_choice_window(0x10000, read);
  assert(window && window->choosing() && window->count == 2 && window->base == 1 &&
         window->cursor == 2 && window->confirm_delay == 0.3f);
  assert(!neur::read_choice_window(0, read));
  assert(!neur::read_choice_window(0x10000, [](uintptr_t, auto &) { return false; }));
}

int main() {
  the_open_menu_is_reported_until_it_is_answered();
  unknown_parts_are_empty();
  the_window_is_read_whole_or_not_at_all();
  // Session 20261024T214014: the photographs request, base 0.
  ChoiceMenu menu;
  menu.add("Help her recover her memories.", 9544248);
  menu.add("Turn her down.", 9544248);
  assert(*menu.take(at(2, 0, 0)) == "Help her recover her memories.");
  // Taken once: a second confirm without a new menu names nothing.
  assert(!menu.take(at(2, 0, 0)));

  // The cursor counts from the window's base index.
  menu.add("Agree to the request.", 10064524);
  menu.add("Refuse.", 10064524);
  assert(*menu.take(at(2, 3, 4)) == "Refuse.");

  // Reopening Pascal's menu 10 s later replaces the old options.
  menu.add("Ask about Pascal's pacifism.", 10188574);
  menu.add("Ask about the aliens.", 10188574);
  menu.add("Ask about the other machines.", 10188574);
  menu.add("Leave.", 10188574);
  menu.add("Ask about the aliens.", 10198928);
  menu.add("Ask about the other machines.", 10198928);
  menu.add("Leave.", 10198928);
  assert(*menu.take(at(3, 0, 2)) == "Leave.");

  // No cursor, a cursor outside the menu, or a count that disagrees with the
  // texts seen: nothing is reported, and the menu is dropped.
  menu.add("Yes", 9919643);
  menu.add("No", 9919643);
  assert(!menu.take(at(2, 0, -1)));
  menu.add("Yes", 9927031);
  menu.add("No", 9927031);
  assert(!menu.take(at(2, 0, 2)));
  menu.add("Yes", 9929389);
  menu.add("No", 9929389);
  assert(!menu.take(at(3, 0, 0)));
  assert(!menu.take(at(2, 0, 0)));

  // More texts than the window's nine slots cannot be one menu.
  for (int i = 0; i < 10; ++i)
    menu.add("Option", 20000000);
  assert(!menu.take(at(9, 0, 0)));
  for (int i = 0; i < 10; ++i)
    menu.add("Option", 30000000);
  assert(!menu.take(at(10, 0, 0)));
  return 0;
}
