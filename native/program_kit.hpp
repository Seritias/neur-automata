#pragma once

#include "programs.hpp"
#include <atomic>
#include <cstdint>
#include <mutex>
#include <optional>

namespace neur {

// The game's noted program press: +15ea0, and the program id at +15ea8.
struct ProgramLatch {
  uint32_t set{}, id{};
};

// A press of a program that is not equipped: the program kit. Which programs are in it
// is the bridge's choice (program_kit.py). The game goes by the id in the table of
// equipped programs in two functions of the player's update: one latches a press
// together with that id and drops it again (program_press), the other launches a
// latched press (program_launch). Two programs also look there while their button is
// held: Spear aims its swords only while the active Pod's entry names it, and a Pod
// scans only while its own entry names the Scanner. The table is part of the save, so a
// Pod's entry holds her program only inside those calls and the human's again before
// they return.
//
// `Game` has read(type), an optional id, and write(type, id), whether it worked, for
// the table; latch(player); selected(player), the active Pod's type; let_go(player),
// which takes the program button out of the player's input; and clear_latch(player), which
// calls nothing of the game's.
//
// The game makes the calls one after the other. Should two overlap all the same, one
// entry at most is lent, and it always gets back what it held.
class KitPress {
public:
  bool open() const { return open_; }

  // Before the button goes down, with no latch set.
  void begin(uintptr_t player, uint32_t type, uint32_t id) {
    std::lock_guard<std::mutex> lock(mutex_);
    player_ = player;
    type_ = type;
    id_ = id;
    latched_ = false;
    open_ = true;
  }

  // Around program_press. When the entry cannot be lent the button is let go of, or
  // the game would latch the human's program from her press.
  template <class Game, class Run> void press(Game &game, uintptr_t player, Run run) {
    settle(game);
    if (!open_)
      return run();
    bool lent = false;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (open_ && player == player_) {
        const auto latch = game.latch(player);
        const bool fresh = !latch.set && !latched_;
        if ((fresh || ours(latch)) && game.selected(player) == type_)
          lent = lend(game);
        if (!lent && !latch.set)
          game.let_go(player);
      }
    }
    {
      const Loan<Game> loan{*this, game, lent};
      run();
    }
    if (lent) {
      std::lock_guard<std::mutex> lock(mutex_);
      latched_ |= ours(game.latch(player));
    }
  }

  // Around program_launch, which returns whether it launched.
  template <class Game, class Run> uint64_t launch(Game &game, uintptr_t player, Run run) {
    settle(game);
    if (!open_)
      return run();
    bool hers = false;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      hers = open_ && player == player_ && ours(game.latch(player));
      if (hers && (game.selected(player) != type_ || !lend(game)))
        return 0;
      latched_ |= hers;
    }
    const Loan<Game> loan{*this, game, hers};
    return run();
  }

  // Around what one of the player's Pods does with the program it runs, while the press
  // that started it is held.
  template <class Game, class Run> auto running(Game &game, uint32_t program, Run run) {
    settle(game);
    bool hers = false;
    if (open_) {
      std::lock_guard<std::mutex> lock(mutex_);
      hers = open_ && latched_ && program == id_ && lend(game);
    }
    const Loan<Game> loan{*this, game, hers};
    return run();
  }

  // Every input frame of the player: the press is over once its latch has cleared.
  template <class Game> void frame(Game &game, uintptr_t player) {
    settle(game);
    if (!open_)
      return;
    std::lock_guard<std::mutex> lock(mutex_);
    if (player != player_)
      open_ = false;
    else if (ours(game.latch(player)))
      latched_ = true;
    else if (latched_)
      open_ = false;
  }

  // Neuro has been told that it did not fire, or nobody waits for it: the game must
  // not launch it any more.
  template <class Game> void give_up(Game &game, uintptr_t player) {
    if (!open_)
      return;
    std::lock_guard<std::mutex> lock(mutex_);
    open_ = false;
    if (player == player_ && ours(game.latch(player)))
      game.clear_latch(player);
  }

  // The human's program, for a thread that may read the table during a loan.
  template <class Game> std::optional<uint32_t> equipped(const Game &game, uint32_t type) {
    std::lock_guard<std::mutex> lock(mutex_);
    return lent_ && type == lent_->type ? std::optional(lent_->id) : game.read(type);
  }

private:
  // The entry that holds her program, and the human's id that goes back into it.
  struct Entry {
    uint32_t type{}, id{};
  };
  template <class Game> struct Loan {
    KitPress &press;
    Game &game;
    bool lent;
    ~Loan() {
      if (lent)
        press.give_back(game);
    }
  };

  bool ours(const ProgramLatch &latch) const { return latch.set && latch.id == id_; }
  // Under the lock. A Pod without a program is refused: during parts of the story the
  // game empties the table itself.
  template <class Game> bool lend(Game &game) {
    if (lent_)
      return false;
    const auto entry = game.read(type_);
    if (!entry || !program_info(*entry) || !game.write(type_, id_))
      return false;
    lent_ = {type_, *entry};
    return true;
  }
  // An entry that cannot be written is owed, and tried again at every call and frame.
  template <class Game> void give_back(Game &game) noexcept {
    owed_ = true;
    try {
      settle(game);
    } catch (...) {
    }
  }
  template <class Game> void settle(Game &game) {
    if (!owed_)
      return;
    std::lock_guard<std::mutex> lock(mutex_);
    if (lent_ && !game.write(lent_->type, lent_->id))
      return;
    lent_.reset();
    owed_ = false;
  }

  std::mutex mutex_; // never held while the game's function runs
  std::atomic<bool> open_{}, owed_{};
  uintptr_t player_{};
  uint32_t type_{}, id_{};
  bool latched_{};
  std::optional<Entry> lent_;
};

} // namespace neur
