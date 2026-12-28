#pragma once
#include <cmath>
#include <cstdint>

namespace neur::program {
struct Binding {
  uint64_t epoch{}, revision{}, nonce{};
  uintptr_t player{}, pod{};
};

inline bool fresh_nonce(uint64_t nonce, uint64_t high_water) {
  return nonce > high_water;
}

enum class Admission { duplicate, not_ready, accept };
inline Admission admit(uint64_t nonce, uint64_t high_water, bool ready) {
  if (!fresh_nonce(nonce, high_water)) return Admission::duplicate;
  return ready ? Admission::accept : Admission::not_ready;
}

inline bool same_epoch(uint64_t feedback_epoch, uint64_t connection_epoch) {
  return feedback_epoch != 0 && feedback_epoch == connection_epoch;
}

inline bool same_queued_order(const Binding &bound, const Binding &current) {
  return bound.epoch == current.epoch && bound.revision == current.revision &&
         bound.nonce == current.nonce && bound.player == current.player &&
         bound.pod == current.pod;
}

enum class QueuedDecision { keep, order_changed, target_lost, not_ready };
inline QueuedDecision queued_decision(const Binding &bound,
                                      const Binding &current, bool owned,
                                      bool same_handles, bool target_valid,
                                      bool ready) {
  if (!owned || !same_handles || !same_queued_order(bound, current))
    return QueuedDecision::order_changed;
  if (!target_valid) return QueuedDecision::target_lost;
  if (!ready) return QueuedDecision::not_ready;
  return QueuedDecision::keep;
}

// An activated skill keeps its original aim when Python clears the nonce or
// changes revision after observing terminal feedback. Ownership is checked
// separately by the caller, and a Pod/session switch still ends the binding.
inline bool active_aim_binding(const Binding &bound, const Binding &current) {
  return bound.epoch == current.epoch && bound.player == current.player &&
         bound.pod == current.pod;
}

// The game's readiness test (498e70) over the selected Pod's cooldown pair
// (player +16a30 total, +16a34 remaining), shared by programs and the burst.
inline bool cooldown_ready(float total, float remaining) {
  return std::isfinite(total) && std::isfinite(remaining) && total >= 0 &&
         remaining >= 0 && !(total > 0 && remaining / total > 0);
}

// Whether the Wire has pulled the android. It is thrown in the android's action 0xa9 (4d2c40),
// whose step goes to 4 once it has caught a machine, and ends before that without one.
struct WireThrow {
  enum class Result { none, pulled, missed };
  bool open{}, thrown{};
  Result result{};

  constexpr void launch() { *this = {.open = true}; }
  // Every input frame. True when the result has just become known.
  constexpr bool step(uint32_t action, uint32_t phase) {
    if (!open || (action != 0xa9 && !thrown))
      return false;
    thrown = true;
    if (action == 0xa9 && phase < 4)
      return false;
    result = action == 0xa9 ? Result::pulled : Result::missed;
    open = false;
    return true;
  }
};
constexpr const char *wire_result(WireThrow::Result result) {
  switch (result) {
  case WireThrow::Result::pulled: return "pulled";
  case WireThrow::Result::missed: return "missed";
  default: return "";
  }
}

// A fresh primary press competes with a pending special press. An already
// held primary fire is left alone while the program is sent.
inline bool defer_new_primary(bool requested, bool previously_firing,
                               bool program_pending) {
  return requested && !previously_firing && program_pending;
}
} // namespace neur::program
