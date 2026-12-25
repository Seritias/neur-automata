#pragma once

#include "addresses.hpp"
#include "enemy_intel.hpp"
#include "game_mode.hpp"
#include "program_state.hpp"
#include "programs.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

// The probe: samplers and one-shot write tests for the levers that static
// analysis describes and nobody has run. It exists for build 26534214 only and
// is off unless the adapter was installed with `install --probe`. This header
// holds its addresses, the code bytes it expects, its gates and its state
// machines; probe_hooks.hpp reads the game and drives them.
// Function addresses in comments are build 7020666's, as elsewhere in native/.
namespace neur::probe {

inline constexpr uint16_t port = 9878; // loopback, served by the adapter

struct Addresses {
  // Functions the probe hooks.
  uint32_t self_destruct_input; // reads the two-stick input; takes the controller
  uint32_t auto_use_item;       // the Auto-Use Item chip's per-frame function; takes the player
  uint32_t ui_step;             // the message windows' update, inside the UI step
  // The lock-on update's call of the difficulty getter. The comparison with
  // Hard that follows it is what the probe patches.
  uint32_t lockon_difficulty;
  // Functions the probe calls.
  uint32_t item_count;     // (item_manager, id)
  uint32_t item_usable;    // (inventory, id), the menus' own test
  uint32_t use_item;       // (item_manager, id, float multiplier)
  uint32_t item_log;       // (id), the HUD line "used. (Remaining: n)"
  uint32_t item_sound;     // (id)
  uint32_t window_puts;    // (message_manager, type, &text, &opts, 0)
  uint32_t opts_init;      // (opts)
  uint32_t opts_destroy;   // (opts)
  uint32_t string_intern;  // (&handle, chars)
  uint32_t string_release; // (&handle)
  // (window, option): draws the highlight on an option, counted from the base.
  // The dialogue window's virtual function +e8, called through its vtable.
  uint32_t choice_highlight;
  // Globals.
  uint32_t item_manager;
  uint32_t inventory;
  uint32_t message_manager; // its windows: +8 TALK, +398 PLAYABLE, +e70 NOVEL, +1230 PODTALK
  uint32_t difficulty;      // 0 Easy to 3 Very Hard
  uint32_t self_destruct_setting;
  uint32_t pet_counts;      // three ints: 2B, 9S, A2
  uint32_t choice_recorder; // nonzero while the game records or replays choice input
};
static_assert(sizeof(Addresses) % sizeof(uint32_t) == 0);

inline constexpr Addresses build_26534214{
    .self_destruct_input = 0x49e630,
    .auto_use_item = 0x50e580,
    .ui_step = 0x953b50,
    .lockon_difficulty = 0x51b1b7,
    .item_count = 0x7e3b90,
    .item_usable = 0x7ef2f0,
    .use_item = 0x844300,
    .item_log = 0x8c78f0,
    .item_sound = 0x890e10,
    .window_puts = 0x8c0d10,
    .opts_init = 0x3d0510,
    .opts_destroy = 0x317720,
    .string_intern = 0x150620,
    .string_release = 0x150c60,
    .choice_highlight = 0x8d5160,
    .item_manager = 0xf56120,
    .inventory = 0x133b890,
    .message_manager = 0x1414640,
    .difficulty = 0x1495a10,
    .self_destruct_setting = 0x1495a1c,
    .pet_counts = 0x14948c0,
    .choice_recorder = 0xf6dae8,
};
// The adapter's own table names the manager's TALK window.
static_assert(build_26534214.message_manager + 8 == neur::build_26534214.message_manager);

// The probe's table for an adapter table, or null: only build 26534214 has one.
constexpr const Addresses *addresses_for(const neur::Addresses *build) {
  return build == &neur::build_26534214 ? &build_26534214 : nullptr;
}

// The code the probe expects at each address before it hooks, patches or calls
// anything; ? matches any byte. scripts/check_addresses.py checks them against
// the executable on disk.
struct Site {
  uint32_t Addresses::*site;
  const char *pattern;
};
inline constexpr Site sites[] = {
    {&Addresses::self_destruct_input,
     "48 83 EC 28 F7 05 ? ? ? ? 00 00 20 00 75 51 F7 05 ? ? ? ? 00 00 00 20 75 45"},
    {&Addresses::auto_use_item,
     "40 53 48 81 EC A0 01 00 00 48 8B 05 ? ? ? ? 48 33 C4 48 89 84 24 40 01 00 00 48 8B 01 "
     "48 8B D9 FF 90 50 03 00 00"},
    {&Addresses::ui_step,
     "48 8B C4 57 41 54 41 55 41 56 41 57 48 83 EC 40 48 C7 40 B8 FE FF FF FF 48 89 58 08 "
     "48 89 68 18 48 89 70 20 48 8B F9 8B 05"},
    {&Addresses::lockon_difficulty,
     "E8 ? ? ? ? 8B 97 70 06 00 00 83 F8 02 8B C6 8B CE 0F 4D DE"},
    {&Addresses::item_count,
     "48 89 5C 24 08 57 48 83 EC 20 8B FA 83 FA FF 74 49 48 8D 0D ? ? ? ? E8 ? ? ? ? 83 F8 07"},
    {&Addresses::item_usable,
     "48 89 5C 24 08 48 89 6C 24 10 56 57 41 56 48 83 EC 20 F7 05 ? ? ? ? 00 00 04 00 8B FA"},
    {&Addresses::use_item,
     "40 53 55 57 48 83 EC 60 0F 29 74 24 50 48 8B 05 ? ? ? ? 48 33 C4 48 89 44 24 40 "
     "48 63 DA 0F 28 F2"},
    {&Addresses::item_log,
     "40 57 48 83 EC 40 48 C7 44 24 30 FE FF FF FF 48 89 5C 24 50 8B D9 83 3D ? ? ? ? 00 74 5F"},
    {&Addresses::item_sound,
     "40 53 48 83 EC 20 8B D9 83 F9 FF 75 08 33 C0 48 83 C4 20 5B C3 8B D3 48 8D 0D ? ? ? ? "
     "E8 ? ? ? ? 48 8B C8 48 8D 15"},
    {&Addresses::window_puts,
     "40 56 57 41 54 41 56 41 57 48 83 EC 30 48 C7 44 24 20 FE FF FF FF 48 89 5C 24 68 "
     "48 89 6C 24 70 49 8B F1 49 8B E8 4C 63 E2 48 8B F9"},
    {&Addresses::opts_init,
     "33 C0 48 89 41 08 48 89 41 10 48 89 41 18 48 8D 05 ? ? ? ? 48 89 01 48 8B C1 C3"},
    {&Addresses::opts_destroy,
     "40 57 48 83 EC 30 48 C7 44 24 20 FE FF FF FF 48 89 5C 24 40 48 8B D9 48 8D 05 ? ? ? ? "
     "48 89 01 E8"},
    {&Addresses::string_intern,
     "40 57 48 83 EC 30 48 C7 44 24 20 FE FF FF FF 48 89 5C 24 48 48 89 74 24 50 48 8B FA "
     "48 8B F1 33 C0 48 85 D2 74 31 48 C7 C3 FF FF FF FF 0F 1F 00 48 FF C3 38 04 1A 75 F8 "
     "48 8B D3 48 8B CF E8 ? ? ? ? 8B D0 4C 8B CB 4C 8B C7 48 8D 0D ? ? ? ? E8 ? ? ? ? "
     "48 8B 0E 48 89 4C 24 40 48 89 06"},
    {&Addresses::string_release,
     "40 57 48 83 EC 30 48 C7 44 24 20 FE FF FF FF 48 89 5C 24 48 48 89 74 24 50 48 8B F9 "
     "48 8B 19 48 85 DB"},
    {&Addresses::choice_highlight,
     "4C 8B 91 80 03 00 00 44 8B DA 4D 85 D2 74 5B 41 B9 09 00 00 00 41 8B C1 41 2B 82 30 06 00 00 "
     "48 63 D0 49 3B D1 7D 43 48 8D 0C 92 48 C1 E1 05 4D 8D 82 20 01 00 00 4C 03 C1 4C 2B CA"},
};
// The slot of choice_highlight in the dialogue window's vtable.
inline constexpr uint32_t choice_highlight_slot = 0xe8;
// The byte the lock-on patch changes: the level in `cmp eax, 2`. With 0x7f no
// difficulty reaches it. One byte, so the write cannot be seen half done.
inline constexpr uint32_t lockon_level_offset = 13;
inline constexpr uint8_t lockon_level = 2, lockon_never = 0x7f;

// Bits of the controller's held and pressed words.
namespace bit {
inline constexpr uint32_t program = 0x10, fire = 0x40, next_pod = 0x200, previous_pod = 0x400;
}
// Player actions.
namespace action {
inline constexpr uint32_t self_destruct = 0x37, self_destruct_2 = 0x38, berserk = 0x39,
                          petting = 0xd1;
}

struct PodFacts {
  bool present{};        // the handle resolves to a Pod the player owns
  uint32_t type{};       // +187c
  int32_t program{-1};   // +39b4, the active program
  int32_t charge{};      // +3b70, charge level 0-2
  float charge_time{};   // +3b78
  float charge_step{};   // +3b7c, seconds a level
  int32_t assist{};      // +39bc
  int32_t gun_level{};   // +1b44
  float shot3{}, shot3_full{}, shot4{}, shot4_full{}; // +1b4c +1b48 +1b54 +1b50
  uint32_t move_mode{};  // +3dc0
  float error_time{};    // +1894
  float cooldown{}, cooldown_left{}; // player +16a30 and +16a34, 8 bytes a Pod
  uint32_t equipped{};   // the equipped-program table's entry for this Pod's type
  bool ready() const { return present && program::cooldown_ready(cooldown, cooldown_left); }
};

// What one frame of the local player's input hook read.
struct Facts {
  // Pod.
  uint32_t active{}, requested{}; // +10820 +10824
  uint32_t held{}, pressed{};     // +13d8 +13dc, as the game computed them
  uint32_t latch{}, latched_id{}; // +15ea0 +15ea8
  std::array<PodFacts, 3> pods{};
  // Player.
  uint32_t action{}, phase{}, action_flags{}; // +670 +674 +884
  float self_destruct{};        // +1061c, 0 to 120
  int32_t self_destruct_held{}; // +17854, frames the input has been held
  uint32_t exploded{}, berserk{}; // +16ee0 +12ac4
  float petting{};  // +170ac, 0 to 90
  float incoming{}; // +17590
  int32_t hp{}, max_hp{}, shown_hp{}; // +858 +85c +10668
  uint32_t lock_target{}, locked{}, lock_state{}; // +1ae0 +1ae4 +16c80
  uint32_t light{};      // +174b0
  int32_t light_block{}; // +174b4
  float fired{};         // +177e4, 60 after a shot
  uint32_t controlling{}, state_12aa4{}, state_bc4{}; // +12a68 +12aa4 +bc4
  float state_1783c{}, state_10620{};                 // +1783c +10620
  uint32_t limits{}; // +16d18
  uint32_t model{};  // +5b8
  uint32_t local{};  // +10b64
  // Globals.
  GameFlags flags;
  uint32_t sta2{};
  int32_t difficulty{-1};
  uint32_t self_destruct_setting{};
  std::array<int32_t, 3> pets{};
  bool conversation{};  // the dialogue panel is open
  bool windows_busy{};  // one of the ten message-window fields the Pod switch tests
  bool enemy_near{};    // an enemy within taunt range, from the last scan

  const PodFacts *pod() const { return active < 3 && pods[active].present ? &pods[active] : nullptr; }
};

// Why a test may not start. Names are stable: they go to the log and to `poke`.
struct Blocks {
  std::array<const char *, 20> names{};
  size_t count{};
  constexpr void add(bool blocked, const char *name) {
    if (blocked && count < names.size())
      names[count++] = name;
  }
  constexpr bool clear() const { return count == 0; }
  constexpr bool has(std::string_view name) const {
    for (size_t i = 0; i < count; ++i)
      if (name == names[i])
        return true;
    return false;
  }
};

// Actions whose handler launches a latched program on release (473620's callers).
constexpr bool launch_action(uint32_t a) {
  return a <= 0x08 || a == 0x0b || a == 0x0d || a == 0x0e || a == 0x10 ||
         (a >= 0x12 && a <= 0x15) || (a >= 0x1b && a <= 0x1f) || (a >= 0x21 && a <= 0x23) ||
         a == 0x26 || a == 0x27 || (a >= 0x2a && a <= 0x31) || a == 0x33 || a == 0x34 ||
         a == 0x39 || a == 0x3a || a == 0x3e || a == 0xa6 || a == 0xa9 || a == 0xaa ||
         a == 0xae || a == 0xaf;
}
// The android's own action while a program launches.
constexpr bool launch_pose(uint32_t a) { return a >= 0xa6 && a <= 0xaa; }

// Input may be written only in gameplay, as for the adapter's own input.
inline void gameplay_blocks(const Facts &f, Blocks &b) {
  b.add(!injection_allowed(f.flags), "not_in_gameplay");
  b.add(f.conversation, "conversation_open");
}

// The Pod-switch gates of the player update that memory shows (43ecf0). The
// held lock-on button also blocks a switch and is not readable here: the
// presser's retries and its result cover it.
inline Blocks switch_blocks(const Facts &f, std::optional<uint32_t> target) {
  Blocks b;
  gameplay_blocks(f, b);
  const auto *pod = f.pod();
  b.add(!pod, "no_active_pod");
  b.add(target && (*target > 2 || !f.pods[*target].present), "pod_not_owned");
  b.add(f.controlling != 0, "controlling_machine");
  b.add(f.state_12aa4 != 0, "state_12aa4");
  b.add(f.latch != 0, "program_latched");
  b.add(pod && pod->move_mode != 0, "pod_move_mode");
  b.add(f.action == 0x41 || f.action == 0x46 || f.action == 0x6b || f.action == 0xc7 ||
            f.action == action::self_destruct || f.action == action::self_destruct_2,
        "action");
  b.add(f.action >= 0xa6 && f.action <= 0xab && !(f.action_flags & 1), "program_launching");
  b.add((f.flags.sta & (0x40000000u | 0x100000u | 0x8000u | 0x2000u)) != 0, "sta_flags");
  b.add((f.limits & 0x100) != 0, "limit_flag");
  b.add(f.windows_busy, "message_window");
  for (const auto &other : f.pods)
    if (other.present && other.error_time > 0) {
      b.add(true, "pod_error_timer");
      break;
    }
  return b;
}

// Pods that are owned and off cooldown: a charge can reach one level less.
constexpr int ready_pods(const Facts &f) {
  int ready = 0;
  for (const auto &pod : f.pods)
    ready += pod.ready();
  return ready;
}

// Gates of a program press on the active Pod (522930 latches, 473620 launches).
inline Blocks press_blocks(const Facts &f) {
  Blocks b;
  gameplay_blocks(f, b);
  const auto *pod = f.pod();
  b.add(!pod, "no_active_pod");
  b.add(f.latch != 0, "program_latched");
  b.add(pod && pod->program > 0, "program_running");
  b.add(pod && !pod->ready(), "cooldown");
  b.add(!launch_action(f.action), "action");
  return b;
}
inline Blocks charge_blocks(const Facts &f, int level) {
  auto b = press_blocks(f);
  const auto *pod = f.pod();
  b.add(level < 1 || level > 2, "level");
  b.add(pod && pod->equipped == 0, "no_program_equipped");
  b.add(pod && pod->equipped == 24, "scanner_does_not_charge");
  b.add(ready_pods(f) - 1 < level, "too_few_ready_pods");
  return b;
}
// The swap writes only ids the adapter can name: six more have handlers and
// no name, and nobody has run them.
inline Blocks swap_blocks(const Facts &f, uint32_t id) {
  auto b = press_blocks(f);
  b.add(!program_info(id), "unknown_program");
  return b;
}

// The checks the game's item-use function lacks. The stock and the menus' own
// test need game calls and follow these.
inline Blocks item_blocks(const Facts &f, int id) {
  Blocks b;
  b.add(id < 0 || id > 3, "not_a_recovery_item");
  b.add(!f.flags.read || f.flags.scene_state != 1, "scene");
  // 0x40000 is the game's own test; 0x20 and 0x60000000 are the HUD's talk and event tests.
  b.add((f.flags.sta & 0x60040021u) != 0, "sta_flags");
  b.add(!gameplay_flags(f.flags), "not_in_gameplay");
  b.add((f.sta2 & 0x2000000u) != 0, "choice_or_dialog");
  b.add(f.conversation, "conversation_open");
  b.add(f.local == 0, "not_local_player");
  b.add(f.hp <= 0 || f.shown_hp <= 0, "dead");
  b.add(f.hp > 0 && f.max_hp > 0 && f.hp >= f.max_hp, "full_hp");
  return b;
}

// The light is the taunt's input: an enemy counts a flash when the light comes
// back on within its dark gap, inside 17 m and the selected Pod's cone (6bca00).
inline Blocks taunt_blocks(const Facts &f) {
  Blocks b;
  gameplay_blocks(f, b);
  const auto *pod = f.pod();
  b.add(!pod, "no_active_pod");
  b.add(f.light_block > 0, "light_forced_off");
  b.add(pod && pod->move_mode != 0, "pod_move_mode");
  b.add(!f.enemy_near, "no_enemy_within_17m");
  return b;
}

// What memory shows of the start test in 478120. The game keeps every one of
// its own gates: the probe only answers the input read.
inline Blocks self_destruct_blocks(const Facts &f) {
  Blocks b;
  gameplay_blocks(f, b);
  b.add(f.hp <= 1, "hp");
  b.add(f.berserk != 0, "berserk");
  b.add(f.controlling != 0, "controlling_machine");
  b.add(f.state_12aa4 != 0, "state_12aa4");
  b.add(f.state_bc4 != 0, "state_bc4");
  b.add(f.state_1783c > 0, "state_1783c");
  b.add(f.state_10620 > 0, "state_10620");
  b.add((f.limits & 0x40) != 0, "limit_flag");
  b.add(f.action == 0x41 || f.action == 0x46 || f.action == 0xc7 ||
            (f.action >= 0x37 && f.action <= 0x39) || f.action == 0xac || f.action == 0xad,
        "action");
  // A2 (models 10100, 10101) needs no setting.
  b.add(f.model - 0x10100u >= 2 && f.self_destruct_setting == 0, "setting_off");
  return b;
}

// The radio-subtitle window takes a line only while every story window is idle.
struct TextFacts {
  GameFlags flags;
  std::array<int32_t, 4> window_states{}; // TALK, PLAYABLE, NOVEL, PODTALK: +170
  bool alive{};
};
inline Blocks text_blocks(const TextFacts &f) {
  Blocks b;
  b.add(!f.flags.read || f.flags.scene_state != 1, "scene");
  b.add((f.flags.sta & 0x60000020u) != 0, "sta_flags");
  b.add(f.window_states[0] != 0, "talk_window");
  b.add(f.window_states[1] != 0, "subtitle_window");
  b.add(f.window_states[2] != 0, "novel_window");
  b.add(f.window_states[3] != 0, "pod_talk_window");
  b.add(!f.alive, "dead");
  return b;
}
// One line of plain ASCII: `<` starts the window's markup.
inline std::string subtitle_text(std::string_view text) {
  std::string out;
  for (const char c : text) {
    if (out.size() == 80)
      break;
    if (c >= 0x20 && c < 0x7f && c != '<' && c != '>')
      out += c;
  }
  const auto first = out.find_first_not_of(' ');
  const auto last = out.find_last_not_of(' ');
  return first == std::string::npos ? std::string() : out.substr(first, last - first + 1);
}

// Next, previous or "switch to Pod k": one-frame presses of the game's own
// inputs, closed on the active index. The game steps from the requested index,
// which its own auto-switch after a program leaves behind, so each press is
// chosen from that.
struct PodSwitch {
  enum class Goal { next, previous, index };
  enum class Step { press_next, press_previous, wait, done, failed };
  static constexpr uint32_t max_presses = 3, settle_frames = 20;
  Goal goal{};
  uint32_t target{}, first_active{};
  uint32_t presses{}, waited{};
  bool started{};

  Step step(uint32_t active, uint32_t requested) {
    if (!started) {
      started = true;
      first_active = active;
    }
    const bool arrived = goal == Goal::index ? active == target
                                             : presses > 0 && active != first_active;
    if (arrived)
      return Step::done;
    if (presses > 0 && waited < settle_frames) {
      ++waited;
      return Step::wait;
    }
    if (presses == (goal == Goal::index ? max_presses : 1u))
      return Step::failed;
    ++presses;
    waited = 0;
    if (goal == Goal::next)
      return Step::press_next;
    if (goal == Goal::previous)
      return Step::press_previous;
    return (target + 3 - requested % 3) % 3 == 2 ? Step::press_previous : Step::press_next;
  }
};

// Hold the program input until the active Pod shows the wanted charge level,
// then let go and watch the launch.
struct Charge {
  enum class Step { press, hold, release, watch, done };
  // The world runs at half speed while charging, so a level takes about 4 s.
  static constexpr uint32_t max_hold = 600, watch_frames = 45;
  int level{1};
  uint32_t frames{}, watched{};
  int reached{};
  bool released{}, timed_out{};

  Step step(int charge) {
    if (released)
      return watched++ < watch_frames ? Step::watch : Step::done;
    reached = std::max(reached, charge);
    if (frames == 0) {
      ++frames;
      return Step::press;
    }
    timed_out = frames >= max_hold;
    if (charge >= level || timed_out) {
      released = true;
      return Step::release;
    }
    ++frames;
    return Step::hold;
  }
};

// A program the Pod does not have equipped: write its id into the active Pod's
// entry of the equipped-program table, press, and put the old entry back only
// once the launch was seen. The latch (+15ea0) clears on release only while the
// entry still equals the latched id, so an entry restored under a set latch
// leaves the program button stuck. The entry is the human's loadout, so a menu,
// a save or a load gets it back first (probe_hooks.hpp's watchdog), and resume()
// then lets a latch that was left set clear before the final restore.
//
// The launch (4f4340) clears the latch and, for Blade, the shields, Decoy,
// Repair and two more below charge level 2, makes the next idle Pod the active
// one in the same call. The program is therefore read from the Pod the press
// went to, and a pose seen under our latch counts wherever that Pod is now.
struct Swap {
  enum class Step { press, wait, restore };
  enum class Outcome { pending, launched, cancelled, no_latch, timeout };
  // 2 frames latch the press and release it; a launch pose follows at once.
  static constexpr uint32_t no_latch_frames = 12, timeout_frames = 60;
  uint32_t id{}, old{}, type{};
  uint32_t pod{}; // the active Pod's index at the press
  uint32_t frames{};
  bool latch_seen{}, pose_seen{};
  Outcome outcome{Outcome::pending};

  // `program` is the running program of the Pod the press went to,
  // `latched_id` the id the press latched.
  Step step(uint32_t latch, uint32_t latched_id, int32_t program, uint32_t action) {
    if (frames++ == 0)
      return Step::press;
    const bool ours = static_cast<int32_t>(id) == program;
    latch_seen |= latch != 0 && latched_id == id;
    pose_seen |= (ours || latch_seen) && launch_pose(action);
    if (latch != 0) // never restore under a set latch
      return Step::wait;
    // Scanner launches without a pose.
    if (latch_seen && (pose_seen || (ours && id == 24)))
      outcome = Outcome::launched;
    else if (latch_seen && !ours)
      outcome = Outcome::cancelled;
    else if (!latch_seen && frames > no_latch_frames)
      outcome = Outcome::no_latch;
    else if (frames > timeout_frames)
      outcome = Outcome::timeout;
    return outcome == Outcome::pending ? Step::wait : Step::restore;
  }
  // After the watchdog restored the entry early: whether the swapped id has to
  // go back into the table so that a latch still set on it can clear.
  constexpr bool resume(uint32_t latch, uint32_t latched_id) const {
    return latch != 0 && latched_id == id;
  }
};
constexpr const char *outcome_name(Swap::Outcome outcome) {
  switch (outcome) {
  case Swap::Outcome::launched: return "launched";
  case Swap::Outcome::cancelled: return "cancelled";
  case Swap::Outcome::no_latch: return "no_latch";
  case Swap::Outcome::timeout: return "timeout";
  default: return "pending";
  }
}

// Flashes of the Pod's light. An enemy counts one each time the light comes
// back on, and the first time only arms its counter, so five counted flashes
// take six. Each dark gap must stay under 60 frames.
struct Flash {
  static constexpr uint32_t on_frames = 10, off_frames = 10, max_flashes = 8;
  bool lit{};
  uint32_t left{}, flashes{};
  bool started{};

  // Whether the light is to be on this frame; nullopt once the flashes are spent.
  std::optional<bool> step(bool light_is_on) {
    if (!started) {
      started = true;
      lit = !light_is_on; // start with the opposite of what is there
      left = lit ? on_frames : off_frames;
      flashes = lit ? 1 : 0;
    }
    if (left == 0) {
      if (lit && flashes == max_flashes)
        return std::nullopt;
      lit = !lit;
      left = lit ? on_frames : off_frames;
      flashes += lit;
    }
    --left;
    return lit;
  }
};

// The game's own Auto-Fire cadence: fire held 150 frames, released 90. The
// release is what lets a charged shot go at Pod level 3 and 4.
struct Cadence {
  static constexpr uint32_t hold_frames = 150, release_frames = 90;
  uint32_t frame{};
  struct Fire {
    bool held, pressed;
  };
  Fire step() {
    const auto at = frame++ % (hold_frames + release_frames);
    return {at < hold_frames, at == 0};
  }
};

// The answer "held" to the two-stick read, for the first phase of a
// self-destruct: 120 frames, and the game starts it on the frame the held count is 1.
struct SelfDestruct {
  enum class Step { hold, done };
  enum class Outcome { pending, committed, not_started, cancelled, ended };
  static constexpr uint32_t hold_frames = 125, start_frames = 10;
  uint32_t frames{};
  bool started{};
  float progress{};
  Outcome outcome{Outcome::pending};

  Step step(uint32_t action, float self_destruct) {
    started |= action == action::self_destruct;
    progress = std::max(progress, self_destruct);
    if (action == action::self_destruct_2 || action == action::berserk)
      outcome = Outcome::committed;
    else if (!started && frames >= start_frames)
      outcome = Outcome::not_started;
    else if (started && action != action::self_destruct)
      outcome = Outcome::cancelled;
    else if (frames >= hold_frames)
      outcome = Outcome::ended;
    ++frames;
    return outcome == Outcome::pending ? Step::hold : Step::done;
  }
};
constexpr const char *outcome_name(SelfDestruct::Outcome outcome) {
  switch (outcome) {
  case SelfDestruct::Outcome::committed: return "committed";
  case SelfDestruct::Outcome::not_started: return "not_started";
  case SelfDestruct::Outcome::cancelled: return "cancelled";
  case SelfDestruct::Outcome::ended: return "ended";
  default: return "pending";
  }
}

// A message window's choice fields.
struct ChoiceWindow {
  int32_t state{}, count{}, base{}, cursor{-1}; // +170 +160 +164 +168
  float confirm_delay{};                         // +2ec
  constexpr bool choosing() const { return state == 5; }
};
struct ChoiceHold {
  bool active{};
  int32_t option{-1}; // -1 holds back the confirm and leaves the cursor
  bool confirm{};
  bool shown{}; // an earlier frame of this menu had the cursor on the option
};
struct ChoiceStep {
  enum class Confirm { game, refuse, accept };
  std::optional<int32_t> cursor; // the cursor to write, when it is elsewhere
  Confirm confirm{Confirm::game};
};
// What the confirm check does for a window this frame. With the game's choice
// recorder running, or for an option the menu does not have, the probe leaves
// the window alone.
//
// The game's cursor function (977ee0) runs first each frame and puts the cursor
// back on the option under the mouse pointer, so the cursor may need writing
// every frame. Only the first write of a menu waits a frame for the option to
// show; after it an armed confirm is taken in the frame that rewrites the cursor.
constexpr ChoiceStep choice_step(const ChoiceWindow &window, const ChoiceHold &hold,
                                 bool recorder) {
  ChoiceStep step;
  if (!hold.active || !window.choosing() || recorder || hold.option >= window.count)
    return step;
  const bool held = hold.option >= 0;
  const bool away = held && window.cursor != window.base + hold.option;
  if (away)
    step.cursor = window.base + hold.option;
  const bool shown = hold.shown || !away;
  step.confirm = hold.confirm && held && shown && window.confirm_delay <= 0
                     ? ChoiceStep::Confirm::accept
                     : ChoiceStep::Confirm::refuse;
  return step;
}
// Why `poke choice` may not hold or confirm an option now, or null: only an
// option of the menu that is open.
constexpr const char *choice_refusal(const ChoiceWindow &window, int32_t option) {
  if (!window.choosing())
    return "no choice is open";
  if (option >= window.count)
    return "the menu has fewer options";
  return nullptr;
}

// The human's inputs the probe can clear. The light is no bit of the input
// words: its mask keeps the light state as it was when the mask went on.
struct Mask {
  bool program{}, pod_switch{}, light{};
  constexpr uint32_t bits() const {
    return (program ? bit::program : 0) | (pod_switch ? bit::next_pod | bit::previous_pod : 0);
  }
};

// Recovery items by size: ids 0 small, 1 medium, 2 large, 3 full.
inline std::array<int, 4> recovery_counts(std::span<const ItemSlot> slots) {
  std::array<int, 4> counts{};
  std::array<bool, 4> seen{};
  for (const auto &slot : slots) {
    if (slot.id < 0 || slot.id > 3 || seen[slot.id])
      continue;
    seen[slot.id] = true;
    if (slot.count > 0 && slot.count < 1000)
      counts[slot.id] = slot.count;
  }
  return counts;
}

// A sampler logs when a value changed. Timers change every frame, so they are
// compared in steps; a change that comes too soon after the last line waits.
inline int64_t quantise(double value, double step) {
  if (!std::isfinite(value))
    return INT64_MIN;
  return static_cast<int64_t>(std::floor(value / step + 1e-6));
}
struct ChangeGate {
  std::vector<int64_t> reported;
  uint64_t reported_at{};
  bool any{};
  bool due(const std::vector<int64_t> &values, uint64_t now, uint64_t interval) {
    if (any && (values == reported || now - reported_at < interval))
      return false;
    reported = values;
    reported_at = now;
    any = true;
    return true;
  }
};

// `neur-automata poke <verb> [args]`.
enum class Verb {
  state, status, stop, pod, mask, charge, swap, item, auto_use_skip, lock_on_hard, taunt,
  self_destruct, choice, text, cadence
};
struct Command {
  Verb verb{};
  std::string mode; // pod: next, previous, index; mask: program, switch, light, all;
                    // choice: hold, confirm, release; self-destruct: start, abort
  int value{-1};    // Pod index, charge level, program id, item id, option, test id
  bool on{};
  std::string text;
};
inline std::optional<int> number(std::string_view text) {
  if (text.empty() || text.size() > 6)
    return std::nullopt;
  int value = 0;
  for (const char c : text) {
    if (c < '0' || c > '9')
      return std::nullopt;
    value = value * 10 + (c - '0');
  }
  return value;
}
// The command, or nullopt with `error` saying what is wrong.
inline std::optional<Command> parse(std::string_view verb, std::span<const std::string> args,
                                    std::string &error) {
  Command c;
  const auto arg = [&](size_t i) { return i < args.size() ? std::string_view(args[i]) : ""; };
  const auto count = [&](size_t most) {
    if (args.size() > most)
      error = "too many arguments";
    return args.size() <= most;
  };
  const auto toggle = [&](size_t i) {
    if (arg(i) != "on" && arg(i) != "off") {
      error = "expected on or off";
      return false;
    }
    c.on = arg(i) == "on";
    return count(i + 1);
  };
  const auto ranged = [&](size_t i, int low, int high, const char *what) {
    const auto value = number(arg(i));
    if (!value || *value < low || *value > high) {
      error = std::string("expected ") + what;
      return false;
    }
    c.value = *value;
    return count(i + 1);
  };
  if (verb == "state" || verb == "stop" || verb == "taunt") {
    c.verb = verb == "state" ? Verb::state : verb == "stop" ? Verb::stop : Verb::taunt;
    return count(0) ? std::optional(c) : std::nullopt;
  }
  if (verb == "status") {
    c.verb = Verb::status;
    return args.empty() || ranged(0, 1, 999999, "a test id") ? std::optional(c) : std::nullopt;
  }
  if (verb == "pod") {
    c.verb = Verb::pod;
    c.mode = arg(0);
    if (c.mode == "next" || c.mode == "previous")
      return count(1) ? std::optional(c) : std::nullopt;
    c.mode = "index";
    return ranged(0, 0, 2, "next, previous or a Pod index 0-2") ? std::optional(c)
                                                                : std::nullopt;
  }
  if (verb == "mask") {
    c.verb = Verb::mask;
    c.mode = arg(0);
    if (c.mode != "program" && c.mode != "switch" && c.mode != "light" && c.mode != "all") {
      error = "expected program, switch, light or all";
      return std::nullopt;
    }
    return toggle(1) ? std::optional(c) : std::nullopt;
  }
  if (verb == "charge") {
    c.verb = Verb::charge;
    return ranged(0, 1, 2, "a charge level 1-2") ? std::optional(c) : std::nullopt;
  }
  if (verb == "swap") {
    c.verb = Verb::swap;
    return ranged(0, 1, 99, "a program id") ? std::optional(c) : std::nullopt;
  }
  if (verb == "item") {
    c.verb = Verb::item;
    return ranged(0, 0, 3, "a recovery item id 0-3") ? std::optional(c) : std::nullopt;
  }
  if (verb == "auto-use-skip" || verb == "lock-on-hard" || verb == "cadence") {
    c.verb = verb == "cadence" ? Verb::cadence
             : verb == "lock-on-hard" ? Verb::lock_on_hard : Verb::auto_use_skip;
    return toggle(0) ? std::optional(c) : std::nullopt;
  }
  if (verb == "self-destruct") {
    c.verb = Verb::self_destruct;
    c.mode = args.empty() ? "start" : std::string(arg(0));
    if (c.mode != "start" && c.mode != "abort") {
      error = "expected start or abort";
      return std::nullopt;
    }
    return count(1) ? std::optional(c) : std::nullopt;
  }
  if (verb == "choice") {
    c.verb = Verb::choice;
    c.mode = arg(0);
    if (c.mode == "confirm" || c.mode == "release")
      return count(1) ? std::optional(c) : std::nullopt;
    if (c.mode != "hold") {
      error = "expected hold, confirm or release";
      return std::nullopt;
    }
    return args.size() == 1 || ranged(1, 0, 8, "an option 0-8") ? std::optional(c)
                                                                : std::nullopt;
  }
  if (verb == "text") {
    c.verb = Verb::text;
    for (const auto &word : args)
      c.text += (c.text.empty() ? "" : " ") + word;
    c.text = subtitle_text(c.text);
    if (c.text.empty())
      error = "expected a line of text";
    return c.text.empty() ? std::nullopt : std::optional(c);
  }
  error = "unknown command";
  return std::nullopt;
}

} // namespace neur::probe
