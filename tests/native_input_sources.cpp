#include "input_sources.hpp"
#include <cassert>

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
    auto actual = niero::read_pod_input_sources(
        0x10000, [&](uintptr_t address, std::array<uint32_t, 3> &value) {
          assert(address == 0x10720);
          value = test.sources;
          return true;
        });
    assert(actual.primary == test.primary);
    assert(actual.program == test.program);
  }

  auto unreadable = niero::read_pod_input_sources(
      0x10000, [](uintptr_t, std::array<uint32_t, 3> &value) {
        value = {1, 1, 1}; // Even a partial failed read grants no permission.
        return false;
      });
  assert(!unreadable.primary && !unreadable.program);
  auto missing = niero::read_pod_input_sources(
      0, [](uintptr_t, std::array<uint32_t, 3> &) {
        assert(false); // No controller must not produce a relative read.
        return true;
      });
  assert(!missing.primary && !missing.program);
}
