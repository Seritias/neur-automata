// The game's half of two levers on the android itself: Neuro's self-destruct
// and the lock-on on Hard. dinput8.cpp includes it once, after its memory
// helpers; self_destruct.hpp and lock_on.hpp hold what can be tested without
// the game.
#include "lock_on.hpp"
#include "self_destruct.hpp"

namespace android {

// Until when the two-stick read says "held" for the local player. Each input
// frame that wants it moves it on, so it lapses when those frames stop.
static std::atomic<uint64_t> sticks_held_until{};
static std::atomic<bool> self_destruct_installed{};
struct SelfDestructAttempt {
  uint64_t epoch{}, high_water{};
  uintptr_t player{};
  neur::SelfDestruct run;
};
static SelfDestructAttempt self_destruct; // under program_state_mutex
struct SelfDestructFeedback {
  uint64_t epoch{}, nonce{};
  const char *status{"idle"}, *reason{""};
};
static SelfDestructFeedback self_destruct_feedback; // under program_feedback_mutex
static SelfDestructFeedback read_self_destruct_feedback() {
  std::lock_guard<std::mutex> lock(program_feedback_mutex);
  return self_destruct_feedback;
}

// Whether the android is in the explosion that Neuro set off, until a second after it.
// The game takes no attack of the android meanwhile, so what dies there without a shot
// dies of it. Which attacker its record names is not known.
static bool explosion_is_hers() {
  static constexpr uint64_t after_ms = 1000;
  static uint64_t until{};
  std::lock_guard<std::mutex> lock(program_state_mutex);
  uint32_t action{};
  const auto now = now_ms();
  if (self_destruct.player && self_destruct.player == local_behavior.load() &&
      read_at(self_destruct.player + 0x670, action) && self_destruct.run.exploding(action))
    until = now + after_ms;
  return now < until;
}

using SelfDestructInput = uint32_t(WINAPI *)(void *);
static SelfDestructInput original_self_destruct_input{};
static uint32_t WINAPI self_destruct_input_hook(void *controller) {
  try {
    const auto now = now_ms();
    if (now < sticks_held_until.load() &&
        reinterpret_cast<uintptr_t>(controller) == local_behavior.load() + 0xca0 &&
        current_order().leased(now)) {
      // The function's own three tests, in which the game takes no such input.
      uint32_t stop{}, stop2{}, game{};
      if (read_at(exe_base + build->flags_stop, stop) &&
          read_at(exe_base + build->flags_stop2, stop2) &&
          read_at(exe_base + build->flags_game, game) &&
          !(stop & neur::flags::stop_player_key) &&
          !(stop2 & neur::flags::stop2_hap_player_key) && !(game & neur::flags::game_hacking))
        return 1;
    }
  } catch (...) {
    note_hook_error("self-destruct input");
  }
  return original_self_destruct_input(controller);
}

static bool read_self_destruct_facts(uintptr_t player, neur::SelfDestructFacts &f) {
  uint32_t model{}, setting{};
  const bool read =
      read_at(player + 0x670, f.action) && read_at(player + 0x858, f.hp) &&
      read_at(player + 0x5b8, model) && read_at(exe_base + build->self_destruct_setting, setting) &&
      read_at(player + 0x12ac4, f.berserk) && read_at(player + 0x16ee0, f.exploded) &&
      read_at(player + 0x12a68, f.controlling) && read_at(player + 0x12aa4, f.state_12aa4) &&
      read_at(player + 0xbc4, f.state_bc4) && read_at(player + 0x1783c, f.state_1783c) &&
      read_at(player + 0x10620, f.state_10620) && read_at(player + 0x16d18, f.limits);
  f.a2 = model - 0x10100u < 2;
  f.setting = setting != 0;
  return read;
}

// One input frame of the local player, under program_state_mutex. `owned` is
// whether the lease holds and the android on foot takes input.
static void self_destruct_frame(uintptr_t player, const neur::Order &command, bool owned) {
  auto &attempt = self_destruct;
  const auto now = now_ms();
  const auto before = attempt.run.at;
  const auto known = attempt.high_water;
  bool answered = false;
  if (attempt.epoch != command.epoch) {
    attempt = {};
    attempt.epoch = command.epoch;
    answered = true;
  }
  // One at a time: the bridge sends no second request while one is pending.
  if (command.leased(now) && !attempt.run.pending() &&
      neur::program::fresh_nonce(command.self_destruct_nonce, attempt.high_water)) {
    attempt.high_water = command.self_destruct_nonce;
    attempt.player = player;
    attempt.run.begin(now);
  }
  bool held = false;
  neur::SelfDestructFacts facts;
  if (attempt.run.pending() && read_self_destruct_facts(player, facts)) {
    const bool allowed = owned && self_destruct_installed && attempt.player == player &&
                         command.self_destruct_nonce == attempt.high_water;
    held = attempt.run.step(now, allowed, facts);
  }
  sticks_held_until = held ? now + 250 : 0;
  // A request refused on its first frame leaves the step as the last one's failure.
  if (!answered && attempt.run.at == before && attempt.high_water == known)
    return;
  {
    std::lock_guard<std::mutex> lock(program_feedback_mutex);
    self_destruct_feedback = {attempt.epoch, attempt.high_water, neur::self_destruct_status(attempt.run.at),
                              attempt.run.reason};
  }
  if (attempt.high_water)
    log_line("self-destruct nonce=" + std::to_string(attempt.high_water) + " " +
             neur::self_destruct_status(attempt.run.at) + " " + attempt.run.reason +
             " action=" + hex(facts.action) + " hp=" + std::to_string(facts.hp) +
             " exploded=" + std::to_string(facts.exploded));
}

// The code at these tests is the one the table expects.
static bool lock_on_checked{}, ship_hit_checked{};
// Change the byte if it has to change. Only the bridge's thread calls this, and
// DllMain once that thread is gone. The threads that run the test keep running:
// the page stays executable, and one byte is written at once, so they meet the
// old level or the new one. Returns false if the page cannot be written.
static bool set_level(uintptr_t at, uint8_t level, bool lifted, bool &changed) {
  uint8_t now{};
  if (!read_at(at, now))
    return false;
  const auto wanted = neur::lock_on::change(lifted, now, level);
  if (!wanted)
    return true;
  DWORD protection{};
  if (!VirtualProtect(reinterpret_cast<void *>(at), 1, PAGE_EXECUTE_READWRITE, &protection))
    return false;
  *reinterpret_cast<volatile uint8_t *>(at) = *wanted;
  VirtualProtect(reinterpret_cast<void *>(at), 1, protection, &protection);
  FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void *>(at), 1);
  changed = true;
  return true;
}
static bool set_lock_on(bool lifted, bool &changed) {
  return set_level(exe_base + build->lockon_difficulty + neur::lock_on::level_offset,
                   neur::lock_on::hard, lifted, changed);
}
static bool set_ship_hit(bool lifted, bool &changed) {
  bool ok = true;
  for (const auto site : build->ship_hit_difficulty)
    ok &= set_level(exe_base + site + neur::lock_on::hit_level_offset, neur::lock_on::very_hard,
                    lifted, changed);
  return ok;
}
// Keep the lock-on on Hard while lock_on::lift says so, and as the game has it otherwise.
static void lift_lock_on(bool lifted) {
  static bool failed{};
  if (!lock_on_checked)
    return;
  bool changed = false;
  const bool ok = set_lock_on(lifted, changed);
  if (changed)
    log_line(std::string("lock-on on Hard ") + (lifted ? "lifted" : "put back"));
  if (!ok && !failed)
    log_line("the lock-on test cannot be changed");
  failed = !ok;
}
// While it is lifted, a hit on Very Hard costs the ship one life and not all of them.
static void lift_ship_hit(bool lifted) {
  if (!ship_hit_checked)
    return;
  bool changed = false;
  if (!set_ship_hit(lifted, changed)) {
    log_line("the test of a hit on the ship cannot be changed");
    set_ship_hit(false, changed);
    ship_hit_checked = false;
  } else if (changed)
    log_line(std::string("ship hit on Very Hard ") + (lifted ? "lifted" : "put back"));
}
static void unload() {
  bool changed = false;
  if (lock_on_checked)
    set_lock_on(false, changed);
  if (ship_hit_checked)
    set_ship_hit(false, changed);
}

static void install() {
  if (!enable_pod_control || !build || !input_hook_installed)
    return;
  if (code_is(exe_base + build->self_destruct_input, neur::code::self_destruct_input(*build))) {
    const auto at = reinterpret_cast<void *>(exe_base + build->self_destruct_input);
    self_destruct_installed =
        MH_CreateHook(at, reinterpret_cast<void *>(&self_destruct_input_hook),
                      reinterpret_cast<void **>(&original_self_destruct_input)) == MH_OK &&
        MH_EnableHook(at) == MH_OK;
  }
  const bool getter =
      code_is(exe_base + build->difficulty_getter, neur::code::difficulty_getter(*build));
  lock_on_checked =
      getter && code_is(exe_base + build->lockon_difficulty, neur::code::lockon_test(*build));
  ship_hit_checked = getter && std::ranges::all_of(build->ship_hit_difficulty, [](uint32_t site) {
    return code_is(exe_base + site, neur::code::ship_hit_test(*build, site));
  });
  log_line("self-destruct input hook=" + std::to_string(self_destruct_installed) +
           " lock-on test=" + std::to_string(lock_on_checked) +
           " ship hit test=" + std::to_string(ship_hit_checked));
}

} // namespace android
