// Ends 9S's hacking minigame as won or lost, for tests. Only `build_native.py --move`
// compiles this: the DLL that players get has no such code (scripts/check_wheel.py looks
// for `marker`). probe_hooks.hpp includes it inside probe_live, so it also needs
// `install --probe`. end_hack.hpp holds what can be tested without the game.

namespace hack_ender {
namespace nh = neur::end_hack;

static constexpr char marker[] = "neur-automata can end a hacking minigame";

// 8069b0 (won, show the menu, skip the ending, leave at once). Everything after the call
// is the game's own.
using MinigameEnd = void(WINAPI *)(int32_t, int32_t, int32_t, int32_t);

static std::mutex mutex; // guards all below
static std::optional<bool> order; // whether to win, until a frame takes it
static json answer;

static bool read_minigame(uintptr_t owner, nh::Minigame &minigame) {
  return read_at(exe_base + build->hacking_flags, minigame.flags) &&
         read_at(exe_base + build->hacking_phase, minigame.phase) &&
         read_at(exe_base + build->hacking_story, minigame.story) &&
         read_at(owner + 0x670, minigame.action);
}
static json refuse(std::string why) { return {{"ok", false}, {"error", std::move(why)}}; }

// The player's own input frame, on the game's thread.
static void frame(uintptr_t owner) {
  std::lock_guard<std::mutex> lock(mutex);
  if (!order)
    return;
  const bool won = *order;
  order.reset();
  nh::Minigame before, after;
  if (!read_minigame(owner, before)) {
    answer = refuse("the hacking state could not be read");
    return;
  }
  if (const auto *why = nh::refusal(before)) {
    answer = refuse(why);
    return;
  }
  // What the game passes when the last target is destroyed, and when the ship is.
  game<MinigameEnd>(build->minigame_end)(won, 1, 0, 0);
  const bool ended = read_minigame(owner, after) && after.phase == nh::ending;
  answer = ended ? json{{"ok", true}, {"won", won}} : refuse("the game did not end the minigame");
  note("hack-end", {{"won", won}, {"ended", ended}, {"flags_before", hex(before.flags)},
                    {"flags", hex(after.flags)}, {"phase", after.phase}});
}

// On the probe's thread. Waits for the frame that carries it out.
static json end(const json &request) {
  const auto won = request.value("won", json());
  if (!won.is_boolean())
    return refuse("expected \"won\": true or false");
  if (!code_matches(build->*neur::code::minigame_end.site, neur::code::minigame_end.bytes))
    return refuse("the game's code that ends the minigame is not the expected one");
  {
    std::lock_guard<std::mutex> lock(mutex);
    order = won.get<bool>();
  }
  for (const auto until = now_ms() + 1000; now_ms() < until; Sleep(10)) {
    std::lock_guard<std::mutex> lock(mutex);
    if (!order)
      return answer;
  }
  std::lock_guard<std::mutex> lock(mutex);
  if (!order)
    return answer;
  order.reset();
  return refuse("the player's input did not run for a second");
}

} // namespace hack_ender
