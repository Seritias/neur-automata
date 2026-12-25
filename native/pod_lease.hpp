#pragma once

#include "programs.hpp"
#include <algorithm>
#include <atomic>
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
  // Pod gun shots go to enemy shots near the android before the target.
  bool intercept{};
  // The program that `program_nonce` asks for: which one, on which Pod and how far
  // to charge it. Id 0 without a Pod is the flight unit's missile burst.
  PodType program_pod{PodType::none};
  uint32_t program_id{};
  int program_charge{};
  bool program_kit{}; // the Pod need not carry the program (program_kit.hpp)
  // The Pod that `switch_nonce` asks to make the active one.
  uint64_t switch_nonce{};
  PodType switch_pod{PodType::none};
  // The android's self-destruct, held for as long as the order carries it.
  uint64_t self_destruct_nonce{};
  uint64_t reel_nonce{}; // her request to reel in the fishing line
  // How the partner android fights; nothing: as the game's setting says.
  std::optional<int32_t> partner_stance{};
  uint64_t taunt_nonce{}; // the taunt she asks for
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
// The human's presses of the program and the fire button that a lease took from
// them. ProcessButtons rebuilds both words from the pad and the keyboard on every
// frame, so before the adapter writes to them they hold only the human's input.
struct LostPresses {
  uint32_t program{}, fire{}; // since the game started
  uint32_t down{};            // the buttons that were down in the last frame

  // A button held down is one press. It belongs to the frame in which it went down,
  // so one that began before the lease did its work and is not counted.
  constexpr void step(ButtonWords human, bool leased) {
    const uint32_t now = (human.held | human.pressed) & (button::program | button::fire);
    const uint32_t began = leased ? now & ~down : 0;
    down = now;
    program += (began & button::program) != 0;
    fire += (began & button::fire) != 0;
  }
};

// Whose input frames the adapter works on. Only a snapshot finds the local player, and
// the bridge can go away while none does, as during a load. A press or a light of
// Neuro's must end all the same, so the last player is wound up until there is another.
class TendedPlayer {
public:
  enum class Tend { no, wind_up, play };

  // One input frame of `player`; `local` is the local player of the last snapshot, or 0.
  Tend step(uintptr_t player, uintptr_t local) {
    if (!player)
      return Tend::no;
    if (player == local) {
      last_.store(player);
      return Tend::play;
    }
    return player == last_.load() ? Tend::wind_up : Tend::no;
  }

private:
  std::atomic<uintptr_t> last_{}; // the game may update its androids on several threads
};

// The program press buffer under a lease, from its value before and after
// ProcessButtons. While Neuro's press is in flight it counts down as usual. The
// human's presses must not stay in it, from before the lease or during it, nor
// bring back one of hers that the game has consumed.
constexpr uint32_t leased_program_buffer(bool hers, uint32_t before, uint32_t after) {
  return hers && before ? std::min(after, before - 1) : 0;
}

// The light button is no bit of the words: the game toggles the light's state
// itself (0 off, 1 or 2 on). Under a lease the state is put back to what Neuro
// set, or to what it was when the lease began. The flashes of a taunt go over
// that state and do not change it, so it is back once they end, whatever ends
// them.
struct LightLock {
  std::optional<uint32_t> kept;
  bool flashed{}; // the last state written was a flash's
  // The state to write this frame, or nothing. `flash` is a taunt's, on or off.
  std::optional<uint32_t> step(bool leased, std::optional<bool> hers, uint32_t light,
                               std::optional<bool> flash = {}) {
    if (!leased) {
      const auto back = flashed ? kept : std::nullopt;
      *this = {};
      return back;
    }
    if (!kept)
      kept = light;
    if (hers && *hers != (*kept != 0))
      kept = *hers ? 1 : 0;
    flashed = flash.has_value();
    const uint32_t wanted = !flash ? *kept : !*flash ? 0 : *kept ? *kept : 1;
    return (light != 0) == (wanted != 0) ? std::nullopt : std::optional(wanted);
  }
};

} // namespace neur
