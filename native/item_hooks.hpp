// Recovery items in the running game: Neuro's one-time use, the Auto-Use Item chip
// kept still while she has the Pod, and the items kept from the human (--neuro-heals).
// dinput8.cpp includes it once, after its memory helpers; item_use.hpp holds what can
// be tested without the game.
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

// While the bridge keeps the items that restore HP from the human, the game shows and
// treats them as at full HP. The lease is one of its own, because the Pod's ends in the
// pause menu.
static bool keep_ready{}; // the three hooks below are in
static std::atomic<uint64_t> kept_until{};
static bool kept() { return now_ms() < kept_until.load(); }
static void lease_items(const json &control, uint32_t lease_ms) {
  const bool keep = keep_ready && control.value("keep_items", false);
  kept_until = keep ? now_ms() + lease_ms : 0;
}

// The test of the item menus, in play and in the pause menu.
using ItemUsable = int(WINAPI *)(void *, int);
static ItemUsable original_item_usable{};
static int WINAPI item_usable_hook(void *inventory, int item) {
  return kept() && neur::restores_hp(item) ? 0 : original_item_usable(inventory, item);
}

// The quick items on the HUD have a test of their own, which goes by this.
using HpFull = int(WINAPI *)();
static HpFull original_hp_full{};
static int WINAPI hp_full_hook() { return kept() ? 1 : original_hp_full(); }

// At full HP the item that also cures is still usable with an ailment, so the mark is
// cleared here as well.
using QuickItem = void(WINAPI *)(void *);
static QuickItem original_quick_item{};
static void WINAPI quick_item_hook(void *items) {
  const auto at = reinterpret_cast<uintptr_t>(items);
  int32_t cursor{}, slot{}, item{};
  if (kept() && read_at(at + 0x108, cursor) && read_at(at + 0xe0 + cursor * 4ll, slot) &&
      read_at(at + 0x150 + slot * 12ll, item) && neur::restores_hp(item))
    write_at(at + 0x158 + slot * 12ll, int32_t{});
  original_quick_item(items);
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
  else if (!(original_item_usable ? original_item_usable
                                  : game<ItemUsable>(build->item_usable))(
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
           (current_order().leased(now_ms()) || kept()) && !neur::flying(read_game_flags());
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
  keep_ready = ready &&
               std::ranges::all_of(neur::code::quick_items, [](const auto &function) {
                 return code_matches(build->*function.site, function.bytes);
               }) &&
               hook(exe_base + build->item_usable, reinterpret_cast<void *>(&item_usable_hook),
                    reinterpret_cast<void **>(&original_item_usable)) &&
               hook(exe_base + build->hp_full, reinterpret_cast<void *>(&hp_full_hook),
                    reinterpret_cast<void **>(&original_hp_full)) &&
               hook(exe_base + build->quick_item, reinterpret_cast<void *>(&quick_item_hook),
                    reinterpret_cast<void **>(&original_quick_item));
  log_line("recovery items=" + std::to_string(ready.load()) +
           " kept from the human=" + std::to_string(keep_ready));
}

} // namespace items
