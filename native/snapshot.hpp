// Puts the snapshot for the bridge together. dinput8.cpp includes it once, after samples.hpp.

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
      // In a flight unit the partner's AI (51b450) returns before it asks for the setting.
      // Only the unit's guns look at it (4bcd70), and only for Passive, where they are silent.
      // While the player flies too, the setting stays: hers holds until both are on foot.
      if (name && stance_hook_installed && (flight || !has_flight_unit(behavior)) &&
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
