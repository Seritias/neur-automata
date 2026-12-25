// The probe's half that reads and writes the running game. dinput8.cpp includes
// it once, after its memory helpers; probe.hpp holds what can be tested without
// the game. Nothing here runs unless the adapter was installed with
// `install --probe` and every code site in probe.hpp matched.
#include "probe.hpp"

namespace probe_live {
namespace np = neur::probe;

static const np::Addresses *table{};
static std::string unavailable{"the probe is starting"}; // why `active` is false
static std::atomic<bool> active{};
static FILE *file{};
static std::mutex file_mutex;
static std::atomic<uint64_t> frames{};     // input frames of the local player
static std::atomic<uint64_t> last_frame{}; // ms
static std::atomic<uintptr_t> player{};    // found by the scan, with or without a bridge
static std::atomic<uint32_t> player_handle{};
static std::atomic<uint64_t> running_test{};

// One JSON line: tick, wall clock, frame and the running test, then the fields.
static void note(const char *kind, json fields = json::object()) {
  SYSTEMTIME now{};
  GetSystemTime(&now);
  char utc[40];
  snprintf(utc, sizeof(utc), "%04d-%02d-%02dT%02d:%02d:%02d.%03dZ", now.wYear, now.wMonth,
           now.wDay, now.wHour, now.wMinute, now.wSecond, now.wMilliseconds);
  json line{{"t", now_ms()}, {"utc", utc}, {"frame", frames.load()}, {"kind", kind}};
  if (const auto id = running_test.load())
    line["test"] = id;
  line.update(fields);
  const auto text = line.dump(-1, ' ', false, json::error_handler_t::replace);
  std::lock_guard<std::mutex> lock(file_mutex);
  if (file) {
    fprintf(file, "%s\n", text.c_str());
    fflush(file);
  }
}

template <class T> static T peek(uintptr_t address, T fallback = {}) {
  T value{};
  return read_at(address, value) ? value : fallback;
}
static json names(const np::Blocks &blocks) {
  json out = json::array();
  for (size_t i = 0; i < blocks.count; ++i)
    out.push_back(blocks.names[i]);
  return out;
}

// The message windows of the manager, by offset.
constexpr uintptr_t talk = 0x8, playable = 0x398, novel = 0xe70, pod_talk = 0x1230;
static uintptr_t manager() { return exe_base + table->message_manager; }
static uintptr_t program_entry(uint32_t type) {
  return exe_base + build->equipped_programs + type * 4ull;
}

struct Enemy {
  uint32_t handle{};
  std::string type;
  float distance{};
  int32_t flashes{};
  float time_left{}, multiplier{};
};
static std::mutex enemy_mutex;
static std::vector<Enemy> enemies; // under enemy_mutex, nearest first
static std::atomic<bool> enemy_near{};
static bool read_taunt(uintptr_t behavior, Enemy &enemy) {
  return read_at(behavior + 0x2bd10, enemy.flashes) &&
         read_at(behavior + 0x2bd08, enemy.time_left) &&
         read_at(behavior + 0x2bd0c, enemy.multiplier);
}

static thread_local uint32_t human_held{}, human_pressed{}; // set by human_input for frame

static np::Facts read_facts(uintptr_t owner) {
  np::Facts f;
  const auto handle = player_handle.load();
  f.active = peek<uint32_t>(owner + 0x10820, 3);
  f.requested = peek<uint32_t>(owner + 0x10824, 3);
  f.held = human_held;
  f.pressed = human_pressed;
  f.latch = peek<uint32_t>(owner + 0x15ea0);
  f.latched_id = peek<uint32_t>(owner + 0x15ea8);
  for (uint32_t i = 0; i < 3; ++i) {
    auto &pod = f.pods[i];
    const auto at = behavior_for_handle(peek<uint32_t>(owner + 0x10810 + i * 4ull));
    if (!at || !handle || peek<uint32_t>(at + 0xc80) != handle || !read_at(at + 0x187c, pod.type))
      continue;
    pod.present = true;
    pod.program = peek<int32_t>(at + 0x39b4, -1);
    pod.charge = peek<int32_t>(at + 0x3b70);
    pod.charge_time = peek<float>(at + 0x3b78);
    pod.charge_step = peek<float>(at + 0x3b7c);
    pod.assist = peek<int32_t>(at + 0x39bc);
    pod.gun_level = peek<int32_t>(at + 0x1b44);
    pod.shot3_full = peek<float>(at + 0x1b48);
    pod.shot3 = peek<float>(at + 0x1b4c);
    pod.shot4_full = peek<float>(at + 0x1b50);
    pod.shot4 = peek<float>(at + 0x1b54);
    pod.move_mode = peek<uint32_t>(at + 0x3dc0);
    pod.error_time = peek<float>(at + 0x1894);
    pod.cooldown = peek<float>(owner + 0x16a30 + i * 8ull);
    pod.cooldown_left = peek<float>(owner + 0x16a34 + i * 8ull);
    pod.equipped = pod.type < 3 ? peek<uint32_t>(program_entry(pod.type)) : 0;
  }
  f.action = peek<uint32_t>(owner + 0x670);
  f.phase = peek<uint32_t>(owner + 0x674);
  f.action_flags = peek<uint32_t>(owner + 0x884);
  f.self_destruct = peek<float>(owner + 0x1061c);
  f.self_destruct_held = peek<int32_t>(owner + 0x17854);
  f.exploded = peek<uint32_t>(owner + 0x16ee0);
  f.berserk = peek<uint32_t>(owner + 0x12ac4);
  f.petting = peek<float>(owner + 0x170ac);
  f.incoming = peek<float>(owner + 0x17590);
  f.hp = peek<int32_t>(owner + 0x858);
  f.max_hp = peek<int32_t>(owner + 0x85c);
  f.shown_hp = peek<int32_t>(owner + 0x10668);
  f.lock_target = peek<uint32_t>(owner + 0x1ae0);
  f.locked = peek<uint32_t>(owner + 0x1ae4);
  f.lock_state = peek<uint32_t>(owner + 0x16c80);
  f.light = peek<uint32_t>(owner + 0x174b0);
  f.light_block = peek<int32_t>(owner + 0x174b4);
  f.fired = peek<float>(owner + 0x177e4);
  f.controlling = peek<uint32_t>(owner + 0x12a68);
  f.state_12aa4 = peek<uint32_t>(owner + 0x12aa4);
  f.state_bc4 = peek<uint32_t>(owner + 0xbc4);
  f.state_1783c = peek<float>(owner + 0x1783c);
  f.state_10620 = peek<float>(owner + 0x10620);
  f.limits = peek<uint32_t>(owner + 0x16d18);
  f.model = peek<uint32_t>(owner + 0x5b8);
  f.local = peek<uint32_t>(owner + 0x10b64);
  f.flags = read_game_flags();
  f.sta2 = peek<uint32_t>(exe_base + build->flags_sta + 4); // STA2 follows STA
  f.difficulty = peek<int32_t>(exe_base + table->difficulty, -1);
  f.self_destruct_setting = peek<uint32_t>(exe_base + table->self_destruct_setting);
  read_at(exe_base + table->pet_counts, f.pets);
  f.conversation = conversation_open();
  // The ten fields the Pod switch tests; the one at +1614 is a float.
  for (const uintptr_t field : {0x158, 0x178, 0x320, 0xc38, 0xc58, 0xe00, 0xfe0, 0x13a0, 0x1614,
                                0x1684})
    f.windows_busy |= peek<uint32_t>(manager() + field) != 0;
  f.enemy_near = enemy_near.load();
  return f;
}

static json pod_json(const np::Facts &f, uint32_t held, uint32_t pressed) {
  json pods = json::array();
  for (const auto &p : f.pods) {
    if (!p.present) {
      pods.push_back(nullptr);
      continue;
    }
    pods.push_back({{"type", p.type},
                    {"program", p.program},
                    {"equipped", p.equipped},
                    {"charge", p.charge},
                    {"charge_time", p.charge_time},
                    {"charge_step", p.charge_step},
                    {"assist", p.assist},
                    {"gun_level", p.gun_level},
                    {"shot3_time", p.shot3},
                    {"shot3_full", p.shot3_full},
                    {"shot4_time", p.shot4},
                    {"shot4_full", p.shot4_full},
                    {"move_mode", p.move_mode},
                    {"error_time", p.error_time},
                    {"cooldown", p.cooldown},
                    {"cooldown_left", p.cooldown_left}});
  }
  return {{"active", f.active},         {"requested", f.requested},
          {"human_held", hex(f.held)},  {"human_pressed", hex(f.pressed)},
          {"held", hex(held)},          {"pressed", hex(pressed)},
          {"latch", f.latch},           {"latched_id", f.latched_id},
          {"fired", f.fired},           {"pods", pods}};
}
static json player_json(const np::Facts &f) {
  return {{"action", hex(f.action)},
          {"phase", f.phase},
          {"action_flags", hex(f.action_flags)},
          {"self_destruct", f.self_destruct},
          {"self_destruct_held", f.self_destruct_held},
          {"exploded", f.exploded},
          {"berserk", f.berserk},
          {"petting", f.petting},
          {"pets", f.pets},
          {"incoming", f.incoming},
          {"hp", f.hp},
          {"max_hp", f.max_hp},
          {"shown_hp", f.shown_hp},
          {"lock_target", hex(f.lock_target)},
          {"locked", f.locked},
          {"lock_state", f.lock_state},
          {"light", f.light},
          {"light_block", f.light_block},
          {"difficulty", f.difficulty},
          {"model", hex(f.model)},
          {"limits", hex(f.limits)},
          {"sta", hex(f.flags.sta)},
          {"sta2", hex(f.sta2)},
          {"stop", hex(f.flags.stop)},
          {"stop2", hex(f.flags.stop2)},
          {"game", hex(f.flags.game)},
          {"game_mode", f.flags.game_mode},
          {"scene_state", f.flags.scene_state},
          {"conversation", f.conversation}};
}

// What a sampler compares: a float stands in steps, so a running timer gives
// one line a step and not one a frame.
struct Values {
  std::vector<int64_t> v;
  Values &i(int64_t value) {
    v.push_back(value);
    return *this;
  }
  Values &f(double value, double step) {
    v.push_back(np::quantise(value, step));
    return *this;
  }
};
constexpr uint64_t sample_interval = 100; // ms, while no test runs

enum class Kind { none, pod, charge, swap, item, taunt, self_destruct, text };
struct Test {
  uint64_t id{};
  Kind kind{Kind::none};
  std::string name;
  bool running{}, started{}, stop{};
  uint64_t created{};
  json result;
  np::PodSwitch pod;
  np::Charge charge;
  bool charge_launch{};
  np::Swap swap;
  bool swapped{}, suspended{}; // the table holds our id; the watchdog put the old one back
  int item{}, count_before{}, hp_before{};
  uint32_t watched{};
  np::Flash flash;
  uint32_t light_before{};
  uintptr_t light_owner{}; // the player whose light the flashes write
  std::vector<uint32_t> taunted_before;
  np::SelfDestruct destruct;
  std::string text;
  bool posted{};
};
static std::mutex state_mutex;
// Under state_mutex.
static Test test;
static uint64_t tests{};
static bool cadence_on{};
static np::Cadence cadence;
static np::Facts last_facts;
static uint32_t last_held{}, last_pressed{}; // the words the game went on to read
static np::ChangeGate pod_gate, player_gate, enemy_gate, dialogue_gate, item_gate;
// Read by hooks on other threads.
static std::atomic<uint32_t> mask_bits{};
static std::atomic<int> light_latch{-1}; // the light state the mask keeps, or -1
static std::atomic<bool> destruct_hold{}, auto_use_skip{};
static std::atomic<uint64_t> auto_use_skipped{}, destruct_answers{}, masked_presses{};
static std::atomic<bool> choice_hold{}, choice_confirm{};
// The held option was on the cursor in an earlier frame of the open menu.
static std::atomic<bool> choice_shown{};
static std::atomic<uint32_t> choice_writes{};
static std::atomic<int> choice_option{-1};
static std::mutex text_mutex;
static std::string posted_text; // under text_mutex: the probe's own subtitle line
static uint64_t posted_at{};
static std::atomic<bool> text_seen{}, text_rendered{}; // in part, in full

static void finish(json result) {
  if (test.kind == Kind::self_destruct)
    destruct_hold = false;
  test.running = false;
  test.result = std::move(result);
  note("test_end", {{"name", test.name}, {"result", test.result}});
  running_test = 0;
}
static json blocked(const np::Blocks &blocks) {
  return {{"ok", false}, {"blocked", names(blocks)}};
}

using ItemCount = int(WINAPI *)(void *, int);
using ItemUsable = int(WINAPI *)(void *, int);
using UseItem = void(WINAPI *)(void *, int, float);
using ItemCall = uintptr_t(WINAPI *)(int);
using WindowPuts = uintptr_t(WINAPI *)(void *, int, uint64_t *, void *, int);
using OptsCall = uintptr_t(WINAPI *)(void *);
using StringIntern = uintptr_t(WINAPI *)(uint64_t *, const char *);
using StringRelease = uintptr_t(WINAPI *)(uint64_t *);
template <class F> static F game(uint32_t rva) { return reinterpret_cast<F>(exe_base + rva); }
static int item_count(int id) {
  return game<ItemCount>(table->item_count)(
      reinterpret_cast<void *>(exe_base + table->item_manager), id);
}

// The program input as the adapter's own press sends it: the held and pressed
// bit and, on the edge, the game's press buffer.
static void press_program(uintptr_t base, uint32_t &held, uint32_t &pressed, bool edge) {
  held |= np::bit::program;
  if (!edge)
    return;
  pressed |= np::bit::program;
  if (const auto tick = peek<uint32_t>(base + 0x790))
    write_at(base + 0x780, tick);
}
// Put the human's program back, unless something else wrote the entry meanwhile.
static bool restore_program() {
  const auto entry = program_entry(test.swap.type);
  const auto now = peek<uint32_t>(entry, ~0u);
  const bool ours = now == test.swap.id;
  if (ours)
    write_at(entry, test.swap.old);
  test.swapped = false;
  note("swap_restore", {{"entry_was", now}, {"restored", ours}, {"old", test.swap.old}});
  return ours;
}

static np::Blocks gates(const np::Facts &f) {
  switch (test.kind) {
  case Kind::pod:
    return np::switch_blocks(f, test.pod.goal == np::PodSwitch::Goal::index
                                    ? std::optional(test.pod.target) : std::nullopt);
  case Kind::charge:
    return np::charge_blocks(f, test.charge.level);
  case Kind::swap: {
    auto b = np::swap_blocks(f, test.swap.id);
    const auto *pod = f.pod();
    b.add(pod && pod->equipped == test.swap.id, "already_equipped");
    b.add(pod && pod->type > 2, "pod_type");
    return b;
  }
  case Kind::item:
    return np::item_blocks(f, test.item);
  case Kind::taunt:
    return np::taunt_blocks(f);
  case Kind::self_destruct:
    return np::self_destruct_blocks(f);
  default:
    return {};
  }
}

static std::vector<Enemy> taunt_state() {
  std::vector<Enemy> seen;
  std::lock_guard<std::mutex> lock(enemy_mutex);
  for (auto enemy : enemies)
    if (const auto at = behavior_for_handle(enemy.handle); at && read_taunt(at, enemy))
      seen.push_back(enemy);
  return seen;
}
static json enemy_json(const std::vector<Enemy> &list) {
  json out = json::array();
  for (const auto &e : list)
    out.push_back({{"handle", hex(e.handle)},
                   {"type", e.type},
                   {"distance", e.distance},
                   {"flashes", e.flashes},
                   {"taunt_left", e.time_left},
                   {"multiplier", e.multiplier}});
  return out;
}

// One input frame of the running test. It may add to the words the game reads.
static void run_test(const np::Facts &f, uintptr_t base, uint32_t &held, uint32_t &pressed) {
  if (!test.running || test.kind == Kind::text)
    return;
  const auto owner = base - 0xca0;
  const bool swap_open = test.kind == Kind::swap && (test.swapped || test.suspended);
  if (test.stop && !swap_open) {
    json result{{"ok", false}, {"stopped", true}};
    if (test.kind == Kind::taunt && test.watched)
      write_at(owner + 0x174b0, test.light_before);
    if (test.kind == Kind::self_destruct)
      result.update({{"frames", test.destruct.frames},
                     {"progress", test.destruct.progress},
                     {"answers", destruct_answers.load()},
                     {"action", hex(f.action)}});
    finish(std::move(result));
    return;
  }
  if (!test.started) {
    const auto blocks = gates(f);
    if (!blocks.clear()) {
      finish(blocked(blocks));
      return;
    }
    test.started = true;
    note("test_start", {{"name", test.name}});
  }
  const auto *pod = f.pod();
  switch (test.kind) {
  case Kind::pod: {
    using Step = np::PodSwitch::Step;
    const auto step = test.pod.step(f.active, f.requested);
    if (step == Step::press_next || step == Step::press_previous) {
      const auto bit = step == Step::press_next ? np::bit::next_pod : np::bit::previous_pod;
      held |= bit;
      pressed |= bit;
      note("pod_press", {{"input", step == Step::press_next ? "next" : "previous"},
                         {"active", f.active}, {"requested", f.requested},
                         {"press", test.pod.presses}});
    } else if (step != Step::wait) {
      finish({{"ok", step == Step::done},       {"from", test.pod.first_active},
              {"active", f.active},             {"requested", f.requested},
              {"presses", test.pod.presses}});
    }
    break;
  }
  case Kind::charge: {
    using Step = np::Charge::Step;
    held &= ~np::bit::program;
    pressed &= ~np::bit::program;
    if (!pod) {
      finish({{"ok", false}, {"error", "the active Pod is gone"}});
      break;
    }
    const auto step = test.charge.step(pod->charge);
    if (step == Step::press || step == Step::hold)
      press_program(base, held, pressed, step == Step::press);
    test.charge_launch |= test.charge.released &&
                          (np::launch_pose(f.action) || (pod->program > 0));
    if (step == Step::release)
      note("charge_release", {{"charge", pod->charge}, {"held_frames", test.charge.frames},
                              {"timed_out", test.charge.timed_out}});
    if (step == Step::done)
      finish({{"ok", test.charge.reached >= test.charge.level && test.charge_launch},
              {"level", test.charge.level},
              {"reached", test.charge.reached},
              {"held_frames", test.charge.frames},
              {"timed_out", test.charge.timed_out},
              {"launch_seen", test.charge_launch}});
    break;
  }
  case Kind::swap: {
    using Step = np::Swap::Step;
    held &= ~np::bit::program;
    pressed &= ~np::bit::program;
    if (test.suspended) {
      // The watchdog put the human's program back while no input frame came.
      test.suspended = false;
      if (test.swap.resume(f.latch, f.latched_id)) {
        write_at(program_entry(test.swap.type), test.swap.id);
        test.swapped = true;
        note("swap_resume", {{"latched_id", f.latched_id}});
      } else {
        finish({{"ok", false}, {"outcome", "interrupted"}, {"restored", true}});
        break;
      }
    }
    if (test.swap.frames == 0) {
      if (!pod) {
        finish({{"ok", false}, {"error", "the active Pod is gone"}});
        break;
      }
      test.swap.type = pod->type;
      test.swap.old = pod->equipped;
      test.swap.pod = f.active;
    }
    // A launch can make another Pod the active one: read the Pod pressed on.
    const auto &pressed_on = f.pods[test.swap.pod];
    const auto step = test.swap.step(f.latch, f.latched_id,
                                     pressed_on.present ? pressed_on.program : -1, f.action);
    if (step == Step::press) {
      const auto entry = program_entry(test.swap.type);
      if (!write_at(entry, test.swap.id) || peek<uint32_t>(entry) != test.swap.id) {
        finish({{"ok", false}, {"error", "the program table cannot be written"}});
        break;
      }
      test.swapped = true;
      press_program(base, held, pressed, true);
      note("swap_write", {{"pod", test.swap.pod}, {"pod_type", test.swap.type},
                          {"old", test.swap.old}, {"id", test.swap.id}});
    } else if (step == Step::restore) {
      const bool restored = restore_program();
      finish({{"ok", test.swap.outcome == np::Swap::Outcome::launched && restored},
              {"outcome", np::outcome_name(test.swap.outcome)},
              {"id", test.swap.id},
              {"old", test.swap.old},
              {"restored", restored},
              {"frames", test.swap.frames},
              {"stopped", test.stop}});
    }
    break;
  }
  case Kind::item: {
    if (test.watched++ == 0) {
      test.count_before = item_count(test.item);
      np::Blocks stock;
      stock.add(test.count_before <= 0, "out_of_stock");
      // The menus' own test of whether the item can be used now.
      stock.add(test.count_before > 0 &&
                    !game<ItemUsable>(table->item_usable)(
                        reinterpret_cast<void *>(exe_base + table->inventory), test.item),
                "menu_test_refused");
      if (!stock.clear()) {
        finish(blocked(stock));
        break;
      }
      test.hp_before = f.hp;
      game<UseItem>(table->use_item)(reinterpret_cast<void *>(exe_base + table->item_manager),
                                     test.item, 1.0f);
      game<ItemCall>(table->item_log)(test.item);
      game<ItemCall>(table->item_sound)(test.item);
      note("item_used", {{"id", test.item}, {"count", test.count_before}, {"hp", f.hp}});
    } else if (test.watched > 30) {
      const int count = item_count(test.item);
      finish({{"ok", count == test.count_before - 1 && f.hp > test.hp_before},
              {"id", test.item},
              {"count_before", test.count_before},
              {"count_after", count},
              {"hp_before", test.hp_before},
              {"hp_after", f.hp},
              {"max_hp", f.max_hp}});
    }
    break;
  }
  case Kind::taunt: {
    const auto seen = taunt_state();
    if (test.watched++ == 0) {
      test.light_before = f.light;
      test.light_owner = owner;
      for (const auto &enemy : seen)
        if (enemy.time_left > 0)
          test.taunted_before.push_back(enemy.handle);
    }
    const Enemy *taunted{};
    for (const auto &enemy : seen)
      if (enemy.time_left > 0 && std::find(test.taunted_before.begin(), test.taunted_before.end(),
                                           enemy.handle) == test.taunted_before.end())
        taunted = &enemy;
    const auto light = taunted ? std::nullopt : test.flash.step(f.light != 0);
    note("taunt_frame", {{"light", light ? json(*light) : json(nullptr)},
                         {"flashes", test.flash.flashes}, {"enemies", enemy_json(seen)}});
    if (light) {
      if ((f.light != 0) != *light)
        write_at(owner + 0x174b0, uint32_t{*light});
      break;
    }
    write_at(owner + 0x174b0, test.light_before);
    json result{{"ok", taunted != nullptr}, {"flashes", test.flash.flashes},
                {"enemies", enemy_json(seen)}};
    if (taunted)
      result["taunted"] = hex(taunted->handle);
    finish(std::move(result));
    break;
  }
  case Kind::self_destruct: {
    using Outcome = np::SelfDestruct::Outcome;
    destruct_hold = true;
    if (test.destruct.step(f.action, f.self_destruct) == np::SelfDestruct::Step::done)
      finish({{"ok", test.destruct.outcome == Outcome::committed},
              {"outcome", np::outcome_name(test.destruct.outcome)},
              {"frames", test.destruct.frames},
              {"progress", test.destruct.progress},
              {"answers", destruct_answers.load()},
              {"action", hex(f.action)},
              {"exploded", f.exploded}});
    break;
  }
  default:
    break;
  }
}

static void sample(const np::Facts &f, uint32_t held, uint32_t pressed) {
  const auto now = now_ms();
  const uint64_t interval = test.running ? 0 : sample_interval;
  Values pod;
  pod.i(f.active).i(f.requested).i(f.held).i(f.pressed).i(held).i(pressed).i(f.latch)
      .i(f.latched_id).f(f.fired, 20);
  for (const auto &p : f.pods)
    pod.i(p.present).i(p.type).i(p.program).i(p.equipped).i(p.charge).f(p.charge_time, 0.5)
        .i(p.assist).i(p.gun_level).f(p.shot3, 0.5).f(p.shot4, 0.5).i(p.move_mode)
        .f(p.error_time, 0.5).f(p.cooldown, 0.5).f(p.cooldown_left, 0.5);
  if (pod_gate.due(pod.v, now, interval))
    note("pod", pod_json(f, held, pressed));
  Values body;
  body.i(f.action).i(f.phase).i(f.action_flags).f(f.self_destruct, 10).i(f.self_destruct_held > 0)
      .i(f.exploded).i(f.berserk).f(f.petting, 10).i(f.pets[0]).i(f.pets[1]).i(f.pets[2])
      .f(f.incoming, 5).i(f.hp).i(f.max_hp).i(f.lock_target).i(f.locked).i(f.lock_state)
      .i(f.light).i(f.light_block > 0).i(f.difficulty).i(f.model).i(f.limits).i(f.flags.sta)
      .i(f.sta2).i(f.flags.stop).i(f.flags.stop2).i(f.flags.game).i(f.flags.game_mode)
      .i(f.flags.scene_state).i(f.conversation);
  if (player_gate.due(body.v, now, interval))
    note("player", player_json(f));
}

// Before the game computes the input words: the program press buffer, which a
// masked press must not refresh.
static uint32_t before_input(uintptr_t base) {
  return active.load(std::memory_order_relaxed) && base - 0xca0 == player.load() &&
                 (mask_bits.load() & np::bit::program)
             ? peek<uint32_t>(base + 0x780)
             : 0;
}
// Right after the game computed them, and before the adapter adds Neuro's
// input: clear the human's masked bits.
static void human_input(uintptr_t base, uint32_t buffer_before) {
  if (!active.load(std::memory_order_relaxed) || base - 0xca0 != player.load() || !player.load())
    return;
  uint32_t held{}, pressed{};
  if (!read_at(base + 0x738, held) || !read_at(base + 0x73c, pressed))
    return;
  human_held = held;
  human_pressed = pressed;
  // A press lasts one frame, which the samplers' rate limit can skip.
  constexpr uint32_t watched = np::bit::program | np::bit::next_pod | np::bit::previous_pod;
  if (pressed & watched)
    note("human_press", {{"pressed", hex(pressed & watched)}});
  const auto bits = mask_bits.load();
  if (!((held | pressed) & bits))
    return;
  write_at(base + 0x738, held & ~bits);
  write_at(base + 0x73c, pressed & ~bits);
  if (!(pressed & bits))
    return;
  if (pressed & bits & np::bit::program)
    write_at(base + 0x780, buffer_before ? buffer_before - 1 : 0);
  ++masked_presses;
  note("masked_press", {{"pressed", hex(pressed & bits)}, {"held", hex(held & bits)}});
}
// After the adapter's own input logic: samplers, the running test, the toggles.
static void frame(uintptr_t base) {
  const auto owner = base - 0xca0;
  if (!active.load(std::memory_order_relaxed) || owner != player.load() || !owner)
    return;
  ++frames;
  last_frame = now_ms();
  auto f = read_facts(owner);
  uint32_t held{}, pressed{};
  if (!read_at(base + 0x738, held) || !read_at(base + 0x73c, pressed))
    return;
  const auto before_held = held, before_pressed = pressed;
  std::lock_guard<std::mutex> lock(state_mutex);
  run_test(f, base, held, pressed);
  np::Blocks play;
  np::gameplay_blocks(f, play);
  if (cadence_on && play.clear() && f.pod()) {
    const auto at = cadence.frame % (np::Cadence::hold_frames + np::Cadence::release_frames);
    const auto fire = cadence.step();
    if (at == 0 || at == np::Cadence::hold_frames)
      note("cadence", {{"fire", fire.held}, {"gun_level", f.pod()->gun_level},
                       {"shot3_time", f.pod()->shot3}, {"shot4_time", f.pod()->shot4}});
    held = (held & ~np::bit::fire) | (fire.held ? np::bit::fire : 0);
    pressed = (pressed & ~np::bit::fire) | (fire.pressed ? np::bit::fire : 0);
  } else {
    cadence = {};
  }
  // The light is no input bit: its mask puts the state back after the game's
  // own toggle changed it.
  const auto latch = light_latch.load();
  const bool flashing = test.running && test.kind == Kind::taunt;
  if (latch >= 0 && !flashing && (f.light != 0) != (latch != 0)) {
    write_at(owner + 0x174b0, static_cast<uint32_t>(latch));
    ++masked_presses;
    note("light_restored", {{"light_was", f.light}, {"kept", latch}});
  }
  if (held != before_held)
    write_at(base + 0x738, held);
  if (pressed != before_pressed)
    write_at(base + 0x73c, pressed);
  sample(f, held, pressed);
  last_facts = f;
  last_held = held;
  last_pressed = pressed;
}

// The dialogue window's choice fields.
static np::ChoiceWindow choice_window() {
  const auto window = manager() + talk;
  np::ChoiceWindow w;
  w.state = peek<int32_t>(window + 0x170);
  w.count = peek<int32_t>(window + 0x160);
  w.base = peek<int32_t>(window + 0x164);
  w.cursor = peek<int32_t>(window + 0x168, -1);
  w.confirm_delay = peek<float>(window + 0x2ec, 1.0f);
  return w;
}
// A confirm is armed for the menu that was open: once that menu is gone it must
// not take the next one.
static void choice_closed() {
  choice_confirm = false;
  choice_shown = false;
}
// Draw the highlight on an option, as the game's cursor function (977ee0) does
// after each cursor write. Only the function the probe's table names is called.
using ChoiceHighlight = void(WINAPI *)(void *, int32_t);
static bool highlight_choice(uintptr_t window, int32_t option) {
  uintptr_t vtable{}, function{};
  if (!read_at(window, vtable) || !read_at(vtable + np::choice_highlight_slot, function) ||
      function != exe_base + table->choice_highlight)
    return false;
  reinterpret_cast<ChoiceHighlight>(function)(reinterpret_cast<void *>(window), option);
  return true;
}

// The message windows' confirm check for the dialogue window: nullopt leaves
// the answer to the game, else the answer to give without calling it.
static std::optional<bool> choice(uintptr_t window) {
  if (!active.load(std::memory_order_relaxed) || !choice_hold.load() ||
      window != manager() + talk)
    return std::nullopt;
  const auto w = choice_window();
  if (!w.choosing()) {
    choice_closed();
    return std::nullopt;
  }
  const np::ChoiceHold hold{true, choice_option.load(), choice_confirm.load(),
                            choice_shown.load()};
  const auto step =
      np::choice_step(w, hold, peek<uint32_t>(exe_base + table->choice_recorder, 1) != 0);
  if (step.confirm == np::ChoiceStep::Confirm::game)
    return std::nullopt;
  json fields{{"count", w.count}, {"base", w.base}, {"cursor", w.cursor},
              {"option", hold.option}, {"confirm_delay", w.confirm_delay}};
  if (step.cursor) {
    const bool written = write_at(window + 0x168, *step.cursor);
    const bool drawn = written && highlight_choice(window, hold.option);
    // The pointer on another option means a write every frame: log the first.
    if (choice_writes++ == 0 || !hold.shown) {
      fields["written"] = written;
      fields["highlight_drawn"] = drawn;
      note("choice_cursor", fields);
    }
  }
  if (hold.option >= 0)
    choice_shown = true;
  if (step.confirm != np::ChoiceStep::Confirm::accept)
    return false;
  fields["cursor_writes"] = choice_writes.load();
  choice_hold = false;
  choice_closed();
  note("choice_accept", fields);
  return true;
}

// Whether a rendered radio line is the probe's own, so that it never reaches
// the bridge. The window may reveal a line letter by letter.
static bool own_text(const std::string &line) {
  if (!active.load(std::memory_order_relaxed))
    return false;
  std::lock_guard<std::mutex> lock(text_mutex);
  if (posted_text.empty() || now_ms() - posted_at > 6000 || line.size() < 3 ||
      !posted_text.starts_with(line))
    return false;
  if (!text_seen.exchange(true))
    note("text_seen", {{"text", line}});
  if (line == posted_text && !text_rendered.exchange(true))
    note("text_rendered", {{"text", line}});
  return true;
}

static std::array<int32_t, 4> window_states() {
  return {peek<int32_t>(manager() + talk + 0x170, -1), peek<int32_t>(manager() + playable + 0x170, -1),
          peek<int32_t>(manager() + novel + 0x170, -1),
          peek<int32_t>(manager() + pod_talk + 0x170, -1)};
}
// The text test, in the UI step: post one line to the radio-subtitle window.
static void run_text() {
  if (!test.running || test.kind != Kind::text)
    return;
  if (test.stop) {
    finish({{"ok", false}, {"stopped", true}, {"posted", test.posted}});
    return;
  }
  if (test.posted) {
    if (text_rendered.load() || ++test.watched > 120)
      finish({{"ok", text_rendered.load()},
              {"posted", true},
              {"seen", text_seen.load()},
              {"rendered", text_rendered.load()},
              {"text", test.text}});
    return;
  }
  np::TextFacts facts;
  facts.flags = read_game_flags();
  facts.window_states = window_states();
  const auto owner = player.load();
  facts.alive = owner && peek<int32_t>(owner + 0x858) > 0;
  const auto blocks = np::text_blocks(facts);
  if (!blocks.clear()) {
    finish(blocked(blocks));
    return;
  }
  test.started = true;
  {
    std::lock_guard<std::mutex> lock(text_mutex);
    posted_text = test.text;
    posted_at = now_ms();
    text_seen = false;
    text_rendered = false;
  }
  alignas(16) uint8_t opts[64]{};
  uint64_t handle{};
  game<OptsCall>(table->opts_init)(opts);
  game<StringIntern>(table->string_intern)(&handle, test.text.c_str());
  game<WindowPuts>(table->window_puts)(reinterpret_cast<void *>(manager()), 1, &handle, opts, 0);
  game<StringRelease>(table->string_release)(&handle);
  game<OptsCall>(table->opts_destroy)(opts);
  test.posted = true;
  note("text_posted", {{"text", test.text}, {"subtitle_state", window_states()[1]}});
}

// The human's loadout must not sit swapped where a menu or a save can read it:
// once input frames stop, the old entry goes back. Tests that no frame will
// ever finish end here too.
static void watchdog() {
  std::lock_guard<std::mutex> lock(state_mutex);
  const auto idle = now_ms() - last_frame.load();
  if (destruct_hold.load() && idle > 200)
    destruct_hold = false;
  if (!test.running)
    return;
  if (test.kind == Kind::text) {
    // The UI step runs the text test; if it never comes, say so.
    if (!test.posted && now_ms() - test.created > 5000) {
      np::Blocks b;
      b.add(true, "no_ui_step");
      finish(blocked(b));
    }
    return;
  }
  if (test.kind == Kind::swap && test.swapped && idle > 100) {
    restore_program();
    test.suspended = true;
    return;
  }
  const bool swap_open = test.kind == Kind::swap && test.suspended;
  if (!test.started && now_ms() - test.created > 5000) {
    np::Blocks b;
    b.add(true, "no_input_frames");
    finish(blocked(b));
  } else if (test.started && !swap_open && idle > 2000) {
    json result{{"ok", false}, {"error", "input frames stopped"}};
    if (test.kind == Kind::taunt && test.watched) {
      // The last flash left the light on or off: put the human's state back,
      // unless that player is gone.
      const bool same = test.light_owner && test.light_owner == player.load();
      result["light_restored"] =
          same && write_at(test.light_owner + 0x174b0, test.light_before);
    }
    finish(std::move(result));
  }
}

static void sample_dialogue() {
  const auto window = manager() + talk;
  const auto states = window_states();
  const auto count = peek<int32_t>(window + 0x160), base = peek<int32_t>(window + 0x164),
             cursor = peek<int32_t>(window + 0x168);
  const auto delay = peek<float>(window + 0x2ec), duration = peek<float>(window + 0x2d0),
             advance = peek<float>(window + 0x2c4);
  const auto sta2 = peek<uint32_t>(exe_base + build->flags_sta + 4);
  const auto recorder = peek<uint32_t>(exe_base + table->choice_recorder);
  const bool asking = (sta2 & 0x2000000u) != 0, panel = conversation_open();
  Values v;
  v.i(states[0]).i(states[1]).i(states[2]).i(states[3]).i(count).i(base).i(cursor)
      .f(delay, 0.1).f(duration, 1).f(advance, 1).i(asking).i(recorder).i(panel)
      .i(choice_hold.load()).i(choice_option.load()).i(choice_confirm.load());
  std::lock_guard<std::mutex> lock(state_mutex);
  if (!dialogue_gate.due(v.v, now_ms(), sample_interval))
    return;
  note("dialogue", {{"state", states[0]},
                    {"options", count},
                    {"base", base},
                    {"cursor", cursor},
                    {"confirm_delay", delay},
                    {"duration", duration},
                    {"auto_advance", advance},
                    {"choice_or_dialog_up", asking},
                    {"recorder", recorder},
                    {"panel_open", panel},
                    {"subtitle_state", states[1]},
                    {"novel_state", states[2]},
                    {"pod_talk_state", states[3]},
                    {"hold", choice_hold.load()},
                    {"hold_option", choice_option.load()}});
}

using UiStep = uintptr_t(WINAPI *)(void *);
static UiStep original_ui_step{};
static uintptr_t WINAPI ui_step_hook(void *self) {
  const auto result = original_ui_step(self);
  try {
    if (active.load(std::memory_order_relaxed) &&
        reinterpret_cast<uintptr_t>(self) == manager()) {
      watchdog();
      {
        std::lock_guard<std::mutex> lock(state_mutex);
        run_text();
      }
      sample_dialogue();
      if (!choice_window().choosing())
        choice_closed();
    }
  } catch (...) {
    note_hook_error("probe UI step");
  }
  return result;
}

// The two-stick read of a self-destruct. While the test holds, the local
// player's controller answers "held" under the function's own three flag tests.
using SelfDestructInput = uint32_t(WINAPI *)(void *);
static SelfDestructInput original_self_destruct_input{};
static uint32_t WINAPI self_destruct_input_hook(void *controller) {
  if (destruct_hold.load(std::memory_order_relaxed) &&
      reinterpret_cast<uintptr_t>(controller) == player.load() + 0xca0 &&
      now_ms() - last_frame.load() < 200) {
    uint32_t stop{}, stop2{}, game_flags{};
    if (read_at(exe_base + build->flags_stop, stop) && read_at(exe_base + build->flags_stop2, stop2) &&
        read_at(exe_base + build->flags_game, game_flags) &&
        !(stop & neur::flags::stop_player_key) && !(stop2 & neur::flags::stop2_hap_player_key) &&
        !(game_flags & neur::flags::game_hacking)) {
      ++destruct_answers;
      return 1;
    }
  }
  return original_self_destruct_input(controller);
}

using AutoUse = void(WINAPI *)(void *);
static AutoUse original_auto_use{};
static void WINAPI auto_use_hook(void *owner) {
  if (!auto_use_skip.load(std::memory_order_relaxed)) {
    original_auto_use(owner);
    return;
  }
  const auto calls = ++auto_use_skipped;
  if (calls % 60 == 1) {
    try {
      const auto at = reinterpret_cast<uintptr_t>(owner);
      note("auto_use_skipped", {{"calls", calls}, {"hp", peek<int32_t>(at + 0x858)},
                                {"max_hp", peek<int32_t>(at + 0x85c)}});
    } catch (...) {
      note_hook_error("probe auto-use");
    }
  }
}

// The lock-on update drops the lock when the difficulty is Hard or above. The
// patch changes the level it compares with; `on` lets the lock stay.
static json patch_lock_on(bool on) {
  const auto at = exe_base + table->lockon_difficulty + np::lockon_level_offset;
  const auto before = peek<uint8_t>(at);
  if (before != np::lockon_level && before != np::lockon_never)
    return {{"ok", false}, {"error", "unexpected byte " + hex(before) + " at the lock-on test"}};
  const uint8_t wanted = on ? np::lockon_never : np::lockon_level;
  DWORD protection{};
  if (!VirtualProtect(reinterpret_cast<void *>(at), 1, PAGE_EXECUTE_READWRITE, &protection))
    return {{"ok", false}, {"error", "the lock-on test cannot be made writable"}};
  *reinterpret_cast<volatile uint8_t *>(at) = wanted;
  VirtualProtect(reinterpret_cast<void *>(at), 1, protection, &protection);
  FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void *>(at), 1);
  const auto after = peek<uint8_t>(at);
  note("lock_on_patch", {{"on", on}, {"byte_before", before}, {"byte_after", after}});
  return {{"ok", after == wanted}, {"on", on}, {"byte_before", before}, {"byte_after", after}};
}
static bool lock_on_patched() {
  return peek<uint8_t>(exe_base + table->lockon_difficulty + np::lockon_level_offset) ==
         np::lockon_never;
}

// Every 100 ms on the probe's own thread: the local player, the enemies near
// it with their taunt state, and the recovery items.
static void scan() {
  struct Descriptor {
    uint32_t handle, pad;
    uintptr_t entity;
  };
  struct Seen {
    uint32_t handle;
    uintptr_t behavior;
    std::string type;
  };
  static std::unordered_map<uintptr_t, bool> em_classes; // by vtable; this thread only
  uintptr_t list{}, found{};
  uint32_t count{}, found_handle{};
  std::vector<Seen> machines;
  if (read_at(entity_list_global, list) && read_at(entity_count_global, count) && list &&
      count > 0 && count <= 65536) {
    std::vector<Descriptor> descriptors(count);
    if (read_bytes(list, descriptors.data(), count * sizeof(Descriptor)))
      for (const auto &d : descriptors) {
        std::array<uint8_t, 0x50> data{};
        if (!d.entity || !read_bytes(d.entity, data.data(), data.size()))
          continue;
        uintptr_t behavior{}, vtable{};
        uint32_t handle{}, entity_flags{};
        memcpy(&behavior, data.data() + 0x48, 8);
        memcpy(&handle, data.data() + 0x30, 4);
        memcpy(&entity_flags, data.data() + 0x2c, 4);
        if (!behavior || ((handle ^ d.handle) & 0xffffff00))
          continue;
        const auto *name = reinterpret_cast<const char *>(data.data() + 8);
        if (!strncmp(name, "Player", 32)) {
          const auto hp = peek<int32_t>(behavior + 0x858, -1);
          if (!(entity_flags & 3) && hp >= 0 && hp <= 10000000 && is_pl0000(behavior)) {
            found = behavior;
            found_handle = handle;
          }
          continue;
        }
        if (!read_at(behavior, vtable) || vtable < exe_base + 8 || vtable >= exe_base + exe_size)
          continue;
        auto known = em_classes.find(vtable);
        if (known == em_classes.end())
          known = em_classes.emplace(vtable, derives_em_base(vtable)).first;
        if (known->second && peek<int32_t>(behavior + 0x858) > 0)
          machines.push_back({handle, behavior, behavior_type(behavior)});
      }
  }
  player_handle = found_handle;
  player = found;
  std::vector<Enemy> close_by;
  std::array<float, 4> here{};
  if (found && read_at(found + 0x50, here))
    for (const auto &m : machines) {
      std::array<float, 4> there{};
      Enemy enemy{m.handle, m.type};
      if (!read_at(m.behavior + 0x50, there) || !read_taunt(m.behavior, enemy))
        continue;
      enemy.distance = std::sqrt((there[0] - here[0]) * (there[0] - here[0]) +
                                 (there[1] - here[1]) * (there[1] - here[1]) +
                                 (there[2] - here[2]) * (there[2] - here[2]));
      if (std::isfinite(enemy.distance) && enemy.distance <= 30)
        close_by.push_back(std::move(enemy));
    }
  std::sort(close_by.begin(), close_by.end(),
            [](const Enemy &a, const Enemy &b) { return a.distance < b.distance; });
  if (close_by.size() > 16)
    close_by.resize(16);
  enemy_near = !close_by.empty() && close_by.front().distance <= 17;
  Values v;
  for (const auto &e : close_by)
    v.i(e.handle).i(e.flashes).f(e.time_left, 1).f(e.multiplier, 0.01).f(e.distance, 5);
  std::vector<neur::ItemSlot> slots(456);
  const bool items =
      read_bytes(exe_base + build->item_slots, slots.data(), 256 * sizeof(neur::ItemSlot)) &&
      read_bytes(exe_base + build->more_item_slots, slots.data() + 256,
                 200 * sizeof(neur::ItemSlot));
  const auto counts = items ? np::recovery_counts(slots) : std::array<int, 4>{-1, -1, -1, -1};
  {
    std::lock_guard<std::mutex> lock(enemy_mutex);
    enemies = close_by;
  }
  std::lock_guard<std::mutex> lock(state_mutex);
  if (enemy_gate.due(v.v, now_ms(), 250))
    note("enemies", {{"near", enemy_json(close_by)}});
  if (item_gate.due({counts[0], counts[1], counts[2], counts[3]}, now_ms(), sample_interval))
    note("items", {{"small", counts[0]}, {"medium", counts[1]}, {"large", counts[2]},
                   {"full", counts[3]}});
}

static json toggles() {
  const auto bits = mask_bits.load();
  return {{"mask_program", (bits & np::bit::program) != 0},
          {"mask_switch", (bits & np::bit::next_pod) != 0},
          {"mask_light", light_latch.load() >= 0},
          {"masked_presses", masked_presses.load()},
          {"auto_use_skip", auto_use_skip.load()},
          {"auto_use_skipped_calls", auto_use_skipped.load()},
          {"lock_on_hard", lock_on_patched()},
          {"cadence", cadence_on},
          {"choice_hold", choice_hold.load()},
          {"choice_option", choice_option.load()},
          {"choice_confirm", choice_confirm.load()},
          {"choice_cursor_writes", choice_writes.load()},
          {"self_destruct_hold", destruct_hold.load()}};
}
static json test_json() {
  if (!test.id)
    return {{"ok", true}, {"state", "none"}};
  json out{{"ok", true}, {"id", test.id}, {"name", test.name},
           {"state", test.running ? "running" : "done"}};
  if (!test.running)
    out["result"] = test.result;
  return out;
}
// Under state_mutex.
static json start(Kind kind, std::string name, Test fresh) {
  if (test.running)
    return {{"ok", false},
            {"error", "test " + std::to_string(test.id) + " (" + test.name +
                          ") is running; `poke stop` ends it"}};
  fresh.id = ++tests;
  fresh.kind = kind;
  fresh.name = std::move(name);
  fresh.running = true;
  fresh.created = now_ms();
  test = std::move(fresh);
  running_test = test.id;
  note("test_queued", {{"name", test.name}});
  return test_json();
}

static json command(const std::string &line) {
  const auto request = json::parse(line, nullptr, false);
  if (!request.is_object() || !request.value("cmd", json()).is_string())
    return {{"ok", false}, {"error", "expected {\"cmd\": \"...\", \"args\": [...]}"}};
  const auto verb = request["cmd"].get<std::string>();
  std::vector<std::string> args;
  for (const auto &arg : request.value("args", json::array()))
    if (arg.is_string())
      args.push_back(arg.get<std::string>());
  std::string error;
  const auto parsed = np::parse(verb, args, error);
  if (!parsed)
    return {{"ok", false}, {"error", error}};
  if (!active)
    return {{"ok", false}, {"error", unavailable}};
  const auto &c = *parsed;
  std::string label = verb;
  for (const auto &arg : args)
    label += " " + arg;
  std::lock_guard<std::mutex> lock(state_mutex);
  if (c.verb != np::Verb::state && c.verb != np::Verb::status)
    note("command", {{"line", label}});
  Test fresh;
  switch (c.verb) {
  case np::Verb::state: {
    const auto age = now_ms() - last_frame.load();
    json out{{"ok", true},
             {"frame", frames.load()},
             {"player_found", player.load() != 0},
             {"toggles", toggles()},
             {"test", test_json()}};
    if (frames.load()) {
      out["frame_age_ms"] = age;
      out["pod"] = pod_json(last_facts, last_held, last_pressed);
      out["player"] = player_json(last_facts);
    }
    std::lock_guard<std::mutex> enemy_lock(enemy_mutex);
    out["enemies"] = enemy_json(enemies);
    return out;
  }
  case np::Verb::status:
    if (c.value >= 0 && static_cast<uint64_t>(c.value) != test.id)
      return {{"ok", false}, {"error", "no such test"}};
    return test_json();
  case np::Verb::stop: {
    const bool was_running = test.running;
    test.stop = test.running;
    mask_bits = 0;
    light_latch = -1;
    auto_use_skip = false;
    destruct_hold = false;
    cadence_on = false;
    choice_hold = false;
    choice_confirm = false;
    json out{{"ok", true}, {"stopping_test", was_running ? json(test.id) : json(nullptr)}};
    if (lock_on_patched())
      out["lock_on"] = patch_lock_on(false);
    out["toggles"] = toggles();
    return out;
  }
  case np::Verb::pod:
    fresh.pod.goal = c.mode == "next"       ? np::PodSwitch::Goal::next
                     : c.mode == "previous" ? np::PodSwitch::Goal::previous
                                            : np::PodSwitch::Goal::index;
    fresh.pod.target = c.value < 0 ? 0 : static_cast<uint32_t>(c.value);
    return start(Kind::pod, label, std::move(fresh));
  case np::Verb::charge:
    fresh.charge.level = c.value;
    return start(Kind::charge, label, std::move(fresh));
  case np::Verb::swap:
    fresh.swap.id = static_cast<uint32_t>(c.value);
    return start(Kind::swap, label, std::move(fresh));
  case np::Verb::item:
    fresh.item = c.value;
    return start(Kind::item, label, std::move(fresh));
  case np::Verb::taunt:
    return start(Kind::taunt, label, std::move(fresh));
  case np::Verb::text:
    fresh.text = c.text;
    return start(Kind::text, label, std::move(fresh));
  case np::Verb::self_destruct:
    if (c.mode == "start")
      return start(Kind::self_destruct, label, std::move(fresh));
    if (!test.running || test.kind != Kind::self_destruct)
      return {{"ok", false}, {"error", "no self-destruct test is running"}};
    destruct_hold = false;
    test.stop = true;
    return {{"ok", true}, {"aborting", test.id}};
  case np::Verb::mask: {
    const bool all = c.mode == "all";
    auto bits = mask_bits.load();
    const auto set = [&](uint32_t mask) { bits = c.on ? bits | mask : bits & ~mask; };
    if (all || c.mode == "program")
      set(np::bit::program);
    if (all || c.mode == "switch")
      set(np::bit::next_pod | np::bit::previous_pod);
    mask_bits = bits;
    if (all || c.mode == "light") {
      const auto owner = player.load();
      // The value itself: the game's own "on" is 1 or 2 (49c6c0).
      light_latch = c.on && owner ? static_cast<int>(peek<uint32_t>(owner + 0x174b0)) : -1;
      if (c.on && !owner)
        return {{"ok", false}, {"error", "no local player to read the light from"},
                {"toggles", toggles()}};
    }
    return {{"ok", true}, {"toggles", toggles()}};
  }
  case np::Verb::auto_use_skip:
    auto_use_skip = c.on;
    return {{"ok", true}, {"toggles", toggles()}};
  case np::Verb::lock_on_hard: {
    auto out = patch_lock_on(c.on);
    out["difficulty"] = peek<int32_t>(exe_base + table->difficulty, -1);
    return out;
  }
  case np::Verb::cadence:
    cadence_on = c.on;
    cadence = {};
    return {{"ok", true}, {"toggles", toggles()}};
  case np::Verb::choice: {
    // Holding or confirming an option needs the menu that has it. A hold
    // without an option only keeps back the human's confirm, at any time.
    const auto window = choice_window();
    const auto refused = [&](int32_t option) -> std::optional<json> {
      const auto *why = np::choice_refusal(window, option);
      if (!why)
        return std::nullopt;
      return json{{"ok", false}, {"error", why}, {"window_state", window.state},
                  {"count", window.count}, {"option", option}};
    };
    if (c.mode == "hold") {
      if (const auto no = c.value >= 0 ? refused(c.value) : std::nullopt)
        return *no;
      choice_option = c.value;
      choice_confirm = false;
      choice_shown = false;
      choice_writes = 0;
      choice_hold = true;
    } else if (c.mode == "release") {
      choice_hold = false;
      choice_closed();
    } else if (!choice_hold.load() || choice_option.load() < 0) {
      return {{"ok", false}, {"error", "hold an option first: `poke choice hold <k>`"}};
    } else if (const auto no = refused(choice_option.load())) {
      return *no;
    } else {
      choice_confirm = true;
    }
    return {{"ok", true}, {"toggles", toggles()}};
  }
  }
  return {{"ok", false}, {"error", "unknown command"}};
}

static void serve(SOCKET client) {
  if (client == INVALID_SOCKET)
    return;
  DWORD timeout = 2000;
  setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char *>(&timeout),
             sizeof(timeout));
  std::string line;
  char block[1024];
  while (line.find('\n') == std::string::npos && line.size() < 65536) {
    const int got = recv(client, block, sizeof(block), 0);
    if (got <= 0)
      break;
    line.append(block, static_cast<size_t>(got));
  }
  json reply;
  try {
    reply = command(line.substr(0, line.find('\n')));
  } catch (...) {
    reply = {{"ok", false}, {"error", "the probe failed on this command"}};
  }
  const auto text = reply.dump(-1, ' ', false, json::error_handler_t::replace) + "\n";
  send(client, text.data(), static_cast<int>(text.size()), 0);
  closesocket(client);
}
// `neur-automata poke` connects here; the bridge keeps its own socket.
static DWORD WINAPI server(void *) {
  WSADATA ws{};
  if (WSAStartup(MAKEWORD(2, 2), &ws))
    return 0;
  const SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(np::port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  if (listener == INVALID_SOCKET ||
      bind(listener, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) == SOCKET_ERROR ||
      listen(listener, 4) == SOCKET_ERROR) {
    note("server", {{"listening", false}, {"error", WSAGetLastError()}});
    return 0;
  }
  note("server", {{"listening", true}, {"port", np::port}});
  uint64_t next_scan{};
  while (running) {
    fd_set readable;
    FD_ZERO(&readable);
    FD_SET(listener, &readable);
    timeval wait{0, 50000};
    if (select(0, &readable, nullptr, nullptr, &wait) > 0)
      serve(accept(listener, nullptr, nullptr));
    if (active && now_ms() >= next_scan) {
      next_scan = now_ms() + 100;
      try {
        scan();
        watchdog();
      } catch (...) {
        note_hook_error("probe scan");
      }
    }
  }
  closesocket(listener);
  return 0;
}

static bool site_matches(const np::Site &site) {
  const auto pattern = parse_pattern(site.pattern);
  std::vector<uint8_t> code(pattern.size());
  if (!read_bytes(exe_base + table->*site.site, code.data(), code.size()))
    return false;
  for (size_t i = 0; i < pattern.size(); ++i)
    if (pattern[i] >= 0 && code[i] != pattern[i])
      return false;
  return true;
}
// The lock-on site's call must reach `mov eax, [difficulty]; ret`.
static bool difficulty_getter() {
  const auto call = exe_base + table->lockon_difficulty;
  const auto getter = call + 5 + static_cast<int64_t>(peek<int32_t>(call + 1));
  std::array<uint8_t, 7> code{};
  int32_t offset{};
  if (!read_bytes(getter, code.data(), code.size()) || code[0] != 0x8b || code[1] != 0x05 ||
      code[6] != 0xc3)
    return false;
  memcpy(&offset, code.data() + 2, 4);
  return getter + 6 + offset == exe_base + table->difficulty;
}

// Check every site, then hook. Any mismatch leaves the whole probe off.
static void install() {
  const auto path = module_dir() + L"\\neur-automata-probe.log";
  file = _wfopen(path.c_str(), L"a");
  table = np::addresses_for(build);
  const auto refuse = [](std::string why) {
    unavailable = "the probe is off: " + why;
    note("start", {{"ready", false}, {"reason", why}});
    log_line("probe off: " + why);
  };
  if (!table)
    return refuse("this build has no probe addresses");
  if (!input_hook_installed || !original_choice_confirm)
    return refuse("the adapter's input or dialogue hook is not installed");
  for (size_t i = 0; i < std::size(np::sites); ++i)
    if (!site_matches(np::sites[i]))
      return refuse("unexpected code at site " + std::to_string(i) + " (" +
                    hex(table->*np::sites[i].site) + ")");
  if (!difficulty_getter())
    return refuse("the lock-on test does not read the difficulty");
  const auto hook = [](uint32_t rva, void *detour, void **original) {
    const auto at = reinterpret_cast<void *>(exe_base + rva);
    return MH_CreateHook(at, detour, original) == MH_OK && MH_EnableHook(at) == MH_OK;
  };
  if (!hook(table->ui_step, reinterpret_cast<void *>(&ui_step_hook),
            reinterpret_cast<void **>(&original_ui_step)) ||
      !hook(table->self_destruct_input, reinterpret_cast<void *>(&self_destruct_input_hook),
            reinterpret_cast<void **>(&original_self_destruct_input)) ||
      !hook(table->auto_use_item, reinterpret_cast<void *>(&auto_use_hook),
            reinterpret_cast<void **>(&original_auto_use)))
    return refuse("a hook could not be installed");
  active = true;
  note("start", {{"ready", true}, {"build", "26534214"}});
  log_line("probe on; poke port " + std::to_string(np::port));
}

} // namespace probe_live
