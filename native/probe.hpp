#pragma once

#include "enemy_intel.hpp"
#include "game_mode.hpp"
#include "player_state.hpp"
#include "pod_control.hpp"
#include "program_state.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

// The probe: samplers for the reads that no live pass has confirmed. It is off
// unless the adapter was installed with `install --probe`. This header holds what
// it reads and when a sampler writes a line; probe_hooks.hpp reads the game.
// Function addresses in comments are build 7020666's, as elsewhere in native/.
namespace neur::probe {

inline constexpr uint16_t port = 9878; // loopback, served by the adapter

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
  bool conversation{};  // the dialogue panel is open

  const PodFacts *pod() const { return active < 3 && pods[active].present ? &pods[active] : nullptr; }
};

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

} // namespace neur::probe
