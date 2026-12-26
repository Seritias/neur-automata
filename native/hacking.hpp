#pragma once

#include <cstdint>
#include <optional>

namespace neur::hacking {

// The game's hacking manager as its end handler (822d30) finds it. The handler acts on the
// machine and then clears all of this, so it has to be read before.
struct Hack {
  uint32_t flags{};
  int32_t phase{}, story{};
  uint32_t sta2{};
  int32_t option{-1}; // what was picked in the menu after a success, see below
  uint32_t machine{}; // its handle
  bool em_base{};     // whether that is a machine at all, see counts
};
constexpr uint32_t started_by_player = 0x40000000, succeeded = 0x00800000;
constexpr uint32_t sta2_no_effect = 0x2000; // the handler then leaves the machine alone
// The options of the menu (hacking_menu.hpp), by the number that the game gives each kind.
enum Option : int32_t { detonate = 0, subjugate = 1, remote_control = 2 };

// Whether this is a machine that 9S hacked, and not the story's hacking or Simone's. A
// locked chest, 9S's hack of himself, and the doors and terminals of the scripts set the
// same flag; their target is no EmBase, or there is none. The handler also runs when a
// stage could not be loaded, in phase 3.
constexpr bool counts(const Hack &hack) {
  return hack.em_base && (hack.flags & started_by_player) && hack.story == -1 &&
         (hack.phase == 6 || hack.phase == 9) && !(hack.sta2 & sta2_no_effect);
}

// The machine around the handler: nothing where it could not be read.
struct Effect {
  std::optional<int32_t> hp_before, hp_after;
  bool ally{};       // it fights for the player now
  bool controlled{}; // the player steers it now
};

struct Result {
  const char *outcome{};
  bool destroyed{};
};
// What came of it, by what the game did and not by the option alone: some bosses and
// scripted machines take a hack in their own way.
constexpr Result result(const Hack &hack, const Effect &effect) {
  if (!(hack.flags & succeeded))
    return {"failed", false};
  const bool hurt =
      effect.hp_before && effect.hp_after && *effect.hp_after < *effect.hp_before;
  const bool destroyed = hurt && *effect.hp_after <= 0;
  if (hack.option == remote_control && effect.controlled)
    return {"controlled", false};
  if (hack.option == subjugate && effect.ally)
    return {"subjugated", false};
  if (hack.option == detonate && hurt)
    return {"detonated", destroyed};
  return {"succeeded", destroyed};
}

} // namespace neur::hacking
