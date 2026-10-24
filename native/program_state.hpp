#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace neur::program {
struct Binding {
  uint64_t epoch{}, revision{}, nonce{};
  uintptr_t player{}, pod{};
  uint32_t target{};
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
         bound.pod == current.pod && bound.target == current.target;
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

inline bool sent_timed_out(uint64_t now, uint64_t sent_at) {
  return now >= sent_at && now - sent_at > 800;
}

enum class SentDecision {
  wait, activated, ownership_lost, order_changed, target_lost, no_activation
};
inline SentDecision sent_decision(bool same_identity, bool game_activated,
                                  bool owned, bool same_order,
                                  bool target_valid, bool timed_out) {
  if (!same_identity) return SentDecision::ownership_lost;
  if (game_activated) return SentDecision::activated;
  if (!owned) return SentDecision::ownership_lost;
  if (!same_order) return SentDecision::order_changed;
  if (!target_valid) return SentDecision::target_lost;
  if (timed_out) return SentDecision::no_activation;
  return SentDecision::wait;
}

// A zero before ProcessButtons means the game consumed the buffered press;
// an original human press inside ProcessButtons must not resurrect it.
inline uint32_t natural_buffer(uint32_t tracked, uint32_t before,
                               uint32_t after) {
  if (!tracked || !before) return 0;
  return std::min({after, before - 1, tracked - 1});
}

// A fresh primary press competes with a pending special press. An already
// held primary fire is left alone while the program is sent.
inline bool defer_new_primary(bool requested, bool previously_firing,
                               bool program_pending) {
  return requested && !previously_firing && program_pending;
}
} // namespace neur::program
