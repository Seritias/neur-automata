#pragma once

#include <cstdint>

namespace neur {

// Fishing: player action 0x41. The active Pod is the lure and runs the game's
// fishing states (pod+3e24). The same buttons cast and reel in, and the Pod
// program button is one of them (4b4df0).
namespace fishing {
inline constexpr uint32_t player_action = 0x41;
inline constexpr uint32_t listening = 7;    // +674: the line is out and a press reels it in
inline constexpr uint32_t getting_up = 0x12; // +674 from here on
// A press this close to the end of a bite could reach the game after it.
inline constexpr float margin = 3; // frames

enum class Phase { none, seated, out, bite, spent, hooked, landed, returning };

struct Line {
  uint32_t action{}, step{}; // player +670, +674
  int32_t state{};           // pod+3e24
  float left{};              // pod+3e84, frames left in the state
  bool missed{};             // pod+3ebc: a bite passed, and nothing more bites on this line

  constexpr bool biting() const {
    return (state == 0x15 || state == 0x17 || state == 0x19) && left > 0;
  }
  constexpr Phase phase() const {
    if (action != player_action)
      return Phase::none;
    if (state >= 0x3c)
      return Phase::returning;
    if (state >= 0x35) // 0x34 gives the android the catch and goes on to 0x35
      return Phase::landed;
    if (state >= 0x1e)
      return Phase::hooked;
    if (step >= getting_up)
      return Phase::none;
    if (state < 6)
      return Phase::seated; // the Pod is by the chair or still in the air
    return biting() ? Phase::bite : missed ? Phase::spent : Phase::out;
  }
};

constexpr const char *name(Phase phase) {
  switch (phase) {
  case Phase::seated: return "seated";
  case Phase::out: return "out";
  case Phase::bite: return "bite";
  case Phase::spent: return "spent";
  case Phase::hooked: return "hooked";
  case Phase::landed: return "landed";
  case Phase::returning: return "returning";
  default: return "";
  }
}

// What hangs on the line, by the model id of the object: 4f000 to 4f034 go into
// the fish log, 4f040 and 4f041 are Pod B, 4f042 is a weapon, the Iron Pipe.
constexpr const char *catch_name(uint32_t model) {
  if (model >= 0x4f000 && model <= 0x4f034)
    return "fish";
  if (model == 0x4f040 || model == 0x4f041)
    return "pod_b";
  return model == 0x4f042 ? "iron_pipe" : nullptr;
}

// Neuro's request to reel in at the next bite. A bite lasts one or three
// seconds, less than she needs to answer it, so it waits here for one. A line
// on which nothing more bites comes in at once.
struct Reel {
  enum class Step { wait, press, reeled, human_reeled, not_fishing, no_activation };
  uint64_t pressed_at{};
  bool line_seen{}; // since the request, a line without a catch on it

  // `open` while the lease holds and the button is hers to press.
  constexpr Step step(uint64_t now, const Line &line, bool open) {
    const auto phase = line.phase();
    if (pressed_at) {
      if (line.action != player_action || line.step != listening)
        return Step::reeled;
      if (now - pressed_at > 1000)
        return Step::no_activation;
      return open ? Step::press : Step::wait;
    }
    if (phase == Phase::none)
      return Step::not_fishing;
    if (phase == Phase::hooked || phase == Phase::landed)
      return line_seen ? Step::human_reeled : Step::wait;
    line_seen = true;
    if (!open || line.step != listening ||
        !(phase == Phase::spent || (phase == Phase::bite && line.left > margin)))
      return Step::wait;
    pressed_at = now;
    return Step::press;
  }
};
} // namespace fishing

} // namespace neur
