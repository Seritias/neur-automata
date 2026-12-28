#pragma once

#include <cmath>
#include <cstdint>

namespace neur {

// The taunt is flashes of the Pod's light. An enemy within 17 m that the Pod
// points at (within about 37 degrees) counts one each time the light comes back
// on after a dark gap of less than 60 frames, and is taunted at the fifth
// (6bca00). The first flash after a dark light only arms the counter, so five
// counted flashes take six. The Pod is turned to the creature that the bridge names,
// and without one the game aims it, at the human's lock-on target or where the camera looks.
struct TauntFlashes {
  enum class Step { wait, light, dark, done, blocked };
  // The enemy counts in the game's frame time, so these are frames of a game that runs at 60.
  static constexpr float flashes = 6, on_frames = 10, off_frames = 10;
  // The Pod turns from her gun's target to the taunt's before the first flash.
  static constexpr float quiet_frames = 20;
  static constexpr uint64_t limit_ms = 2000;
  // An enemy forgets the flashes it has counted once the light was dark for 60
  // frames (6c4460). Until then a single blink would taunt it again when its
  // taunt is over, so the light stays dark for longer than that at the end.
  static constexpr float rest_frames = 66;
  uint64_t asked{};
  float quiet{}, frame{}, rested{};
  bool begun{};

  // `firing` is whether her gun's trigger is held, `usable` whether the game would
  // leave the light on, `lit` whether it is on right now, and `frames` the game's frame time.
  Step step(uint64_t now, bool firing, bool usable, bool lit, float frames) {
    if (!begun) {
      if (!asked)
        asked = now;
      quiet = firing || !usable ? 0 : quiet + frames;
      if (quiet < quiet_frames)
        return now - asked >= limit_ms ? Step::blocked : Step::wait;
      begun = true;
      frame = lit ? 0 : off_frames; // a light that is on goes dark first
    }
    if (frame >= flashes * (off_frames + on_frames))
      return Step::done;
    const float at = std::fmod(frame, off_frames + on_frames);
    frame += frames;
    return at < off_frames ? Step::dark : Step::light;
  }
  // After the taunt has ended in any way: whether to keep the light dark this frame.
  constexpr bool rest(float frames) {
    if (!begun || rested >= rest_frames)
      return false;
    rested += frames;
    return true;
  }
};

} // namespace neur
