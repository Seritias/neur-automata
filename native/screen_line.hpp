#pragma once

#include "game_mode.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace neur {

// One short line of the bridge's in the game's radio-subtitle window. Nothing
// here touches the game, so all of it is tested without it.

struct WindowFacts {
  GameFlags flags;
  std::array<int32_t, 4> states{}; // TALK, PLAYABLE, NOVEL, PODTALK: +170, 0 while idle
  bool alive{};
};
// Why the window cannot take a line now, or null. It takes one only while every
// story window is idle.
constexpr const char *screen_line_block(const WindowFacts &f) {
  if (!gameplay_flags(f.flags) || (f.flags.sta & (flags::sta_soft_event | 0x20u)))
    return "not in play";
  if (f.states[0] != 0)
    return "talk window";
  if (f.states[1] != 0)
    return "radio window";
  if (f.states[2] != 0)
    return "novel window";
  if (f.states[3] != 0)
    return "Pod talk window";
  return f.alive ? nullptr : "player dead";
}

// Plain ASCII on one line. `<` starts the window's markup.
constexpr bool screen_text_ok(std::string_view text) {
  return !text.empty() && text.size() <= 80 && std::all_of(text.begin(), text.end(), [](char c) {
    return c >= 0x20 && c < 0x7f && c != '<' && c != '>';
  });
}

class ScreenLine {
public:
  // The game closes the window by itself after 3 s. Twice that leaves room for
  // a pause in between.
  static constexpr uint64_t on_screen_ms = 6000;

  // What a control message asks for, until its lease ends. It replaces a line
  // that still waits. Each number is shown at most once per connection.
  void offer(uint64_t epoch, uint64_t nonce, std::string_view text, uint64_t until) {
    if (epoch != epoch_) {
      epoch_ = epoch;
      high_water_ = 0;
    }
    if (nonce <= high_water_ || !screen_text_ok(text)) {
      waiting_ = 0;
      return;
    }
    waiting_ = nonce;
    until_ = until;
    text_ = text;
  }
  void withdraw() { waiting_ = 0; }
  // The number of the line that waits, or 0.
  uint64_t waiting(uint64_t now) const { return now < until_ ? waiting_ : 0; }
  // The waiting line, which counts as shown from here on.
  std::optional<std::string> take(uint64_t now) {
    if (!waiting(now))
      return std::nullopt;
    high_water_ = waiting_;
    waiting_ = 0;
    shown_ = text_;
    shown_at_ = now;
    open_ = true;
    return shown_;
  }
  // Whether a rendered radio line is the bridge's own, so that it is not
  // reported as dialogue. The window draws a whole line at once.
  bool own(std::string_view line, uint64_t now) const {
    return !shown_.empty() && line == shown_ && now - shown_at_ < on_screen_ms;
  }
  // The game puts a line of its own into the window. True if the bridge's line
  // may still be there, once: whatever is in the window after that is the game's.
  bool give_way(uint64_t now) {
    const bool open = open_ && now - shown_at_ < on_screen_ms;
    open_ = false;
    return open;
  }

private:
  uint64_t epoch_{}, high_water_{}, waiting_{}, until_{}, shown_at_{};
  std::string text_, shown_;
  bool open_{};
};

} // namespace neur
