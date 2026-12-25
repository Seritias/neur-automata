#pragma once

#include "choices.hpp"
#include <cstdint>
#include <optional>

namespace neur {

// What the bridge last asked for about the dialogue choice. It is a lease of its
// own, because the Pod's ends as soon as a conversation starts.
struct ChoiceLease {
  uint64_t expires{};
  uint64_t menu{};           // the menu that is Neuro's to answer, 0 for none
  std::optional<int> option; // her answer, counted from the first option
  constexpr bool leased(uint64_t now) const { return menu != 0 && now < expires; }
};

// Whether the game is in a place where a choice may be hers at all.
struct ChoiceFacts {
  bool hooked{};         // both hooks are in, and the adapter may act
  bool read{};           // the three below were read
  uint32_t recorder{};   // the game records or replays choice input
  uint32_t phase{};      // story phase
  uint32_t language{};   // of the game's text
};
// The title screen and the last ending. The last ending asks for the save data.
inline constexpr uint32_t ending_phases = 0xf00;
// The bridge knows the questions that stay with the human by their English text.
inline constexpr uint32_t english = 1;
constexpr bool choice_holdable(const ChoiceFacts &f) {
  return f.hooked && f.read && f.recorder == 0 && f.phase < ending_phases &&
         f.language == english;
}

// What to do to the window in this frame's confirm check.
struct ChoiceStep {
  enum class Confirm { game, refuse, accept };
  std::optional<int32_t> cursor; // the cursor to write, when it is elsewhere
  Confirm confirm{Confirm::game};
};

// The dialogue choice while it is Neuro's: the human's confirm is refused, and
// her answer puts the cursor on her option and confirms it a second later. F8
// gives the menu that is open back to the human for good.
class ChoiceHold {
public:
  static constexpr uint64_t show_ms = 1000;

  // Once per UI step, before the window runs. `key` is whether F8 is down.
  void frame(const std::optional<OpenChoice> &open, bool holdable, bool key,
             const ChoiceLease &lease, uint64_t now) {
    if (!open) {
      *this = {};
      return;
    }
    if (open->menu != menu_) {
      *this = {};
      menu_ = open->menu;
    }
    taken_ = taken_ || (key && !key_down_);
    key_down_ = key;
    holdable_ = holdable && !open->options.empty();
    const bool known = !lease.option || (*lease.option >= 0 && static_cast<size_t>(
                                             *lease.option) < open->options.size());
    held_ = holdable_ && !taken_ && known && lease.leased(now) && lease.menu == menu_;
    until_ = lease.expires;
    const auto option = held_ ? lease.option : std::nullopt;
    if (option != option_)
      shown_at_.reset();
    option_ = option;
  }

  // For the menu `frame` last saw. The game's cursor function runs before the
  // confirm check and puts the cursor back on the option under the mouse
  // pointer, so the cursor may need writing every frame.
  ChoiceStep step(const ChoiceWindow &window, uint64_t menu, uint64_t now) {
    ChoiceStep step;
    if (!held_ || now >= until_ || !window.choosing() || menu != menu_)
      return step;
    step.confirm = ChoiceStep::Confirm::refuse;
    if (!option_)
      return step;
    const int32_t wanted = window.base + *option_;
    if (window.cursor != wanted)
      step.cursor = wanted;
    if (!shown_at_)
      shown_at_ = now;
    if (window.confirm_delay <= 0 && now - *shown_at_ >= show_ms)
      step.confirm = ChoiceStep::Confirm::accept;
    return step;
  }

  // +35c lets a cancel on the last option close the window without the confirm
  // check. It is 0 while the choice is held and gets its value back afterwards.
  // Returns the value to write, if any.
  std::optional<int32_t> back_close(int32_t value) {
    if (!held_)
      return free_back_close();
    if (value == 0)
      return std::nullopt;
    back_close_ = value;
    return 0;
  }
  std::optional<int32_t> free_back_close() {
    const auto value = back_close_;
    back_close_.reset();
    return value;
  }

  // Lets go of the choice until the next frame. Returns the value to put back at
  // +35c, if any.
  std::optional<int32_t> release() {
    held_ = false;
    option_.reset();
    shown_at_.reset();
    return free_back_close();
  }

  // The snapshot's `choice.hold` for a menu.
  const char *name(uint64_t menu) const {
    if (menu != menu_ || !holdable_)
      return "unavailable";
    return taken_ ? "taken" : held_ ? "held" : "free";
  }

private:
  uint64_t menu_{};
  bool key_down_{true}; // a key held since before the menu does not count
  bool taken_{}, holdable_{}, held_{};
  uint64_t until_{}; // the lease of the last frame
  std::optional<int> option_;
  std::optional<uint64_t> shown_at_;
  std::optional<int32_t> back_close_;
};

} // namespace neur
