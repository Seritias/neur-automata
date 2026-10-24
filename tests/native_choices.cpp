#include "choices.hpp"

#include <cassert>

using neur::ChoiceMenu;

int main() {
  // Session 20261024T214014: the photographs request, base 0.
  ChoiceMenu menu;
  menu.add("Help her recover her memories.", 9544248);
  menu.add("Turn her down.", 9544248);
  assert(*menu.take(2, 0, 0) == "Help her recover her memories.");
  // Taken once: a second confirm without a new menu names nothing.
  assert(!menu.take(2, 0, 0));

  // The cursor counts from the window's base index.
  menu.add("Agree to the request.", 10064524);
  menu.add("Refuse.", 10064524);
  assert(*menu.take(2, 3, 4) == "Refuse.");

  // Reopening Pascal's menu 10 s later replaces the old options.
  menu.add("Ask about Pascal's pacifism.", 10188574);
  menu.add("Ask about the aliens.", 10188574);
  menu.add("Ask about the other machines.", 10188574);
  menu.add("Leave.", 10188574);
  menu.add("Ask about the aliens.", 10198928);
  menu.add("Ask about the other machines.", 10198928);
  menu.add("Leave.", 10198928);
  assert(*menu.take(3, 0, 2) == "Leave.");

  // No cursor, a cursor outside the menu, or a count that disagrees with the
  // texts seen: nothing is reported, and the menu is dropped.
  menu.add("Yes", 9919643);
  menu.add("No", 9919643);
  assert(!menu.take(2, 0, -1));
  menu.add("Yes", 9927031);
  menu.add("No", 9927031);
  assert(!menu.take(2, 0, 2));
  menu.add("Yes", 9929389);
  menu.add("No", 9929389);
  assert(!menu.take(3, 0, 0));
  assert(!menu.take(2, 0, 0));

  // More texts than the window's nine slots cannot be one menu.
  for (int i = 0; i < 10; ++i)
    menu.add("Option", 20000000);
  assert(!menu.take(9, 0, 0));
  for (int i = 0; i < 10; ++i)
    menu.add("Option", 30000000);
  assert(!menu.take(10, 0, 0));
  return 0;
}
