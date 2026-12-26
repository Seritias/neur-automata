#pragma once

#include "choice_hold.hpp"
#include "hacking.hpp"
#include <array>
#include <cstdint>
#include <optional>
#include <string>

namespace neur::hacking {

// The menu after a successful hack, UIHackingMenu: what is to become of the machine. It has
// no time limit. Its options are the game's texts HUD_HACK_COMP_01 to _03, by their kind.
constexpr const char *option_name(int32_t kind) {
  switch (kind) {
  case detonate: return "Detonate";
  case subjugate: return "Subjugate";
  case remote_control: return "Remote Control";
  default: return nullptr;
  }
}

struct Menu {
  static constexpr uint32_t flags_at = 0x58, step_at = 0x88, stage_at = 0x8c, kind_at = 0x90,
                            highlight_at = 0x130, option_size = 0xc0, count_at = 0x2d0,
                            cursor_at = 0x2d4;
  static constexpr uint32_t shown = 0x40000000, decided = 0x20000000;
  static constexpr int32_t running = 2;                             // step
  static constexpr int32_t any_button = 0, choosing = 1, done = 2; // stage

  uint32_t flags{};
  int32_t step{}, stage{}, count{}, cursor{};
  std::array<int32_t, 3> kinds{};

  // Whether it waits for the human. With one option it decides by itself.
  constexpr bool open() const {
    if (step != running || !(flags & shown) || (flags & decided) || stage < any_button ||
        stage > choosing || count < 2 || count > static_cast<int32_t>(kinds.size()))
      return false;
    for (int32_t i = 0; i < count; ++i)
      if (!option_name(kinds[static_cast<size_t>(i)]))
        return false;
    return true;
  }
};
template <class Read> std::optional<Menu> read_menu(uintptr_t at, Read read) {
  Menu m;
  if (!at || !read(at + Menu::flags_at, m.flags) || !read(at + Menu::step_at, m.step) ||
      !read(at + Menu::stage_at, m.stage) || !read(at + Menu::count_at, m.count) ||
      !read(at + Menu::cursor_at, m.cursor))
    return std::nullopt;
  for (uint32_t i = 0; i < m.kinds.size(); ++i)
    if (!read(at + Menu::kind_at + i * Menu::option_size, m.kinds[i]))
      return std::nullopt;
  return m;
}

// The menu while it is Neuro's. The game's update of the menu (999850) does nothing but
// look at the human's buttons and act on them, so it is left out for as long.
class MenuChoice {
public:
  // The update runs every frame while the menu is there.
  static constexpr uint64_t gone_ms = 500;

  // In place of the update. False when the game is to run it, which is always so without
  // a lease. `number` gives a number for a menu not seen before.
  template <class Read, class Write, class Number>
  bool run(uintptr_t at, Read read, Write write, Number number, bool holdable, bool key,
           const ChoiceLease &lease, uint64_t now) {
    const auto menu = read_menu(at, read);
    if (!menu || !menu->open()) {
      hold_.frame(std::nullopt, false, false, {}, now);
      at_ = 0;
      return false;
    }
    // The game can put the next menu in the place of one that it took away.
    if (at != at_ || menu->stage < stage_ || now - seen_ >= gone_ms) {
      open_ = {};
      open_.menu = number();
    }
    at_ = at;
    stage_ = menu->stage;
    seen_ = now;
    open_.options.clear();
    for (int32_t i = 0; i < menu->count; ++i)
      open_.options.emplace_back(option_name(menu->kinds[static_cast<size_t>(i)]));
    // Before the first button nothing is highlighted, whatever the cursor says.
    const int32_t cursor = menu->stage == Menu::choosing ? menu->cursor : -1;
    const bool valid = cursor >= 0 && cursor < menu->count;
    open_.cursor = valid ? std::optional<int>(cursor) : std::nullopt;
    hold_.frame(open_, holdable, key, lease, now);
    const auto step = hold_.step({5, menu->count, 0, cursor, 0, -1}, open_.menu, now);
    if (step.confirm == ChoiceStep::Confirm::game)
      return false;
    bool written = true;
    if (step.cursor) {
      // As the update does it, without the line of help below the options.
      if (valid)
        written = write(highlight(at, cursor), int32_t{0});
      written = written && write(highlight(at, *step.cursor), int32_t{1}) &&
                write(at + Menu::cursor_at, *step.cursor) &&
                write(at + Menu::stage_at, Menu::choosing);
      stage_ = Menu::choosing;
      open_.cursor = *step.cursor;
    }
    if (written && step.confirm == ChoiceStep::Confirm::accept) {
      // The game takes the option under the cursor once it sees the flag, whatever the stage.
      // In the last stage without the flag, no button would do anything any more.
      written = write(at + Menu::flags_at, menu->flags | Menu::decided);
      if (written) {
        write(at + Menu::stage_at, Menu::done);
        at_ = 0;
      }
    }
    if (!written)
      release();
    return written;
  }

  // The menu on screen, for the snapshot.
  std::optional<OpenChoice> open(uint64_t now) const {
    return at_ && now - seen_ < gone_ms ? std::optional(open_) : std::nullopt;
  }
  const char *hold() const { return hold_.name(open_.menu); }
  void release() { hold_.release(); }

private:
  static constexpr uintptr_t highlight(uintptr_t at, int32_t option) {
    return at + Menu::highlight_at + static_cast<uint32_t>(option) * Menu::option_size;
  }
  ChoiceHold hold_;
  OpenChoice open_;
  uintptr_t at_{}; // 0 while no menu is open
  int32_t stage_{};
  uint64_t seen_{};
};

} // namespace neur::hacking
