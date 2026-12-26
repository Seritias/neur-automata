#include "game_mode.hpp"
#include <cassert>
#include <cstring>

using namespace neur;

static ModeInputs playing() {
  ModeInputs in;
  in.flags.read = true;
  in.flags.scene_state = 1;
  in.flags.game_mode = 1;
  in.player_valid = in.player_alive = in.input_recent = true;
  return in;
}

static GameMode with(void (*change)(ModeInputs &)) {
  auto in = playing();
  change(in);
  return classify(in);
}

int main() {
  assert(classify(playing()) == GameMode::world);
  assert(pod_gun_allowed(playing().flags));

  assert(with([](ModeInputs &in) { in.player_valid = false; }) == GameMode::loading);
  assert(with([](ModeInputs &in) { in.flags.scene_state = 0; }) == GameMode::loading);
  assert(with([](ModeInputs &in) { in.flags.sta |= flags::sta_fast_travel; }) ==
         GameMode::loading);
  assert(with([](ModeInputs &in) { in.flags.continue_state = 3; }) == GameMode::dead);
  assert(with([](ModeInputs &in) { in.player_alive = false; }) == GameMode::dead);
  assert(with([](ModeInputs &in) { in.flags.sta |= flags::sta_pause; }) == GameMode::paused);
  assert(with([](ModeInputs &in) { in.flags.game_mode = 4; }) == GameMode::paused);
  assert(with([](ModeInputs &in) { in.input_recent = false; }) == GameMode::paused);
  assert(with([](ModeInputs &in) { in.flags.sta |= flags::sta_movie; }) == GameMode::cutscene);
  assert(with([](ModeInputs &in) { in.flags.sta |= flags::sta_event; }) == GameMode::cutscene);
  // A soft event with the player still in control is ordinary play.
  assert(with([](ModeInputs &in) { in.flags.sta |= flags::sta_soft_event; }) ==
         GameMode::world);
  assert(with([](ModeInputs &in) {
           in.flags.sta |= flags::sta_soft_event;
           in.flags.stop |= flags::stop_player_key;
         }) == GameMode::cutscene);
  assert(with([](ModeInputs &in) { in.flags.game |= flags::game_hacking; }) ==
         GameMode::hacking);
  assert(with([](ModeInputs &in) { in.flight = true; }) == GameMode::flight);
  assert(with([](ModeInputs &in) { in.controlling_machine = true; }) == GameMode::controlling);
  // 9S can hack another machine from the one under remote control.
  assert(with([](ModeInputs &in) {
           in.controlling_machine = true;
           in.flags.game |= flags::game_hacking;
         }) == GameMode::hacking);
  assert(with([](ModeInputs &in) { in.flags.sta |= 0x1000; }) == GameMode::flight);
  assert(with([](ModeInputs &in) { in.conversation = true; }) == GameMode::menu);
  // The player stands still on a text screen, and nobody paused.
  const auto text_screen = [](void (*change)(ModeInputs &)) {
    auto in = playing();
    in.text_screen = true;
    in.input_recent = false;
    change(in);
    return classify(in);
  };
  assert(text_screen([](ModeInputs &) {}) == GameMode::cutscene);
  assert(text_screen([](ModeInputs &in) { in.flags = {}; }) == GameMode::cutscene);
  // The Pods also talk during play, a real pause is one there too, and the dialogue window
  // is a conversation.
  assert(text_screen([](ModeInputs &in) { in.input_recent = true; }) == GameMode::world);
  assert(text_screen([](ModeInputs &in) { in.flags.sta |= flags::sta_pause; }) ==
         GameMode::paused);
  assert(text_screen([](ModeInputs &in) { in.conversation = true; }) == GameMode::menu);
  assert(text_screen([](ModeInputs &in) { in.flags.scene_state = 0; }) == GameMode::loading);
  // Ending E is one scene, with its questions and with the shooter, but a pause is a pause.
  const auto ending_e = [](void (*change)(ModeInputs &)) {
    auto in = playing();
    in.ending_e = true;
    change(in);
    return classify(in);
  };
  assert(ending_e([](ModeInputs &) {}) == GameMode::cutscene);
  assert(ending_e([](ModeInputs &in) { in.conversation = true; }) == GameMode::cutscene);
  assert(ending_e([](ModeInputs &in) { in.player_alive = false; }) == GameMode::cutscene);
  assert(ending_e([](ModeInputs &in) { in.input_recent = false; }) == GameMode::cutscene);
  assert(ending_e([](ModeInputs &in) { in.flags.sta |= flags::sta_pause; }) == GameMode::paused);
  // Precedence: a pause during a cutscene is a pause; loading beats everything.
  assert(with([](ModeInputs &in) {
           in.flags.sta |= flags::sta_pause | flags::sta_event;
         }) == GameMode::paused);
  assert(with([](ModeInputs &in) {
           in.flags.scene_state = 2;
           in.flags.sta |= flags::sta_pause;
         }) == GameMode::loading);
  // Unreadable flags keep the older evidence-based behaviour.
  assert(with([](ModeInputs &in) { in.flags = {}; }) == GameMode::world);

  auto locked = playing().flags;
  locked.stop |= flags::stop_player_key;
  assert(!pod_gun_allowed(locked));
  locked = playing().flags;
  locked.stop2 |= flags::stop2_hap_player_key;
  assert(!pod_gun_allowed(locked));
  locked = playing().flags;
  locked.game |= flags::game_stop_pod_gun;
  assert(!pod_gun_allowed(locked));
  assert(!pod_gun_allowed(GameFlags{}));

  // The per-frame gate agrees with classify() on every flag-driven mode.
  assert(injection_allowed(playing().flags));
  void (*blocked[])(ModeInputs &) = {
      [](ModeInputs &in) { in.flags.sta |= flags::sta_pause; },
      [](ModeInputs &in) { in.flags.sta |= flags::sta_event; },
      [](ModeInputs &in) { in.flags.sta |= flags::sta_movie; },
      [](ModeInputs &in) { in.flags.game |= flags::game_hacking; },
      [](ModeInputs &in) { in.flags.continue_state = 1; },
      [](ModeInputs &in) { in.flags.scene_state = 3; },
      [](ModeInputs &in) { in.flags.game_mode = 2; },
      [](ModeInputs &in) { in.flags.stop |= flags::stop_player_key; },
      [](ModeInputs &in) { in.flags.game |= flags::game_stop_pod_gun; },
      [](ModeInputs &in) { in.flags.sta |= flags::sta_shooting | flags::sta_shooting_lock; },
      [](ModeInputs &in) {
        in.flags.sta |= flags::sta_shooting;
        in.flags.game |= flags::game_stop_pod_gun;
      },
  };
  for (auto change : blocked) {
    auto in = playing();
    change(in);
    assert(!injection_allowed(in.flags));
  }
  // The flight unit's guns read the same fire bit as the Pod.
  auto flight = playing();
  flight.flags.sta |= flags::sta_shooting;
  assert(classify(flight) == GameMode::flight);
  assert(injection_allowed(flight.flags));
  // The lock alone, on foot, is not a flight lock.
  auto grounded = playing();
  grounded.flags.sta |= flags::sta_shooting_lock;
  assert(injection_allowed(grounded.flags));
  auto soft = playing();
  soft.flags.sta |= flags::sta_soft_event;
  assert(injection_allowed(soft.flags));
  assert(std::strcmp(mode_name(GameMode::hacking), "hacking") == 0);
  assert(std::strcmp(mode_name(GameMode::controlling), "controlling") == 0);
  // The game may note an input frame after another thread has read the clock.
  assert(input_age(1000, 900) == 100 && input_age(1000, 1003) == 0);
  assert(input_recent(1000, 751) && !input_recent(1000, 750));
  assert(input_recent(1000, 1000) && input_recent(1000, 1003));
}
