#include "choices.hpp"

#include <cassert>
#include <cmath>

using neur::ChoiceMenu;

using neur::ChoiceWindow;

static ChoiceWindow at(int count, int base, int cursor, float delay = 0) {
  return {5, count, base, cursor, delay, -1};
}
static const ChoiceWindow closed{2, 2, 0, 1, 0, -1};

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

static void the_question_is_the_text_drawn_with_the_options() {
  ChoiceMenu menu;
  // Session 20261024T214014: the text is drawn again up to 24 ms before the options.
  menu.ask("Do you want to save?", 1000);
  menu.ask("Do you want to save?", 3000);
  menu.add("Yes", 3020);
  menu.add("No", 3020);
  assert(menu.observe(at(2, 0, -1))->question == "Do you want to save?");
  // A text drawn while the menu is open is not its question, nor is an old one the next's.
  menu.ask("Something else.", 3100);
  assert(menu.observe(at(2, 0, -1))->question == "Do you want to save?");
  assert(!menu.observe(closed));
  menu.add("Yes", 9000);
  menu.add("No", 9000);
  assert(menu.observe(at(2, 0, -1))->question.empty());
}

static void a_question_drawn_again_with_its_options_is_the_same_line() {
  neur::OpenWindow window;
  window.drawn();
  assert(!window.since_last_text()); // the hook that watches it is missing
  window.observe(false);             // the first text can come before the window counts as open
  window.drawn();
  assert(window.since_last_text());
  window.observe(true), window.observe(true);
  assert(window.since_last_text());
  // The same words in the next conversation are a new line.
  window.observe(false), window.observe(true);
  assert(!window.since_last_text());
  window.drawn();
  assert(window.since_last_text());
}

static void the_text_on_a_novel_screen_is_the_question_of_its_options() {
  neur::WindowText novel;
  ChoiceMenu menu;
  // Ending D, 26-12: the options come 2.4 s after the text, which is not drawn again.
  novel.drawn("The first screen.");
  novel.observe(false); // it can come before the window counts as open
  novel.observe(true);
  assert(novel.text() == "The first screen.");
  novel.drawn("I force out the words...");
  for (int frame = 0; frame < 150; ++frame)
    novel.observe(true);
  menu.ask("A line of the dialogue window.", 1000);
  for (const char *option : {"I'll go with you.", "I'll stay."}) {
    menu.ask(novel.text(), 3400);
    menu.add(option, 3400);
  }
  const auto open = menu.observe(at(2, 0, 0));
  assert(open->question == "I force out the words..." && open->options.size() == 2);
  assert(*menu.take(at(2, 0, 1)) == "I'll stay.");
  // The text of a screen that has closed is no question.
  novel.observe(false);
  assert(novel.text().empty());
}

static void a_time_limit_is_reported() {
  assert(neur::choice_time_left(0, 0, 0, 0) < 0 && neur::choice_time_left(-1, -1, -1, -1) < 0);
  assert(neur::choice_time_left(5, 2, 0, 0) == 3 && neur::choice_time_left(5, 9, 0, 0) == 0);
  // The game counts the duration twice a frame and leaves the window up 0.2 s more.
  assert(std::abs(neur::choice_time_left(0, 0, 10, 4) - 3.2f) < 1e-4f);
  assert(neur::choice_time_left(2, 0, 10, 4) == 2);
  ChoiceMenu menu;
  menu.add("Yes", 1000);
  menu.add("No", 1000);
  assert(!menu.observe(at(2, 0, 0))->closes_in);
  assert(menu.observe({5, 2, 0, 0, 0, 4.21f})->closes_in == 4.3);
}

static void the_window_is_read_whole_or_not_at_all() {
  const auto read = [](uintptr_t address, auto &value) {
    if constexpr (sizeof(value) == 20) {
      assert(address == 0x10160);
      value = {2, 1, 2, 99, 5};
    } else {
      assert(address == 0x102c4 && sizeof(value) == 44);
      value = {};
      value[3] = 6, value[4] = 2, value[10] = 0.3f; // +2d0, +2d4, +2ec
    }
    return true;
  };
  const auto window = neur::read_choice_window(0x10000, read);
  assert(window && window->choosing() && window->count == 2 && window->base == 1 &&
         window->cursor == 2 && window->confirm_delay == 0.3f);
  assert(std::abs(window->closes_in - 2.2f) < 1e-4f);
  // The novel window and the Pods' do not go on by the first timer.
  const auto timed = [](uintptr_t, auto &value) {
    value = {};
    value[0] = 5;
    return true;
  };
  assert(neur::read_choice_window(0x10000, timed)->closes_in == 5);
  assert(neur::read_choice_window(0x10000, timed, false)->closes_in < 0);
  assert(!neur::read_choice_window(0, read));
  assert(!neur::read_choice_window(0x10000, [](uintptr_t, auto &) { return false; }));
}

int main() {
  the_open_menu_is_reported_until_it_is_answered();
  unknown_parts_are_empty();
  the_question_is_the_text_drawn_with_the_options();
  a_question_drawn_again_with_its_options_is_the_same_line();
  the_text_on_a_novel_screen_is_the_question_of_its_options();
  a_time_limit_is_reported();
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
  // The Pods' window as recorded on 26-12: a line that does not clear it comes with the
  // ones before it.
  const auto newest = [](const std::string &before, const std::string &drawn) {
    std::string out;
    for (const auto &line : neur::new_pod_lines(before, drawn))
      out += "[" + line.speaker + "] " + line.text + ";";
    return out;
  };
  const std::string alert = "Pod 153: Fatal system error detected.";
  const std::string leak = alert + "\nPod 153: Memory leak verified. Repair impossible.";
  assert(newest("", alert) == "[Pod 153] Fatal system error detected.;");
  assert(newest(alert, leak) == "[Pod 153] Memory leak verified. Repair impossible.;");
  assert(newest(leak, "Pod 042: Select unit to support.") == "[Pod 042] Select unit to support.;");
  // Two at once, a line of two rows, one without a name, and an end without a line.
  assert(newest("", leak + "\nPod 042: One\ntwo.") ==
         "[Pod 153] Fatal system error detected.;"
         "[Pod 153] Memory leak verified. Repair impossible.;[Pod 042] One\ntwo.;");
  assert(newest(alert, alert + "\nNothing.") == "[pod] Nothing.;");
  assert(newest(alert, alert) == newest("", alert) && !newest(alert, alert + "\n").empty());

  return 0;
}
