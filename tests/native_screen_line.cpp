#include "screen_line.hpp"
#include <cassert>

using namespace neur;

static void only_idle_windows_take_a_line() {
  WindowFacts idle;
  idle.flags.read = true;
  idle.flags.scene_state = 1;
  idle.alive = true;
  idle.manager = 2;
  assert(!screen_line_block(idle));
  for (size_t i = 0; i < 4; ++i)
    for (const int32_t state : {4, -1}) { // busy, unreadable
      auto busy = idle;
      busy.states[i] = state;
      assert(screen_line_block(busy));
    }
  for (const uint32_t bit : {0x40000000u, 0x20000000u, 0x20u, 0x80000000u, 0x8000u, 0x10u}) {
    auto event = idle;
    event.flags.sta = bit;
    assert(screen_line_block(event));
  }
  auto hacking = idle;
  hacking.flags.game = flags::game_hacking;
  assert(screen_line_block(hacking));
  auto loading = idle;
  loading.manager = 0;
  assert(screen_line_block(loading));
  auto suspended = idle;
  suspended.sta2 = 0x40000000u;
  assert(screen_line_block(suspended));
  auto call = idle; // between two lines of a radio call
  call.portrait = true;
  assert(screen_line_block(call));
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
  assert(!line.waiting(0));
}

// Steps of 16 ms with every window free, up to `until`; the line posted, if any.
static std::optional<std::string> run(ScreenLine &line, uint64_t &now, uint64_t until) {
  std::optional<std::string> shown;
  for (; now < until; now += 16)
    if (auto text = line.step(now, true)) {
      assert(!shown);
      shown = text;
    }
  return shown;
}

static void a_line_is_shown_once() {
  ScreenLine line;
  uint64_t now = 0;
  assert(!run(line, now, 1000));
  line.offer(1, 1, "one", 2000);
  assert(run(line, now, 1100) == "one");
  line.offer(1, 1, "one", 2100); // the next control repeats it
  assert(!run(line, now, 1200));
  line.offer(1, 2, "two", 2200);
  assert(run(line, now, 1300) == "two");
  line.offer(1, 1, "one", 2300);
  assert(!run(line, now, 1400));
  line.offer(2, 1, "one", 2400); // another bridge counts from the start
  assert(run(line, now, 1500) == "one");
}

static void a_waiting_line_is_replaced_or_dropped() {
  ScreenLine line;
  uint64_t now = 0;
  run(line, now, 1000);
  line.offer(1, 1, "one", 2000);
  line.offer(1, 2, "two", 2000);
  assert(line.waiting(now) == 2);
  assert(run(line, now, 1100) == "two");
  line.offer(1, 3, "three", now); // the lease has ended
  assert(!run(line, now, 1200));
  line.offer(1, 3, "three", 3000);
  line.withdraw();
  assert(!run(line, now, 1300));
  line.offer(1, 3, "three", 3000);
  line.offer(1, 0, "", 3000); // the bridge has stopped asking
  assert(!run(line, now, 1400));
}

// The script of a radio conversation looks once a frame whether the window has
// closed, and posts the next part when it has.
static void the_next_part_of_a_conversation_goes_first() {
  ScreenLine line;
  uint64_t now = 0;
  for (; now < 1000; now += 16) {
    line.offer(1, 1, "Pod gun: on", now + 1000);
    assert(!line.step(now, false));
  }
  assert(!line.step(now, true)); // the first part closes; the script has not run yet
  now += 16;
  for (const auto end = now + 1000; now < end; now += 16) { // the second part
    line.offer(1, 1, "Pod gun: on", now + 1000);
    assert(!line.step(now, false));
  }
  const auto closed = now;
  line.offer(1, 1, "Pod gun: on", now + 1000);
  while (!line.step(now, true))
    now += 16;
  assert(now - closed >= 450 && now - closed <= 550);
}

static void time_without_steps_is_no_free_time() {
  ScreenLine line;
  assert(!line.step(1000, false));
  line.offer(1, 1, "Pod gun: on", 9000);
  assert(!line.step(1016, true));
  assert(!line.step(8000, true)); // a load or a hitch: the script did not run either
}

static void its_own_line_is_no_dialogue() {
  ScreenLine line;
  uint64_t now = 0;
  assert(!line.own(""));
  line.offer(1, 1, "Pod gun: on", 2000);
  assert(!line.own("Pod gun: on"));
  assert(run(line, now, 1000));
  assert(line.own("Pod gun: on"));
  run(line, now, 60000); // drawn after a long pause
  assert(line.own("Pod gun: on"));
  assert(!line.own("Pod"));
}

int main() {
  only_idle_windows_take_a_line();
  only_plain_text_is_taken();
  a_line_is_shown_once();
  a_waiting_line_is_replaced_or_dropped();
  the_next_part_of_a_conversation_goes_first();
  time_without_steps_is_no_free_time();
  its_own_line_is_no_dialogue();
}
