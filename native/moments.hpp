#pragma once

#include <cstdint>

namespace neur {

// The human's perfect dodge on foot: the player's action (+670) switches from
// an ordinary dodge (0x12) to 0x13 (478120). 0x8e is the perfect dodge in
// shooting sections. A 100 ms poll can miss 0x13, so an ordinary dodge
// followed straight by the dodge counter (0x24) counts too. The 0.1x slow
// motion that follows a perfect dodge is no evidence: Pod programs use it.
class DodgeWatch {
public:
  bool update(uint32_t action) {
    const bool entered = action != previous_;
    const bool perfect = entered && (action == 0x13 || action == 0x8e ||
                                     (action == 0x24 && previous_ == 0x12));
    previous_ = action;
    return perfect;
  }
  void reset() { previous_ = 0; }

private:
  uint32_t previous_{};
};

} // namespace neur
