// What each snapshot measures anew: the player and creatures, the room, markers, hits, kills
// and enemy shots. dinput8.cpp includes it once, after startup.hpp.

// A moose or a boar. Their object IDs look like a machine's.
static bool wildlife(const EntitySample &e) {
  const auto species = e.object_id & 0xffff0;
  return species == 0x2a010 || species == 0x2a000;
}
static std::string creature_name(const EntitySample &e) {
  if ((e.object_id & 0xffff0) == 0x2a010) return "Moose";
  if ((e.object_id & 0xffff0) == 0x2a000) return "Boar";
  if (neur::adam_or_eve(e.model) && adam_eve_hidden())
    return "Stranger";
  if (const auto *boss = neur::boss_name(e.model, e.variant))
    return boss;
  if (const auto *name = neur::variant_name(e.object_id, e.variant))
    return name;
  if (e.object_id == neur::emp_generator)
    return "EMP generator";
  if (e.object_id == 0x31600 || e.object_id == 0x31601)
    return "Cannon";
  if ((e.object_id & 0xffff0000) == 0x20000) {
    char id[7]{};
    snprintf(id, sizeof(id), "em%04x", e.object_id & 0xffff);
    auto found = creature_names.find(id);
    if (found != creature_names.end()) return found->second;
    return std::string("Machine (") + id + ")";
  }
  return "Unidentified machine";
}
static void dump_actor(const wchar_t *name, uintptr_t behavior, size_t size) {
  if (!dump_entity_state || !behavior)
    return;
  std::vector<uint8_t> data(size);
  if (!read_bytes(behavior, data.data(), data.size()))
    return;
  auto path = module_dir() + L"\\" + name;
  if (auto *file = _wfopen(path.c_str(), L"wb")) {
    fwrite(data.data(), 1, data.size(), file);
    fclose(file);
  }
}
// Leaves one sample of each machine that has two bodies: the one that the game shows.
static void join_bodies() {
  second_bodies.clear();
  std::vector<uint32_t> spare;
  for (const auto &e : entity_samples) {
    const auto field = neur::other_body_field(e.type);
    uint32_t handle{}, shown{}, other_shown{};
    if (!field || !read_at(e.behavior + field, handle) || !handle)
      continue;
    const auto behavior = behavior_for_handle(handle);
    const auto other = std::ranges::find(entity_samples, behavior, &EntitySample::behavior);
    if (!behavior || behavior == e.behavior || other == entity_samples.end() ||
        !neur::other_body_field(other->type) || !read_at(e.behavior + 0x5c0, shown) ||
        !read_at(behavior + 0x5c0, other_shown))
      continue;
    second_bodies[e.handle] = other->handle;
    second_bodies[other->handle] = e.handle;
    const bool spared = neur::spare_body(
        {e.handle, (shown & 1) != 0, (e.flags & 3) != 0},
        {other->handle, (other_shown & 1) != 0, (other->flags & 3) != 0});
    spare.push_back(spared ? e.handle : other->handle);
  }
  std::erase_if(entity_samples, [&](const auto &e) {
    return std::ranges::find(spare, e.handle) != spare.end();
  });
}
static bool emil_beaten(uintptr_t behavior, int32_t max_health) {
  std::array<uint32_t, 9> heads{};
  if (!read_at(behavior + neur::emil_heads, heads))
    return false;
  return std::ranges::any_of(heads, [&](uint32_t handle) {
    const auto head = behavior_for_handle(handle);
    std::array<int32_t, 2> hp{}; // now and at most
    return head && read_at(head + 0x858, hp) && neur::emil_bomb(hp[1], max_health) && hp[0] <= 1;
  });
}
static void sample_player() {
  uintptr_t list{};
  uint32_t count{};
  uint32_t shot_object{};
  player_valid = false;
  entity_samples.clear();
  std::array<uint32_t, bosses_without_bar.size()> bosses{};
  size_t boss_count{};
  const auto played = played_handle();
  static uint32_t last_played{};
  bool followed = false, scene_goes_on = false;
  if (read_at(entity_list_global, list) &&
      read_at(entity_count_global, count) && list && count > 0 &&
      count <= 65536) {
    struct Descriptor {
      uint32_t handle, pad;
      uintptr_t entity;
    };
    std::vector<Descriptor> descriptors(count);
    if (read_bytes(list, descriptors.data(), count * sizeof(Descriptor))) {
      for (const auto &d : descriptors) {
        if (!d.entity)
          continue;
        std::array<uint8_t, 0x50> data{};
        if (!read_bytes(d.entity, data.data(), data.size())) {
          ++entity_descriptor_failures;
          continue;
        }
        EntitySample e;
        memcpy(&e.behavior, data.data() + 0x48, 8);
        memcpy(&e.handle, data.data() + 0x30, 4);
        memcpy(&e.object_id, data.data() + 0x28, 4);
        memcpy(&e.flags, data.data() + 0x2c, 4);
        if (!e.behavior || ((e.handle ^ d.handle) & 0xffffff00)) {
          ++entity_behavior_failures;
          continue;
        }
        const auto *name = reinterpret_cast<const char *>(data.data() + 8);
        e.name.assign(name, strnlen(name, 32));
        e.type = behavior_type(e.behavior);
        if (!(e.flags & 3) &&
            (e.type == neur::shot_object::steel_frame ||
             (e.type == neur::shot_object::emils_truck && truck_drives(e.behavior))))
          shot_object = e.handle;
        if (e.type.empty() || !read_at(e.behavior + 0x50, e.position)) {
          ++entity_position_failures;
          continue;
        }
        if (!neur::usable_position(e.position)) {
          ++entity_position_failures;
          continue;
        }
        read_at(e.behavior + 0x858, e.health);
        read_at(e.behavior + 0x85c, e.max_health);
        read_at(e.behavior + 0x5b8, e.model);
        if (neur::broken_segment(e.object_id, e.health, e.max_health))
          e.health = 0;
        const bool flags_read = read_at(e.behavior + 0x598, e.behavior_flags);
        const bool em_base = is_em_base(e.behavior);
        e.body_part = build && e.type.starts_with(".?AVEm") &&
                      !neur::creature_of_its_own(em_base, e.object_id);
        if (int32_t level{}; e.object_id == neur::emp_generator) {
          if (read_at(e.behavior + neur::emp_generator_level, level))
            e.level = neur::level(level);
          e.aggression = neur::Aggression::aggressive; // a weapon has no peaceful state
        }
        // The rules of the gun take a creature of unknown mood only once it is hurt.
        if (uint32_t body{}; e.object_id == 0x28802 && read_at(e.behavior + neur::part_of, body)) {
          int32_t body_max{};
          if (const auto emil = behavior_for_handle(body);
              emil && read_at(emil + 0x85c, body_max) && neur::emil_bomb(e.max_health, body_max))
            e.aggression = neur::Aggression::aggressive;
        }
        if (flags_read && em_base &&
            read_at(e.behavior + 0x5f40, e.combat_mode)) {
          e.aggression = neur::machine_aggression(e.behavior_flags, e.combat_mode);
          uint32_t ally{}, controlled{}, returning{};
          int32_t ally_index{};
          if (read_at(e.behavior + 0x28228, ally) && read_at(e.behavior + 0x2ad18, ally_index) &&
              read_at(e.behavior + 0x28254, controlled) &&
              read_at(e.behavior + 0x2ad04, returning))
            e.ally = neur::friendly_machine(ally, ally_index, controlled, returning);
          else {
            e.side_unknown = true; // never guess a side
            e.aggression = neur::Aggression::unknown;
          }
          if (e.ally)
            e.aggression = neur::Aggression::passive;
          int32_t level{};
          uint32_t barrier{}, action{};
          if (read_at(e.behavior + 0x28030, level))
            e.level = neur::level(level);
          const bool variant_read = read_at(e.behavior + 0x590, e.variant);
          e.shielded = read_at(e.behavior + 0x5fa8, barrier) &&
                       read_at(e.behavior + 0x670, action) &&
                       neur::shielded(barrier, e.behavior_flags, action);
          uint32_t species{}, carried{};
          int32_t shield_hp{};
          e.carries_shield = read_at(e.behavior + 0x2819c, species) &&
                             read_at(e.behavior + 0x2775c, carried) &&
                             read_at(e.behavior + 0x28038, shield_hp) &&
                             neur::carries_shield(species, carried, shield_hp);
          // It is down, not dead: a row at 0 HP would be a kill. No hit counts until it stands.
          if (variant_read && e.health <= 0 && neur::stands_up_again(e.object_id, e.variant)) {
            e.health = 1;
            e.shielded = true;
          }
          if (e.object_id == 0x28800 && variant_read && e.variant == 1) {
            const bool beaten = emil_beaten(e.behavior, e.max_health);
            if (beaten || e.health <= 1) {
              e.health = 1; // where the last segment leaves Hegel
              e.shielded = !beaten;
            }
          }
          // EmBase.startTraining sets it. The game then only knocks the machine out at 0 HP
          // (58e6ff), and a talk ends the fight.
          int32_t training{};
          e.training = read_at(e.behavior + 0x2c000, training) && training > 0;
          float taunt_left{}, taunt_multiplier{};
          if (read_at(e.behavior + 0x2bd08, taunt_left) &&
              read_at(e.behavior + 0x2bd0c, taunt_multiplier))
            e.taunt = neur::taunt(taunt_left, taunt_multiplier);
          uintptr_t cached{}, target_entity{}, secondary{};
          uint32_t target{}, target_flags{};
          if (read_at(e.behavior + 0x5eb4, target) &&
              read_at(e.behavior + 0x5eb8, cached) && cached) {
            const auto target_behavior = behavior_for_handle(target);
            if (target_behavior && read_at(target_behavior + 0x610, target_entity) &&
                read_at(target_entity + 0x60, secondary) && secondary == cached &&
                read_at(target_entity + 0x2c, target_flags) && !(target_flags & 3)) {
              e.combat_target = target;
              e.combat_target_known = true;
            }
          }
        }
        e.animal = build ? neur::animal_class(e.type) : neur::Animal::none;
        if (e.animal != neur::Animal::none) {
          const auto layout = neur::animal_layout(e.animal);
          neur::AnimalState state;
          uint32_t target{};
          if (read_at(e.behavior + 0x670, state.action) &&
              read_at(e.behavior + 0x2bec, state.hostile) &&
              read_at(e.behavior + 0x2be0, state.rider) &&
              read_at(e.behavior + layout.counter, state.counter) &&
              read_at(e.behavior + layout.target, target) &&
              (e.animal != neur::Animal::boar || read_at(e.behavior + 0x2d50, state.stopped))) {
            // The player is sampled in this same pass; the previous pass's
            // handle is stable across frames.
            state.targets_player = target && target == local_handle.load(std::memory_order_acquire);
            const auto combat = neur::animal_combat(e.animal, state);
            e.aggression = combat.aggression;
            e.animal_attacking = combat.attacking;
            e.combat_mode = state.action;
          }
        }
        // The entity named "Player" becomes the partner when a script changes the android
        // that the human plays, and keeps its name.
        const bool plays = played && !((e.handle ^ played) & 0xffffff00);
        const bool usable = !(e.flags & 3) && e.health >= 0 && e.health <= 10000000;
        if ((plays || (e.name == "Player" && !followed && usable)) && is_pl0000(e.behavior)) {
          followed = plays;
          player_valid = usable;
          e.max_health += max_hp_bonus(e.behavior);
          player_sample = e;
        }
        if (boss_count < bosses.size() && !(e.flags & 3) && !e.ally &&
            !e.side_unknown && e.health > 0 &&
            neur::boss_without_bar(e.model, e.aggression, e.health < e.max_health))
          bosses[boss_count++] = e.handle;
        scene_goes_on |= e.handle == last_played && !(e.flags & 3) && is_pl0000(e.behavior);
        if (e.name == "Player" || e.type.starts_with(".?AVEm") ||
            e.type.starts_with(".?AVBa") ||
            e.type.find("Funnel") != std::string::npos ||
            e.type.find("Bullet") != std::string::npos ||
            e.type.starts_with(".?AVPl"))
          entity_samples.push_back(e);
      }
    } else ++entity_list_failures;
  } else ++entity_list_failures;
  join_bodies();
  std::array<uint32_t, 2> on_bar{};
  if (build)
    read_at(exe_base + build->boss_bar + 0x274, on_bar);
  for (size_t i = 0; i < on_bar.size(); ++i)
    boss_bodies[i].store(other_body(on_bar[i]));
  for (size_t i = 0; i < bosses.size(); ++i)
    bosses_without_bar[i].store(bosses[i]);
  if (player_valid) {
    if (!scene_goes_on)
      scene_handle = player_sample.handle;
    last_played = player_sample.handle;
  }
  local_behavior.store(player_valid ? player_sample.behavior : 0,
                       std::memory_order_release);
  local_handle.store(player_valid ? player_sample.handle : 0,
                     std::memory_order_release);
  shot_object_handle.store(shot_object);
  uint32_t light{};
  light_on = player_valid && read_at(player_sample.behavior + 0x174b0, light) && light != 0;
  // The input hook may see a switch while this reads; its word is then the newer.
  auto word = selected_pod_word.load(std::memory_order_acquire);
  const auto selected = player_valid
                            ? active_pod(player_sample.behavior, owned_pods(player_sample.behavior))
                            : neur::PodSlot{};
  const auto pod = selected.at;
  selected_pod_word.compare_exchange_strong(word, selected_word(selected));
  static uint64_t last_report{};
  if (dump_entity_state && now_ms() - last_report >= 1000) {
    last_report = now_ms();
    dump_actor(L"neur-automata-player.bin", player_valid ? player_sample.behavior : 0,
               0x17920);
    dump_actor(L"neur-automata-pod.bin", pod, 0x4000);
    if (build)
      dump_actor(L"neur-automata-mode.bin", exe_base + build->flags_sta, 0x100);
    json entities = json::array();
    for (const auto &e : entity_samples) {
      entities.push_back({{"handle", hex(e.handle)},
                          {"behavior", hex(e.behavior)},
                          {"name", e.name},
                          {"class", e.type},
                          {"flags", hex(e.flags)},
                          {"behavior_flags", hex(e.behavior_flags)},
                          {"aggression", static_cast<int>(e.aggression)},
                          {"combat_mode", e.combat_mode},
                          {"combat_target", hex(e.combat_target)},
                          {"object_id", hex(e.object_id)},
                          {"position", e.position},
                          {"health", e.health},
                          {"max_health", e.max_health},
                          {"model", hex(e.model)}});
      if (entities.size() >= 128)
        break;
    }
    auto path = module_dir() + L"\\neur-automata-entities.json";
    if (auto *file = _wfopen(path.c_str(), L"wb")) {
      auto text = json{
          {"tick", now_ms()},
          {"descriptor_count", count},
          {"player_valid", player_valid},
          {"last_player_input", last_player_input.load()},
          {"selected_pod", hex(pod)},
          {"injected_frames", injected_frames.load()},
          {"entities",
           entities}}.dump(2, ' ', false, json::error_handler_t::replace);
      fwrite(text.data(), 1, text.size(), file);
      fclose(file);
    }
  }
}
static std::optional<uint32_t> current_room() {
  static std::vector<neur::RoomEntry> table;
  if (table.empty()) {
    std::vector<neur::RoomEntry> read(9);
    if (!read_bytes(exe_base + build->room_table, read.data(), read.size() * sizeof(neur::RoomEntry)))
      return std::nullopt;
    table = std::move(read);
  }
  neur::StreamState state{};
  if (!read_at(exe_base + build->open_world, state.open_world) ||
      !read_at(exe_base + build->stream_x, state.x) ||
      !read_at(exe_base + build->stream_z, state.z) ||
      !read_at(exe_base + build->stream_valid, state.valid) ||
      !read_at(exe_base + build->stream_enabled, state.enabled) ||
      !read_at(exe_base + build->phase, state.phase) ||
      !read_at(exe_base + build->room_slot, state.first_slot) ||
      !read_at(exe_base + build->room_slot_used, state.first_used))
    return std::nullopt;
  return neur::current_room(state, table);
}
// A fresh ray result, or null when none is recent enough to trust.
static json line_of_sight(uint32_t handle) {
  std::lock_guard<std::mutex> lock(los_mutex);
  const auto found = los_results.find(handle);
  if (found == los_results.end() || found->second.at + 500 < now_ms())
    return nullptr;
  return !found->second.blocked;
}
static void publish_ray_candidates(std::vector<uint32_t> handles) {
  std::lock_guard<std::mutex> lock(los_mutex);
  const auto now = now_ms();
  los_candidates = std::move(handles);
  std::erase_if(los_results, [now](const auto &entry) {
    return entry.second.at + 5000 < now;
  });
}
// The human's camera on the ground. cCameraGame's data: view matrix at +c0.
static std::optional<neur::CameraAxes> camera_axes() {
  uintptr_t camera{};
  std::array<float, 12> view{};
  if (!read_at(exe_base + build->camera, camera) || !camera || !read_at(camera + 0xc0, view))
    return std::nullopt;
  return neur::ground_axes(-view[8], -view[10], view[0], view[2]);
}
static json goal_json(const std::optional<neur::GoalView> &goal) {
  if (!goal)
    return nullptr;
  return {{"distance", goal->distance},
          {"up", goal->up},
          {"radius", goal->radius},
          {"ahead", goal->ahead ? json(*goal->ahead) : json(nullptr)},
          {"right", goal->right ? json(*goal->right) : json(nullptr)}};
}
// The nearest shown marker of one location-manager pool (StaticArray
// headers with data at +8 and count at +10, inline storage at +20) relative to
// the player and the human's camera. Pool +a980 holds the "Current
// Destination" goals, +54c0 the access points.
static json nearest_marker(neur::MarkerPool &known, uintptr_t pool_offset,
                           const std::array<float, 4> &player, uint32_t sta) {
  if (!build)
    return nullptr;
  const auto pool = exe_base + build->location_manager + pool_offset;
  uintptr_t data{};
  uint64_t count{};
  if (!read_at(pool + 0x08, data) || data != pool + 0x20 || !read_at(pool + 0x10, count) ||
      count > 150)
    return nullptr;
  std::vector<neur::MarkerRecord> markers(count);
  if (count && !read_bytes(data, markers.data(), count * sizeof(neur::MarkerRecord)))
    return nullptr;
  return goal_json(neur::nearest_goal(known.settle(std::move(markers), now_ms()),
                                      (sta & 0x400000) != 0,
                                      {player[0], player[1], player[2]}, camera_axes()));
}
static neur::MarkerPool goal_pool, access_point_pool; // read for each snapshot
// Where an entity of the Scanner's list stands, read as the game reads it
// (745f20, 385f10): an entity on its way out has a flag of +2c & 3.
static std::optional<std::array<float, 3>> scanned_position(uint32_t handle) {
  uintptr_t list{}, entity{}, behavior{};
  uint32_t count{}, found{}, flags{};
  const uint32_t index = (handle >> 8) & 0xffff;
  std::array<float, 3> at{};
  if (!handle || !read_at(entity_list_global, list) || !list ||
      !read_at(entity_count_global, count) || index >= count ||
      !read_at(list + index * 16ull, found) || ((found ^ handle) & 0xffffff00) ||
      !read_at(list + index * 16ull + 8, entity) || !entity || !read_at(entity + 0x2c, flags) ||
      (flags & 3) || !read_at(entity + 0x60, behavior) || !behavior ||
      !read_at(behavior + 0x50, at) ||
      !std::all_of(at.begin(), at.end(), [](float v) { return std::isfinite(v); }))
    return std::nullopt;
  return at;
}
// What the Scanner finds from where the player stands, while the scan she asked
// for runs; null at any other time.
static json scan_result(const neur::PodSlot &pod, const std::array<float, 4> &player) {
  const auto nonce = scan_nonce.load();
  if (!build || !nonce || !runs_program(pod, neur::scanner))
    return nullptr;
  const std::array<float, 3> from{player[0], player[1], player[2]};
  const auto items = neur::hidden_items(
      exe_base + build->hidden_items, from,
      [](uintptr_t address, auto &out) { return read_at(address, out); }, scanned_position);
  static uint64_t logged{};
  if (std::exchange(logged, nonce) != nonce)
    log_line("scan nonce=" + std::to_string(nonce) + " hidden_items=" +
             (items ? std::to_string(items->count) : std::string("unreadable")));
  if (!items)
    return nullptr;
  return {{"nonce", nonce},
          {"hidden_items", items->count},
          {"nearest", items->nearest
                          ? goal_json(neur::view_of(*items->nearest, from, camera_axes()))
                          : json(nullptr)}};
}
// Bullets recycle quickly, so remember each one's shooter from the last pass.
static std::unordered_map<uint32_t, uint32_t> bullet_shooters;
// Whose attack the player's last hit came from: the player's hit handler
// (474fb0) stores the hitter at +103a0; a bullet leads to its shooter
// (+da0), a weapon to its owner (+c80), a part to its body.
static uint32_t attacker_of(uint32_t handle) {
  for (int depth = 0; handle && depth < 3; ++depth) {
    const auto behavior = behavior_for_handle(handle);
    if (!behavior) {
      const auto found = bullet_shooters.find(handle);
      handle = found == bullet_shooters.end() ? 0 : found->second;
      continue;
    }
    const auto type = behavior_type(behavior);
    if (is_em_base(behavior) || neur::animal_class(type) != neur::Animal::none)
      return handle;
    const bool bullet = type == ".?AVBehaviorBullet@@";
    const bool weapon = type.find("Weapon") != std::string::npos || type.starts_with(".?AVBehaviorWp");
    const bool part = type.starts_with(".?AVEm");
    uint32_t next{};
    if ((!bullet && !weapon && !part) ||
        !read_at(behavior + (bullet ? 0xda0 : weapon ? 0xc80 : neur::part_of), next))
      return 0;
    handle = next;
  }
  return 0;
}
static json last_hit() {
  int32_t seq{};
  uint32_t by{};
  if (!player_valid || !read_at(player_sample.behavior + 0x106ec, seq) || seq < 0 || seq > 7)
    return nullptr;
  read_at(player_sample.behavior + 0x103a0, by);
  const auto attacker = attacker_of(by);
  std::unordered_map<uint32_t, uint32_t> shooters;
  for (const auto &e : entity_samples) {
    uint32_t shooter{};
    if (e.type == ".?AVBehaviorBullet@@" && read_at(e.behavior + 0xda0, shooter) && shooter)
      shooters.emplace(e.handle, shooter);
  }
  bullet_shooters = std::move(shooters);
  return {{"seq", seq},
          {"by", attacker ? json(creature_id(attacker)) : json(nullptr)}};
}
static bool neuro_bullet(uint32_t handle) {
  std::lock_guard<std::mutex> lock(neuro_bullet_mutex);
  return handle && std::find(neuro_bullets.begin(), neuro_bullets.end(), handle) !=
                       neuro_bullets.end();
}
struct KillCredit {
  uint32_t handle{};
  const char *by{};
  const char *program{}; // what of Neuro's did it besides her gun, or null
};
static std::unordered_set<uint32_t> credited_kills;
static std::deque<KillCredit> kills;
static std::vector<uint32_t> pod_beams; // read once for each snapshot
static void sample_pod_beams() {
  pod_beams.clear();
  if (!player_valid)
    return;
  for (const auto &pod : owned_pods(player_sample.behavior))
    if (uint32_t beam{}; read_at(pod.at + 0x1cf0, beam) && beam)
      pod_beams.push_back(beam);
}
static bool last_hit_on(uintptr_t machine, neur::HitRecord &hit) {
  return read_at(machine + 0x280a4, hit.type) && read_at(machine + 0x280d0, hit.flags) &&
         read_at(machine + 0x28104, hit.hitbox) && read_at(machine + 0x28108, hit.direct);
}
static neur::MoveWatch move_watch; // sampled for each snapshot
static void watch_move() {
  uint32_t action{};
  if (player_valid)
    read_at(player_sample.behavior + 0x670, action);
  move_watch.sample(action, now_ms());
}
// The program of Neuro's that landed this hit, or null.
static const neur::ProgramInfo *neuro_program(const neur::HitRecord &hit) {
  const auto id = neur::program_of(hit, player_valid ? player_sample.handle : 0,
                                   move_watch.program());
  std::lock_guard<std::mutex> lock(program_state_mutex);
  return program_launches.recent(id, now_ms()) ? neur::program_info(id) : nullptr;
}
// The partner android: the player's buddy handle, as the game's own buddy getter
// 7bc040 reads it. 0 without one.
static uint32_t partner_handle() {
  uint32_t buddy{};
  return player_valid && read_at(player_sample.behavior + 0x1647c, buddy) ? buddy : 0;
}
static void watch_running_programs() {
  bool decoy = false;
  const auto pods = owned_pods(player_valid ? player_sample.behavior : 0);
  std::lock_guard<std::mutex> lock(program_state_mutex);
  for (const auto &pod : pods) {
    const auto program = player_pod_program(pod.at);
    program_launches.running(program, now_ms());
    decoy |= program == neur::decoy && program_launches.recent(program, now_ms());
  }
  her_decoy.store(decoy);
}
// Who landed the killing blow on machines that died in range. EmBase's hit
// handler (5859f0) copies the record of each accepted hit, and it freezes at death.
static void credit_kills() {
  watch_running_programs();
  if (!player_valid)
    return;
  const bool exploding = android::explosion_is_hers();
  // The human can also blow up the machine that 9S steers, which leaves no record of a hit.
  uint32_t steered{};
  if (!controlling_machine(player_sample.behavior) ||
      !read_at(player_sample.behavior + 0x12a6c, steered))
    steered = 0;
  for (const auto &e : entity_samples) {
    // The game reuses a dead machine's exact handle for a new one; forget the
    // old credit once the handle is alive again.
    if (e.health > 0 && credited_kills.erase(e.handle))
      std::erase_if(kills,
                    [&](const auto &kill) { return kill.handle == machine_name(e.handle); });
    // Only the enemy base class keeps that record. Nobody gets the credit for the parts that
    // count as creatures.
    const bool part = neur::creature_of_its_own(false, e.object_id);
    if (e.health > 0 || !(part || is_em_base(e.behavior)) ||
        credited_kills.contains(e.handle))
      continue;
    float squared = 0;
    for (int i = 0; i < 3; ++i)
      squared += (e.position[i] - player_sample.position[i]) *
                 (e.position[i] - player_sample.position[i]);
    neur::HitRecord hit;
    if (!in_range(e.handle, squared) || !(part || last_hit_on(e.behavior, hit)))
      continue;
    if (credited_kills.size() > 1024)
      credited_kills.clear();
    credited_kills.insert(e.handle);
    if (const auto other = other_body(e.handle))
      credited_kills.insert(other);
    const char *by{}, *program{};
    if (part) {
      by = "other";
    } else if (destroyed_by_hack(e.handle) || destroyed_by_hack(other_body(e.handle))) {
      by = "human";
    } else if (steered && machine_name(e.handle) == machine_name(steered)) {
      by = "other";
    } else if (steered && machine_name(hit.direct) == machine_name(steered)) {
      by = "human"; // through the machine that 9S steers
    } else if (exploding && !hit.shot()) {
      by = "neuro";
      program = "self-destruct";
    } else {
      const auto *launched = neuro_program(hit);
      // Without the bullet hook Neuro's Pod A/C shots look like the human's.
      const bool hers = neuro_bullet(hit.hitbox) ||
                        (neur::flight_unit_shot(hit) && current_order().leased(now_ms()));
      const neur::Shot shot{hers,
                            std::ranges::find(pod_beams, hit.hitbox) != pod_beams.end(),
                            now_ms() < neuro_fire_until.load(), bullet_hook_installed};
      by = neur::killer(hit, player_sample.handle, partner_handle(),
                        launched ? launched->id : 0, shot);
      program = launched ? launched->name : nullptr;
    }
    kills.push_back({machine_name(e.handle), by, program});
    if (kills.size() > 16)
      kills.pop_front();
  }
}
// The human's perfect dodges, counted for the bridge.
static neur::DodgeWatch dodge_watch;
static uint64_t perfect_dodges{}, last_moment_poll{};
static void watch_moments() {
  // Snapshots stop while the bridge is away; a dodge from before the gap is
  // not the one the next sample sees.
  const auto now = now_ms();
  if (now - last_moment_poll > 500)
    dodge_watch.reset();
  last_moment_poll = now;
  uint32_t action{};
  if (player_valid && read_at(player_sample.behavior + 0x670, action) &&
      dodge_watch.update(action))
    ++perfect_dodges;
}
struct Incoming {
  int interceptable{}, unstoppable{};
  uint32_t shooter{};
};
// Enemy shots near the android, and the machine behind the ones heading at it.
// The bullet hook takes its targets from the list this publishes; the interceptable
// count gates the intercept order.
static Incoming sample_threats() {
  Incoming counts;
  std::vector<std::pair<float, Threat>> found;
  std::vector<uint32_t> shooters;
  if (player_valid) {
    const auto chest = chest_of(player_sample.position);
    for (const auto &e : entity_samples) {
      neur::OrbFields fields;
      neur::Vec3 position, step;
      if (e.type != ".?AVBehaviorBullet@@" || !read_orb(e.behavior, fields, position, step))
        continue;
      const auto offset = neur::sub(position, chest);
      const float distance = std::sqrt(neur::dot(offset, offset));
      const auto kind = neur::classify_orb(fields, distance);
      if (kind == neur::OrbClass::ignore || !(distance < neur::threat_range))
        continue;
      const auto approach = neur::approach(position, step, chest);
      bool threat = approach && neur::threatens(*approach, distance);
      float eta = approach ? approach->eta : neur::threat_frames;
      uint32_t homing{};
      float homing_frames{};
      if (!threat && read_at(e.behavior + 0xda4, homing) &&
          homing == player_sample.handle && read_at(e.behavior + 0xe38, homing_frames) &&
          homing_frames > 0) {
        threat = true;
        const float speed = std::sqrt(neur::dot(step, step));
        eta = speed > 0 ? distance / speed : neur::threat_frames;
      }
      if (threat) {
        uint32_t shooter{};
        shooters.push_back(read_at(e.behavior + 0xda0, shooter) ? attacker_of(shooter) : 0);
      }
      if (kind == neur::OrbClass::unstoppable) {
        ++counts.unstoppable;
        continue;
      }
      ++counts.interceptable;
      Threat t{e.handle};
      if (read_at(e.behavior + 0x1520, t.spawn))
        found.emplace_back(neur::shot_order(threat, eta, distance), t);
    }
  }
  counts.shooter = neur::dominant_shooter(shooters);
  std::sort(found.begin(), found.end(),
            [](const auto &a, const auto &b) { return a.first < b.first; });
  if (found.size() > 16)
    found.resize(16);
  const auto now = now_ms();
  std::lock_guard<std::mutex> lock(threat_mutex);
  threats.clear();
  for (const auto &[eta, t] : found)
    threats.push_back(t);
  std::erase_if(threat_reserved, [now](const auto &entry) { return entry.second <= now; });
  return counts;
}
static neur::Attacking attacking(const EntitySample &e) {
  if (e.animal != neur::Animal::none)
    return e.animal_attacking;
  return neur::attacking_player(e.aggression, e.combat_mode, e.combat_target_known,
                                 e.combat_target == player_sample.handle);
}
static bool reported_creature(const EntitySample &e, float &distance) {
  if (!player_valid || e.body_part || (!e.type.starts_with(".?AVEm") && !wildlife(e)) ||
      e.health <= 0 || e.health > 10000000 || (e.flags & 3))
    return false;
  float squared = 0;
  for (int i = 0; i < 3; ++i) {
    const float delta = e.position[i] - player_sample.position[i];
    squared += delta * delta;
  }
  distance = std::sqrt(squared);
  return in_range(e.handle, squared);
}
