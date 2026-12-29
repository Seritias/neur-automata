// Where the gun, beams and bullets of Neuro's Pod aim, the enemy shots she can shoot down, and
// what the Pod can see. dinput8.cpp includes it once, after program_hooks.hpp.

static bool aim_allowed(uintptr_t pod, const neur::Order &command) {
  uint32_t owner{};
  const auto selected = selected_pod();
  return enable_pod_control && neur::aims_independently(selected.type) && command.fire &&
         command.leased(now_ms()) && pod && pod == selected.at &&
         read_at(pod + 0xc80, owner) && owner == local_handle.load() &&
         input_sources(local_behavior.load()).primary;
}
static bool neuro_aim(uintptr_t pod, std::array<float, 4> &point) {
  const auto command = current_order();
  return command.target && aim_allowed(pod, command) &&
         target_position(command.target, local_behavior.load(), point);
}
// Whether this enemy shot still flies near the android and the gun can destroy it.
static bool shot_in_reach(const Threat &t, const neur::Vec3 &chest, neur::Vec3 &position,
                          neur::Vec3 &step) {
  const auto orb = behavior_for_handle(t.handle);
  neur::OrbFields fields;
  neur::Vec3 spawn;
  if (!orb || !read_orb(orb, fields, position, step) || !read_at(orb + 0x1520, spawn) ||
      spawn != t.spawn)
    return false;
  const auto offset = neur::sub(position, chest);
  return neur::classify_orb(fields, std::sqrt(neur::dot(offset, offset))) ==
         neur::OrbClass::interceptable;
}
// Read every frame: the bridge's fire order is up to a few snapshots old, and a shot
// fired after the last enemy shot is gone would fly where the human aims.
static bool any_shot_in_reach() {
  std::array<float, 4> player_position{};
  if (!read_at(local_behavior.load() + 0x50, player_position))
    return false;
  const auto chest = chest_of(player_position);
  std::vector<Threat> listed;
  {
    std::lock_guard<std::mutex> lock(threat_mutex);
    listed = threats;
  }
  neur::Vec3 position, step;
  return std::any_of(listed.begin(), listed.end(), [&](const Threat &t) {
    return shot_in_reach(t, chest, position, step);
  });
}
// The first enemy shot of `threats` that a shot from `muzzle` can meet, where, and in
// how many frames. Shots with an earlier Pod shot on its way come after the others.
// Returns the shot's handle, or 0.
static uint32_t intercept_point(uintptr_t pod, const neur::Vec3 &muzzle, float speed,
                                std::array<float, 4> &point, float &frames) {
  const auto command = current_order();
  std::array<float, 4> player_position{};
  if (!command.intercept || !aim_allowed(pod, command) ||
      !read_at(local_behavior.load() + 0x50, player_position))
    return 0;
  const auto chest = chest_of(player_position);
  const auto now = now_ms();
  std::vector<Threat> candidates;
  {
    std::lock_guard<std::mutex> lock(threat_mutex);
    candidates = threats;
    std::stable_partition(candidates.begin(), candidates.end(), [now](const Threat &t) {
      const auto found = threat_reserved.find(t.handle);
      return found == threat_reserved.end() || found->second <= now;
    });
  }
  for (const auto &t : candidates) {
    neur::Vec3 position, step;
    if (!shot_in_reach(t, chest, position, step))
      continue;
    const auto lead = neur::lead_point(muzzle, speed, position, step);
    if (!lead)
      continue;
    const auto path = neur::sub(*lead, muzzle);
    frames = std::sqrt(neur::dot(path, path)) / speed;
    point = {(*lead)[0], (*lead)[1], (*lead)[2], 1.0f};
    return t.handle;
  }
  return 0;
}
// Claim an enemy shot until the Pod bullet sent at it should have arrived.
static void claim_threat(uint32_t handle, float frames) {
  std::lock_guard<std::mutex> lock(threat_mutex);
  threat_reserved[handle] =
      now_ms() + static_cast<uint64_t>(frames * frame_time() * 1000 / 60) + 100;
}
static bool taunt_aim(uintptr_t pod, std::array<float, 4> &point) {
  uint32_t owner{};
  const auto target = taunt_target.load();
  // Only the input hook clears the target, and in a scene it does not run.
  return target && current_order().leased(now_ms()) && pod && pod == selected_pod().at &&
         read_at(pod + 0xc80, owner) && owner == local_handle.load() &&
         target_position(target, local_behavior.load(), point);
}
// Where the Pod turns when that is Neuro's to say. The human's own shots keep their aim.
static bool neuro_turns(void *pod_ptr, std::array<float, 4> &point) {
  const auto pod = reinterpret_cast<uintptr_t>(pod_ptr);
  return neuro_aim(pod, point) || taunt_aim(pod, point);
}
static uintptr_t WINAPI pod_aim_point_hook(void *pod_ptr, const void *native) {
  std::array<float, 4> point{};
  if (neuro_turns(pod_ptr, point)) {
    point[3] = 1.0f;
    ++aimed_frames;
    return original_pod_aim_point(pod_ptr, point.data());
  }
  return original_pod_aim_point(pod_ptr, native);
}
static uintptr_t WINAPI pod_aim_entity_hook(void *pod_ptr, const void *entity) {
  std::array<float, 4> point{};
  if (neuro_turns(pod_ptr, point)) {
    point[3] = 1.0f;
    ++aimed_frames;
    return original_pod_aim_point(pod_ptr, point.data());
  }
  return original_pod_aim_entity(pod_ptr, entity);
}
using LaserUpdate = void(WINAPI *)(void *);
static LaserUpdate original_laser_update{};
static std::atomic<bool> beam_hook_installed{};
// Neuro's target for the beams of the selected Pod, when that is an owned Pod B.
static bool pod_b_aim(uintptr_t pod, std::array<float, 4> &point) {
  const auto command = current_order();
  const auto player = local_behavior.load();
  uint32_t type{}, owner{};
  return enable_pod_control && command.target && command.fire &&
         command.leased(now_ms()) && pod &&
         read_at(pod + 0x187c, type) && type == 1 &&
         read_at(pod + 0xc80, owner) && owner == local_handle.load() &&
         input_sources(player).primary && target_position(command.target, player, point);
}
// The same for the beam that the Pod holds.
static bool beam_aim(uintptr_t laser, std::array<float, 4> &point,
                     std::array<float, 4> &pod_position) {
  const auto pod = selected_pod().at;
  uint32_t handle{};
  return pod && read_at(pod + 0x1cf0, handle) && handle &&
         behavior_for_handle(handle) == laser && read_at(pod + 0x50, pod_position) &&
         pod_b_aim(pod, point);
}
// A charged beam is sixteen shots, one a frame. The game sends each at the aim point that
// the human's camera and lock-on give the android.
static bool charged_beam_aim(const void *shared_aim, std::array<float, 4> &point) noexcept {
  try {
    if (reinterpret_cast<uintptr_t>(shared_aim) != local_behavior.load() + 0x12800 ||
        !pod_b_aim(selected_pod().at, point))
      return false;
    point[3] = 1.0f;
    ++aimed_frames;
    return true;
  } catch (...) {
    note_hook_error("Pod B charged beam");
    return false;
  }
}
static void WINAPI laser_update_hook(void *raw_laser) {
  bool called = false;
  try {
    std::array<float, 4> point{}, pod_position{};
    if (beam_aim(reinterpret_cast<uintptr_t>(raw_laser), point, pod_position)) {
      BeamAimScope scope{point, pod_position};
      struct Restore {
        BeamAimScope *previous = beam_scope;
        ~Restore() { beam_scope = previous; }
      } restore;
      beam_scope = &scope;
      called = true;
      original_laser_update(raw_laser);
      if (scope.applied)
        ++aimed_frames;
      return;
    }
  } catch (...) {
    note_hook_error("Pod B beam");
  }
  if (!called)
    original_laser_update(raw_laser);
}
// The Decoy shoots on its own, with bullets like those of the gun. It stands apart from
// the other Pods, so a bullet of its starts nearest to it.
static bool from_her_decoy(const std::array<float, 4> &bullet) {
  if (!her_decoy.load())
    return false;
  uintptr_t nearest{};
  float least = 3;
  for (const auto &pod : owned_pods(local_behavior.load())) {
    std::array<float, 4> at{};
    if (!read_at(pod.at + 0x50, at))
      continue;
    const float distance =
        std::hypot(at[0] - bullet[0], at[1] - bullet[1], at[2] - bullet[2]);
    if (distance < least) {
      least = distance;
      nearest = pod.at;
    }
  }
  return nearest && player_pod_program(nearest) == neur::decoy;
}
// Ordinary Pod bullets retain the human aim even when the Pod turns elsewhere.
// Redirect each newly emitted local gun bullet once, preserving its speed.
// Generation handles and a near-muzzle check exclude old/in-flight projectiles.
static uintptr_t bullet_update_unguarded(void *bullet_ptr, uintptr_t &result_out,
                                         bool &called) {
  const auto result = result_out = original_bullet_update(bullet_ptr);
  called = true;
  const auto bullet = reinterpret_cast<uintptr_t>(bullet_ptr);
  uintptr_t entity{}, vtable{};
  uint32_t handle{}, shooter{}, kind{}, model{}, attack_type{}, state{}, variant{};
  std::array<float, 3> velocity{};
  std::array<float, 4> position{}, muzzle{}, target{};
  const auto [pod, pod_kind] = selected_pod();
  if (!read_at(bullet, vtable) || vtable != exe_base + build->bullet_vtable ||
      !read_at(bullet + 0x610, entity) || !entity ||
      !read_at(entity + 0x30, handle) ||
      behavior_for_handle(handle) != bullet ||
      !read_at(bullet + 0xda0, shooter) || !shooter || shooter != local_handle.load() ||
      !read_at(bullet + 0xc84, kind) ||
      !read_at(bullet + 0x5b8, model) || model != 0x40002 ||
      !read_at(bullet + 0xdc0, attack_type) || !read_at(bullet + 0xdc4, variant) ||
      !read_at(bullet + 0x674, state) || !neur::pod_shot(kind, attack_type, variant, state) ||
      !read_at(bullet + 0xdf0, velocity) ||
      !read_at(bullet + 0x50, position) || !pod ||
      !read_at(pod + 0x50, muzzle))
    return result;
  bool first{};
  {
    static std::mutex mutex;
    static std::array<uint32_t, 65536> generations{};
    std::lock_guard<std::mutex> lock(mutex);
    auto &seen = generations[(handle >> 8) & 0xffff];
    first = seen != handle;
    seen = handle;
  }
  if (!first || (!applied_fire && !(attack_type == 0 && from_her_decoy(position))))
    return result;
  {
    // Every shot fired under Neuro's lease is hers, redirected or not.
    std::lock_guard<std::mutex> lock(neuro_bullet_mutex);
    neuro_bullets[neuro_bullet_next++ % neuro_bullets.size()] = handle;
  }
  if (!applied_fire)
    return result; // the Decoy aims its own shots
  if (conversation_open() || !neur::input_recent(now_ms(), last_player_input.load()))
    return result;
  float scale{}, orb_frames{};
  if (!step_scale(bullet, scale) || scale <= 0)
    scale = 1;
  const float launch = std::sqrt(velocity[0] * velocity[0] + velocity[1] * velocity[1] +
                                 velocity[2] * velocity[2]) * scale;
  const uint32_t orb =
      attack_type == 0 && launch > 0
          ? intercept_point(pod, {position[0], position[1], position[2]}, launch, target,
                            orb_frames)
          : 0;
  // Under the rule `bullets` a target in the order is the Laser's, not the gun's.
  if (orb || (!current_order().intercept && neuro_aim(pod, target))) {
    float speed2{}, distance2{}, muzzle2{};
    std::array<float, 3> direction{};
    for (int i = 0; i < 3; ++i) {
      direction[i] = target[i] - position[i];
      speed2 += velocity[i] * velocity[i];
      distance2 += direction[i] * direction[i];
      const auto delta = position[i] - muzzle[i];
      muzzle2 += delta * delta;
    }
    const auto steering = neur::steering(pod_kind, kind, attack_type, speed2);
    if (std::isfinite(speed2) && steering != neur::Steering::none &&
        std::isfinite(distance2) && distance2 > 0.01f &&
        std::isfinite(muzzle2) && muzzle2 < 9) {
      const auto factor = std::sqrt(speed2 / distance2);
      for (auto &v : direction)
        v *= factor;
      // The game derives world velocity (+df0) from local velocity (+e00)
      // through +c0 each update. +100 is its inverse, verified against live
      // vectors. Changing only +df0 is overwritten before flight continues.
      std::array<float, 16> inverse{};
      std::array<float, 4> local{};
      bool finite = read_at(bullet + 0x100, inverse);
      for (int i = 0; i < 3; ++i) {
        for (int k = 0; k < 3; ++k)
          local[i] += direction[k] * inverse[k * 4 + i];
        finite &= std::isfinite(local[i]);
      }
      if (finite && write_at(bullet + 0xe00, local) &&
          write_at(bullet + 0xdf0, direction)) {
        // The game gives each missile a machine that the human's camera sees, and the
        // missile turns to it in flight. +db0 is where it flies without a machine.
        if (steering == neur::Steering::homing)
          if (const auto order = current_order(); order.target)
            write_at(bullet + 0xdb0, target) && write_at(bullet + 0xda4, order.target);
        const auto count = ++redirected_bullets;
        if (orb) {
          claim_threat(orb, orb_frames);
          ++intercept_shots;
        }
        if (dump_entity_state && count <= 20)
          log_line("redirected bullet " + json{{"handle", hex(handle)},
              {"shooter", hex(shooter)}, {"position", position},
              {"target", target}, {"before", velocity}, {"after", direction}}.dump());
      }
    }
  }
  return result;
}
static uintptr_t WINAPI bullet_update_hook(void *bullet_ptr) {
  uintptr_t result{};
  bool called = false;
  try {
    return bullet_update_unguarded(bullet_ptr, result, called);
  } catch (...) {
    note_hook_error("bullet update");
  }
  return called ? result : original_bullet_update(bullet_ptr);
}
// Line of sight from the Pod to reported creatures, through the game's own
// bullet collision raycast. The snapshot thread lists the candidates; the
// game thread casts a few per input frame and records the results.
struct LineOfSight {
  uint64_t at{};
  bool blocked{};
};
static std::mutex los_mutex;
static std::unordered_map<uint32_t, LineOfSight> los_results;
static std::vector<uint32_t> los_candidates;
static size_t los_cursor{};
// The collision world exists per scene; +28 marks it initialised and +50 is
// its collider list.
static bool collision_world_ready() {
  uintptr_t world{}, head{};
  int32_t initialised{};
  return read_at(exe_base + build->collision_world, world) && world &&
         read_at(world + 0x28, initialised) && initialised == 1 &&
         read_at(world + 0x50, head) && head;
}
static bool pod_ray(const std::array<float, 4> &a, const std::array<float, 4> &b,
                    bool &blocked) {
  float d[3], length2 = 0;
  for (int i = 0; i < 3; ++i) {
    if (!std::isfinite(a[i]) || !std::isfinite(b[i]))
      return false;
    d[i] = b[i] - a[i];
    length2 += d[i] * d[i];
  }
  const auto cast = game_ray.load();
  const int pieces = neur::ray::pieces(std::sqrt(length2));
  if (!pieces)
    return false;
  neur::ray::Vec4 from{a[0], a[1], a[2], 1.0f};
  for (int k = 1; k <= pieces; ++k) {
    const float t = static_cast<float>(k) / pieces;
    const neur::ray::Vec4 to{a[0] + d[0] * t, a[1] + d[1] * t, a[2] + d[2] * t, 1.0f};
    neur::ray::Hit hit{};
    if (cast(&hit, &from, &to, &neur::ray::pod_bullet)) {
      blocked = true;
      return true;
    }
    from = to;
  }
  blocked = false;
  return true;
}
// Game thread, inside the local player's input frame: the game itself casts
// rays in this same call just before ProcessButtons.
static void cast_visibility_rays(uintptr_t player) {
  const auto pod = selected_pod().at;
  const auto flags = read_game_flags();
  std::array<float, 4> origin{};
  // The flight unit cannot aim, so nothing in flight needs line of sight.
  if (!game_ray.load() || !pod || !collision_world_ready() ||
      !neur::injection_allowed(flags) || neur::flying(flags) || !read_at(pod + 0x50, origin))
    return;
  std::vector<uint32_t> batch;
  {
    std::lock_guard<std::mutex> lock(los_mutex);
    const auto count = los_candidates.size();
    for (size_t i = 0; i < std::min<size_t>(3, count); ++i)
      batch.push_back(los_candidates[(los_cursor + i) % count]);
    los_cursor += batch.size();
  }
  LARGE_INTEGER frequency{}, start{}, now{};
  QueryPerformanceFrequency(&frequency);
  QueryPerformanceCounter(&start);
  for (const auto handle : batch) {
    std::array<float, 4> point{};
    bool blocked{};
    if (!target_position(handle, player, point) || !pod_ray(origin, point, blocked))
      continue;
    {
      std::lock_guard<std::mutex> lock(los_mutex);
      los_results[handle] = {now_ms(), blocked};
    }
    QueryPerformanceCounter(&now);
    if ((now.QuadPart - start.QuadPart) * 10000 > frequency.QuadPart * 3)
      break; // 0.3 ms per frame
  }
}
