#pragma once

#include "programs.hpp"
#include <algorithm>
#include <cstdint>
#include <optional>

namespace neur {

// Bits of the controller's held and pressed words.
namespace button {
inline constexpr uint32_t program = 0x10, fire = 0x40, next_pod = 0x200, previous_pod = 0x400;
// The buttons that are Neuro's alone while the bridge holds a lease.
inline constexpr uint32_t pod = program | fire | next_pod | previous_pod;
} // namespace button

// What the bridge last asked for. It is a lease: the Pod is Neuro's until `expires`.
struct Order {
  uint64_t expires{};
  uint32_t target{};
  bool fire{};
  uint64_t epoch{}, revision{}, program_nonce{};
  std::optional<bool> light{}; // nothing: the light stays as the lease found it
  // Pod gun shots go to enemy shots heading at the android before the target.
  bool intercept{};
  // The program that `program_nonce` asks for: which one, on which Pod and how far
  // to charge it. Id 0 without a Pod is the flight unit's missile burst.
  PodType program_pod{PodType::none};
  uint32_t program_id{};
  int program_charge{};
  // The Pod that `switch_nonce` asks to make the active one.
  uint64_t switch_nonce{};
  PodType switch_pod{PodType::none};
  // The recovery item that `heal_nonce` asks to use, by the game's id.
  uint64_t heal_nonce{};
  int heal_item{-1};

  constexpr bool leased(uint64_t now) const { return now < expires; }
  // The target has gone since the snapshot the bridge picked it from. The Pod
  // stays Neuro's, and its gun is silent until the next control message.
  constexpr Order without_target() const {
    auto order = *this;
    order.target = 0;
    order.fire = false;
    return order;
  }
};

struct ButtonWords {
  uint32_t held{}, pressed{};
};
// The words the game reads under a lease: the human's Pod buttons are cleared,
// and Neuro's trigger and her other presses go in.
constexpr ButtonWords leased_buttons(ButtonWords human, bool trigger, bool was_trigger,
                                     ButtonWords hers = {}) {
  return {(human.held & ~button::pod) | (trigger ? button::fire : 0) | hers.held,
          (human.pressed & ~button::pod) | (trigger && !was_trigger ? button::fire : 0) |
              hers.pressed};
}
// The program press buffer under a lease, from its value before and after
// ProcessButtons. While Neuro's press is in flight it counts down as usual. The
// human's presses must not stay in it, from before the lease or during it, nor
// bring back one of hers that the game has consumed.
constexpr uint32_t leased_program_buffer(bool hers, uint32_t before, uint32_t after) {
  return hers && before ? std::min(after, before - 1) : 0;
}

// The light button is no bit of the words: the game toggles the light's state
// itself (0 off, 1 or 2 on). Under a lease the state is put back to what Neuro
// set, or to what it was when the lease began.
struct LightLock {
  std::optional<uint32_t> kept;
  // The state to write this frame, or nothing.
  std::optional<uint32_t> step(bool leased, std::optional<bool> hers, uint32_t light) {
    if (!leased) {
      kept.reset();
      return {};
    }
    if (!kept)
      kept = light;
    if (hers && *hers != (*kept != 0))
      kept = *hers ? 1 : 0;
    return (light != 0) == (*kept != 0) ? std::nullopt : kept;
  }
};

} // namespace neur
