#include "probe.hpp"
#include <algorithm>
#include <bit>
#include <cassert>
#include <initializer_list>
#include <sstream>

using namespace neur;
using namespace neur::probe;

using Words = std::array<uint32_t, sizeof(probe::Addresses) / sizeof(uint32_t)>;
constexpr bool every_address_set_once(const probe::Addresses &build) {
  auto words = std::bit_cast<Words>(build);
  std::sort(words.begin(), words.end());
  return words.front() != 0 && std::adjacent_find(words.begin(), words.end()) == words.end();
}
static_assert(every_address_set_once(probe::build_26534214));
static_assert(probe::addresses_for(&neur::build_26534214) == &probe::build_26534214);
static_assert(!probe::addresses_for(nullptr));

static void every_site_has_a_pattern_that_holds_the_patched_byte() {
  for (const auto &site : sites) {
    std::istringstream bytes(site.pattern);
    std::vector<std::string> pattern;
    for (std::string byte; bytes >> byte;)
      pattern.push_back(byte);
    assert(pattern.size() >= 16 && pattern.front() != "?");
    if (site.site == &probe::Addresses::lockon_difficulty) {
      // cmp eax, 2: the level is the instruction's last byte.
      assert(pattern[lockon_level_offset - 2] == "83" && pattern[lockon_level_offset - 1] == "F8");
      assert(std::stoi(pattern[lockon_level_offset], nullptr, 16) == lockon_level);
    }
  }
}

// A player standing in the open with three idle Pods and an enemy close by.
static Facts playing() {
  Facts f;
  f.flags.read = true;
  f.flags.scene_state = 1;
  f.hp = 800;
  f.max_hp = 1000;
  f.shown_hp = 800;
  f.local = 1;
  f.model = 0x10000;
  f.self_destruct_setting = 1;
  f.enemy_near = true;
  for (uint32_t i = 0; i < 3; ++i) {
    f.pods[i].present = true;
    f.pods[i].type = i;
    f.pods[i].equipped = 1 + i;
  }
  return f;
}
template <class Change> static Facts with(Change change) {
  auto f = playing();
  change(f);
  return f;
}

static void program_press_gates() {
  assert(press_blocks(playing()).clear());
  assert(press_blocks(with([](Facts &f) { f.latch = 1; })).has("program_latched"));
  assert(press_blocks(with([](Facts &f) { f.pods[0].program = 6; })).has("program_running"));
  assert(press_blocks(with([](Facts &f) { f.pods[0].program = 0; })).clear());
  assert(press_blocks(with([](Facts &f) {
           f.pods[0].cooldown = 10, f.pods[0].cooldown_left = 3;
         })).has("cooldown"));
  for (const uint32_t a : {0x09u, 0x11u, 0x17u, 0x20u, 0x24u, 0x29u, 0x32u, 0x37u, 0x3bu, 0x42u})
    assert(press_blocks(with([a](Facts &f) { f.action = a; })).has("action"));
  for (const uint32_t a : {0x00u, 0x08u, 0x0bu, 0x15u, 0x2au, 0x31u, 0x3eu, 0xa6u, 0xafu})
    assert(press_blocks(with([a](Facts &f) { f.action = a; })).clear());

  assert(swap_blocks(playing(), 15).clear());
  // Programs with a handler and no name are never written.
  for (const uint32_t id : {0u, 13u, 14u, 16u, 17u, 18u, 20u, 23u, 25u})
    assert(swap_blocks(playing(), id).has("unknown_program"));
}

static void swap_restores_only_after_the_launch() {
  using Step = Swap::Step;
  using Outcome = Swap::Outcome;
  // Bomb (15) over an equipped Laser: latch, release, launch pose a6.
  Swap bomb{.id = 15, .old = 1};
  assert(bomb.step(0, 0, -1, 0) == Step::press);
  assert(bomb.step(1, 15, 15, 0) == Step::wait);   // latched
  assert(bomb.step(1, 15, 15, 0) == Step::wait);   // released, latch still set
  assert(bomb.step(0, 0, 15, 0) == Step::wait);    // latch clear, no pose yet
  assert(bomb.step(0, 0, 15, 0xa6) == Step::restore && bomb.outcome == Outcome::launched);

  // The pose can show while the latch is still set: the restore waits for the latch.
  Swap early{.id = 2, .old = 1};
  assert(early.step(0, 0, -1, 0) == Step::press);
  assert(early.step(1, 2, 2, 0xa7) == Step::wait);
  assert(early.step(1, 2, 2, 0xa7) == Step::wait);
  assert(early.step(0, 0, 2, 0xa7) == Step::restore && early.outcome == Outcome::launched);

  // A set latch is never restored under, however long it stays.
  Swap stuck{.id = 15, .old = 1};
  assert(stuck.step(0, 0, -1, 0) == Step::press);
  for (uint32_t i = 0; i < Swap::timeout_frames * 3; ++i)
    assert(stuck.step(1, 15, 15, 0) == Step::wait);
  assert(stuck.outcome == Outcome::pending && stuck.resume(1, 15) && !stuck.resume(0, 15) &&
         !stuck.resume(1, 1));

  // Released in an action that does not launch: the game cancels the program.
  Swap cancelled{.id = 15, .old = 1};
  assert(cancelled.step(0, 0, -1, 0x11) == Step::press);
  assert(cancelled.step(1, 15, 15, 0x11) == Step::wait);
  assert(cancelled.step(0, 0, 15, 0x11) == Step::wait);
  assert(cancelled.step(0, 0, -1, 0x11) == Step::restore && cancelled.outcome == Outcome::cancelled);

  // P Shield (6) below charge level 2: the launch clears the latch and makes
  // another Pod the active one in the same call. The program read is still the
  // pressed Pod's; here it has already ended when the latch is seen clear.
  Swap shield{.id = 6, .old = 1, .pod = 0};
  assert(shield.step(0, 0, -1, 0) == Step::press);
  assert(shield.step(1, 6, 6, 0) == Step::wait);
  assert(shield.step(1, 6, 6, 0xa6) == Step::wait && shield.pose_seen);
  assert(shield.step(0, 0, -1, 0xa6) == Step::restore && shield.outcome == Outcome::launched);
  // The same launch with the pose first seen once the latch is clear.
  Swap blade{.id = 4, .old = 1, .pod = 2};
  assert(blade.step(0, 0, -1, 0) == Step::press);
  assert(blade.step(1, 4, 4, 0) == Step::wait);
  assert(blade.step(0, 0, 4, 0) == Step::wait);
  assert(blade.step(0, 0, -1, 0xa8) == Step::restore && blade.outcome == Outcome::launched);
  // A pose before our latch is some other launch's.
  Swap stale{.id = 6, .old = 1};
  assert(stale.step(0, 0, -1, 0xa6) == Step::press);
  assert(stale.step(0, 0, -1, 0xa6) == Step::wait && !stale.pose_seen);

  // The game ignored the press: nothing latched.
  Swap ignored{.id = 15, .old = 1};
  assert(ignored.step(0, 0, -1, 0) == Step::press);
  for (uint32_t i = 1; i < Swap::no_latch_frames; ++i)
    assert(ignored.step(0, 0, -1, 0) == Step::wait);
  assert(ignored.step(0, 0, -1, 0) == Step::restore && ignored.outcome == Outcome::no_latch);
  // Another program's latch does not count as ours.
  Swap other{.id = 15, .old = 1};
  assert(other.step(0, 0, -1, 0) == Step::press);
  assert(other.step(1, 6, 6, 0) == Step::wait && !other.latch_seen);

  // Scanner launches without a pose.
  Swap scanner{.id = 24, .old = 1};
  assert(scanner.step(0, 0, -1, 0) == Step::press);
  assert(scanner.step(1, 24, 24, 0) == Step::wait);
  assert(scanner.step(0, 0, 24, 0) == Step::restore && scanner.outcome == Outcome::launched);

  // Running with no pose: the entry goes back after a second.
  Swap silent{.id = 15, .old = 1};
  assert(silent.step(0, 0, -1, 0) == Step::press);
  assert(silent.step(1, 15, 15, 0) == Step::wait);
  uint32_t waited = 0;
  while (silent.step(0, 0, 15, 0) == Step::wait)
    ++waited;
  assert(silent.outcome == Outcome::timeout && waited == Swap::timeout_frames - 2);
}

static void item_gates() {
  assert(item_blocks(playing(), 0).clear() && item_blocks(playing(), 3).clear());
  assert(item_blocks(playing(), 4).has("not_a_recovery_item"));
  assert(item_blocks(playing(), 0x5a).has("not_a_recovery_item"));
  assert(item_blocks(with([](Facts &f) { f.hp = f.max_hp; }), 0).has("full_hp"));
  assert(item_blocks(with([](Facts &f) { f.hp = 0; }), 0).has("dead"));
  assert(item_blocks(with([](Facts &f) { f.shown_hp = 0; }), 0).has("dead"));
  assert(!item_blocks(with([](Facts &f) { f.hp = 0; }), 0).has("full_hp"));
  assert(item_blocks(with([](Facts &f) { f.local = 0; }), 0).has("not_local_player"));
  assert(item_blocks(with([](Facts &f) { f.flags.scene_state = 2; }), 0).has("scene"));
  for (const uint32_t sta : {0x40000u, 0x20u, 0x1u, 0x20000000u, 0x40000000u})
    assert(item_blocks(with([sta](Facts &f) { f.flags.sta = sta; }), 0).has("sta_flags"));
  assert(item_blocks(with([](Facts &f) { f.flags.sta = flags::sta_pause; }), 0)
             .has("not_in_gameplay"));
  assert(item_blocks(with([](Facts &f) { f.flags.game_mode = 3; }), 0).has("not_in_gameplay"));
  assert(item_blocks(with([](Facts &f) { f.flags.game = flags::game_hacking; }), 0)
             .has("not_in_gameplay"));
  assert(item_blocks(with([](Facts &f) { f.sta2 = 0x2000000; }), 0).has("choice_or_dialog"));
  assert(item_blocks(with([](Facts &f) { f.conversation = true; }), 0).has("conversation_open"));
  // The Pod gun ban stops input, not items.
  assert(item_blocks(with([](Facts &f) { f.flags.game = flags::game_stop_pod_gun; }), 0).clear());
}

static void taunt_gates_and_flashes() {
  assert(taunt_blocks(playing()).clear());
  assert(taunt_blocks(with([](Facts &f) { f.enemy_near = false; })).has("no_enemy_within_17m"));
  assert(taunt_blocks(with([](Facts &f) { f.light_block = 3; })).has("light_forced_off"));
  assert(taunt_blocks(with([](Facts &f) { f.pods[0].move_mode = 1; })).has("pod_move_mode"));

  // From a dark light: eight flashes of ten frames with ten-frame gaps.
  Flash flash;
  std::vector<bool> light;
  while (const auto on = flash.step(false))
    light.push_back(*on);
  uint32_t edges = 0, longest_gap = 0, gap = 0;
  for (size_t i = 0; i < light.size(); ++i) {
    edges += light[i] && (i == 0 || !light[i - 1]);
    gap = light[i] ? 0 : gap + 1;
    longest_gap = std::max(longest_gap, gap);
  }
  assert(edges == Flash::max_flashes && longest_gap == Flash::off_frames && longest_gap < 60);
  assert(light.size() == 8 * Flash::on_frames + 7 * Flash::off_frames);
  assert(light.front() && light.back() && !flash.step(true));
  // From a lit light the first step is dark, so every flash is counted.
  Flash lit;
  assert(lit.step(true) == std::optional(false));
  uint32_t ons = 0;
  bool before = false;
  while (const auto on = lit.step(true)) {
    ons += *on && !before;
    before = *on;
  }
  assert(ons == Flash::max_flashes);
}

static void self_destruct_holds_the_first_phase() {
  using Step = SelfDestruct::Step;
  using Outcome = SelfDestruct::Outcome;
  assert(self_destruct_blocks(playing()).clear());
  assert(self_destruct_blocks(with([](Facts &f) { f.hp = 1; })).has("hp"));
  assert(self_destruct_blocks(with([](Facts &f) { f.berserk = 1; })).has("berserk"));
  assert(self_destruct_blocks(with([](Facts &f) { f.limits = 0x40; })).has("limit_flag"));
  assert(self_destruct_blocks(with([](Facts &f) { f.self_destruct_setting = 0; }))
             .has("setting_off"));
  // A2 needs no setting.
  for (const uint32_t model : {0x10100u, 0x10101u})
    assert(self_destruct_blocks(with([model](Facts &f) {
             f.self_destruct_setting = 0, f.model = model;
           })).clear());
  assert(self_destruct_blocks(with([](Facts &f) { f.action = 0x37; })).has("action"));
  assert(self_destruct_blocks(with([](Facts &f) { f.state_10620 = 1; })).has("state_10620"));

  // The whole run: the action starts, counts to 120 and commits.
  SelfDestruct run;
  assert(run.step(0, 0) == Step::hold && run.step(0, 0) == Step::hold);
  for (int i = 0; i < 119; ++i)
    assert(run.step(0x37, static_cast<float>(i)) == Step::hold);
  assert(run.step(0x38, 120) == Step::done && run.outcome == Outcome::committed);
  assert(run.progress == 120 && run.frames < SelfDestruct::hold_frames);
  // The game refused: stop answering after ten frames.
  SelfDestruct refused;
  uint32_t frames = 0;
  while (refused.step(0, 0) == Step::hold)
    ++frames;
  assert(frames == SelfDestruct::start_frames && refused.outcome == Outcome::not_started);
  // The action ended without committing.
  SelfDestruct cancelled;
  assert(cancelled.step(0x37, 1) == Step::hold);
  assert(cancelled.step(0, 0) == Step::done && cancelled.outcome == Outcome::cancelled);
  // It never left the first phase: stop at 125 frames.
  SelfDestruct endless;
  frames = 0;
  while (endless.step(0x37, 5) == Step::hold)
    ++frames;
  assert(frames == SelfDestruct::hold_frames && endless.outcome == Outcome::ended);
  // A2 commits into berserk.
  SelfDestruct a2;
  assert(a2.step(0x37, 1) == Step::hold);
  assert(a2.step(0x39, 120) == Step::done && a2.outcome == Outcome::committed);
}

static void choice_holds_the_cursor_and_the_confirm() {
  using Confirm = ChoiceStep::Confirm;
  const ChoiceWindow open{5, 3, 4, 4, 0.0f};
  // No hold, another window state or the game's recorder: untouched.
  for (const auto &step : {choice_step(open, {}, false),
                           choice_step({2, 3, 4, 4, 0.0f}, {true, 1, true}, false),
                           choice_step(open, {true, 1, true}, true)})
    assert(!step.cursor && step.confirm == Confirm::game);
  // Hold back the confirm only.
  auto step = choice_step(open, {true, -1, false}, false);
  assert(!step.cursor && step.confirm == Confirm::refuse);
  // Hold option 2: the cursor is an index from the base.
  step = choice_step(open, {true, 2, false}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 6, 0.0f}, {true, 2, false}, false);
  assert(!step.cursor && step.confirm == Confirm::refuse);
  // Confirm waits for the window's delay.
  step = choice_step({5, 3, 4, 6, 0.3f}, {true, 2, true}, false);
  assert(step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 6, 0.0f}, {true, 2, true}, false);
  assert(!step.cursor && step.confirm == Confirm::accept);
  // The first cursor write of a menu shows for a frame before any confirm.
  step = choice_step({5, 3, 4, -1, 0.0f}, {true, 2, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  // The mouse pointer on option 0 puts the cursor back every frame: once the
  // option has shown, the frame that rewrites the cursor also takes the confirm.
  step = choice_step(open, {true, 2, true, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::accept);
  step = choice_step(open, {true, 2, false, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  step = choice_step({5, 3, 4, 4, 0.3f}, {true, 2, true, true}, false);
  assert(step.cursor == 6 && step.confirm == Confirm::refuse);
  // An option the menu does not have leaves the menu to the human.
  for (const int option : {3, 8})
    assert(!choice_step(open, {true, option, true, true}, false).cursor &&
           choice_step(open, {true, option, true, true}, false).confirm == Confirm::game);
  // Without an option there is nothing to confirm.
  assert(choice_step(open, {true, -1, true, true}, false).confirm == Confirm::refuse);

  // `poke choice` holds or confirms only an option of the open menu.
  assert(!choice_refusal(open, 0) && !choice_refusal(open, 2));
  assert(choice_refusal(open, 3) == std::string_view("the menu has fewer options"));
  for (const int state : {0, 2, 4, 6})
    assert(choice_refusal({state, 3, 4, 4, 0.0f}, 1) == std::string_view("no choice is open"));
}

static void text_gates_and_wording() {
  TextFacts idle;
  idle.flags.read = true;
  idle.flags.scene_state = 1;
  idle.alive = true;
  assert(text_blocks(idle).clear());
  const char *names[] = {"talk_window", "subtitle_window", "novel_window", "pod_talk_window"};
  for (size_t i = 0; i < 4; ++i) {
    auto busy = idle;
    busy.window_states[i] = 3;
    assert(text_blocks(busy).count == 1 && text_blocks(busy).has(names[i]));
  }
  auto event = idle;
  event.flags.sta = 0x20;
  assert(text_blocks(event).has("sta_flags"));
  auto dead = idle;
  dead.alive = false;
  assert(text_blocks(dead).has("dead"));

  assert(subtitle_text("  Test line  ") == "Test line");
  assert(subtitle_text("<DURATION_99>hi<b>") == "DURATION_99hib");
  assert(subtitle_text("two\nlines\t\xc3\xa9") == "twolines");
  assert(subtitle_text(std::string(200, 'x')).size() == 80);
  assert(subtitle_text("<> \n").empty());
}

static void change_gate() {
  // A timer is compared in steps, so one line a step.
  assert(quantise(1.49, 0.5) == 2 && quantise(1.5, 0.5) == 3 && quantise(-0.1, 0.5) == -1);
  assert(quantise(0.3, 0.1) == 3);
  assert(quantise(std::nan(""), 1) == quantise(INFINITY, 1));
  ChangeGate gate;
  assert(gate.due({1, 2}, 1000, 100));
  assert(!gate.due({1, 2}, 5000, 100)); // unchanged
  assert(gate.due({1, 3}, 5000, 100));
  assert(!gate.due({1, 4}, 5050, 100) && !gate.due({1, 4}, 5099, 100)); // too soon
  assert(gate.due({1, 4}, 5100, 100)); // the change that waited is reported
  assert(gate.due({1, 5}, 5100, 0));   // a running test logs every frame
}

static void commands() {
  using Args = std::vector<std::string>;
  std::string error;
  const auto ok = [&](const char *verb, Args args) {
    const auto command = parse(verb, args, error);
    assert(command);
    return *command;
  };
  const auto bad = [&](const char *verb, Args args) {
    error.clear();
    assert(!parse(verb, args, error) && !error.empty());
  };
  assert(ok("state", {}).verb == Verb::state && ok("stop", {}).verb == Verb::stop);
  assert(ok("status", {}).value == -1 && ok("status", {"12"}).value == 12);
  assert(ok("swap", {"15"}).value == 15);
  assert(ok("item", {"0"}).value == 0);
  assert(ok("auto-use-skip", {"on"}).verb == Verb::auto_use_skip && ok("auto-use-skip", {"on"}).on);
  assert(ok("lock-on-hard", {"off"}).verb == Verb::lock_on_hard);
  assert(ok("taunt", {}).verb == Verb::taunt);
  assert(ok("self-destruct", {}).mode == "start" && ok("self-destruct", {"abort"}).mode == "abort");
  assert(ok("choice", {"hold"}).value == -1 && ok("choice", {"hold", "1"}).value == 1);
  assert(ok("choice", {"confirm"}).mode == "confirm" && ok("choice", {"release"}).mode == "release");
  assert(ok("text", {"Hello", "<there>"}).text == "Hello there");

  bad("pod", {"1"}), bad("charge", {"1"}), bad("cadence", {"on"}), bad("swap", {"x"});
  bad("item", {"4"}), bad("item", {"90"}), bad("item", {"0", "1"});
  bad("auto-use-skip", {}), bad("taunt", {"now"}), bad("self-destruct", {"go"});
  bad("choice", {}), bad("choice", {"hold", "9"}), bad("choice", {"pick"});
  bad("text", {}), bad("text", {"<>"}), bad("dance", {}), bad("status", {"0"});
  bad("swap", {"9999999"});
}

int main() {
  every_site_has_a_pattern_that_holds_the_patched_byte();
  program_press_gates();
  swap_restores_only_after_the_launch();
  item_gates();
  taunt_gates_and_flashes();
  self_destruct_holds_the_first_phase();
  choice_holds_the_cursor_and_the_confirm();
  text_gates_and_wording();
  change_gate();
  commands();
}
