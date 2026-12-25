// Recovery items in the running game: Neuro's one-time use, and the Auto-Use Item
// chip kept still while she has the Pod. dinput8.cpp includes it once, after its
// memory helpers; item_use.hpp holds what can be tested without the game.
#include "item_use.hpp"

namespace items {

static std::atomic<bool> ready{}; // every function matched and the chip's is hooked

struct Feedback {
  uint64_t epoch{}, nonce{};
  const char *status{"idle"}; // "sent" from just before the game call to its end
  const char *reason{""};
  int hp_before{}, hp_after{}, left{};
};
static std::mutex mutex;
static neur::OnceGate gate; // under mutex
static Feedback feedback;   // under mutex

static void publish(const Feedback &now) {
  std::lock_guard<std::mutex> lock(mutex);
  feedback = now;
}

static neur::ItemFacts facts(uintptr_t player) {
  neur::ItemFacts f;
  int32_t bonus{};
  // A field that cannot be read stays at the value that refuses the item.
  f.flags = read_game_flags();
  if (!read_at(exe_base + build->flags_sta + 4, f.sta2))
    f.flags.read = false;
  f.conversation = conversation_open();
  f.controlling = controlling_machine(player);
  if (!read_at(player + 0x670, f.action))
    f.flags.read = false;
  read_at(player + 0x10b64, f.local);
  read_at(player + 0x858, f.hp);
  read_at(player + 0x10668, f.shown_hp);
  if (read_at(player + 0x85c, f.max_hp) && read_at(player + 0x16948, bonus))
    f.max_hp += std::max(bonus, 0);
  return f;
}

static int count(int item) {
  return game<int(WINAPI *)(void *, int)>(build->item_count)(
      reinterpret_cast<void *>(exe_base + build->item_manager), item);
}

// One input frame of the local player. The request is marked as taken before the
// game is called, so nothing that happens afterwards can use a second item.
static void frame(uintptr_t player) {
  const auto order = current_order();
  if (!ready || !order.leased(now_ms()) || !input_sources(player).primary)
    return;
  {
    std::lock_guard<std::mutex> lock(mutex);
    if (!gate.take(order.epoch, order.heal_nonce))
      return;
  }
  const int item = order.heal_item;
  Feedback result{order.epoch, order.heal_nonce, "rejected"};
  const auto now = facts(player);
  if (const auto *refusal = neur::item_refusal(now, item))
    result.reason = refusal;
  else if (count(item) <= 0)
    result.reason = "out_of_stock";
  else if (!game<int(WINAPI *)(void *, int)>(build->item_usable)(
               reinterpret_cast<void *>(exe_base + build->inventory), item))
    result.reason = "game_refused";
  else {
    result.status = "sent";
    publish(result);
    if (game<int(WINAPI *)(void *, int, float)>(build->use_item)(
            reinterpret_cast<void *>(exe_base + build->item_manager), item, 1.0f)) {
      result.status = "activated";
      result.hp_before = result.hp_after = now.hp;
      read_at(player + 0x858, result.hp_after);
      result.left = count(item);
      publish(result);
      game<uintptr_t(WINAPI *)(int)>(build->item_log)(item);
      game<uintptr_t(WINAPI *)(int)>(build->item_sound)(item);
    } else {
      result.status = "rejected";
      result.reason = "game_refused";
    }
  }
  publish(result);
  log_line("item nonce=" + std::to_string(result.nonce) + " id=" + std::to_string(item) + " " +
           result.status + " " + result.reason + " hp " + std::to_string(result.hp_before) +
           " to " + std::to_string(result.hp_after) + ", left " + std::to_string(result.left));
}

// The chip uses an item by itself under 30% HP. On foot, healing is Neuro's or the
// human's own while the lease runs, and the chip works again on the first frame after
// it. In a flight unit she cannot heal, so the chip is left alone.
using AutoUse = void(WINAPI *)(void *);
static AutoUse original_auto_use{};
static void WINAPI auto_use_hook(void *player) {
  bool held = false;
  try {
    held = reinterpret_cast<uintptr_t>(player) == local_behavior.load() &&
           current_order().leased(now_ms()) && !neur::flying(read_game_flags());
  } catch (...) {
    note_hook_error("auto-use item");
  }
  if (!held)
    original_auto_use(player);
}

template <class Install> static void install(const Install &hook) {
  for (const auto &function : neur::code::item_functions)
    if (!code_matches(build->*function.site, function.bytes)) {
      log_line("recovery items off: unexpected code at " + hex(build->*function.site));
      return;
    }
  ready = hook(exe_base + build->auto_use_item, reinterpret_cast<void *>(&auto_use_hook),
               reinterpret_cast<void **>(&original_auto_use));
  log_line("recovery items=" + std::to_string(ready.load()));
}

} // namespace items
