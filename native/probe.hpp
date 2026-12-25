#pragma once

#include "addresses.hpp"
#include "enemy_intel.hpp"
#include "choices.hpp"
#include "game_mode.hpp"
#include "player_state.hpp"
#include "pod_control.hpp"
#include "program_state.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

// The probe: a hold on a dialogue choice, and samplers for the reads that no live
// pass has confirmed. It exists for build 26534214 only and is off unless the
// adapter was installed with `install --probe`. This header holds its addresses,
// the code bytes it expects and what it decides; probe_hooks.hpp reads the game
// and acts on it.
// Function addresses in comments are build 7020666's, as elsewhere in native/.
namespace neur::probe {

inline constexpr uint16_t port = 9878; // loopback, served by the adapter

struct Addresses {
  // (window, option): draws the highlight on an option, counted from the base.
  // The dialogue window's virtual function +e8, called through its vtable.
  uint32_t choice_highlight;
  // Globals.
  uint32_t message_manager; // its windows: +8 TALK, +398 PLAYABLE, +e70 NOVEL, +1230 PODTALK
  uint32_t pet_counts;      // three ints: 2B, 9S, A2
  uint32_t choice_recorder; // nonzero while the game records or replays choice input
};
static_assert(sizeof(Addresses) % sizeof(uint32_t) == 0);

inline constexpr Addresses build_26534214{
    .choice_highlight = 0x8d5160,
    .message_manager = 0x1414640,
    .pet_counts = 0x14948c0,
    .choice_recorder = 0xf6dae8,
};
// The adapter's own table names the manager's TALK window.
static_assert(build_26534214.message_manager + 8 == neur::build_26534214.message_manager);

// The probe's table for an adapter table, or null: only build 26534214 has one.
constexpr const Addresses *addresses_for(const neur::Addresses *build) {
  return build == &neur::build_26534214 ? &build_26534214 : nullptr;
}

// The code the probe expects at each address before it calls anything; ? matches any
// byte. scripts/check_addresses.py checks them against the executable on disk.
struct Site {
  uint32_t Addresses::*site;
  const char *pattern;
};
inline constexpr Site sites[] = {
    {&Addresses::choice_highlight,
     "4C 8B 91 80 03 00 00 44 8B DA 4D 85 D2 74 5B 41 B9 09 00 00 00 41 8B C1 41 2B 82 30 06 00 00 "
     "48 63 D0 49 3B D1 7D 43 48 8D 0C 92 48 C1 E1 05 4D 8D 82 20 01 00 00 4C 03 C1 4C 2B CA"},
};
// The slot of choice_highlight in the dialogue window's vtable.
inline constexpr uint32_t choice_highlight_slot = 0xe8;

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

  const PodFacts *pod() const { return active < 3 && pods[active].present ? &pods[active] : nullptr; }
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
  state, stop, choice
};
struct Command {
  Verb verb{};
  std::string mode; // choice: hold, confirm, release
  int value{-1};    // option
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
  const auto ranged = [&](size_t i, int low, int high, const char *what) {
    const auto value = number(arg(i));
    if (!value || *value < low || *value > high) {
      error = std::string("expected ") + what;
      return false;
    }
    c.value = *value;
    return count(i + 1);
  };
  if (verb == "state" || verb == "stop") {
    c.verb = verb == "state" ? Verb::state : Verb::stop;
    return count(0) ? std::optional(c) : std::nullopt;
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
  error = "unknown command";
  return std::nullopt;
}

} // namespace neur::probe
