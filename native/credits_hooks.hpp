// The half of credits_shooter.hpp that reads the running game, beside the ship itself, which
// is in hack_board_hooks.hpp. dinput8.cpp includes it once, after choice_hooks.hpp.
#include "credits_shooter.hpp"

static std::optional<neur::credits::Phase> credits_phase() {
  return build ? neur::credits::read_phase(
                     exe_base + build->running_phase,
                     [](uintptr_t address, auto &value) { return read_at(address, value); })
               : std::nullopt;
}

// The offer to connect to the network, in the game's own box. It shares the lease and the
// count of menus with the dialogue choice, and dialogue_mutex with them.
static neur::credits::Offer connect_offer; // under dialogue_mutex
static std::atomic<bool> box_hook_installed{};
using BoxChoice = void(WINAPI *)(void *);
static BoxChoice original_box_choice{};
static bool run_connect_offer(uintptr_t box) {
  int32_t number{};
  const auto phase = credits_phase();
  if (!phase || box != exe_base + build->box ||
      !read_at(exe_base + build->box_number, number) ||
      !neur::credits::offers_to_connect(*phase, number))
    return false;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  const auto now = now_ms();
  const std::string before = connect_offer.open(now) ? connect_offer.hold() : "";
  const bool hers = connect_offer.run(
      box, [](uintptr_t address, auto &value) { return read_at(address, value); },
      [](uintptr_t address, const auto &value) { return write_at(address, value); },
      [] { return choice_menu.reserve(); }, [](uintptr_t text) { return wide_text(text); },
      enable_pod_control && box_hook_installed.load(),
      (GetAsyncKeyState(VK_F8) & 0x8000) != 0, choice_lease, now);
  const auto open = connect_offer.open(now);
  if (const std::string after = open ? connect_offer.hold() : ""; after != before)
    log_line("offer to connect " +
             (after.empty() ? "closed" : std::to_string(open->menu) + " " + after));
  if (hers) { // the game takes no other input while the box is open
    constexpr uint32_t box_open = 0x2000000;
    uint32_t flags{};
    if (read_at(exe_base + build->flags_sta + 4, flags))
      write_at(exe_base + build->flags_sta + 4, flags | box_open);
  }
  return hers;
}
static void WINAPI box_choice_hook(void *box) {
  bool hers = false;
  try {
    hers = run_connect_offer(reinterpret_cast<uintptr_t>(box));
  } catch (...) {
    note_hook_error("offer to connect");
  }
  if (hers)
    return;
  original_box_choice(box);
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  connect_offer.ran(reinterpret_cast<uintptr_t>(box),
                    [](uintptr_t address, auto &value) { return read_at(address, value); });
}
// That offer as the snapshot's choice, or null.
static json connect_offer_json() {
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  const auto open = connect_offer.open(now_ms());
  if (!open)
    return nullptr;
  return {{"menu", open->menu},
          {"kind", "ending-e"},
          {"about", "connect"},
          {"question", open->question},
          {"options", open->options},
          {"cursor", optional_json(open->cursor)},
          {"confirm_delay", nullptr},
          {"hold", connect_offer.hold()}};
}
