#pragma once

#include "choice_hold.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <optional>
#include <string>

// The shooter in the credits of ending E: story phase f31, its parts, its questions and the
// ships of other players.
namespace neur::credits {

inline constexpr int32_t phase = 0xf31;

// The object of the phase that runs, cPf31.
struct Phase {
  // The credits roll while the Pods ask, the shooter, the last name is gone, the ship is lost.
  static constexpr int32_t pods = 0, shooter = 1, cleared = 2, lost = 3;
  int32_t state{}, step{};                       // +138, +13c
  int32_t offers{}, offer_step{}, offer_dialog{}; // +170, +174, +178: the offer to connect
};
// `at` holds the pointer to that object. None in every other phase.
template <class Read> std::optional<Phase> read_phase(uintptr_t at, Read read) {
  uintptr_t object{};
  int32_t number{};
  Phase p;
  if (!read(at, object) || !object || !read(object + 8, number) || number != phase ||
      !read(object + 0x138, p.state) || !read(object + 0x13c, p.step) ||
      !read(object + 0x170, p.offers) || !read(object + 0x174, p.offer_step) ||
      !read(object + 0x178, p.offer_dialog))
    return std::nullopt;
  return p;
}

// What the question in the dialogue window is about, or null. After a loss (85e6a0) the
// phase waits for the first answer in step 6 and for the one about help in step 7.
constexpr const char *about(const Phase &p) {
  if (p.state == Phase::pods)
    return "pods";
  if (p.state == Phase::lost && p.step == 6)
    return "give-up";
  if (p.state == Phase::lost && p.step == 7)
    return "help";
  return nullptr;
}
// The offer to connect to the network comes in a box of the game's own instead.
constexpr bool offers_to_connect(const Phase &p, int32_t dialog) {
  return p.state == Phase::lost && p.step == 4 && p.offers && p.offer_step == 1 &&
         p.offer_dialog == dialog;
}

// The lines of names at which a try can start again (85f820).
inline constexpr std::array<int32_t, 9> checkpoints{0, 62, 157, 213, 265, 326, 374, 447, 526};
// The part of the credits, from 1, by the line that comes next.
constexpr int part(int32_t next_line) {
  int part = 1;
  while (part < static_cast<int>(checkpoints.size()) &&
         next_line >= checkpoints[static_cast<size_t>(part)])
    ++part;
  return part;
}

// The ship stays in this room, whose edges are the game's own (4afa00).
inline constexpr float half_width = 12, half_height = 6.5f; // m

// The ships of other players. The one that takes a hit goes on for three seconds; the game
// shows its player's name and drops the last record of its list (471150, 8ca120).
class Helpers {
public:
  static constexpr uint32_t places = 6, on_at = 0x174b8, ships_at = 0x174c8, dying_at = 0x174e0;
  static constexpr size_t record_size = 0xa2, name_length = 17;
  using Name = std::array<uint16_t, name_length>;

  // Once a frame. `list` holds a pointer to the records and their count. `there` is whether a
  // handle is still an object's.
  template <class Read, class There>
  void frame(uintptr_t player, uintptr_t list, Read read, There there) {
    std::array<uint32_t, places> ships{};
    std::array<float, places> dying{};
    int32_t on{};
    uintptr_t records{};
    uint64_t count{};
    if (!read(player + on_at, on) || !read(player + ships_at, ships) ||
        !read(player + dying_at, dying) || !read(list, records) || !read(list + 8, count))
      return;
    flying_ = 0;
    bool hit = false;
    for (size_t i = 0; i < places; ++i) {
      flying_ += on && ships[i] && dying[i] <= 0 && there(ships[i]);
      hit = hit || dying[i] > dying_[i];
    }
    if (hit) {
      lost_ = {};
      if (records && count < records_ && !read(records + count * record_size, lost_))
        lost_ = {};
    }
    dying_ = dying;
    records_ = count;
  }
  void end() { *this = {}; }
  int flying() const { return flying_; }
  // The name in the newest notice, up to a zero.
  const Name &lost() const { return lost_; }

private:
  int flying_{};
  std::array<float, places> dying_{};
  uint64_t records_{};
  Name lost_{};
};

// The game's box with a question and Yes and No, one object for all of them.
struct Box {
  static constexpr uint32_t state_at = 0x08, text_at = 0x20, cursor_at = 0x48, result_at = 0x50,
                            window_at = 0x60, confirmed_at = 0x68;
  // In the window that draws it.
  static constexpr uint32_t flags_at = 0x58, shown = 0x40000000;
  static constexpr std::array<uint32_t, 2> highlight_at{0x120, 0x1c0}; // of Yes and No (8d46d0)
  static constexpr int32_t choosing = 2;  // state
  static constexpr uint64_t closing = 5; // state, with the step after it
  static constexpr int32_t yes = 1, no = 2;
};

// The offer to connect while it is Neuro's. The box's function for this state (2f6140) looks
// at the human's buttons and acts on them, so it is left out for as long.
class Offer {
public:
  static constexpr uint64_t gone_ms = 500;

  // In place of that function. False when the game is to run it, which is always so without
  // a lease. `number` gives a number for a menu, `text(address)` a text of the game.
  template <class Read, class Write, class Number, class Text>
  bool run(uintptr_t box, Read read, Write write, Number number, Text text, bool holdable,
           bool key, const ChoiceLease &lease, uint64_t now) {
    int32_t state{}, cursor{};
    uintptr_t window{}, question{};
    uint32_t flags{};
    if (!read(box + Box::state_at, state) || state != Box::choosing ||
        !read(box + Box::cursor_at, cursor) || !read(box + Box::window_at, window) || !window ||
        !read(window + Box::flags_at, flags) || !read(box + Box::text_at, question)) {
      end();
      return false;
    }
    if (!seen_ || now - seen_ >= gone_ms) {
      open_ = {};
      open_.menu = number();
      open_.question = text(question);
      open_.options = {"Yes", "No"};
    }
    seen_ = now;
    const bool valid = cursor == Box::yes || cursor == Box::no;
    open_.cursor = valid ? std::optional<int>(cursor - 1) : std::nullopt;
    hold_.frame(open_, holdable, key, lease, now);
    const auto step = hold_.step({5, 2, 0, valid ? cursor - 1 : -1, 0, -1}, open_.menu, now);
    if (step.confirm == ChoiceStep::Confirm::game)
      return false;
    if (step.cursor) {
      if (!write(box + Box::cursor_at, *step.cursor + 1) ||
          !write(window + Box::highlight_at[0], int32_t{*step.cursor == 0}) ||
          !write(window + Box::highlight_at[1], int32_t{*step.cursor == 1})) {
        hold_.release();
        return false;
      }
      open_.cursor = *step.cursor;
    }
    if (step.confirm != ChoiceStep::Confirm::accept)
      return true;
    // As the function does it when the human confirms.
    const int32_t answer = *open_.cursor + 1;
    if (!write(box + Box::result_at, answer) ||
        !write(window + Box::flags_at, flags & ~Box::shown) ||
        !write(box + Box::state_at, Box::closing)) {
      hold_.release();
      return false;
    }
    if (answer == Box::yes)
      write(box + Box::confirmed_at, int32_t{1});
    end();
    return true;
  }
  // After the game's function: the human may have closed the box in it.
  template <class Read> void ran(uintptr_t box, Read read) {
    int32_t state{};
    if (!read(box + Box::state_at, state) || state != Box::choosing)
      end();
  }
  void end() {
    hold_.release();
    seen_ = 0;
  }
  std::optional<OpenChoice> open(uint64_t now) const {
    return seen_ && now - seen_ < gone_ms ? std::optional(open_) : std::nullopt;
  }
  const char *hold() const { return hold_.name(open_.menu); }

private:
  ChoiceHold hold_;
  OpenChoice open_;
  uint64_t seen_{};
};

} // namespace neur::credits
