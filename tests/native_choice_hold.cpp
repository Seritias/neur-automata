#include "choice_hold.hpp"

#include <cassert>
#include <string_view>

using namespace neur;
using Confirm = ChoiceStep::Confirm;

// Menu 7 with three options, counted from base 4.
static OpenChoice menu(uint64_t number = 7) {
  OpenChoice open;
  open.menu = number;
  open.options = {"A", "B", "C"};
  return open;
}
static ChoiceWindow window(int cursor, float delay = 0) { return {5, 3, 4, cursor, delay, -1}; }
static bool untouched(const ChoiceStep &step) {
  return !step.cursor && step.confirm == Confirm::game;
}

static void without_a_lease_the_human_answers() {
  ChoiceHold hold;
  hold.frame(menu(), true, false, {}, 1000);
  assert(untouched(hold.step(window(4), 7, 1000)));
  assert(hold.name(7) == std::string_view("free"));
  // A lease for another menu, one that has run out, and an option the menu does not have.
  for (const ChoiceLease &lease :
       {ChoiceLease{2000, 6, 1}, ChoiceLease{1000, 7, 1}, ChoiceLease{2000, 7, 3},
        ChoiceLease{2000, 7, -1}, ChoiceLease{2000, 0, 1}}) {
    hold.frame(menu(), true, false, lease, 1000);
    assert(untouched(hold.step(window(4), 7, 1000)));
  }
  hold.frame(menu(), false, false, {2000, 7, 1}, 1000);
  assert(untouched(hold.step(window(4), 7, 1000)) &&
         hold.name(7) == std::string_view("unavailable"));
  // A menu whose options were not read.
  auto unread = menu();
  unread.options.clear();
  hold.frame(unread, true, false, {2000, 7, {}}, 1000);
  assert(untouched(hold.step(window(4), 7, 1000)) &&
         hold.name(7) == std::string_view("unavailable"));
}

static void her_answer_shows_for_a_second_and_then_counts() {
  ChoiceHold hold;
  // Unanswered: the human moves the cursor, and the confirm does nothing.
  hold.frame(menu(), true, false, {2000, 7, {}}, 1000);
  auto step = hold.step(window(5), 7, 1000);
  assert(!step.cursor && step.confirm == Confirm::refuse);
  assert(hold.name(7) == std::string_view("held"));
  // Option 2 is cursor 6. The human or the mouse pointer moves it away, and it comes back.
  for (uint64_t now = 1100; now < 2100; now += 100) {
    hold.frame(menu(), true, false, {now + 1000, 7, 2}, now);
    step = hold.step(window(now % 200 ? 4 : 6), 7, now);
    assert(step.confirm == Confirm::refuse && step.cursor.has_value() == (now % 200 != 0));
    assert(!step.cursor || *step.cursor == 6);
  }
  hold.frame(menu(), true, false, {3100, 7, 2}, 2100);
  assert(hold.step(window(6, 0.1f), 7, 2100).confirm == Confirm::refuse); // the window's own delay
  step = hold.step(window(4), 7, 2100);
  assert(step.cursor == 6 && step.confirm == Confirm::accept);
  // Not for a menu that opened since, nor for a window that shows none.
  assert(untouched(hold.step(window(4), 8, 2100)));
  assert(untouched(hold.step({2, 3, 4, 4, 0, -1}, 7, 2100)));
}

static void the_end_of_the_lease_gives_the_confirm_back() {
  ChoiceHold hold;
  hold.frame(menu(), true, false, {2000, 7, 2}, 1000);
  assert(hold.step(window(6), 7, 1000).confirm == Confirm::refuse);
  hold.frame(menu(), true, false, {2000, 7, 2}, 2000);
  assert(untouched(hold.step(window(6), 7, 2000)));
  // The bridge is back: the second starts again.
  hold.frame(menu(), true, false, {3500, 7, 2}, 2500);
  assert(hold.step(window(6), 7, 2500).confirm == Confirm::refuse);
  hold.frame(menu(), true, false, {4500, 7, 2}, 3500);
  assert(hold.step(window(6), 7, 3500).confirm == Confirm::accept);
}

static void f8_takes_the_open_menu_and_gives_it_back() {
  ChoiceHold hold;
  const ChoiceLease lease{9000, 7, 2};
  // Held down since before the menu opened: not a press.
  hold.frame(menu(), true, true, lease, 1000);
  hold.frame(menu(), true, true, lease, 1016);
  assert(hold.name(7) == std::string_view("held"));
  hold.frame(menu(), true, false, lease, 1032);
  hold.frame(menu(), true, true, lease, 1048);
  assert(hold.name(7) == std::string_view("taken") && untouched(hold.step(window(4), 7, 1048)));
  // A second press gives it back, and her answer shows for its second again.
  hold.frame(menu(), true, false, lease, 1064);
  assert(hold.name(7) == std::string_view("taken"));
  hold.frame(menu(), true, true, lease, 5000);
  assert(hold.name(7) == std::string_view("held"));
  assert(hold.step(window(4), 7, 5000).confirm == Confirm::refuse);
  hold.frame(menu(), true, false, lease, 5016);
  hold.frame(menu(), true, true, lease, 5032);
  // The next menu is Neuro's again.
  hold.frame(std::nullopt, true, false, lease, 5096);
  hold.frame(menu(8), true, false, {9000, 8, {}}, 5112);
  assert(hold.name(8) == std::string_view("held"));
  hold.frame(menu(9), true, true, {9000, 9, {}}, 5128); // no frame without a menu between
  assert(hold.name(9) == std::string_view("held"));
}

static void a_cancel_cannot_close_a_held_window() {
  ChoiceHold hold;
  const ChoiceLease lease{9000, 7, {}};
  hold.frame(menu(), true, false, lease, 1000);
  assert(hold.back_close(1) == 0 && !hold.back_close(0));
  hold.frame(menu(), true, false, {}, 1016);
  assert(hold.back_close(0) == 1 && !hold.back_close(1)); // back as it was, once
  hold.frame(menu(), true, false, lease, 1032);
  assert(!hold.back_close(0)); // this one had it off
  assert(hold.back_close(1) == 0 && hold.free_back_close() == 1 && !hold.free_back_close());
}

static void an_error_in_the_hook_gives_the_choice_back() {
  ChoiceHold hold;
  hold.frame(menu(), true, false, {2000, 7, {}}, 1000);
  assert(hold.back_close(1) == 0 && hold.step(window(4), 7, 1000).confirm == Confirm::refuse);
  // No frame follows any more, and the lease ends all the same.
  assert(untouched(hold.step(window(4), 7, 2000)));
  hold.frame(menu(), true, false, {9000, 7, 2}, 3000);
  assert(hold.release() == 1 && untouched(hold.step(window(4), 7, 3000)));
  assert(!hold.release() && hold.name(7) == std::string_view("free"));
}

static void other_languages_stay_with_the_human() {
  assert(choice_holdable({true, true, 0, english}));
  assert(!choice_holdable({false, true, 0, english}));
  assert(!choice_holdable({true, false, 0, english}));
  assert(!choice_holdable({true, true, 1, english}));
  for (const uint32_t language : {0u, 2u, 0xffffffffu})
    assert(!choice_holdable({true, true, 0, language}));
}

int main() {
  without_a_lease_the_human_answers();
  her_answer_shows_for_a_second_and_then_counts();
  the_end_of_the_lease_gives_the_confirm_back();
  f8_takes_the_open_menu_and_gives_it_back();
  a_cancel_cannot_close_a_held_window();
  an_error_in_the_hook_gives_the_choice_back();
  other_languages_stay_with_the_human();
}
