// What Neuro's orders do: the player's buttons, which work the Pod, and the partner's combat
// style. dinput8.cpp includes it once, after aim_hooks.hpp.

namespace items {
static void frame(uintptr_t player); // item_hooks.hpp
}
// The probe (probe_hooks.hpp). Each of these does nothing unless the adapter
// was installed with `install --probe`.
namespace probe_live {
static void human_input(uintptr_t controller);
static void frame(uintptr_t controller);
} // namespace probe_live
namespace hack_board {
static void hold_button(uintptr_t controller); // hack_board_hooks.hpp
}
// Under program_state_mutex; see android_hooks.hpp.
namespace android {
static void self_destruct_frame(uintptr_t player, const neur::Order &command, bool owned);
} // namespace android
static uintptr_t process_buttons_unguarded(void *controller, uintptr_t &result_out,
                                           bool &called) {
  const auto base = reinterpret_cast<uintptr_t>(controller);
  const auto owner = base - 0xCA0;
  // The program press buffer, before a press of the human's can fill it.
  uint32_t buffer_before{};
  if (owner == local_behavior.load(std::memory_order_acquire) && owner != 0)
    read_at(base + 0x780, buffer_before);
  const auto result = result_out = original_process_buttons(controller);
  called = true;
  probe_live::human_input(base);
  hack_board::hold_button(base);
  static neur::TendedPlayer tended;
  const auto tend = tended.step(owner, local_behavior.load(std::memory_order_acquire));
  if (tend != neur::TendedPlayer::Tend::no) {
    const bool local = tend == neur::TendedPlayer::Tend::play;
    const auto command = current_order();
    const auto sources = input_sources(owner);
    if (!sources.primary) {
      applied_ownership = false;
      applied_fire = false;
    }
    std::unique_lock<std::mutex> state_lock(program_state_mutex);
    bool on_foot{}; // hers, and not in a flight unit
    // The handle of the player that is tended, also while no snapshot sees them.
    static uint32_t player_handle{};
    if (local) {
      player_handle = local_handle.load();
      last_player_input.store(now_ms());
    }
    uint32_t held{}, pressed{};
    if (read_at(base + 0x738, held) && read_at(base + 0x73c, pressed)) {
      // The snapshot thread reads the active Pod too, a little later than the game.
      const auto pods = owned_pods(owner);
      const auto active = active_pod(owner, pods);
      if (active.at)
        selected_pod_word.store(selected_word(active), std::memory_order_release);
      const auto game_flags = read_game_flags();
      const auto kind = program_kind(game_flags);
      // In flight the flight unit's guns take the Pod's fire and program
      // input. They fire where the human steers: no target, no light.
      const auto flight = kind == ProgramKind::flight_burst
                              ? std::optional(flight_state(owner)) : std::nullopt;
      // While this holds, the Pod's buttons and light are Neuro's alone.
      const bool owned = local && enable_pod_control && sources.primary &&
                         neur::injection_allowed(game_flags) && !conversation_open() &&
                         command.leased(now_ms()) && active.at &&
                         (!flight || neur::flight::has_guns(*flight));
      on_foot = owned && !flight;
      android::self_destruct_frame(owner, command, on_foot);
      static bool previously_held{}, previously_firing{};
      std::array<float, 4> target_point{};
      const auto target = flight ? 0 : command.target;
      const bool target_ok =
          !target || (aim_hook_installed &&
                      target_position(target, owner, target_point));
      auto &attempt = program_attempt;
      auto &moving = switch_attempt;
      const auto press_in_flight = [&] {
        return attempt.status == ProgramStatus::sent ||
               attempt.status == ProgramStatus::charging;
      };
      const uintptr_t pressed_for = press_in_flight() ? attempt.player : 0;
      // What is under way ends when the human plays another android. Requests that know
      // their android end by themselves below.
      static uintptr_t steered{};
      static neur::KeptSetChange kept_change;
      if (steered != owner) {
        kept_change = {};
        if (pressed_for == steered || scan_hold.nonce)
          left_behind = steered;
        if (moving.status == ProgramStatus::queued)
          end_switch(ProgramStatus::rejected, "ownership_lost");
        steered = owner;
      }
      if (attempt.epoch != command.epoch) {
        attempt = {};
        attempt.epoch = command.epoch;
        publish_program_feedback();
        moving = {};
        moving.epoch = command.epoch;
        publish_switch_feedback();
        taunt_attempt = {};
        taunt_attempt.epoch = command.epoch;
        publish_taunt_feedback();
      }
      const bool program_owned = owned && program_lease(command, owner);
      const auto level_of = [&](const neur::PodSlot &pod, uint32_t offset) {
        int32_t level{};
        return pod.at && read_at(pod.at + offset, level) ? level : 0;
      };
      uint32_t latch{}, requested{}, action{};
      read_at(owner + 0x15ea0, latch);
      read_at(owner + 0x10824, requested);
      read_at(owner + 0x670, action);
      kit_press.frame(kit_game, owner);
      uint32_t step_of_action{};
      if (read_at(owner + 0x674, step_of_action) && wire_throw.step(action, step_of_action)) {
        publish_program_feedback();
        log_line(std::string("wire ") + neur::program::wire_result(wire_throw.result));
      }
      // Only the Laser is bound to its target. The bridge raises the revision when it
      // picks another one, so a control without it means that the target has gone. A
      // charge that builds follows her target, and keeps the last point when there is
      // none, and so does a program that can do without a target.
      const auto target_held = [&] {
        if (attempt.aiming == neur::Aiming::by_itself)
          return true;
        const bool needed = attempt.aiming == neur::Aiming::needs_target;
        std::array<float, 4> point{};
        if (attempt.charge || !needed) {
          if (target_ok && target) {
            attempt.target = target;
            attempt.point = target_point;
            if (auto &aim = program_aims[attempt.pod.index]; aim && aim->nonce == attempt.nonce) {
              aim->target = target;
              aim->point = target_point;
            }
          }
          if (press_in_flight() || !needed)
            return true;
        }
        if (command.target != attempt.target ||
            !target_position(attempt.target, owner, point))
          return false;
        attempt.point = point;
        return true;
      };
      const auto same_program = [&] {
        const auto now_on = attempt.kind == kind ? program_action(kind, attempt.pod)
                                                 : std::nullopt;
        const auto pod = pod_in(pods, attempt.pod.index);
        return pod.at == attempt.pod.at && pod.handle == attempt.pod.handle &&
               attempt.player == owner && attempt.player_handle == player_handle &&
               now_on && (attempt.kit || now_on->id == attempt.program_id);
      };
      if (attempt.status == ProgramStatus::queued) {
        // Another program on the Pod, or the flight unit in its place, must not
        // go off instead of the one she named.
        if (!program_owned)
          reject_program("ownership_lost");
        else if (!same_program())
          reject_program("program_changed");
        else if (command.program_nonce != attempt.nonce || command.revision != attempt.revision)
          reject_program("order_changed");
        else if (!target_held())
          reject_program("target_lost");
        else if (!program_ready(kind, owner, attempt.pod))
          reject_program("not_ready");
      }
      bool holding = false; // the button stays down this frame
      if (press_in_flight()) {
        using Step = neur::PodPress::Step;
        auto &press = attempt.press;
        int others = 0;
        for (const auto &pod : pods)
          others += pod.index != attempt.pod.index && cooled_down(owner, pod.index);
        uint32_t refused{};
        read_at(owner + 0x163e4, refused);
        const bool same = same_program();
        const auto step = press.step({.now = now_ms(),
                                      .same_program = same,
                                      .launched = same && program_started(attempt, owner),
                                      .owned = program_owned,
                                      .wanted = command.program_nonce == attempt.nonce,
                                      .target_ok = target_held(),
                                      .latched = latch != 0,
                                      .dropped = attempt.kit && !kit_press.open(),
                                      .refused = refused != 0,
                                      .level = level_of(attempt.pod, 0x3b70),
                                      .others_ready = others,
                                      .frames = frame_time()});
        const auto reject = [&](const char *reason) {
          log_line("program nonce=" + std::to_string(attempt.nonce) + " over: " +
                   (latch ? "latched" : "not latched") + ", " + std::to_string(std::lround(press.ticks)) +
                   " ticks since the release, action " + hex(action));
          reject_program(reason);
        };
        switch (step) {
        case Step::hold: holding = !press.burst; break;
        case Step::lift: break;
        case Step::wait:
          if (attempt.status == ProgramStatus::charging) {
            attempt.status = ProgramStatus::sent;
            publish_program_feedback();
            log_line("program nonce=" + std::to_string(attempt.nonce) + " let go of at charge " +
                     std::to_string(press.reached) + " of " + std::to_string(attempt.charge));
          }
          if (!write_at(owner + 0x15eac, uint32_t{1}))
            reject("no_activation");
          break;
        case Step::launched:
          attempt.status = ProgramStatus::activated;
          attempt.reason.clear();
          if (!press.burst)
            program_launches.launched(attempt.program_id, now_ms());
          if (attempt.program_id == neur::wire)
            wire_throw.launch();
          publish_program_feedback();
          log_line("program " + std::to_string(attempt.program_id) + " nonce=" +
                   std::to_string(attempt.nonce) + " activated after a wait of " +
                   std::to_string(std::lround(press.ticks)) + " ticks");
          break;
        case Step::program_changed: reject("program_changed"); break;
        case Step::ownership_lost: reject("ownership_lost"); break;
        case Step::order_changed: reject("order_changed"); break;
        case Step::target_lost: reject("target_lost"); break;
        case Step::no_activation:
          reject(press.ticks > neur::PodPress::wait_ticks ? "android_busy" : "no_activation");
          break;
        }
      }
      // The game must not launch a press of hers that is over, nor keep it buffered. The
      // Pod names the program for three more frames, so the next request waits for them.
      static uint64_t next_program_at{};
      if (pressed_for && !press_in_flight()) {
        write_at(base + 0x780, uint32_t{});
        if (attempt.status != ProgramStatus::activated) {
          if (latch && pressed_for == owner)
            kit_game.clear_latch(owner);
          next_program_at = now_ms() + 100;
        }
      }
      // An aim ends with its program: when no Pod runs it any more.
      for (auto &aim : program_aims) {
        if (!aim)
          continue;
        const bool pending = attempt.pending() && attempt.nonce == aim->nonce;
        const bool runs = runs_program(aim->pod, aim->program_id) ||
                          (aim->charged && std::any_of(pods.begin(), pods.end(), [&](auto &pod) {
                             return runs_program(pod, aim->program_id);
                           }));
        if (!program_owned || aim->epoch != command.epoch || aim->player != owner ||
            (!pending && !runs))
          aim.reset();
      }
      if (program_owned && now_ms() >= next_program_at &&
          neur::program::fresh_nonce(command.program_nonce, attempt.nonce)) {
        const bool burst = command.program_pod == neur::PodType::none;
        attempt = {};
        attempt.epoch = command.epoch;
        attempt.nonce = command.program_nonce;
        attempt.revision = command.revision;
        attempt.player = owner;
        attempt.player_handle = player_handle;
        attempt.pod = burst ? active : pod_of(pods, command.program_pod);
        attempt.kind = burst ? ProgramKind::flight_burst : ProgramKind::pod_program;
        attempt.program_id = command.program_id;
        attempt.target = target;
        attempt.charge =
            burst || command.program_id == neur::scanner ? 0 : command.program_charge;
        attempt.wait.start(now_ms());
        attempt.status = ProgramStatus::queued;
        const auto action = program_action(kind, attempt.pod);
        attempt.kit = command.program_kit && !burst && kit_ready &&
                      neur::program_info(attempt.program_id) && action &&
                      action->id != attempt.program_id;
        attempt.aiming = neur::aiming(attempt.program_id);
        if (attempt.aiming == neur::Aiming::at_target) {
          if (!program_aim_installed)
            attempt.aiming = neur::Aiming::by_itself;
          if (!target_ok)
            attempt.target = 0;
          attempt.point = target_point;
        }
        if (!same_program())
          reject_program("program_changed");
        else if (attempt.aiming == neur::Aiming::needs_target &&
                 (!laser_hooks_installed || !attempt.target || !target_held()))
          reject_program("invalid_target");
        else if (!program_ready(kind, owner, attempt.pod))
          reject_program("not_ready");
        else
          publish_program_feedback();
      }
      // One switch at a time: a request that has begun is finished first, and one
      // that has not waits for a program on its way.
      neur::ButtonWords hers{};
      const auto press_switch = [&](neur::PodSwitch &mover, uint32_t slot) {
        const auto step = mover.step(now_ms(), slot, active.index, requested,
                                     neur::switch_open(switch_facts(owner, pods, active,
                                                                    game_flags)));
        if (step == neur::PodSwitch::Step::press_next ||
            step == neur::PodSwitch::Step::press_previous) {
          const auto bit = step == neur::PodSwitch::Step::press_next ? neur::button::next_pod
                                                                     : neur::button::previous_pod;
          hers.held |= bit;
          hers.pressed |= bit;
        }
        return step;
      };
      const bool can_switch = program_owned && !flight;
      if (can_switch && neur::program::fresh_nonce(command.switch_nonce, moving.high_water)) {
        moving = {};
        moving.epoch = command.epoch;
        moving.high_water = command.switch_nonce;
        moving.pod = command.switch_pod;
        moving.status = ProgramStatus::queued;
        publish_switch_feedback();
      }
      if (moving.status == ProgramStatus::queued) {
        const auto wanted = pod_of(pods, moving.pod);
        if (!can_switch)
          end_switch(ProgramStatus::rejected, "ownership_lost");
        else if (command.switch_nonce != moving.high_water)
          end_switch(ProgramStatus::rejected, "order_changed");
        else if (!wanted.at)
          end_switch(ProgramStatus::rejected, "pod_not_owned");
        else if (moving.mover.begun() || !attempt.pending()) {
          const auto step = press_switch(moving.mover, wanted.index);
          if (step == neur::PodSwitch::Step::done)
            end_switch(ProgramStatus::activated);
          else if (step == neur::PodSwitch::Step::failed)
            end_switch(ProgramStatus::rejected, "switch_failed");
        }
      }
      const bool switching = moving.status == ProgramStatus::queued && moving.mover.begun();
      if (attempt.status == ProgramStatus::queued && !flight && !switching &&
          attempt.pod.index != active.index) {
        if (press_switch(attempt.mover, attempt.pod.index) == neur::PodSwitch::Step::failed)
          reject_program("switch_failed");
        attempt.wait.extend(now_ms());
      } else if (switching || action == neur::launch_gesture) {
        attempt.wait.extend(now_ms());
      }
      // The human's Interact press (bit 8, buffered at +0x77c) wins over a program:
      // when the game takes a program press, it clears all buffered presses. Held
      // fire clears none, and the game itself keeps the gun still near people.
      // With the swapped layout Interact shares the light-attack button, which
      // cannot be told apart, so no yield there.
      static uint64_t interact_until{};
      uint32_t layout_swap{}, interact_buffer{};
      if (read_at(base + 0x72c, layout_swap) && !layout_swap &&
          (((held | pressed) & 0x8) ||
           (read_at(base + 0x77c, interact_buffer) && interact_buffer > 0)))
        interact_until = now_ms() + 500;
      const bool interacting = now_ms() < interact_until;
      // A queued burst waits out the human's strike or evade.
      uint32_t evade_buffer{};
      const bool human_moving = flight && (!read_at(base + 0x78c, evade_buffer) ||
                                           !neur::flight::takes_burst(flight->action, evade_buffer));
      // No charge begins in an action that cannot launch it, and the press buffer does
      // other things in some: in 0x41 it reels in the line.
      const bool may_press = program_owned && attempt.status == ProgramStatus::queued &&
                             !switching && (flight || (attempt.pod.index == active.index &&
                                                       neur::launch_action(action) &&
                                                       action != neur::launch_gesture));
      // A scan would hold up a weapon change of the human's that waits, for up to 20 s.
      const bool before_scan = attempt.program_id == neur::scanner &&
                               (kept_change.until || (pressed & neur::button::weapon_set));
      const bool pressable = may_press && !interacting && !before_scan && (flight || !latch) &&
                             program_ready(kind, owner, attempt.pod);
      const bool program_edge = pressable && !human_moving;
      const bool strike_waits = flight && (pressable || press_in_flight()) &&
                                neur::flight::burst_before_strike(flight->action);
      if (!program_edge && attempt.status == ProgramStatus::queued &&
          attempt.wait.over(now_ms())) {
        log_line("program nonce=" + std::to_string(attempt.nonce) + " not pressed in action " +
                 hex(action));
        reject_program(neur::launch_action(action) ? "no_activation" : "android_busy");
      }
      const bool gun_wanted = owned && command.fire && target_ok &&
                              (!command.intercept || any_shot_in_reach());
      const bool scanning = scan_hold.step(
          now_ms(),
          {program_owned && !flight && active.index == attempt.pod.index &&
               active.at == attempt.pod.at,
           attempt.nonce == scan_hold.nonce && attempt.status != ProgramStatus::rejected &&
               moving.status != ProgramStatus::queued && (!attempt.kit || kit_press.open()) &&
               !(pressed & neur::button::weapon_set), // the game takes none during a scan
           // A taunt silences the gun for a moment, and it is the same gun after it.
           gun_wanted || (command.taunt_nonce && scan_hold.gun)});
      const bool starts_scan = program_edge && !flight && attempt.program_id == neur::scanner;
      // A fire press during a scan would cancel it.
      const bool firing = gun_wanted && !scanning && !starts_scan;
      // The game waits until the steel frame or Emil's truck is shot, and a human who steers
      // the Pod can do nothing but shoot. They can do both whenever Neuro does not fire.
      const bool human_fires =
          !gun_wanted && !scanning && !flight &&
          (action == neur::steering_the_pod || shot_object_in_reach(owner));
      static neur::GunCadence cadence;
      const bool trigger = cadence.step(firing, flight ? 0 : level_of(active, 0x1b44),
                                        active.index, frame_time());
      const bool defer_primary = neur::program::defer_new_primary(
          trigger, previously_held, program_owned && (program_edge || press_in_flight()));
      const bool held_fire = trigger && !defer_primary;
      applied_ownership = owned;
      applied_fire = firing;
      // The player update keeps a nonzero light state each frame and still
      // forces it off under its own conditions (+174b0, mirrored to the Pod).
      static neur::LightLock light_lock;
      static uintptr_t light_owner{};
      if (light_owner != owner)
        light_lock = {};
      light_owner = owner;
      const bool light_owned = owned && !flight;
      auto &taunt = taunt_attempt;
      if (light_owned && neur::program::fresh_nonce(command.taunt_nonce, taunt.high_water)) {
        taunt = {};
        taunt.epoch = command.epoch;
        taunt.high_water = command.taunt_nonce;
        taunt.player = owner;
        taunt.status = ProgramStatus::queued;
        publish_taunt_feedback();
      }
      uint32_t light{};
      const bool light_read = read_at(owner + 0x174b0, light);
      std::optional<bool> flash;
      if (taunt.status == ProgramStatus::queued) {
        using Step = neur::TauntFlashes::Step;
        if (!light_owned || !light_read || taunt.player != owner)
          end_taunt(ProgramStatus::rejected, "ownership_lost");
        else if (command.taunt_nonce != taunt.high_water)
          end_taunt(ProgramStatus::rejected, "order_changed");
        else {
          const auto step = taunt.flashes.step(now_ms(), held_fire, light_usable(owner, active),
                                               light != 0, frame_time());
          if (step == Step::done)
            end_taunt(ProgramStatus::activated);
          else if (step == Step::blocked)
            end_taunt(ProgramStatus::rejected, "light_blocked");
          else if (step != Step::wait)
            flash = step == Step::light;
        }
      }
      // While a script lets the human steer and shoot the Pod, it points where they aim.
      taunt_target.store(taunt.status == ProgramStatus::queued && !human_fires
                             ? command.taunt_target : 0);
      if (taunt.status != ProgramStatus::queued && light_owned && taunt.player == owner &&
          taunt.flashes.rest(frame_time()))
        flash = false;
      if (light_read)
        if (const auto wanted = light_lock.step(light_owned, command.light, light, flash))
          write_at(owner + 0x174b0, *wanted);
      // A scan is that one press until its end.
      if (!attempt.kit || !(press_in_flight() || scanning))
        kit_press.give_up(kit_game, owner);
      // While a program of Neuro's holds the latch, and in the frame of her Pod switch or
      // program press, the game passes over the human's change of the weapon set.
      const auto facts = switch_facts(owner, pods, active, game_flags);
      const bool presses = program_edge || hers.pressed;
      uint32_t weapon_set{};
      read_at(owner + 0x107d8, weapon_set);
      if (kept_change.step(now_ms(), owned && !flight, pressed & neur::button::weapon_set,
                           presses || neur::program_blocks(facts),
                           !presses && neur::switch_open(facts), weapon_set))
        hers.pressed |= neur::button::weapon_set;
      if (owned) {
        // Held fire alone drives continuous fire, so only the human fills the
        // +0x788 fire press buffer. When the game takes a press from it, it
        // wipes every buffered press, hers and the human's.
        uint32_t fire_buffer{};
        bool input_ok = read_at(base + 0x788, fire_buffer) &&
                        (!fire_buffer || write_at(base + 0x788, uint32_t{}));
        // The program press buffer: filled by her press, and empty unless one
        // of hers is in flight.
        uint32_t buffer{}, wanted{};
        input_ok = read_at(base + 0x780, buffer) && input_ok;
        if (program_edge)
          input_ok = read_at(base + 0x790, wanted) && wanted > 0 && input_ok;
        else
          wanted = neur::leased_program_buffer(press_in_flight(), buffer_before, buffer);
        if (buffer != wanted)
          input_ok = input_ok && write_at(base + 0x780, wanted);
        // The light and the heavy strike, each at another place with the swapped layout.
        if (strike_waits)
          for (const uint32_t strike : {layout_swap ? 0x77c : 0x770, layout_swap ? 0x778 : 0x774})
            write_at(base + strike, uint32_t{});
        if (program_edge)
          attempt.launches = last_program_launch().count;
        if (program_edge && attempt.kit)
          kit_press.begin(owner, static_cast<uint32_t>(attempt.pod.type), attempt.program_id);
        if (program_edge || holding || scanning)
          hers.held |= neur::button::program;
        if (program_edge)
          hers.pressed |= neur::button::program;
        const auto words =
            neur::leased_buttons({held, pressed}, held_fire, previously_held, hers, human_fires);
        input_ok = write_at(base + 0x738, words.held) && input_ok;
        input_ok = write_at(base + 0x73c, words.pressed) && input_ok;
        // For 0.2 s after fire goes down, the game makes a Pod throw (action 0x25, up to
        // 2 s) of the human's jump and attack (51dec0, 472f90). With the latch of that press
        // already set, the trigger of Neuro's gun opens no such window.
        if (held_fire)
          write_at(owner + 0x165f4, uint32_t{1});
        if (program_edge && input_ok) {
          attempt.status = attempt.charge ? ProgramStatus::charging : ProgramStatus::sent;
          attempt.press = {.charge = attempt.charge, .burst = flight.has_value(),
                           .pressed_at = now_ms()};
          if (starts_scan)
            scan_hold.start(attempt.nonce, now_ms(), gun_wanted);
          if (attempt.aiming != neur::Aiming::by_itself)
            program_aims[attempt.pod.index] =
                ProgramAim{attempt.epoch, attempt.nonce, owner, attempt.pod, attempt.target,
                           attempt.program_id, attempt.charge > 0, attempt.point};
          publish_program_feedback();
          log_line("program nonce=" + std::to_string(attempt.nonce) +
                   " edge_sent buffer780=" + std::to_string(wanted));
        } else if (!input_ok && (program_edge || press_in_flight())) {
          // Take back any partial program press before returning to game code.
          write_at(base + 0x780, uint32_t{});
          write_at(base + 0x738, words.held & ~neur::button::program);
          write_at(base + 0x73c, words.pressed & ~neur::button::program);
          reject_program("input_unavailable");
          if (latch && !flight)
            kit_game.clear_latch(owner);
          kit_press.give_up(kit_game, owner);
        }
        // A latched program slows the game down for as long as this timer runs, about 3 s.
        // That is part of a charge, and nothing the human should have while one waits.
        if (press_in_flight() && !flight && attempt.status != ProgramStatus::charging)
          write_at(owner + 0x15eb4, 0.0f);
        if (held_fire)
          ++injected_frames;
      }
      if (scan_nonce.exchange(scan_hold.nonce) && !scan_hold.nonce)
        log_line("scan ended");
      program_charges.store(attempt.status == ProgramStatus::charging);
      pressed_on.store(attempt.player);
      pressed_nonce.store(press_in_flight() && !attempt.press.burst ? attempt.nonce : 0);
      scan_latched.store(scan_hold.nonce || (scan_latched.load() && latch));
      if (firing != previously_firing)
        log_line(std::string("Neuro Pod fire=") + (firing ? "on" : "off") +
                 " handle=" + hex(local_handle.load()));
      previously_firing = firing;
      previously_held = held_fire;
      if (firing)
        neuro_fire_until.store(now_ms() + 500);
    }
    state_lock.unlock(); // the game may wait for a thread that wants it, or call a hook
    kit_game.stop_charge(owner);
    if (on_foot)
      watch_person(owner);
    if (local) {
      items::frame(owner);
      cast_visibility_rays(owner);
    }
  }
  probe_live::frame(base);
  return result;
}
static uintptr_t WINAPI process_buttons_hook(void *controller) {
  uintptr_t result{};
  bool called = false;
  try {
    return process_buttons_unguarded(controller, result, called);
  } catch (...) {
    note_hook_error("ProcessButtons");
    applied_ownership = false;
    applied_fire = false;
    try {
      clear_control();
    } catch (...) {
    }
  }
  return called ? result : original_process_buttons(controller);
}
// The partner's AI reads its combat style through this getter. So do the settings
// menu and the AI of the player's other allies, which are told apart by the caller.
using PartnerStanceGetter = int32_t(WINAPI *)();
static PartnerStanceGetter original_partner_stance{};
static std::mutex stance_mutex;
static neur::StanceOrder stance_order;
static void lease_stance(const json &j, uint64_t lease) {
  neur::StanceOrder order;
  if (enable_pod_control && j.contains("partner_stance") && j["partner_stance"].is_string())
    order = {neur::partner_stance_named(j["partner_stance"].get<std::string>()),
             now_ms() + lease};
  {
    std::lock_guard<std::mutex> lock(stance_mutex);
    std::swap(order, stance_order);
  }
  if (stance_order.stance != order.stance) // only this thread writes it
    log_line(std::string("partner stance of Neuro's: ") +
             (stance_order.stance ? neur::partner_stance_name(*stance_order.stance) : "none"));
}
static int32_t WINAPI partner_stance_hook() {
  const auto caller = reinterpret_cast<uintptr_t>(__builtin_return_address(0));
  const auto setting = original_partner_stance();
  try {
    const bool from_partner = std::ranges::any_of(build->partner_stance_calls, [&](uint32_t call) {
      return caller == exe_base + call + neur::code::call_size;
    });
    std::lock_guard<std::mutex> lock(stance_mutex);
    return neur::partner_stance(stance_order, now_ms(), from_partner, setting);
  } catch (...) {
    note_hook_error("partner stance");
  }
  return setting;
}
