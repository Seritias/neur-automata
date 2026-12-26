// The half of hacking.hpp that reads the running game. dinput8.cpp includes it once,
// after its helpers for machines.

// What came of 9S's last hack, for the snapshots of the next three seconds.
struct HackEvent {
  uint64_t id{}, created{};
  uint32_t machine{};
  neur::hacking::Result result;
  std::optional<int32_t> hp; // what the hack left it
};
static std::mutex hack_mutex;
static HackEvent hack_event; // under hack_mutex
static std::optional<int32_t> machine_hp(uint32_t handle) {
  const auto behavior = behavior_for_handle(handle);
  int32_t hp{};
  return behavior && is_em_base(behavior) && read_at(behavior + 0x858, hp) ? std::optional(hp)
                                                                           : std::nullopt;
}
using HackEnd = void(WINAPI *)();
static HackEnd original_hack_end{};
static void WINAPI hack_end_hook() {
  neur::hacking::Hack hack;
  neur::hacking::Effect effect;
  bool ordinary = false;
  try {
    ordinary = read_at(exe_base + build->hacking_flags, hack.flags) &&
               read_at(exe_base + build->hacking_phase, hack.phase) &&
               read_at(exe_base + build->hacking_story, hack.story) &&
               read_at(exe_base + build->flags_sta + 4, hack.sta2) &&
               read_at(exe_base + build->hacking_option, hack.option) &&
               read_at(exe_base + build->hacking_target, hack.machine);
    effect.hp_before = machine_hp(hack.machine);
    hack.em_base = effect.hp_before.has_value();
    ordinary = ordinary && neur::hacking::counts(hack);
  } catch (...) {
    ordinary = false;
    note_hook_error("hack end");
  }
  original_hack_end();
  if (!ordinary)
    return;
  try {
    effect.hp_after = machine_hp(hack.machine);
    uint32_t ally{}, controlling{}, steered{};
    if (const auto behavior = behavior_for_handle(hack.machine); behavior && is_em_base(behavior))
      effect.ally = read_at(behavior + 0x28228, ally) && ally != 0;
    const auto player = local_behavior.load(std::memory_order_acquire);
    // For a machine of several parts, the game steers the whole and not the hacked part.
    if (player && read_at(player + 0x12a68, controlling) && controlling &&
        read_at(player + 0x12a6c, steered) && hack.option == neur::hacking::remote_control) {
      effect.controlled = true;
      hack.machine = steered;
    }
    std::lock_guard<std::mutex> lock(hack_mutex);
    hack_event = {hack_event.id + 1, now_ms(), hack.machine, neur::hacking::result(hack, effect),
                  effect.hp_after};
    log_line("hack " + std::string(hack_event.result.outcome) + " machine=" + hex(hack.machine) +
             " flags=" + hex(hack.flags) + " option=" + std::to_string(hack.option) +
             " hp=" + std::to_string(effect.hp_before.value_or(-1)) + "->" +
             std::to_string(effect.hp_after.value_or(-1)));
  } catch (...) {
    note_hook_error("hack end");
  }
}
// Whether a hack just destroyed this machine. The HP that a hack takes leaves no record of a
// hit, so the machine still names whoever hit it before.
static bool destroyed_by_hack(uint32_t handle) {
  std::lock_guard<std::mutex> lock(hack_mutex);
  return hack_event.result.destroyed && hack_event.machine == handle &&
         now_ms() - hack_event.created < 3000;
}
static json hack_json() {
  std::lock_guard<std::mutex> lock(hack_mutex);
  if (!hack_event.id || now_ms() - hack_event.created > 3000)
    return nullptr;
  return {{"id", hack_event.id},
          {"machine", "e-" + hex(hack_event.machine).substr(2)},
          {"outcome", hack_event.result.outcome},
          {"destroyed", hack_event.result.destroyed},
          {"hp", hack_event.hp ? json(std::max(*hack_event.hp, 0)) : json(nullptr)}};
}
