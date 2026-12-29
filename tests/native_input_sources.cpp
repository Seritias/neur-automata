#include "input_sources.hpp"
#include <cassert>
#include <type_traits>

// Memory of a player at 0x10000: the three source words, and whether they work a fixed gun.
static auto player_with(std::array<uint32_t, 3> sources, uint32_t fixed_gun) {
  return [=](uintptr_t address, auto &value) {
    if constexpr (std::is_same_v<std::decay_t<decltype(value)>, uint32_t>) {
      assert(address == 0x10000 + neur::fixed_gun);
      value = fixed_gun;
    } else {
      assert(address == 0x10000 + 0xca0 + 0x720);
      value = sources;
    }
    return true;
  };
}

int main() {
  // Expected permissions from original ProcessButtons source branches.
  struct Case {
    std::array<uint32_t, 3> sources;
    bool primary, program;
  };
  constexpr Case cases[] = {
      {{0, 0, 0}, false, false}, {{1, 0, 0}, true, true},
      {{0, 1, 0}, true, false},  {{0, 0, 1}, true, true},
      {{1, 1, 0}, true, true},   {{1, 0, 1}, true, true},
      {{0, 1, 1}, true, true},   {{1, 1, 1}, true, true},
      {{0, 7, 0}, true, false}, {{0, 0, 0xffffffff}, true, true},
  };
  for (const auto &test : cases) {
    auto actual = neur::read_pod_input_sources(0x10000, player_with(test.sources, 0));
    assert(actual.primary == test.primary);
    assert(actual.program == test.program);
  }

  // The fire button shoots a cannon there, and every button is the human's.
  const auto at_cannon = neur::read_pod_input_sources(0x10000, player_with({1, 1, 1}, 1));
  assert(!at_cannon.primary && !at_cannon.program);

  auto unreadable = neur::read_pod_input_sources(
      0x10000, [](uintptr_t, auto &value) {
        value = {1}; // Even a partial failed read grants no permission.
        return false;
      });
  assert(!unreadable.primary && !unreadable.program);
  auto missing = neur::read_pod_input_sources(
      0, [](uintptr_t, auto &) {
        assert(false); // No player must not produce a relative read.
        return true;
      });
  assert(!missing.primary && !missing.program);
}
