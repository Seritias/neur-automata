#include "scanner.hpp"
#include <cassert>
#include <limits>
#include <map>

using namespace neur;

static constexpr ScanHold::Facts running{true, true, false};

static void one_request_holds_the_button_for_the_whole_search() {
  ScanHold scan;
  assert(!scan.step(0, running)); // nothing without a request
  scan.start(4, 1000, false);
  assert(scan.step(1000, running));
  assert(scan.step(1000 + ScanHold::limit_ms - 1, running));
  assert(!scan.step(1000 + ScanHold::limit_ms, running));
  assert(!scan.step(1000, running)); // and does not come back by itself
}

static void the_button_is_let_go_when_the_scan_loses_its_place() {
  for (const auto &facts : {ScanHold::Facts{false, true, false}, {true, false, false}}) {
    ScanHold scan;
    scan.start(1, 0, false);
    assert(!scan.step(16, facts));
    assert(!scan.step(32, running));
  }
}

static void the_gun_ends_a_scan_only_when_it_gets_a_target() {
  constexpr ScanHold::Facts shooting{true, true, true};
  ScanHold scan;
  scan.start(1, 0, true); // asked for in a fight
  assert(scan.step(16, shooting));
  assert(scan.step(32, running)); // the target is gone
  assert(!scan.step(48, shooting)); // and there is a new one
}

static void a_taunt_does_not_end_a_scan() {
  // As the adapter gives the gun while the bridge holds it for a taunt.
  const auto silenced = [](const ScanHold &scan) { return ScanHold::Facts{true, true, scan.gun}; };
  constexpr ScanHold::Facts shooting{true, true, true};
  ScanHold scan;
  scan.start(1, 0, true);
  assert(scan.step(16, shooting) && scan.step(32, silenced(scan)) && scan.step(48, shooting));
  scan.start(2, 100, false);
  assert(scan.step(116, silenced(scan)) && !scan.step(132, shooting));
}

// The game's list, laid out as in its memory.
struct Memory {
  static constexpr uintptr_t list = 0x1000, end = 0x9000;
  std::map<uintptr_t, uint64_t> words;
  std::map<uint32_t, std::array<float, 3>> there;

  explicit Memory(std::vector<uint32_t> handles) {
    words[list + 8] = end;
    uintptr_t slot = list;
    for (uintptr_t node = 0x2000; const auto handle : handles) {
      words[slot] = node;
      words[node] = handle;
      slot = node + 0x10;
      node += 0x18;
    }
    words[slot] = end;
  }
  auto scan(std::array<float, 3> from = {}) const {
    return hidden_items(
        list, from,
        [&](uintptr_t at, auto &value) {
          const auto found = words.find(at);
          if (found == words.end())
            return false;
          value = static_cast<std::remove_reference_t<decltype(value)>>(found->second);
          return true;
        },
        [&](uint32_t handle) {
          const auto found = there.find(handle);
          return found == there.end() ? std::nullopt : std::optional(found->second);
        });
  }
};

static void items_that_are_still_there_are_counted() {
  Memory memory({1, 2, 3, 4});
  memory.there = {{1, {30, 0, 0}}, {2, {0, 0, -12}}, {4, {0, 6000, 0}}};
  const auto found = memory.scan(); // 3 has been taken, 4 is out of reach
  assert(found && found->count == 2);
  assert((*found->nearest == std::array<float, 3>{0, 0, -12}));
  // The nearest one is measured in all three dimensions, as the Scanner does.
  memory.there[2] = {0, 40, 0};
  assert((*memory.scan()->nearest == std::array<float, 3>{30, 0, 0}));
}

static void an_empty_list_is_an_answer_and_a_broken_one_is_not() {
  const auto none = Memory({}).scan();
  assert(none && none->count == 0 && !none->nearest);

  Memory loop({1, 2});
  loop.there = {{1, {1, 0, 0}}, {2, {2, 0, 0}}};
  loop.words[0x2018 + 0x10] = 0x2000;
  assert(!loop.scan());

  Memory cut({1, 2});
  cut.words[0x2000 + 0x10] = 0;
  assert(!cut.scan());

  Memory missing({});
  missing.words.clear();
  assert(!missing.scan());
}

static void a_position_that_is_no_number_is_left_out() {
  Memory memory({1});
  memory.there[1] = {std::numeric_limits<float>::quiet_NaN(), 0, 0};
  assert(memory.scan()->count == 0);
}

static void a_spot_is_described_from_the_camera() {
  const auto axes = ground_axes(0, -1, 1, 0);
  const auto view = view_of({5, 3, -40}, {5, 1, 0}, axes);
  assert(view && view->distance == 40 && view->up == 2 && view->radius == 0);
  assert(view->ahead == 40 && view->right == 0);
}

int main() {
  one_request_holds_the_button_for_the_whole_search();
  the_button_is_let_go_when_the_scan_loses_its_place();
  the_gun_ends_a_scan_only_when_it_gets_a_target();
  a_taunt_does_not_end_a_scan();
  items_that_are_still_there_are_counted();
  an_empty_list_is_an_answer_and_a_broken_one_is_not();
  a_position_that_is_no_number_is_left_out();
  a_spot_is_described_from_the_camera();
}
