#pragma once

#include <cstdint>

namespace neur {

// The taunt is flashes of the Pod's light. An enemy within 17 m that the Pod
// points at (within about 37 degrees) counts one each time the light comes back
// on after a dark gap of less than 60 frames, and is taunted at the fifth
// (6bca00). The first flash after a dark light only arms the counter, so five
// counted flashes take six. The game aims the Pod, at the human's lock-on
// target or where the camera looks, as long as Neuro's gun is silent.
struct TauntFlashes {
  enum class Step { wait, light, dark, done, blocked };
  static constexpr uint32_t flashes = 6, on_frames = 10, off_frames = 10;
  // The Pod turns away from her last target before the first flash.
  static constexpr uint32_t quiet_frames = 20;
  static constexpr uint64_t limit_ms = 2000;
  // An enemy forgets the flashes it has counted once the light was dark for 60
  // frames (6c4460). Until then a single blink would taunt it again when its
  // taunt is over, so the light stays dark for longer than that at the end.
  static constexpr uint32_t rest_frames = 66;
  uint64_t asked{};
  uint32_t quiet{}, frame{}, rested{};
  bool begun{};

  // `firing` is whether her gun's trigger is held, `usable` whether the game would
  // leave the light on, and `lit` whether it is on right now.
  constexpr Step step(uint64_t now, bool firing, bool usable, bool lit) {
    if (!begun) {
      if (!asked)
        asked = now;
      quiet = firing || !usable ? 0 : quiet + 1;
      if (quiet < quiet_frames)
        return now - asked >= limit_ms ? Step::blocked : Step::wait;
      begun = true;
      frame = lit ? 0 : off_frames; // a light that is on goes dark first
    }
    constexpr uint32_t cycle = off_frames + on_frames;
    if (frame >= flashes * cycle)
      return Step::done;
    return frame++ % cycle < off_frames ? Step::dark : Step::light;
  }
  // After the taunt has ended in any way: whether to keep the light dark this frame.
  constexpr bool rest() { return begun && rested < rest_frames && ++rested; }
};

} // namespace neur
