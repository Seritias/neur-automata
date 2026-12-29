#define WIN32_LEAN_AND_MEAN
#include <MinHook.h>
#include <xmmintrin.h>
#include "addresses.hpp"
#include "code_checks.hpp"
#include "combat_state.hpp"
#include "projectiles.hpp"
#include "enemy_intel.hpp"
#include "location.hpp"
#include "speakers.hpp"
#include "choices.hpp"
#include "game_ray.hpp"
#include "hacking.hpp"
#include "navigation.hpp"
#include "objective.hpp"
#include "moments.hpp"
#include "creature_selection.hpp"
#include "documents.hpp"
#include "endings.hpp"
#include "fishing.hpp"
#include "flight.hpp"
#include "frame_budget.hpp"
#include "game_mode.hpp"
#include "player_state.hpp"
#include "pod_state.hpp"
#include "program_aim.hpp"
#include "program_credit.hpp"
#include "program_kit.hpp"
#include "programs.hpp"
#include "protocol.hpp"
#include "quests.hpp"
#include "input_sources.hpp"
#include "observation_queue.hpp"
#include "partner_stance.hpp"
#include "picture.hpp"
#include "pod_beam.hpp"
#include "pod_control.hpp"
#include "pod_lease.hpp"
#include "program_state.hpp"
#include "scanner.hpp"
#include "shot_object.hpp"
#include "styled_text.hpp"
#include "target_point.hpp"
#include "taunt.hpp"
#include "text_markup.hpp"
#include "two_bodies.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <mutex>
#include <optional>
#include <span>
#include <nlohmann/json.hpp>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
#include <windows.h>
#include <winsock2.h>
#include <ws2tcpip.h>

using json = nlohmann::json;

// One translation unit in parts. Each part needs those before it and says at its top what
// it holds.
#include "shared_state.hpp"
#include "game_memory.hpp"
#include "program_hooks.hpp"
#include "aim_hooks.hpp"
#include "control_hooks.hpp"
#include "dialogue_hooks.hpp"
#include "choice_hooks.hpp"
#include "credits_hooks.hpp"
#include "scene_hooks.hpp"
#include "android_hooks.hpp"
#include "hacking_hooks.hpp"
static std::optional<neur::CameraAxes> camera_axes();
#include "hack_board_hooks.hpp"
#include "item_hooks.hpp"
#include "title_logo_hooks.hpp"
#include "probe_hooks.hpp"
#include "startup.hpp"
#include "samples.hpp"
static std::string encode(const json &value) {
  return value.dump(-1, ' ', false, json::error_handler_t::replace);
}
template <class T> static json optional_json(const std::optional<T> &value) {
  return value ? json(*value) : json(nullptr);
}
// A machine that 9S hacked, or null when it is not there.
static json hacked_machine(uint32_t handle) {
  for (const auto &e : entity_samples)
    if (handle && machine_name(e.handle) == machine_name(handle) && is_em_base(e.behavior)) {
      const int32_t hp = std::clamp(e.health, 0, 10000000);
      return {{"id", creature_id(e.handle)},
              {"name", creature_name(e)},
              {"level", optional_json(e.level)},
              {"hp", hp},
              {"max_hp", e.max_health > 0 && e.max_health >= hp && e.max_health <= 10000000
                             ? json(e.max_health) : json(nullptr)}};
    }
  return nullptr;
}
// The machine under 9S's remote control, or null. It is the one that takes the damage,
// and it stays under control for two seconds after it is destroyed. Also the machine the
// story lets the human walk as, which is no enemy and so not among the samples.
static json controlled_machine(uintptr_t player) {
  uint32_t handle{}, model{};
  if (const auto played = character_played(player)) {
    const auto behavior = behavior_for_handle(played);
    int32_t hp{};
    if (!behavior || !read_at(behavior + 0x5b8, model) || model != 0x11000 ||
        !read_at(behavior + 0x858, hp))
      return nullptr;
    return {{"id", "e-" + hex(played).substr(2)}, {"name", "Pascal"},
            {"hp", std::clamp(hp, 0, 10000000)}};
  }
  return controlling_machine(player) && read_at(player + 0x12a6c, handle)
             ? hacked_machine(handle) : json(nullptr);
}
// The player's Pods in the order A, B, C, or null when they cannot be read.
static json pods_json(uintptr_t player) {
  auto pods = neur::read_pods(
      player, local_handle.load(), exe_base + build->equipped_programs,
      [](uintptr_t address, auto &value) { return read_at(address, value); },
      pod_behind, pod_found);
  if (!pods)
    return nullptr;
  json rows = json::array();
  for (auto &pod : *pods) {
    pod.equipped = equipped_id(pod.slot.type); // the human's, also during a loan
    // An id without a name in programs.hpp is as unknown as an unread one.
    const auto *program = pod.equipped ? neur::program_info(*pod.equipped) : nullptr;
    json row{{"pod", neur::pod_name(pod.slot.type)},
             {"program", program                             ? json(program->name)
                         : pod.equipped && *pod.equipped == 0 ? json("")
                                                             : json(nullptr)},
             {"cooldown_left", optional_json(pod.cooldown_left)},
             {"ready", program_ready(ProgramKind::pod_program, player, pod.slot)}};
    if (pod.charge != 0) // said only while a program is charging, or unread
      row["charge"] = optional_json(pod.charge);
    rows.push_back(std::move(row));
  }
  return rows;
}
static json snapshot() {
  sample_player();
  const auto incoming = sample_threats();
  const bool raised_levels = scene_flag(neur::raised_levels_flag).value_or(false);
  sample_pod_beams();
  watch_move();
  credit_kills();
  json kill_rows = json::array();
  for (const auto &kill : kills) {
    kill_rows.push_back({{"id", "e-" + hex(kill.handle).substr(2)}, {"by", kill.by}});
    if (kill.program)
      kill_rows.back()["program"] = kill.program;
  }
  const auto room = build ? current_room() : std::nullopt;
  const auto seq = ++sequence;
  const auto player = player_valid ? player_sample.behavior : uintptr_t{};
  const auto sources = input_sources(player);
  const bool talking = conversation_open();
  const auto game_flags = read_game_flags();
  const auto mode = neur::classify(
      {game_flags, player_valid, player_valid && player_sample.health > 0, talking,
       neur::input_recent(now_ms(), last_player_input.load()),
       player_valid && piloting_flight_unit(player),
       player_valid && (controlling_machine(player) || character_played(player)),
       text_screen_open(), credits_phase().has_value()});
  const bool world = mode == neur::GameMode::world;
  const bool flight = mode == neur::GameMode::flight;
  const auto kind = program_kind(game_flags);
  // The game itself refuses Pod fire under a scripted control lock or gun ban.
  // STA_SHOOTING alone does not say that the player sits in a flight unit.
  const bool gun_ok = (world || (flight && neur::flight::has_guns(flight_state(player)))) &&
                      neur::injection_allowed(game_flags);
  gameplay_now.store(gun_ok);
  flying_now.store(flight);
  // During load, +85c briefly contains the already-boosted maximum before
  // returning to base HP. Adding the chip bonus then would count it twice.
  // Publish a maximum only after this scene has run in world.
  static uint32_t hp_ready_scene{};
  if (world) hp_ready_scene = scene_handle;
  const bool hp_ready = player_valid && hp_ready_scene == scene_handle;
  // Outside of play, or with the game's own input off, there is nothing to lease.
  if (!gun_ok || !sources.primary)
    clear_control();
  json enemies = json::array(), dialogue = json::array();
  std::vector<std::pair<float, uint32_t>> rays;
  json pickups = json::array(), quests = json::array(), choice = nullptr;
  json document = nullptr, ending = nullptr;
  json human_target = nullptr;
  std::string objective;
  uint64_t recovered{};
  if (player_valid) {
    struct Nearby {
      const EntitySample *actor;
      float distance;
    };
    std::vector<Nearby> nearby;
    std::array<uint32_t, 2> human_lock{};
    if (world)
      read_at(player_sample.behavior + 0x1ae0, human_lock);
    // A lock on a part is one on its body. The tank in the Amusement Park gets it that way.
    const auto locked = std::ranges::find(entity_samples, human_lock[0], &EntitySample::handle);
    if (locked != entity_samples.end() && locked->body_part)
      read_at(locked->behavior + neur::part_of, human_lock[0]);
    uint32_t human_handle{};
    for (const auto &e : entity_samples) {
      float distance{};
      if (!reported_creature(e, distance))
        continue;
      nearby.push_back({&e, distance});
      if (human_lock[1] == 1 && human_lock[0] &&
          (human_lock[0] == e.handle || human_lock[0] == other_body(e.handle)) &&
          behavior_for_handle(e.handle) == e.behavior)
        human_handle = e.handle;
    }
    if (const auto object = shot_object_handle.load();
        object && human_lock[1] == 1 && human_lock[0] == object &&
        shot_object_in_reach(player_sample.behavior))
      human_target = "e-" + hex(object).substr(2);
    // The bounded selector keeps what a rule can aim at before truncation.
    std::vector<neur::CreatureCandidate> candidates;
    candidates.reserve(nearby.size());
    for (const auto &row : nearby) {
      const auto &e = *row.actor;
      candidates.push_back({e.handle, row.distance, e.aggression});
    }
    const auto picture = neur::read_picture(
        exe_base, *build, [](uintptr_t address, auto &value) { return read_at(address, value); });
    const auto order_target = current_order().target;
    for (const auto index : neur::select_creatures(candidates, order_target,
                                                   128, human_handle)) {
      const auto &row = nearby[index];
      const auto &e = *row.actor;
      if (e.handle == human_handle)
        human_target = creature_id(e.handle);
      std::string name = creature_name(e);
      std::array<float, 4> aim_point{};
      // A machine whose side is unreadable might be an ally: never a target.
      const bool targetable = !e.side_unknown &&
                              target_position(e.handle, player_sample.behavior, aim_point);
      enemies.push_back(
          {{"id", creature_id(e.handle)},
           {"name", name},
           {"kind", wildlife(e) ? "wildlife" : "machine"},
           {"distance", row.distance},
           {"hp", e.health},
           {"max_hp", e.max_health >= e.health && e.max_health <= 10000000
                          ? json(e.max_health) : json(nullptr)},
           {"hostile", e.aggression == neur::Aggression::unknown ? json(nullptr)
                       : json(e.aggression == neur::Aggression::aggressive)},
           {"attacking_player", attacking(e) == neur::Attacking::unknown
                                    ? json(nullptr)
                                    : json(attacking(e) == neur::Attacking::yes)},
           {"visible", line_of_sight(e.handle)},
           {"targetable", targetable},
           {"boss", boss(e.handle)},
           {"level", e.level ? json(neur::shown_level(*e.level, e.model, raised_levels))
                             : json(nullptr)},
           {"shielded", e.shielded},
           {"ally", e.ally}});
      if (e.training)
        enemies.back()["training"] = true;
      uintptr_t entity{};
      if (read_at(e.behavior + 0x610, entity) &&
          neur::lockon_refused(exe_base, *build, entity, [](uintptr_t address, auto &value) {
            return read_at(address, value);
          }))
        enemies.back()["lockable"] = false;
      if (is_em_base(e.behavior) && neur::hits_dropped(picture, e.position))
        enemies.back()["in_picture"] = false;
      // Up to 128 rows: a row says something about the taunt only when there is
      // one, or when it could not be read.
      if (!e.taunt) {
        enemies.back()["taunt_left"] = nullptr;
      } else if (e.taunt->left > 0) {
        enemies.back()["taunt_left"] = optional_json(neur::tenths(e.taunt->left, 60));
        enemies.back()["taunt_multiplier"] = std::round(e.taunt->multiplier * 100.0) / 100;
      }
      if (e.carries_shield)
        enemies.back()["carries_shield"] = true;
      if (neur::HitRecord hit; is_em_base(e.behavior) && last_hit_on(e.behavior, hit))
        if (const auto *program = neuro_program(hit))
          enemies.back()["program_hit"] = program->name;
      if (targetable)
        rays.emplace_back(
            e.handle == order_target || boss(e.handle) ? -1.0f : row.distance, e.handle);
    }
  }
  if (game_ray.load()) {
    std::sort(rays.begin(), rays.end());
    std::vector<uint32_t> handles;
    for (const auto &[distance, handle] : rays)
      if (handles.size() < 24)
        handles.push_back(handle);
    publish_ray_candidates(std::move(handles));
  }
  {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    objective = game_objective.value_or(observed_objective);
    recovered = bodies_recovered;
    choice = choice_json();
    for (const auto &event : dialogue_events)
      if (now_ms() - event.created >= 200) {
        json line = {{"id", event.id}, {"speaker", event.speaker}, {"text", event.text}};
        if (event.menu) {
          line["choice"] = true;
          line["menu"] = event.menu;
        }
        if (event.more)
          line["more"] = true;
        dialogue.push_back(std::move(line));
      }
    while (!pickup_events.empty() && now_ms() - pickup_events.front().created > 10000)
      pickup_events.pop_front();
    for (const auto &event : pickup_events)
      pickups.push_back({{"id", event.id}, {"text", event.text}});
    while (!quest_events.empty() && now_ms() - quest_events.front().created > 10000)
      quest_events.pop_front();
    for (const auto &event : quest_events)
      quests.push_back({{"id", event.id}, {"text", event.text}, {"failed", event.failed}});
    if (document_event && now_ms() - document_event->created > 3000)
      document_event.reset();
    if (document_event)
      document = {{"id", document_event->id}, {"title", document_event->title},
                  {"text", document_event->text}};
    if (ending_event && now_ms() - ending_event->created > 5000)
      ending_event.reset();
    if (ending_event && !awaits_title(*ending_event))
      ending = {{"id", ending_event->id},
                {"letter", std::string(1, neur::endings::letter(ending_event->index))},
                {"title", ending_event->title}};
  }
  if (choice.is_null() && build)
    choice = hack_choice_json();
  if (choice.is_null() && build)
    choice = connect_offer_json();
  uint32_t phase{};
  if (build && read_at(exe_base + build->phase, phase) && phase &&
      phase != neur::endings::credits_phase)
    phase_before_credits = phase;
  watch_moments();
  json player_level = nullptr, recovery = nullptr, recovery_by_size = nullptr;
  json pods = nullptr, player_action = nullptr, difficulty = nullptr, self_destruct = nullptr;
  json berserk = nullptr;
  json fishing = nullptr, no_program = nullptr;
  // These offsets and globals are known only for a supported build.
  if (player_valid && build) {
    int32_t level{};
    if (read_at(player_sample.behavior + 0x14bc, level) && neur::level(level))
      player_level = level;
    // Slots 0-255 and 256-455 live in two arrays.
    std::vector<neur::ItemSlot> slots(456);
    if (read_bytes(exe_base + build->item_slots, slots.data(), 256 * sizeof(neur::ItemSlot)) &&
        read_bytes(exe_base + build->more_item_slots, slots.data() + 256, 200 * sizeof(neur::ItemSlot)))
      if (const auto items = neur::recovery_items(slots)) {
        const auto &[small, medium, large, full] = *items;
        recovery = small + medium + large + full;
        recovery_by_size = {
            {"small", small}, {"medium", medium}, {"large", large}, {"full", full}};
      }
    pods = pods_json(player);
    if (const auto *lock = flight ? nullptr : program_lock(player, game_flags))
      no_program = lock;
    uint32_t action{}, allowed{}, in_berserk{};
    int32_t level_of_difficulty{};
    if (read_at(player + 0x670, action))
      player_action = neur::player_action_name(action);
    if (read_at(player + 0x12ac4, in_berserk))
      berserk = in_berserk != 0;
    const auto lure = active_pod(player, owned_pods(player));
    if (const auto phase = fishing_line(player, lure).phase();
        phase != neur::fishing::Phase::none) {
      fishing = {{"phase", neur::fishing::name(phase)}, {"catch", nullptr}};
      uint32_t caught{}, model{};
      if ((phase == neur::fishing::Phase::hooked || phase == neur::fishing::Phase::landed) &&
          read_at(lure.at + 0x3ed8, caught) &&
          read_at(behavior_for_handle(caught) + 0x5b8, model))
        if (const auto *name = neur::fishing::catch_name(model))
          fishing["catch"] = name;
    }
    if (read_at(exe_base + build->difficulty, level_of_difficulty))
      if (const auto *name = neur::difficulty_name(level_of_difficulty))
        difficulty = name;
    if (read_at(exe_base + build->self_destruct_setting, allowed) && allowed <= 1)
      self_destruct = allowed == 1;
  }
  json partner = nullptr;
  if (const auto buddy = partner_handle()) {
    const auto behavior = behavior_for_handle(buddy);
    uint32_t model{};
    int32_t hp{}, max_hp{};
    if (behavior && behavior != player_sample.behavior && is_pl0000(behavior) &&
        read_at(behavior + 0x5b8, model) && read_at(behavior + 0x858, hp) &&
        read_at(behavior + 0x85c, max_hp) && hp >= 0 && hp <= 10000000) {
      // During a load the base can hold the bonus already, as for the player above.
      static uint32_t ready{};
      if (world)
        ready = buddy;
      if (ready != buddy)
        max_hp = 0;
      else if (max_hp > 0 && max_hp <= 10000000)
        max_hp += max_hp_bonus(behavior);
      const char *name = model == 0x10000 ? "2B" : model == 0x10200 ? "9S"
                       : model == 0x10100 ? "A2" : nullptr;
      if (name)
        partner = {{"name", name},
                   {"hp", hp},
                   {"max_hp", max_hp >= hp && max_hp > 0 && max_hp <= 10000000
                                  ? json(max_hp) : json(nullptr)}};
      int32_t stance{};
      if (name && stance_hook_installed &&
          read_at(exe_base + build->partner_stance_setting, stance))
        if (const auto *setting = neur::partner_stance_name(stance))
          partner["stance_setting"] = setting;
    }
  }
  std::string player_name;
  if (player_valid) {
    switch (player_sample.model) {
    case 0x10000:
      player_name = "2B";
      break;
    case 0x10200:
      player_name = "9S";
      break;
    case 0x10100:
      player_name = "A2";
      break;
    default:
      player_name = "Player";
    }
  }
  const auto order = current_order();
  ProgramFeedback feedback, switched, taunted;
  {
    std::lock_guard<std::mutex> lock(program_feedback_mutex);
    feedback = program_feedback;
    switched = switch_feedback;
    taunted = taunt_feedback;
  }
  items::Feedback healed;
  {
    std::lock_guard<std::mutex> lock(items::mutex);
    healed = items::feedback;
  }
  if (!neur::program::same_epoch(healed.epoch, connection_number))
    healed = {};
  if (!neur::program::same_epoch(feedback.epoch, connection_number))
    feedback = {};
  if (!neur::program::same_epoch(switched.epoch, connection_number))
    switched = {};
  auto destruct = android::read_self_destruct_feedback();
  if (!neur::program::same_epoch(destruct.epoch, connection_number))
    destruct = {};
  if (!neur::program::same_epoch(taunted.epoch, connection_number))
    taunted = {};
  const bool leased = gun_ok && sources.primary && order.leased(now_ms());
  const auto owned_slots = player_valid ? owned_pods(player) : std::vector<neur::PodSlot>{};
  const auto pod = active_pod(player, owned_slots);
  const bool program_input =
      gun_ok && sources.program && enable_pod_control && input_hook_installed;
  // The active Pod's program, for `program_*`. The capability is for any Pod's.
  const bool offered = program_input && (!flight || flight_state(player).burst_open);
  const auto program = offered ? program_action(kind, pod) : std::nullopt;
  const bool any_program =
      program || (offered && !flight && std::any_of(owned_slots.begin(), owned_slots.end(),
                                               [](auto &slot) { return equipped_program(slot); }));
  const auto pod_kind = pod.type;
  uint32_t native_held{}, steers_pod{};
  if (player_valid) {
    read_at(player_sample.behavior + 0x13d8, native_held);
    read_at(player_sample.behavior + 0x16f08, steers_pod);
  }
  json snap{
      {"type", "snapshot"},
      {"protocol", neur::protocol},
      {"session", session},
      {"seq", seq},
      {"source", "native"},
      {"scene", player_valid ? hex(scene_handle) : ""},
      {"mode", neur::mode_name(mode)},
      {"location", ""},
      {"room", room ? json(*room) : json(nullptr)},
      {"area", game_flags.read && game_flags.area >= 0 && game_flags.area <= 4096
                   ? json(game_flags.area) : json(nullptr)},
      {"fast_travel", fast_travel_target(game_flags, mode == neur::GameMode::loading)},
      {"pascal_named", pascal_named()},
      {"trial", arena_trial()},
      {"objective", objective},
      {"player", player_name},
      {"player_level", player_level},
      {"partner", partner},
      {"objective_marker",
       player_valid && world
           ? nearest_marker(goal_pool, 0xa980, player_sample.position, game_flags.sta)
           : json(nullptr)},
      {"access_point",
       player_valid && world
           ? nearest_marker(access_point_pool, 0x54c0, player_sample.position, game_flags.sta)
           : json(nullptr)},
      {"scan", leased && world ? scan_result(pod, player_sample.position) : json(nullptr)},
      {"perfect_dodges", perfect_dodges},
      {"bodies_recovered", recovered},
      {"last_hit", last_hit()},
      {"recovery_items", recovery},
      {"recovery_by_size", recovery_by_size},
      {"player_action", player_action},
      {"pod_steered", world && steers_pod && neur::pod_gun_allowed(game_flags)},
      {"fishing", std::move(fishing)},
      {"program_lock", no_program},
      {"difficulty", difficulty},
      {"self_destruct_enabled", self_destruct},
      {"berserk", berserk},
      {"player_hp", player_valid ? json(player_sample.health) : json(nullptr)},
      {"player_max_hp",
       hp_ready && player_sample.max_health > 0 &&
               player_sample.max_health <= 10000000 &&
               player_sample.health <= player_sample.max_health
           ? json(player_sample.max_health)
           : json(nullptr)},
      {"controlled", player_valid ? controlled_machine(player) : json(nullptr)},
      {"hack", hack_json()},
      {"hack_board", hack_board::board_json()},
      {"human_target", human_target},
      {"capabilities",
       {{"fire", gun_ok && sources.primary && enable_pod_control && input_hook_installed &&
                     pod.at != 0},
        {"independent_target",
         gun_ok && !flight && sources.primary && enable_pod_control &&
             ((neur::aims_independently(pod_kind) && aim_hook_installed &&
               bullet_hook_installed) ||
              (pod_kind == neur::PodType::laser && beam_hook_installed))},
        {"intercept",
         gun_ok && !flight && sources.primary && enable_pod_control &&
             bullet_hook_installed && pod_kind == neur::PodType::gatling},
        {"program", any_program},
        {"laser", laser_hooks_installed.load()},
        {"program_aim", program_aim_installed.load()},
        {"light", gun_ok && !flight && enable_pod_control && input_hook_installed},
        {"self_destruct", android::self_destruct_installed.load()},
        {"heal", gun_ok && items::ready.load() &&
                     neur::items_open(items::facts(player_sample.behavior))},
        {"dialogue", render_hook_installed.load()}}},
      {"enemies", enemies},
      {"incoming",
       {{"interceptable", incoming.interceptable},
        {"unstoppable", incoming.unstoppable},
        {"shooter", incoming.shooter ? json(creature_id(incoming.shooter))
                                     : json(nullptr)}}},
      {"dialogue", json::array()},
      {"pickups", std::move(pickups)},
      {"quests", std::move(quests)},
      {"document", std::move(document)},
      {"ending", std::move(ending)},
      {"kills", std::move(kill_rows)},
      {"pod", neur::pod_name(pod_kind)},
      {"pods", std::move(pods)},
      {"choice", std::move(choice)},
      {"program_name", program ? program->name : ""},
      {"program_ready", program && program_ready(kind, player, pod)},
      {"program_aimed", program && neur::aiming(program->id) != neur::Aiming::by_itself},
      {"light_on", player_valid && light_on},
      {"pod_feedback",
       {{"controlled", leased && applied_ownership.load()},
        {"firing", leased && applied_fire.load()},
        {"native_fire_held", (native_held & 0x40) != 0},
        {"fire_frames", injected_frames.load()},
        {"aim_frames", aimed_frames.load()},
        {"redirected_bullets", redirected_bullets.load()},
        {"intercept_shots", intercept_shots.load()},
        {"program_nonce", feedback.nonce},
        {"program_status", program_status_name(feedback.status)},
        {"program_reason", feedback.reason},
        {"program_charge", feedback.charge},
        {"program_wire", neur::program::wire_result(feedback.wire)},
        {"switch_nonce", switched.nonce},
        {"switch_status", program_status_name(switched.status)},
        {"switch_reason", switched.reason},
        {"self_destruct_nonce", destruct.nonce},
        {"self_destruct_status", destruct.status},
        {"self_destruct_reason", destruct.reason},
        {"taunt_nonce", taunted.nonce},
        {"taunt_status", program_status_name(taunted.status)},
        {"taunt_reason", taunted.reason},
        {"heal_nonce", healed.nonce},
        {"heal_status", healed.status},
        {"heal_reason", healed.reason},
        {"heal_hp_before", healed.hp_before},
        {"heal_hp_after", healed.hp_after},
        {"heal_left", healed.left}}}};
  // Dialogue gets what the rest of the frame leaves, newest lines first. The
  // bridge already saw older lines in earlier frames and dedupes by id.
  std::vector<size_t> sizes;
  for (const auto &row : dialogue)
    sizes.push_back(encode(row).size());
  const auto base = encode(snap).size() + 1;
  const auto kept = neur::newest_within(
      sizes, base < neur::frame_limit ? neur::frame_limit - base : 0);
  dialogue.erase(dialogue.begin(), dialogue.end() - static_cast<std::ptrdiff_t>(kept));
  snap["dialogue"] = std::move(dialogue);
  return snap;
}
static std::string observation_line(uint64_t seq, uint64_t tick,
                                    const char *kind, const json &data) {
  return encode(json{{"type", "event"}, {"schema", 1}, {"session", session},
                     {"process_id", GetCurrentProcessId()},
                     {"native_seq", seq}, {"tick_ms", tick}, {"kind", kind},
                     {"data", data}}) + "\n";
}
static std::string queued_observation_line(const neur::Observation &event) {
  json data = {{"text", event.text}, {"outcome", event.outcome},
               {"repeat_count", event.repeat_count},
               {"first_tick_ms", event.first_tick_ms}};
  if (event.dialogue_id[0]) data["dialogue_id"] = event.dialogue_id;
  data["caller_rva"] = hex(event.caller_rva);
  return observation_line(event.seq, event.tick_ms, "ui_text", data);
}
static std::string native_state_line(uint64_t snapshot_seq) {
  const auto tick = now_ms();
  const auto player = player_valid ? player_sample.behavior : uintptr_t{};
  uintptr_t panel{};
  const bool panel_read = build &&
      read_at(exe_base + build->message_manager + 0x378, panel);
  std::array<uint32_t, 3> source_words{};
  const bool source_read = player && read_at(player + 0xca0 + 0x720, source_words);
  const auto last_input = last_player_input.load();
  const bool talking = panel_read && panel;
  const bool world = player_valid && !talking && player_sample.health > 0 &&
                     neur::input_recent(tick, last_input);
  json missing = json::array();
  uint32_t candidate_count = 0, excluded_count = 0;
  for (const auto &e : entity_samples) {
    float distance{};
    if (reported_creature(e, distance)) ++candidate_count;
    else if (e.type.starts_with(".?AVEm")) ++excluded_count;
    if (wildlife(e) || (e.object_id & 0xffff0000) != 0x20000 ||
        missing.size() >= 12) continue;
    char id[7]{};
    snprintf(id, sizeof(id), "em%04x", e.object_id & 0xffff);
    if (creature_names.contains(id)) continue;
    bool seen = false;
    for (const auto &row : missing) if (row["em_id"] == id) { seen = true; break; }
    if (!seen) missing.push_back({{"em_id", id}, {"object_id", hex(e.object_id)},
                                  {"model", hex(e.model)}, {"class", e.type}});
  }
  const auto flags = read_game_flags();
  uint32_t phase{}, flight_attached{};
  char subphase[33]{};
  if (build) {
    read_at(exe_base + build->phase, phase);
    read_bytes(exe_base + build->subphase, subphase, 32);
    if (player) read_at(player + 0x15b60, flight_attached);
  }
  for (auto &c : subphase)
    if (c && (c < 32 || c > 126)) c = '?';
  json data = {{"snapshot_seq", snapshot_seq},
               {"sampled_after_snapshot", true},
               {"game_flags", {{"read", flags.read}, {"sta", hex(flags.sta)},
                               {"stop", hex(flags.stop)}, {"stop2", hex(flags.stop2)},
                               {"game", hex(flags.game)}, {"game_mode", flags.game_mode},
                               {"scene_state", flags.scene_state},
                               {"continue_state", flags.continue_state},
                               {"area", flags.area}, {"phase", hex(phase)},
                               {"subphase", std::string(subphase)},
                               {"flight_attached", flight_attached},
                               {"gameplay", gameplay_now.load()}}},
               {"player_valid", player_valid},
               {"player_handle", player_valid ? hex(player_sample.handle) : ""},
               {"player_position", player_valid ? json(player_sample.position) : json(nullptr)},
               {"player_health", player_valid ? json(player_sample.health) : json(nullptr)},
               {"mode_evidence", {{"panel_read", panel_read}, {"panel_open", talking},
                                   {"input_age_ms", neur::input_age(tick, last_input)},
                                   {"world_predicate", world}}},
               {"input_permissions", {{"read", source_read},
                                       {"source_words", source_read ? json(source_words) : json(nullptr)}}},
               {"hooks", {{"input", input_hook_installed.load()},
                           {"render", render_hook_installed.load()},
                           {"aim", aim_hook_installed.load()},
                           {"bullet", bullet_hook_installed.load()},
                           {"laser", laser_hooks_installed.load()}}},
               {"settings", {{"record_observations", record_observations},
                               {"pod_control", enable_pod_control},
                               {"observe_ui_text_log", observe_ui_text}}},
               {"pod", {{"selected", selected_pod().at != 0},
                         {"pod_type", static_cast<int>(selected_pod().type)},
                         {"control_owner", applied_ownership.load()}}},
               {"entity_counts", {{"sampled", entity_samples.size()},
                                    {"reported", candidate_count},
                                    {"excluded_machine", excluded_count}}},
               {"missing_catalog", missing},
               {"loss", {{"queue_dropped", observations.dropped()},
                          {"transport_dropped", observation_transport_dropped.load()},
                          {"render_read_failures", render_read_failures.load()},
                          {"render_utf8_failures", render_utf8_failures.load()},
                          {"coalesced", observations.deduped()},
                          {"hook_errors", hook_errors.load()}}}};
  data["field_failures"] = {{"entity_list", entity_list_failures},
                             {"entity_descriptor", entity_descriptor_failures},
                             {"entity_behavior", entity_behavior_failures},
                             {"entity_position", entity_position_failures}};
  return observation_line(++native_observation_seq, tick, "native_state", data);
}
static void handle_control(const std::string &line) {
  try {
    const auto j = json::parse(line);
    if (j.value("type", std::string()) != "control" ||
        j.value("protocol", 0) != neur::protocol ||
        j.value("session", std::string()) != session)
      return;
    const auto seq = j.at("based_on_seq").get<uint64_t>();
    const auto revision = j.at("revision").get<uint64_t>();
    const auto lease = j.at("lease_ms").get<uint32_t>();
    const auto program_nonce = j.value("program_nonce", uint64_t{});
    if (seq > sequence || sequence - seq > 10 || seq < last_control_seq ||
        revision < last_revision || lease > 1000)
      return;
    const auto creature = [&](const char *key) -> uint32_t {
      if (!j.contains(key) || !j[key].is_string())
        return 0;
      const auto id = j[key].get<std::string>();
      for (const auto &e : entity_samples) {
        float distance{};
        if (reported_creature(e, distance) && id == creature_id(e.handle))
          return e.handle;
      }
      return 0;
    };
    uint32_t target = creature("target");
    const bool wants_target = j.contains("target") && !j["target"].is_null();
    if (wants_target) {
      const auto id = j["target"].get<std::string>();
      if (const auto object = shot_object_handle.load();
          !target && object && id == "e-" + hex(object).substr(2))
        target = object;
    }
    last_revision = revision;
    last_control_seq = seq;
    lease_choice(j, lease);
    lease_stance(j, lease);
    hack_board::take_lease(j, lease);
    const bool active = j.value("takeover", false) && lease > 0;
    const bool available = enable_pod_control && input_hook_installed &&
                           gameplay_now.load() &&
                           selected_pod().at && player_valid &&
                           input_sources(player_sample.behavior).primary &&
                           neur::input_recent(now_ms(), last_player_input.load());
    if (!active || !available) {
      clear_control();
      return;
    }
    neur::Order order;
    order.expires = now_ms() + lease;
    order.target = flying_now.load() ? 0 : target;
    order.fire = j.value("fire", false);
    order.epoch = connection_number;
    order.revision = revision;
    order.program_nonce = program_nonce;
    const auto pod_field = [&](const char *key) {
      return j.contains(key) && j[key].is_string() ? neur::pod_named(j[key].get<std::string>())
                                                   : neur::PodType::none;
    };
    order.program_pod = pod_field("program_pod");
    // An unknown name on a Pod keeps id 0, which no equipped program has.
    if (const auto *program = neur::program_named(j.value("program", std::string())))
      order.program_id = program->id;
    order.program_kit = j.value("program_kit", false);
    order.program_charge = std::clamp(j.value("program_charge", 0), 0, 2);
    order.switch_nonce = j.value("switch_nonce", uint64_t{});
    order.switch_pod = pod_field("switch_pod");
    order.self_destruct_nonce = j.value("self_destruct_nonce", uint64_t{});
    order.taunt_nonce = j.value("taunt_nonce", uint64_t{});
    order.taunt_target = creature("taunt_target");
    order.heal_nonce = j.value("heal_nonce", uint64_t{});
    if (order.heal_nonce)
      order.heal_item = neur::recovery_item(j.value("heal_item", std::string()));
    if (j.contains("light") && j["light"].is_boolean())
      order.light = j["light"].get<bool>();
    order.intercept = j.value("intercept", false);
    publish_order(wants_target && !target ? order.without_target() : order);
  } catch (...) {
    log_line("ignored invalid control JSON");
  }
}
static void client_loop() {
  WSADATA ws{};
  if (WSAStartup(MAKEWORD(2, 2), &ws)) {
    log_line("WSAStartup failed");
    return;
  }
  while (running) {
    logo::follow(false);
    hack_board::over();
    SOCKET sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == INVALID_SOCKET) { // out of buffers for the moment, perhaps
      Sleep(1000);
      continue;
    }
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(9877);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(sock, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) ==
        SOCKET_ERROR) {
      closesocket(sock);
      Sleep(1000);
      continue;
    }
    last_revision = 0;
    last_control_seq = 0;
    sequence = 0;
    session = std::to_string(GetCurrentProcessId()) + "-" +
              std::to_string(now_ms()) + "-" +
              std::to_string(++connection_number);
    clear_control();
    clear_choice();
    hack_board::clear_lease();
    log_line("connected to Python bridge 127.0.0.1:9877 session=" + session);
    u_long nonblock = 1;
    ioctlsocket(sock, FIONBIO, &nonblock);
    std::string recvbuf, sendbuf;
    bool pending_observation = false;
    uint64_t last_send = 0;
    uint64_t last_state = 0;
    uint64_t event_window = 0;
    unsigned event_bytes = 0;
    // Stale lines from before this connection would reach Neuro as new.
    {
      std::lock_guard<std::mutex> lock(dialogue_mutex);
      while (!dialogue_events.empty() && now_ms() - dialogue_events.front().created > 10000)
        dialogue_events.pop_front();
    }
    while (running) try {
      logo::follow(true);
      hack_board::over();
      const auto now = now_ms();
      // Keep at most one unsent snapshot. A slow peer loses samples, never
      // bytes from a frame.
      if (now - last_send >= 100 && sendbuf.empty()) {
        sendbuf = encode(snapshot()) + "\n";
        if (sendbuf.size() > neur::frame_limit) {
          log_line("snapshot exceeds 64KiB");
          break;
        }
        last_send = now;
      }
      // Snapshot/control service takes precedence. Limit observation traffic
      // to 8 KiB per second and one complete frame per idle worker iteration.
      if (record_observations && sendbuf.empty() && now - last_send < 100) {
        if (now - event_window >= 1000) {
          event_window = now;
          event_bytes = 0;
        }
        if (event_bytes < 8192) {
          if (now - last_state >= 1000) {
            auto line = native_state_line(sequence);
            last_state = now;
            if (line.size() <= 4096 && event_bytes + line.size() <= 8192) {
              event_bytes += static_cast<unsigned>(line.size());
              sendbuf = std::move(line);
              pending_observation = true;
            } else ++observation_transport_dropped;
          } else {
            neur::Observation event;
            if (observations.try_pop(event)) {
              auto line = queued_observation_line(event);
              if (line.size() <= 4096 && event_bytes + line.size() <= 8192) {
                event_bytes += static_cast<unsigned>(line.size());
                sendbuf = std::move(line);
                pending_observation = true;
              } else ++observation_transport_dropped;
            }
          }
        }
      }
      if (!sendbuf.empty()) {
        const int sent =
            send(sock, sendbuf.data(), static_cast<int>(sendbuf.size()), 0);
        if (sent > 0) {
          sendbuf.erase(0, static_cast<size_t>(sent));
          if (sendbuf.empty()) pending_observation = false;
        }
        else if (sent == SOCKET_ERROR && WSAGetLastError() != WSAEWOULDBLOCK)
          break;
      }
      char buf[4096];
      const int got = recv(sock, buf, sizeof(buf), 0);
      if (got > 0) {
        recvbuf.append(buf, got);
        size_t pos;
        while ((pos = recvbuf.find('\n')) != std::string::npos) {
          if (pos > neur::frame_limit) {
            log_line("bridge frame exceeds 64KiB");
            break;
          }
          auto line = recvbuf.substr(0, pos);
          recvbuf.erase(0, pos + 1);
          handle_control(line);
        }
        if (recvbuf.size() > neur::frame_limit) {
          log_line("bridge frame exceeds 64KiB");
          break;
        }
      } else if (got == 0)
        break;
      else if (WSAGetLastError() != WSAEWOULDBLOCK)
        break;
      const auto order = current_order();
      if (order.expires && !order.leased(now))
        clear_control();
      int32_t difficulty{};
      const bool known = build && read_at(exe_base + build->difficulty, difficulty);
      android::lift_lock_on(neur::lock_on::lift(
          current_order().leased(now_ms()), known ? std::optional(difficulty) : std::nullopt));
      android::lift_ship_hit(known && difficulty == neur::lock_on::very_hard &&
                             hack_board::is_hers());
      Sleep(10);
    } catch (const std::exception &error) {
      // Never let a sampling or serialization error take the game down.
      log_line(std::string("bridge loop error: ") + error.what());
      clear_control();
      break;
    } catch (...) {
      log_line("bridge loop error");
      clear_control();
      break;
    }
    if (pending_observation && !sendbuf.empty())
      ++observation_transport_dropped;
    closesocket(sock);
    clear_control();
    clear_choice();
    hack_board::clear_lease();
    android::lift_lock_on(false);
    android::lift_ship_hit(false);
    log_line("bridge disconnected; control released");
    Sleep(1000);
  }
  WSACleanup();
}
static DWORD WINAPI worker(void *) {
  HMODULE pinned{};
  GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_PIN |
                         GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                     reinterpret_cast<LPCWSTR>(&worker), &pinned);
  const auto path = module_dir() + L"\\neur-automata-native.log";
  log_file = _wfopen(path.c_str(), L"a");
  log_line("NeuR:Automata native diagnostics start");
  log_line(neur::protocol_marker);
  load_config();
  load_creature_names();
  bool found = false;
  for (int attempt = 0; attempt <= 15 && running; ++attempt) {
    if (find_loaded_image(attempt)) {
      found = true;
      break;
    }
    if (attempt < 15)
      Sleep(1000);
  }
  log_line(found ? "processed signature found after startup"
                 : "processed signature still absent after 15 seconds; runtime "
                   "diagnostics only");
  install_input_observer();
  install_game_hooks();
  install_laser_hooks();
  install_program_aim_hooks();
  android::install();
  if (enable_probe) {
    probe_live::install();
    CloseHandle(CreateThread(nullptr, 0, probe_live::server, nullptr, 0, nullptr));
  }
  client_loop();
  return 0;
}
static HMODULE original_dinput() {
  std::call_once(system_dinput_once, [] {
    wchar_t dir[MAX_PATH]{};
    GetSystemDirectoryW(dir, MAX_PATH);
    std::wstring p = std::wstring(dir) + L"\\dinput8.dll";
    system_dinput = LoadLibraryW(p.c_str());
  });
  return system_dinput;
}
static void *original(const char *name) {
  auto m = original_dinput();
  return m ? reinterpret_cast<void *>(GetProcAddress(m, name)) : nullptr;
}
extern "C" __declspec(dllexport) HRESULT WINAPI
DirectInput8Create(HINSTANCE a, DWORD b, REFIID c, LPVOID *d, void *e) {
  using F = HRESULT(WINAPI *)(HINSTANCE, DWORD, REFIID, LPVOID *, void *);
  auto f = reinterpret_cast<F>(original("DirectInput8Create"));
  return f ? f(a, b, c, d, e) : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllCanUnloadNow() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllCanUnloadNow"));
  return f ? f() : S_FALSE;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID a,
                                                                  REFIID b,
                                                                  LPVOID *c) {
  using F = HRESULT(WINAPI *)(REFCLSID, REFIID, LPVOID *);
  auto f = reinterpret_cast<F>(original("DllGetClassObject"));
  return f ? f(a, b, c) : CLASS_E_CLASSNOTAVAILABLE;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllRegisterServer() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllRegisterServer"));
  return f ? f() : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllUnregisterServer() {
  using F = HRESULT(WINAPI *)();
  auto f = reinterpret_cast<F>(original("DllUnregisterServer"));
  return f ? f() : E_FAIL;
}
BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID exiting) {
  if (reason == DLL_PROCESS_ATTACH) {
    self_module = h;
    DisableThreadLibraryCalls(h);
    auto t = CreateThread(nullptr, 0, worker, nullptr, 0, nullptr);
    if (t)
      CloseHandle(t);
  } else if (reason == DLL_PROCESS_DETACH) {
    running = false;
    // When the game exits, its code goes too.
    if (!exiting)
      android::unload();
  }
  return TRUE;
}
