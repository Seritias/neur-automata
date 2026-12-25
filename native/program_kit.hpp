#pragma once

#include "programs.hpp"
#include <cstdint>

namespace neur {

// The programs Neuro may fire that no Pod carries (`bridge --program-kit`); the
// bridge's list is KIT in program_kit.py. Left out are the four that take the
// android over (Mirage, Wave, Wire, Missile), Scanner, whose input the game treats
// apart, and Spear, which goes on reading the equipped-program table while it runs.
constexpr bool in_kit(uint32_t id) {
  switch (id) {
  case 1: case 3: case 4: case 6: case 7: case 10: case 11: case 12: case 15: case 19: case 21:
    return true;
  default:
    return false;
  }
}

// What the swap goes by in an input frame.
struct KitFacts {
  bool playing{}; // on foot and in control, with no menu, conversation or load
  bool wanted{};  // her press of the kit program is still in flight
  uint32_t latch{}, latched_id{}; // +15ea0 +15ea8
};

// Lends one entry of the equipped-program table to a program that is not equipped.
// The entry is the human's loadout and part of the save, so it goes back as soon as
// the game has let go of the press.
//
// The game latches the press together with the entry's id (529080 in build 26534214).
// On release it launches the program or drops it, and both clear the latch, but only
// while the entry still equals the latched id. An entry that goes back under a set
// latch leaves the program button stuck. When the game leaves play during a press
// the entry goes back all the same. If the latch is still set once play goes on, the
// id is lent again for the frames that the game needs to clear it.
//
// `Table` has read(type), an optional id, and write(type, id), whether it worked.
class KitSwap {
public:
  static constexpr uint64_t stuck_ms = 1000; // the game takes 2 frames
  static constexpr uint64_t stale_ms = 100;  // without an input frame

  // The table holds her program.
  constexpr bool holding() const { return state_ == State::lent; }
  constexpr bool open() const { return state_ != State::closed; }

  // Before the press, with no latch set. A Pod without a program is refused: during
  // parts of the story the game empties the table itself.
  template <class Table> bool begin(Table &table, uint32_t type, uint32_t id, uint64_t now) {
    if (open())
      return false;
    *this = {};
    type_ = type;
    id_ = id;
    seen_ = now;
    return lend(table);
  }

  // Every input frame of the player. True when the latch has to be cleared by hand,
  // because the game can no longer do it.
  template <class Table> bool frame(Table &table, const KitFacts &f, uint64_t now) {
    seen_ = now;
    if (!open())
      return false;
    if (!f.playing) {
      give_back(table);
      return false;
    }
    const bool ours = f.latch && f.latched_id == id_;
    if (!holding()) {
      if (!ours) {
        state_ = State::closed;
        return false;
      }
      let_go_ = 0;
      if (!lend(table)) {
        state_ = State::closed;
        return true;
      }
    } else if (table.read(type_) != id_) { // the game wrote it, and that stays
      state_ = State::closed;
      return ours;
    }
    latched_ |= ours;
    if (ours) {
      if (f.wanted)
        return false;
      if (!let_go_)
        let_go_ = now;
      if (now - let_go_ < stuck_ms)
        return false;
      return finish(table);
    }
    if (latched_ || !f.wanted)
      finish(table);
    return false;
  }

  // From another thread, for when input frames stop.
  template <class Table> void watch(Table &table, bool playing, uint64_t now) {
    if (!playing || now - seen_ > stale_ms)
      give_back(table);
  }

  // Now, whatever the latch says.
  template <class Table> void give_back(Table &table) {
    if (holding() && (table.read(type_) != id_ || table.write(type_, old_)))
      state_ = State::given_back;
  }

  // The human's program for an entry read as `id`.
  constexpr uint32_t equipped(uint32_t type, uint32_t id) const {
    return holding() && type == type_ && id == id_ ? old_ : id;
  }

private:
  enum class State { closed, lent, given_back };

  template <class Table> bool lend(Table &table) {
    const auto entry = table.read(type_);
    if (!entry || !program_info(*entry))
      return false;
    old_ = *entry;
    if (!table.write(type_, id_))
      return false;
    state_ = State::lent;
    return true;
  }
  template <class Table> bool finish(Table &table) {
    give_back(table);
    if (holding()) // not written: the next frame tries again
      return false;
    state_ = State::closed;
    return true;
  }

  State state_{State::closed};
  uint32_t type_{}, id_{}, old_{};
  bool latched_{};
  uint64_t seen_{}, let_go_{};
};

} // namespace neur
