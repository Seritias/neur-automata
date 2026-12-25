#pragma once

#include <array>
#include <cstdint>

namespace neur {

// Whether the attack behind a hit record is a program of this Pod. A Pod is the
// direct attacker (+28108) of its programs and of Pod B's beam. The beam is its gun,
// and owns the hitbox (+28104) itself. Bullets and missiles name the player instead.
constexpr bool program_hit(uint32_t direct, uint32_t hitbox, uint32_t pod, uint32_t beam) {
  return pod && direct == pod && !(beam && hitbox == beam);
}

// Which of Neuro's programs a Pod is hitting with. Programs the human launched
// before she connected are not in here.
class ProgramCredit {
public:
  // Shorter than every cooldown, so a Pod that joins a charge has no launch of its
  // own left in here.
  static constexpr uint64_t credit_ms = 8000;

  constexpr void launched(uint32_t slot, uint32_t program, bool charged, uint64_t now) {
    if (slot >= pods.size())
      return;
    pods[slot] = {program, now};
    if (charged)
      together = {program, now};
  }
  // The program id, or 0 for none of hers.
  constexpr uint32_t program_of(uint32_t slot, uint64_t now) const {
    if (slot >= pods.size())
      return 0;
    return recent(pods[slot], now) ? pods[slot].program
           : recent(together, now) ? together.program : 0;
  }

private:
  struct Launch {
    uint32_t program{};
    uint64_t at{};
  };
  static constexpr bool recent(const Launch &launch, uint64_t now) {
    return launch.program && now - launch.at < credit_ms;
  }
  std::array<Launch, 3> pods{};
  Launch together{}; // the last charged one, which the other Pods fire along with
};

} // namespace neur
