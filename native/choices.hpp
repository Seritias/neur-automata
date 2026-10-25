#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace neur {

// The dialogue window's choice menu. The window sets every option text in
// index order within one frame (8fbd20, once per menu), so a pause between
// options starts a new menu. The confirm check (88a490) then reads the cursor:
// the option index is cursor - base, and the window holds count options.
class ChoiceMenu {
public:
  static constexpr uint64_t new_menu_gap_ms = 250;
  static constexpr size_t max_options = 9; // the window has nine option slots

  void add(std::string text, uint64_t now_ms) {
    if (now_ms - last_ms_ > new_menu_gap_ms)
      options_.clear();
    last_ms_ = now_ms;
    if (options_.size() <= max_options) // one past the limit marks it unusable
      options_.push_back(std::move(text));
  }

  // The confirmed option, once per menu; nothing when the texts seen do not
  // match the window's menu.
  std::optional<std::string> take(int32_t count, int32_t base, int32_t cursor) {
    const auto index = static_cast<int64_t>(cursor) - base;
    if (cursor < 0 || count <= 0 || static_cast<size_t>(count) > max_options ||
        static_cast<size_t>(count) != options_.size() ||
        index < 0 || index >= count) {
      options_.clear();
      return std::nullopt;
    }
    auto chosen = std::move(options_[static_cast<size_t>(index)]);
    options_.clear();
    return chosen;
  }

private:
  std::vector<std::string> options_;
  uint64_t last_ms_{};
};

} // namespace neur
