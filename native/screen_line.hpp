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
  uint32_t sta2{};                 // the flag word after STA
  std::array<int32_t, 4> states{}; // TALK, PLAYABLE, NOVEL, PODTALK: +170, 0 while idle
  int32_t manager{};               // +1610, 2 once a load has made the windows ready
  // A radio call with a portrait is open (+1668), or its next line is to keep the
  // portrait (+16b8). The windows can be idle between two of its lines.
  bool portrait{};
  bool alive{};
};
// Why the window cannot take a line now, or null. It takes one only while every
// story window is idle and the game updates them (953b50 stops at STA 0x10 and at
// STA2 0x40000000). A line without a portrait closes the one that is open (8c1100).
constexpr const char *screen_line_block(const WindowFacts &f) {
  if (!gameplay_flags(f.flags) || (f.flags.sta & (flags::sta_soft_event | 0x20u)))
    return "not in play";
  if (f.manager != 2 || (f.flags.sta & 0x10u) || (f.sta2 & 0x40000000u))
    return "the windows are not updated";
  if (f.portrait)
    return "radio call";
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
  // How long the windows must have been free. The game's script posts a radio
  // conversation in parts and looks once a frame whether the window has closed,
  // so it needs a turn before a line of ours opens the window again.
  static constexpr uint64_t free_ms = 500;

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
  // Called on every UI step with whether the windows are free. Returns the line to
  // post now, which counts as shown from here on.
  std::optional<std::string> step(uint64_t now, bool free) {
    // A gap between two steps counts as one frame: the script had no turn in it.
    free_for_ = free ? free_for_ + std::min<uint64_t>(now - stepped_at_, 50) : 0;
    stepped_at_ = now;
    if (free_for_ < free_ms || !waiting(now))
      return std::nullopt;
    high_water_ = waiting_;
    waiting_ = 0;
    shown_ = text_;
    return shown_;
  }
  // Whether a rendered radio line is the bridge's own, so that it is not
  // reported as dialogue. The window draws a whole line at once, but a pause can
  // put any time between the post and that.
  bool own(std::string_view line) const { return !shown_.empty() && line == shown_; }

private:
  uint64_t epoch_{}, high_water_{}, waiting_{}, until_{};
  uint64_t stepped_at_{}, free_for_{};
  std::string text_, shown_;
};

} // namespace neur
