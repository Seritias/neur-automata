#pragma once

#include <algorithm>
#include <cmath>
#include <optional>

namespace neur {

// The version of the snapshot and control messages. It goes up whenever either
// side would misread the other; src/neur_automata/models.py holds the same number.
inline constexpr int protocol = 8;

// `neur-automata doctor` and `install` look for this text in the DLL file, so
// it must stay in the binary as one string.
inline constexpr char protocol_marker[] = "neur-automata snapshot protocol 8";
static_assert(protocol < 10 && protocol_marker[sizeof(protocol_marker) - 2] == '0' + protocol);

// Seconds as the snapshot sends them: in tenths, rounded up so that only a
// timer that has run out reads 0. Nothing for a value above `most`.
inline std::optional<double> tenths(float seconds, float most) {
  if (!std::isfinite(seconds) || seconds > most)
    return std::nullopt;
  return seconds <= 0 ? 0.0
                      : std::max(1.0, std::ceil(static_cast<double>(seconds) * 10 - 1e-3)) / 10;
}

} // namespace neur
