#include "screen_line.hpp"
#include <cassert>

using namespace neur;

static void only_idle_windows_take_a_line() {
  WindowFacts idle;
  idle.flags.read = true;
  idle.flags.scene_state = 1;
  idle.alive = true;
  assert(!screen_line_block(idle));
  for (size_t i = 0; i < 4; ++i)
    for (const int32_t state : {4, -1}) { // busy, unreadable
      auto busy = idle;
      busy.states[i] = state;
      assert(screen_line_block(busy));
    }
  for (const uint32_t bit : {0x40000000u, 0x20000000u, 0x20u, 0x80000000u, 0x8000u}) {
    auto event = idle;
    event.flags.sta = bit;
    assert(screen_line_block(event));
  }
  auto hacking = idle;
  hacking.flags.game = flags::game_hacking;
  assert(screen_line_block(hacking));
  auto dead = idle;
  dead.alive = false;
  assert(screen_line_block(dead));
  assert(screen_line_block({}));
}

static void only_plain_text_is_taken() {
  assert(screen_text_ok("Pod target: Medium Biped"));
  assert(screen_text_ok(std::string(80, 'x')));
  assert(!screen_text_ok(std::string(81, 'x')));
  assert(!screen_text_ok(""));
  assert(!screen_text_ok("<DURATION_99>"));
  assert(!screen_text_ok("two\nlines"));
  assert(!screen_text_ok("caf\xc3\xa9"));
  ScreenLine line;
  line.offer(1, 1, "<b>", 1000);
  assert(!line.take(0));
}

static void a_line_is_shown_once() {
  ScreenLine line;
  line.offer(1, 1, "one", 1000);
  assert(line.take(100) == "one");
  assert(!line.take(100));
  line.offer(1, 1, "one", 1100); // the next control repeats it
  assert(!line.take(200));
  line.offer(1, 2, "two", 1200);
  assert(line.take(300) == "two");
  line.offer(1, 1, "one", 1300);
  assert(!line.take(400));
  line.offer(2, 1, "one", 1400); // another bridge counts from the start
  assert(line.take(500) == "one");
}

static void a_waiting_line_is_replaced_or_dropped() {
  ScreenLine line;
  line.offer(1, 1, "one", 1000);
  line.offer(1, 2, "two", 1000);
  assert(line.waiting(0) == 2);
  assert(line.take(0) == "two");
  line.offer(1, 3, "three", 1000);
  assert(!line.take(1000)); // the lease has ended
  line.offer(1, 3, "three", 2000);
  line.withdraw();
  assert(!line.take(1100));
  line.offer(1, 3, "three", 2000);
  line.offer(1, 0, "", 2000); // the bridge has stopped asking
  assert(!line.take(1100));
}

static void its_own_line_is_no_dialogue() {
  ScreenLine line;
  assert(!line.own("", 0));
  line.offer(1, 1, "Pod gun: on", 20000);
  assert(!line.own("Pod gun: on", 10000));
  line.take(10000);
  assert(line.own("Pod gun: on", 10000));
  assert(line.own("Pod gun: on", 13000));
  assert(!line.own("Pod", 10000));
  assert(!line.own("Pod gun: on", 16000));
}

static void it_gives_way_to_the_game() {
  ScreenLine line;
  assert(!line.give_way(10));
  line.offer(1, 1, "Pod gun: on", 1000);
  line.take(10);
  assert(line.give_way(500));
  assert(line.own("Pod gun: on", 500)); // a last frame of it is still not dialogue
  assert(!line.give_way(600)); // the game's own line is in the window now
  line.offer(1, 2, "Pod gun: off", 2000);
  line.take(1000);
  assert(!line.give_way(9000));
}

int main() {
  only_idle_windows_take_a_line();
  only_plain_text_is_taken();
  a_line_is_shown_once();
  a_waiting_line_is_replaced_or_dropped();
  its_own_line_is_no_dialogue();
  it_gives_way_to_the_game();
}
