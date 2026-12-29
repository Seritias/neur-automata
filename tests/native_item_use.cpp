#include "item_use.hpp"

#include <cassert>
#include <initializer_list>

using namespace neur;

static ItemFacts hurt() {
  ItemFacts f;
  f.flags.read = true;
  f.flags.scene_state = 1;
  f.local = 1;
  f.hp = f.shown_hp = 800;
  f.max_hp = 1000;
  return f;
}
template <class Change> static std::string_view refused(Change change, int item = 0) {
  auto f = hurt();
  change(f);
  const auto *why = item_refusal(f, item);
  return why ? why : "";
}

static void only_the_four_recovery_items_are_used() {
  assert(recovery_item("small") == 0 && recovery_item("full") == 3);
  assert(recovery_item("") == -1 && recovery_item("Small") == -1);
  for (const int item : {0, 1, 2, 3})
    assert(!item_refusal(hurt(), item));
  for (const int item : {-1, 4, 0x5a})
    assert(refused([](auto &) {}, item) == "unknown_item");
}

static void only_items_that_restore_hp_can_be_kept_from_the_human() {
  for (const int item : {0, 1, 2, 3, 0x5a}) // 0x5a: Cure All + Heal All
    assert(restores_hp(item));
  for (const int item : {-1, 4, 0x32, 0x3c, 0x46, 0x4b, 0x50, 0x64, 0x78, 0x12c, 0x190})
    assert(!restores_hp(item));
}

static void an_item_that_would_be_wasted_is_kept() {
  assert(refused([](auto &f) { f.hp = f.max_hp; }) == "full_hp");
  assert(refused([](auto &f) { f.hp = 0; }) == "dead");
  assert(refused([](auto &f) { f.shown_hp = 0; }) == "dead");
}

static void nothing_is_used_on_an_android_about_to_explode() {
  for (const uint32_t id : {action::self_destruct, action::self_destruct_2})
    assert(refused([id](auto &f) { f.action = id; }) == "not_in_play");
}

static void nothing_is_used_outside_of_play() {
  for (const uint32_t sta : {0x40000u, 0x20u, 0x1u, 0x2u, 0x100000u, flags::sta_event,
                             flags::sta_soft_event, flags::sta_pause,
                             flags::sta_hacking_transition, flags::sta_shooting})
    assert(refused([sta](auto &f) { f.flags.sta = sta; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.read = false; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.scene_state = 2; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.game_mode = 3; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.stop = flags::stop_player_key; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.stop2 = flags::stop2_hap_player_key; }) == "not_in_play");
  assert(refused([](auto &f) { f.flags.game = flags::game_hacking; }) == "not_in_play");
  assert(refused([](auto &f) { f.sta2 = 0x2; }) == "not_in_play");
  assert(refused([](auto &f) { f.conversation = true; }) == "not_in_play");
  assert(refused([](auto &f) { f.controlling = true; }) == "not_in_play");
  assert(refused([](auto &f) { f.local = 0; }) == "not_in_play");
}

// With a gamepad this flag stays set long after the choice.
static void the_mouse_pointer_of_a_choice_keeps_no_item_back() {
  assert(refused([](auto &f) { f.sta2 = 0x2000000; }).empty());
}

static void a_request_is_let_through_once() {
  OnceGate gate;
  assert(!gate.take(1, 0)); // no request
  assert(gate.take(1, 1) && !gate.take(1, 1) && !gate.take(1, 0) && !gate.take(1, 1));
  assert(gate.take(1, 3) && !gate.take(1, 2));
  // The bridge reconnects: its numbers may start again, and a late frame of the
  // connection before does not count any more.
  assert(!gate.take(2, 0));
  assert(!gate.take(1, 4));
  assert(gate.take(2, 1) && !gate.take(2, 1));
}

int main() {
  only_the_four_recovery_items_are_used();
  only_items_that_restore_hp_can_be_kept_from_the_human();
  an_item_that_would_be_wasted_is_kept();
  nothing_is_used_on_an_android_about_to_explode();
  nothing_is_used_outside_of_play();
  the_mouse_pointer_of_a_choice_keeps_no_item_back();
  a_request_is_let_through_once();
}
