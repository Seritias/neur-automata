#include "pod_lease.hpp"
#include "taunt.hpp"
#include <cassert>
#include <vector>

using namespace neur;
using Step = TauntFlashes::Step;

// The light over one taunt, one entry a frame from the first flash on, and what
// an enemy in front of the Pod counts by the game's own rule (6bca00).
struct Watched {
  std::vector<bool> light;
  int counted{};
  float gap_left{}, armed{};
  void frame(bool lit, float time) {
    light.push_back(lit);
    if (!lit) {
      if (gap_left <= 0)
        counted = 0;
      else
        gap_left -= time;
      armed = gap_left;
    } else {
      if (armed > 0) {
        ++counted;
        armed = 0;
      }
      gap_left = 60;
    }
  }
};

static Watched watch(bool lit_before, float time) { // the frame time
  TauntFlashes taunt;
  LightLock lock;
  Watched seen;
  uint32_t light = lit_before ? 2 : 0;
  for (uint64_t frame = 0;; ++frame) {
    assert(frame < 500);
    const auto step = taunt.step(1000 + static_cast<uint64_t>(frame * 17 * time), false, true, light != 0, time);
    std::optional<bool> flash;
    if (step == Step::light || step == Step::dark)
      flash = step == Step::light;
    if (const auto wanted = lock.step(true, {}, light, flash))
      light = *wanted;
    if (flash)
      assert((light != 0) == *flash);
    seen.frame(light != 0, time);
    if (step == Step::done) {
      const int counted = seen.counted;
      while (taunt.rest(time)) {
        light = lock.step(true, {}, light, false).value_or(light);
        seen.frame(light != 0, time);
      }
      assert(seen.counted == 0); // forgotten, so no later blink adds to it
      light = lock.step(true, {}, light).value_or(light);
      assert(light == (lit_before ? 2u : 0u));
      seen.counted = counted;
      return seen;
    }
  }
}

static void six_flashes_taunt_from_a_dark_and_from_a_lit_light() {
  for (const auto &[lit, time] : {std::pair{false, 1.f}, {true, 1.f}, {false, 2.f}, {true, 0.42f}}) {
    const auto seen = watch(lit, time);
    assert(seen.counted >= 5);
    int flashes = 0;
    for (size_t i = 1; i < seen.light.size(); ++i)
      flashes += seen.light[i] && !seen.light[i - 1];
    assert(flashes == 6);
  }
}

static void the_flashes_wait_for_a_silent_gun() {
  TauntFlashes taunt;
  uint64_t now = 1000;
  for (int i = 0; i < 40; ++i)
    assert(taunt.step(now += 17, true, true, false, 1) == Step::wait);
  uint32_t waited = 0;
  while (taunt.step(now += 17, false, true, false, 1) == Step::wait)
    ++waited;
  assert(waited == TauntFlashes::quiet_frames - 1);
}

static void a_light_the_game_keeps_off_ends_the_wait() {
  TauntFlashes taunt;
  assert(taunt.step(1000, false, false, false, 1) == Step::wait);
  assert(taunt.step(1000 + TauntFlashes::limit_ms - 1, false, false, false, 1) == Step::wait);
  assert(taunt.step(1000 + TauntFlashes::limit_ms, false, false, false, 1) == Step::blocked);
}

static void the_light_is_back_after_the_flashes() {
  for (const uint32_t found : {0u, 1u, 2u}) {
    // The last flash left it lit or dark, and then the taunt or the lease ends.
    for (const bool flash : {false, true})
      for (const bool leased : {false, true}) {
        LightLock lock;
        assert(!lock.step(true, {}, found));
        uint32_t light = lock.step(true, {}, found, flash).value_or(found);
        assert((light != 0) == flash);
        light = lock.step(leased, {}, light).value_or(light);
        assert(light == found);
        // Without a lease the button is the human's again at once.
        if (!leased)
          assert(!lock.step(false, {}, found ? 0 : 1));
      }
  }
}

static void a_light_set_during_the_flashes_counts_after_them() {
  LightLock lock;
  assert(!lock.step(true, {}, 0));
  assert(lock.step(true, true, 0, true) == 1u);
  assert(lock.step(true, true, 1, false) == 0u);
  assert(lock.step(true, true, 0) == 1u);
  assert(lock.step(true, false, 1, false) == 0u);
  assert(!lock.step(true, false, 0));
}

int main() {
  six_flashes_taunt_from_a_dark_and_from_a_lit_light();
  the_flashes_wait_for_a_silent_gun();
  a_light_the_game_keeps_off_ends_the_wait();
  the_light_is_back_after_the_flashes();
  a_light_set_during_the_flashes_counts_after_them();
}
