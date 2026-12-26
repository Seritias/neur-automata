#pragma once

#include "protocol.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace neur {

// A message window's choice fields.
struct ChoiceWindow {
  int32_t state{}, count{}, base{}, cursor{-1}; // +170 +160 +164 +168
  float confirm_delay{};                         // +2ec, seconds until a confirm counts
  // Seconds until the window closes by itself with the option under the cursor;
  // negative without a time limit. The game never calls its confirm check then.
  float closes_in{-1};
  constexpr bool choosing() const { return state == 5; }
};
// What is left of a message's two timers. +2c4 is the time its text advances
// after and +2c8 counts up to it. +2d0 is its duration and +2d4 counts up to
// that, twice a frame, and the window stays 0.2 s longer (9b2f70 in build 26534214).
constexpr float choice_time_left(float advance, float advanced, float duration, float elapsed) {
  float left = -1;
  if (advance > 0)
    left = std::max(advance - advanced, 0.0f);
  if (duration > 0) {
    const float rest = std::max(duration - elapsed, 0.0f) / 2 + 0.2f;
    left = left < 0 ? rest : std::min(left, rest);
  }
  return left;
}
// `advances` is false for the windows that have no use for the first timer.
template <class Read>
std::optional<ChoiceWindow> read_choice_window(uintptr_t window, Read read, bool advances = true) {
  std::array<int32_t, 5> fields{}; // +160 to +170 in one read
  std::array<float, 11> times{};   // +2c4 to +2ec
  ChoiceWindow w;
  if (!window || !read(window + 0x160, fields) || !read(window + 0x2c4, times))
    return std::nullopt;
  w.confirm_delay = times[10];
  w.closes_in = choice_time_left(advances ? times[0] : 0, times[1], times[3], times[4]);
  w.count = fields[0];
  w.base = fields[1];
  w.cursor = fields[2];
  w.state = fields[4];
  return w;
}

// The choice on screen, as the snapshot reports it.
struct OpenChoice {
  uint64_t menu{};                  // counts the menus seen, so a reopened one is a new one
  std::string question;             // the window's text above the options; empty when not seen
  std::vector<std::string> options; // empty when the texts seen are not this menu's
  std::optional<int> cursor;        // the option under the cursor; none before the first move
  std::optional<double> confirm_delay;
  std::optional<double> closes_in; // nothing without a time limit
};

// The text on the novel window's screen, or in the Pods' window, which is the question when
// options come under it. The game draws it once, seconds before them.
class WindowText {
public:
  // Every frame. The first text can come before the window counts as open.
  void observe(bool open) {
    if (was_open_ && !open)
      text_.clear();
    was_open_ = open;
  }
  void drawn(std::string text) { text_ = std::move(text); }
  const std::string &text() const { return text_; }

private:
  bool was_open_{};
  std::string text_;
};

struct PodLine {
  std::string speaker; // as in the text, "Pod 042"; "pod" when the text names nobody
  std::string text;
};

// What is new in the Pods' window. A line that does not clear the window is drawn together
// with the ones already in it, and each line begins with its speaker: "Pod 042: Affirmative."
inline std::vector<PodLine> new_pod_lines(const std::string &before, std::string_view drawn) {
  if (!before.empty() && drawn.size() > before.size() + 1 && drawn.starts_with(before) &&
      drawn[before.size()] == '\n')
    drawn.remove_prefix(before.size() + 1);
  constexpr size_t name = sizeof("Pod 042") - 1;
  const auto named = [](std::string_view line) {
    return line.starts_with("Pod ") && line.size() > name + 2 && line.substr(name, 2) == ": ";
  };
  std::vector<PodLine> lines;
  while (!drawn.empty()) {
    size_t end = drawn.find('\n');
    while (end != std::string_view::npos && !named(drawn.substr(end + 1)))
      end = drawn.find('\n', end + 1);
    const auto line = drawn.substr(0, end);
    if (named(line))
      lines.push_back({std::string(line.substr(0, name)), std::string(line.substr(name + 2))});
    else
      lines.push_back({"pod", std::string(line)});
    drawn.remove_prefix(end == std::string_view::npos ? drawn.size() : end + 1);
  }
  return lines;
}

// Whether the dialogue window has stayed open since its last text. The game draws the
// question of a choice once more with the options, two to four seconds after it was said.
class OpenWindow {
public:
  // Every frame.
  constexpr void observe(bool open) {
    if (was_open && !open)
      stayed = false;
    was_open = open;
    watched = true;
  }
  constexpr void drawn() { stayed = true; }
  // Never when nobody watches it.
  constexpr bool since_last_text() const { return watched && stayed; }

private:
  bool was_open{}, stayed{}, watched{};
};

// The choice menu of a message window. The dialogue window sets every option text in
// index order within one frame (8fbd20, once per menu, while +170 is 5), so a
// pause between options starts a new menu. The confirm check (88a490) then
// reads the cursor: the option index is cursor - base, and the window holds
// count options.
class ChoiceMenu {
public:
  static constexpr uint64_t new_menu_gap_ms = 250;
  static constexpr size_t max_options = 9; // the window has nine option slots

  // The window drew its text. It draws it again in the frame that sets a menu's
  // options, so a text from longer before belongs to something else.
  void ask(std::string text, uint64_t now_ms) {
    asked_ = std::move(text);
    asked_ms_ = now_ms;
  }
  void add(std::string text, uint64_t now_ms) {
    if (state_ != State::open || now_ms - last_ms_ > new_menu_gap_ms) {
      question_ = now_ms - asked_ms_ <= new_menu_gap_ms ? asked_ : std::string();
      options_.clear();
      state_ = State::open;
      ++menu_;
    }
    last_ms_ = now_ms;
    if (options_.size() <= max_options) // one past the limit marks it unusable
      options_.push_back(std::move(text));
  }

  // The confirmed option, once per menu; nothing when the texts seen do not
  // match the window's menu.
  std::optional<std::string> take(const ChoiceWindow &window) {
    const auto index = option_index(window);
    const bool good = index && state_ == State::open && matches(window);
    state_ = State::answered;
    return good ? std::optional(options_[static_cast<size_t>(*index)]) : std::nullopt;
  }

  // The menu on screen, if there is one. Call it under the lock that guards
  // add(), with the window read under that lock too: a window that is not
  // choosing then means that every text seen so far is an ended menu's.
  std::optional<OpenChoice> observe(const ChoiceWindow &window) {
    if (!window.choosing()) {
      state_ = State::closed;
      return std::nullopt;
    }
    if (state_ == State::answered) // confirmed, and about to close
      return std::nullopt;
    OpenChoice open;
    // Until its texts come, a menu goes by the number they will give it.
    open.menu = state_ == State::open ? menu_ : menu_ + 1;
    if (state_ == State::open && matches(window)) {
      open.question = question_;
      open.options = options_;
    }
    open.cursor = option_index(window);
    if (window.confirm_delay >= 0)
      open.confirm_delay = tenths(window.confirm_delay, 10);
    if (window.closes_in >= 0)
      open.closes_in = tenths(window.closes_in, 3600);
    return open;
  }
  // A number for a menu that is not the dialogue window's, while that one is closed.
  uint64_t reserve() { return ++menu_; }
  // The number of the menu last seen.
  uint64_t menu() const { return menu_; }

private:
  enum class State { closed, open, answered };
  static std::optional<int> option_index(const ChoiceWindow &w) {
    const auto index = static_cast<int64_t>(w.cursor) - w.base;
    if (w.cursor < 0 || w.count > static_cast<int32_t>(max_options) || index < 0 ||
        index >= w.count)
      return std::nullopt;
    return static_cast<int>(index);
  }
  bool matches(const ChoiceWindow &w) const {
    return w.count > 0 && options_.size() <= max_options &&
           static_cast<size_t>(w.count) == options_.size();
  }

  std::string asked_, question_;
  std::vector<std::string> options_;
  State state_{State::closed};
  uint64_t asked_ms_{}, last_ms_{}, menu_{};
};

} // namespace neur
