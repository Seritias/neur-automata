// Pod programs: whether one can start, the press that lends the Pod another program, and
// Neuro's target for the one she launched. Also when a switch of Pods, a taunt or the light
// can work. dinput8.cpp includes it once, after game_memory.hpp.

// The game stops the charge's sound or effect with it wherever it clears the latch.
using ChargeStop = void(WINAPI *)(void *);
static ChargeStop charge_stop{};
// What a press of a kit program needs from the game, see KitPress.
struct KitGame {
  static uintptr_t entry(uint32_t type) {
    return exe_base + build->equipped_programs + type * 4ull;
  }
  std::optional<uint32_t> read(uint32_t type) const {
    uint32_t id{};
    return read_at(entry(type), id) ? std::optional(id) : std::nullopt;
  }
  bool write(uint32_t type, uint32_t id) const {
    if (write_at(entry(type), id))
      return true;
    log_line("program table: Pod type " + std::to_string(type) + " not written");
    return false;
  }
  neur::ProgramLatch latch(uintptr_t player) const {
    neur::ProgramLatch latch;
    read_at(player + 0x15ea0, latch.set);
    read_at(player + 0x15ea8, latch.id);
    return latch;
  }
  uint32_t selected(uintptr_t player) const {
    return static_cast<uint32_t>(active_pod(player, owned_pods(player)).type);
  }
  void let_go(uintptr_t player) const {
    for (const uint32_t offset : {0x738, 0x73c}) {
      uint32_t word{};
      if (read_at(player + 0xca0 + offset, word) && (word & neur::button::program))
        write_at(player + 0xca0 + offset, word & ~neur::button::program);
    }
  }
  // As the game does it when it drops a press, with stop_charge() for the rest of it. It
  // takes the program off the Pod three frames later.
  void clear_latch(uintptr_t player) {
    charging = player;
    write_at(player + 0x15ea0, uint32_t{});
    write_at(player + 0x15ea8, uint32_t{});
    log_line("program latch cleared");
  }
  // The game's function waits for its list of effects, so none of our locks may be held.
  void stop_charge(uintptr_t player) {
    if (charging.exchange(0) == player && player && charge_stop)
      charge_stop(reinterpret_cast<void *>(player));
  }

private:
  std::atomic<uintptr_t> charging{}; // whose latch was cleared
};
static KitGame kit_game;
static neur::KitPress kit_press;
static std::atomic<bool> kit_ready{}; // its functions are hooked and charge_stop is known
// The id of the program the human equipped on a Pod type, 0 for none.
static std::optional<uint32_t> equipped_id(neur::PodType pod) {
  const auto type = static_cast<uint32_t>(pod);
  if (!build || type > 2)
    return std::nullopt;
  return kit_press.equipped(kit_game, type);
}
// The program equipped on a Pod, or null.
static const neur::ProgramInfo *equipped_program(const neur::PodSlot &pod) {
  const auto id = pod.at ? equipped_id(pod.type) : std::nullopt;
  return id ? neur::program_info(*id) : nullptr;
}
// A Pod's program cooldown pair is over (498e70).
static bool cooled_down(uintptr_t player, uint32_t slot) {
  float total{}, remaining{};
  return slot < 3 && read_at(player + 0x16a30 + slot * 8ull, total) &&
         read_at(player + 0x16a34 + slot * 8ull, remaining) &&
         neur::program::cooldown_ready(total, remaining);
}
static bool cooling_down(uintptr_t player, uint32_t slot) {
  float remaining{};
  return slot < 3 && read_at(player + 0x16a34 + slot * 8ull, remaining) && remaining > 0;
}
static neur::flight::FlightState flight_state(uintptr_t player) {
  neur::flight::PlayerFields fields;
  uint32_t index{};
  if (!build || !player ||
      !read_at(player + 0x16a50, fields.shooting_section) ||
      !read_at(player + 0x15b60, fields.free_flight) ||
      !read_at(player + 0x670, fields.action) ||
      !read_at(player + 0x1784c, fields.program_blocker) ||
      !read_at(player + 0x1752c, fields.burst_lock) || !read_at(player + 0x10820, index))
    return {};
  fields.cooled_down = cooled_down(player, index);
  return neur::flight::state(fields);
}
static ProgramKind program_kind(const neur::GameFlags &flags) {
  return neur::flying(flags) ? ProgramKind::flight_burst : ProgramKind::pod_program;
}
struct ProgramAction {
  uint32_t id{};
  const char *name{};
};
static std::optional<ProgramAction> program_action(ProgramKind kind, const neur::PodSlot &pod) {
  if (kind == ProgramKind::flight_burst)
    return ProgramAction{0, "Missile burst"};
  const auto *program = equipped_program(pod);
  if (!program) return std::nullopt;
  return ProgramAction{program->id, program->name};
}
static bool program_ready(ProgramKind kind, uintptr_t player, const neur::PodSlot &pod) {
  if (kind == ProgramKind::flight_burst)
    return flight_state(player).burst_ready;
  // The game takes no program while another one is pressed or charges (+15ea0). A
  // scan of hers makes way for the program she asks for next.
  uint32_t blocker{}, latch{};
  int32_t active_program{};
  return equipped_program(pod) && read_at(player + 0x15ea0, latch) &&
         (latch == 0 || scan_latched.load()) &&
         read_at(pod.at + 0x39b4, active_program) && active_program == -1 &&
         read_at(player + 0x1784c, blocker) && blocker == 0 && cooled_down(player, pod.index);
}
static bool runs_program(const neur::PodSlot &pod, uint32_t id) {
  int32_t running{};
  return pod.at && read_at(pod.at + 0x39b4, running) && running == static_cast<int32_t>(id);
}
// The game's last launch of a pressed program and how many there were. program_launch
// says so when it launches one. The latch does not: it clears on a drop as well.
struct ProgramLaunched {
  uint32_t id{};
  uint64_t count{};
};
static std::mutex program_launched_mutex;
static ProgramLaunched program_launched;
static ProgramLaunched last_program_launch() {
  std::lock_guard<std::mutex> lock(program_launched_mutex);
  return program_launched;
}
static bool launched_since_press(const ProgramAttempt &attempt) {
  const auto last = last_program_launch();
  return last.count > attempt.launches && last.id == attempt.program_id;
}
// The game launched it. The burst is the player's own action.
static bool program_started(const ProgramAttempt &attempt, uintptr_t player) {
  if (attempt.kind == ProgramKind::flight_burst) {
    uint32_t action{};
    return (read_at(player + 0x670, action) && action == neur::flight::action_burst) ||
           cooling_down(player, attempt.pod.index);
  }
  // The Scanner runs from the press on, and is launched only when it ends.
  if (attempt.program_id == neur::scanner)
    return runs_program(attempt.pod, neur::scanner);
  if (kit_ready.load())
    return launched_since_press(attempt);
  uint32_t latch{1}; // without the hook, the best sign there is
  return read_at(player + 0x15ea0, latch) && !latch &&
         (runs_program(attempt.pod, attempt.program_id) ||
          cooling_down(player, attempt.pod.index));
}
// The lease covers the program button and the Pod-switch buttons right now.
static bool program_lease(const neur::Order &order, uintptr_t player) {
  return enable_pod_control && input_hook_installed && !conversation_open() && order.epoch &&
         order.leased(now_ms()) && player && input_sources(player).program &&
         neur::injection_allowed(read_game_flags());
}
static void drop_program_aim(uint64_t nonce) {
  for (auto &aim : program_aims)
    if (aim && aim->nonce == nonce)
      aim.reset();
}
static void reject_program(const char *reason) {
  if (!program_attempt.pending()) return;
  program_attempt.status = ProgramStatus::rejected;
  program_attempt.reason = reason;
  drop_program_aim(program_attempt.nonce);
  publish_program_feedback();
  log_line("program nonce=" + std::to_string(program_attempt.nonce) +
           " rejected=" + reason);
}
static void end_switch(ProgramStatus status, const char *reason = "") {
  switch_attempt.status = status;
  switch_attempt.reason = reason;
  publish_switch_feedback();
  log_line("switch nonce=" + std::to_string(switch_attempt.high_water) + " to Pod " +
           neur::pod_name(switch_attempt.pod) + ": " + (*reason ? reason : "done") + " after " +
           std::to_string(switch_attempt.mover.presses) + " presses");
}
// Whether the game keeps the Pod still because of a person, asked on the game's thread.
using PersonNear = uint32_t(WINAPI *)(void *);
static std::atomic<PersonNear> person_near{};
static std::atomic<bool> beside_person{};
static void watch_person(uintptr_t player) {
  static uint64_t next{};
  const auto test = person_near.load();
  if (!test || now_ms() < next)
    return;
  next = now_ms() + 100;
  beside_person = test(reinterpret_cast<void *>(player)) != 0;
}
// Why the game takes no program at all right now, or null.
static const char *program_lock(uintptr_t player, const neur::GameFlags &flags) {
  neur::ProgramLock lock{.beside_person = beside_person.load(), .game = flags.game};
  read_at(player + 0x670, lock.action);
  read_at(player + 0x12aec, lock.riding);
  read_at(player + 0x16d18, lock.limits);
  read_at(player + 0x16600, lock.off_for);
  for (const auto field : {0x12aa4, 0x165fc, 0x17678}) {
    uint32_t set{};
    lock.scripted |= read_at(player + field, set) && set;
  }
  return neur::program_lock(lock);
}
static neur::fishing::Line fishing_line(uintptr_t player, const neur::PodSlot &pod) {
  neur::fishing::Line line, none;
  int32_t missed{};
  if (!read_at(player + 0x670, line.action) || line.action != neur::fishing::player_action ||
      !pod.at || !read_at(player + 0x674, line.step) || !read_at(pod.at + 0x3e24, line.state) ||
      !read_at(pod.at + 0x3e84, line.left) || !read_at(pod.at + 0x3ebc, missed))
    return none;
  line.missed = missed != 0;
  return line;
}
static void end_taunt(ProgramStatus status, const char *reason = "") {
  taunt_attempt.status = status;
  taunt_attempt.reason = reason;
  publish_taunt_feedback();
  log_line("taunt nonce=" + std::to_string(taunt_attempt.high_water) + ": " +
           (*reason ? reason : "done") + " after " +
           std::to_string(taunt_attempt.flashes.frame) + " frames");
}
// Whether the player update would leave the light on (43ecf0).
static bool light_usable(uintptr_t player, const neur::PodSlot &active) {
  int32_t forced_off{};
  uint32_t shown{}, move_mode{};
  return read_at(player + 0x174b4, forced_off) && forced_off <= 0 &&
         read_at(active.at + 0x5c0, shown) && (shown & 1) &&
         read_at(active.at + 0x3dc0, move_mode) && !move_mode;
}
// What the game's own Pod-switch test reads.
static neur::SwitchFacts switch_facts(uintptr_t player, const std::vector<neur::PodSlot> &pods,
                                      const neur::PodSlot &active, const neur::GameFlags &flags) {
  neur::SwitchFacts f;
  read_at(player + 0x15ea0, f.latch);
  read_at(player + 0x670, f.action);
  read_at(player + 0x884, f.action_flags);
  read_at(player + 0x12a68, f.controlling);
  read_at(player + 0x12aa4, f.state_12aa4);
  read_at(player + 0x16d18, f.limits);
  f.sta = flags.sta;
  read_at(active.at + 0x3dc0, f.move_mode);
  f.scanning = runs_program(active, neur::scanner);
  for (const auto &pod : pods) {
    float error{};
    f.pod_error |= read_at(pod.at + 0x1894, error) && error > 0;
  }
  return f;
}
using UpdateR010 = void (WINAPI *)(void *);
using CopyVec4 = __m128 (WINAPI *)(void *, const void *);
static UpdateR010 original_update_r010{};
static CopyVec4 original_copy_vec4{};
struct LaserAimScope {
  std::array<float, 4> point{};
  uint32_t copies{};
  uint8_t sites{};
};
static thread_local LaserAimScope *laser_scope{};
// Pod B's beam (BehaviorPodLaser) ends 100 m along the Pod's forward axis. Its
// update copies that raw end once (Addresses::beam_copy_call) before
// smoothing toward it and hit-testing along it; the start sits 0x20 bytes below
// the copied vector in that frame ([rsp+0x60] vs [rbp-0x80]).
struct BeamAimScope {
  std::array<float, 4> point{}, pod{};
  bool applied{};
};
static thread_local BeamAimScope *beam_scope{};
struct ScopedLaserAim {
  LaserAimScope *previous;
  explicit ScopedLaserAim(LaserAimScope &scope) : previous(laser_scope) {
    laser_scope = &scope;
  }
  ~ScopedLaserAim() { laser_scope = previous; }
  ScopedLaserAim(const ScopedLaserAim &) = delete;
  ScopedLaserAim &operator=(const ScopedLaserAim &) = delete;
};
// Her target for the program that a Pod updates, during that update.
struct ProgramScope {
  uint32_t target{};
  std::array<float, 4> point{};
  uint32_t sites{}; // which of the game's looks for an aim it answered, see AimSite
};
static thread_local ProgramScope *program_scope{};
// Bits of `sites`, after one for each of Addresses::program_lockon_calls.
enum AimSite : uint32_t {
  bomb_site = 1u << 9,
  volt_site = 1u << 10,
  hammer_site = 1u << 11,
};
static bool charged_beam_aim(const void *shared_aim, std::array<float, 4> &point) noexcept;
static __m128 WINAPI copy_vec4_hook(void *dst, const void *src) {
  // RVA of the call that led here; the returns are identified by it.
  const auto call = reinterpret_cast<uintptr_t>(__builtin_return_address(0)) -
                    neur::code::call_size - exe_base;
  if (call == build->beam_copy_call) {
    if (auto *beam = beam_scope) {
      auto *end = static_cast<float *>(const_cast<void *>(src));
      if (neur::aim_beam(end - 8, end, beam->point.data(), beam->pod.data()))
        beam->applied = true;
    }
    return original_copy_vec4(dst, src);
  }
  if (call == build->charged_beam_copy) {
    std::array<float, 4> point{};
    return original_copy_vec4(dst, charged_beam_aim(src, point) ? point.data() : src);
  }
  if (call == build->bomb_aim_copy) {
    auto *scope = program_scope;
    if (scope)
      scope->sites |= bomb_site;
    return original_copy_vec4(dst, scope ? scope->point.data() : src);
  }
  const auto &sites = build->r010_copy_calls;
  if (call < sites.front() || call > sites.back())
    return original_copy_vec4(dst, src);
  const auto found = std::find(sites.begin(), sites.end(), call);
  if (found == sites.end())
    return original_copy_vec4(dst, src);
  auto *scope = laser_scope;
  if (scope) {
    ++scope->copies;
    scope->sites |= static_cast<uint8_t>(1u << (found - sites.begin()));
  }
  return original_copy_vec4(dst, scope ? scope->point.data() : src);
}
// The calls that KitPress lends the entry for.
using ProgramPress = void(WINAPI *)(void *);
using ProgramLaunch = uint64_t(WINAPI *)(void *);
using ProgramUpdate = void(WINAPI *)(void *);
using PodScanning = uint32_t(WINAPI *)(void *);
static ProgramPress original_program_press{};
static ProgramLaunch original_program_launch{};
static ProgramUpdate original_program_update{};
static PodScanning original_pod_scanning{};
// Her press of a Pod program that is not over: its request, 0 for none, and whether it
// still charges. The game may launch it before the input hook has seen that a pause has
// begun or that she no longer wants it, and it reads a masked button as one that is up.
static std::atomic<uint64_t> pressed_nonce{};
static std::atomic<uintptr_t> pressed_on{};
static std::atomic<bool> program_charges{};
static bool may_launch(uintptr_t player) {
  const auto nonce = pressed_nonce.load();
  if (!nonce || player != pressed_on.load())
    return true;
  const auto order = current_order();
  return !program_charges.load() && order.program_nonce == nonce &&
         player == local_behavior.load() && program_lease(order, player);
}
// An android that the human stopped playing while a program of hers was under way on it.
// Its own update takes the press back, or its latch would stay and block every program.
static std::atomic<uintptr_t> left_behind{};
static void take_press_back(uintptr_t player) {
  auto expected = player;
  if (!left_behind.compare_exchange_strong(expected, 0))
    return;
  write_at(player + 0xca0 + 0x780, uint32_t{});
  if (kit_game.latch(player).set)
    kit_game.clear_latch(player), kit_game.stop_charge(player);
}
static void WINAPI program_press_hook(void *player) {
  bool called = false;
  try {
    take_press_back(reinterpret_cast<uintptr_t>(player));
    kit_press.press(kit_game, reinterpret_cast<uintptr_t>(player), [&] {
      called = true;
      original_program_press(player);
    });
  } catch (...) {
    note_hook_error("program press");
  }
  if (!called) {
    kit_game.let_go(reinterpret_cast<uintptr_t>(player)); // whose press it is stays unknown
    original_program_press(player);
  }
}
static uint64_t WINAPI program_launch_hook(void *player) {
  uint64_t launched{};
  try {
    const auto at = reinterpret_cast<uintptr_t>(player);
    if (!may_launch(at))
      return 0;
    const auto id = kit_game.latch(at).id;
    launched = kit_press.launch(kit_game, at, [&] { return original_program_launch(player); });
    if (launched && at == local_behavior.load()) {
      std::lock_guard<std::mutex> lock(program_launched_mutex);
      program_launched = {id, program_launched.count + 1};
    }
  } catch (...) {
    note_hook_error("program launch");
  }
  return launched;
}
// The program that one of the player's Pods runs, 0 for none and for any other Pod.
static uint32_t player_pod_program(uintptr_t pod) {
  uint32_t owner{}, program{};
  return read_at(pod + 0xc80, owner) && owner && owner == local_handle.load() &&
                 read_at(pod + 0x39b4, program) && neur::program_info(program)
             ? program : 0;
}
static uint32_t WINAPI pod_scanning_hook(void *pod) {
  try {
    return kit_press.running(kit_game, player_pod_program(reinterpret_cast<uintptr_t>(pod)),
                             [&] { return original_pod_scanning(pod); });
  } catch (...) {
    note_hook_error("Pod scanning");
  }
  return original_pod_scanning(pod);
}
// The aim of Neuro's program that this Pod is firing. Under program_state_mutex.
static ProgramAim *program_aim_for(uintptr_t pod, uint32_t program) {
  for (auto &aim : program_aims)
    if (aim && aim->program_id == program && aim->pod.at == pod)
      return &*aim;
  uint32_t owner{};
  for (auto &aim : program_aims)
    if (aim && aim->program_id == program && aim->charged && read_at(pod + 0xc80, owner) &&
        owner == local_handle.load())
      return &*aim;
  return nullptr;
}
// Brings it up to date, or returns null when it has no target or has ended. A target that
// has gone leaves its last point. Under program_state_mutex.
static ProgramAim *live_aim(ProgramAim *aim, const neur::Order &order) {
  if (!aim || !aim->target || aim->epoch != order.epoch ||
      aim->player != local_behavior.load() || !program_lease(order, aim->player))
    return nullptr;
  std::array<float, 4> point{};
  if (target_position(aim->target, aim->player, point))
    aim->point = point;
  aim->point[3] = 1.0f;
  return aim;
}
static void update_r010_unguarded(void *raw_pod, bool &called) {
  const auto pod = reinterpret_cast<uintptr_t>(raw_pod);
  const auto order = current_order();
  std::optional<ProgramAim> bound;
  std::array<float, 4> before{}, after{};
  bool diagnose{};
  {
    std::lock_guard<std::mutex> state_lock(program_state_mutex);
    if (const auto *aim = live_aim(program_aim_for(pod, 1), order)) {
      bound = *aim;
      diagnose = dump_entity_state && aim->sites_seen != 0x7f &&
                 read_at(aim->player + 0x12800, before);
    }
  }
  if (!bound) { called = true; original_update_r010(raw_pod); return; }
  LaserAimScope scope{bound->point};
  ScopedLaserAim bound_scope(scope);
  called = true;
  original_update_r010(raw_pod);
  if (diagnose && scope.copies && read_at(bound->player + 0x12800, after)) {
    uint8_t first_sites{};
    {
      std::lock_guard<std::mutex> state_lock(program_state_mutex);
      auto &aim = program_aims[bound->pod.index];
      if (aim && aim->epoch == bound->epoch && aim->nonce == bound->nonce) {
        first_sites = scope.sites & ~aim->sites_seen;
        aim->sites_seen |= scope.sites;
      }
    }
    if (first_sites) {
      const auto &sites = build->r010_copy_calls;
      json first = json::array();
      for (size_t i = 0; i < sites.size(); ++i)
        if (first_sites & (1u << i))
          first.push_back(hex(sites[i] + neur::code::call_size));
      log_line("R010 scoped aim " + json{{"nonce", bound->nonce},
          {"target", hex(bound->target)}, {"point", scope.point},
          {"copies", scope.copies}, {"first_returns", first},
          {"player_aim_before", before},
          {"player_aim_after", after}}.dump());
    }
  }
}
static void WINAPI update_r010_hook(void *raw_pod) {
  bool called = false;
  try {
    update_r010_unguarded(raw_pod, called);
    return;
  } catch (...) {
    note_hook_error("R010 update");
  }
  if (!called)
    original_update_r010(raw_pod);
}
// The other programs that aim. While the game updates one of hers, its looks for the
// human's lock-on, the shared aim point and Volt's search get her target instead.
// Nothing else reads the lock-on there, and the lock-on itself does not change.
using LockonComponent = void *(WINAPI *)(const uint32_t *);
using EntitySearch = void *(WINAPI *)(void *, const float *, const float *, float, float, uint32_t,
                                      const void *, int32_t, int32_t);
using SkillHandUpdate = void(WINAPI *)(void *);
static LockonComponent original_lockon_component{};
static EntitySearch original_entity_search{};
static SkillHandUpdate original_skill_hand_update{};
static void *WINAPI lockon_component_hook(const uint32_t *handle) {
  const auto call = reinterpret_cast<uintptr_t>(__builtin_return_address(0)) -
                    neur::code::call_size - exe_base;
  const auto &calls = build->program_lockon_calls;
  if (call < calls.front() || call > calls.back() || !program_scope)
    return original_lockon_component(handle);
  const auto found = std::find(calls.begin(), calls.end(), call);
  if (found == calls.end())
    return original_lockon_component(handle);
  program_scope->sites |= 1u << (found - calls.begin());
  return original_lockon_component(&program_scope->target);
}
// Volt asks for the entity closest to the middle of the picture. For hers the game looks
// around her target, with its own range. If it does not find that one, it picks one itself.
// The point is read again here, as the search reads it, because the one in the scope can be
// a frame old and the searched angle is narrow.
static void *WINAPI entity_search_hook(void *entities, const float *toward, const float *origin,
                                       float range, float angle, uint32_t kind,
                                       const void *ignored, int32_t count, int32_t rays) {
  const auto call = reinterpret_cast<uintptr_t>(__builtin_return_address(0)) -
                    neur::code::call_size - exe_base;
  std::array<float, 4> point{};
  if (call == build->volt_search_call && program_scope &&
      target_position(program_scope->target, local_behavior.load(), point)) {
    alignas(16) const auto line =
        neur::search_line({origin[0], origin[1], origin[2]}, point);
    auto *entity = original_entity_search(entities, line.data(), origin, range,
                                          neur::search_angle, kind, ignored, count, rays);
    uint32_t found{};
    if (entity && read_at(reinterpret_cast<uintptr_t>(entity) + 0x30, found) &&
        !((found ^ program_scope->target) & 0xffffff00)) {
      program_scope->sites |= volt_site;
      return entity;
    }
  }
  return original_entity_search(entities, toward, origin, range, angle, kind, ignored, count,
                                rays);
}
// Says once for each of a program's looks for an aim what it was given.
static void note_aim(const ProgramAim &bound, uint32_t sites) {
  uint32_t first{};
  {
    std::lock_guard<std::mutex> state_lock(program_state_mutex);
    auto &aim = program_aims[bound.pod.index];
    if (aim && aim->epoch == bound.epoch && aim->nonce == bound.nonce) {
      first = sites & ~aim->sites_seen;
      aim->sites_seen |= sites;
    }
  }
  if (!first)
    return;
  uint32_t lock_on{};
  read_at(bound.player + 0x1ae0, lock_on);
  log_line("program aim " + json{{"program", bound.program_id}, {"nonce", bound.nonce},
                                 {"target", hex(bound.target)}, {"point", bound.point},
                                 {"human_target", hex(lock_on)}, {"sites", hex(first)}}.dump());
}
static std::optional<ProgramAim> bound_aim(uintptr_t pod, uint32_t program) {
  if (!program_aim_installed || neur::aiming(program) != neur::Aiming::at_target)
    return std::nullopt;
  const auto order = current_order();
  std::lock_guard<std::mutex> state_lock(program_state_mutex);
  const auto *aim = live_aim(program_aim_for(pod, program), order);
  return aim ? std::optional(*aim) : std::nullopt;
}
static void WINAPI program_update_hook(void *raw_pod) {
  bool called = false;
  try {
    const auto pod = reinterpret_cast<uintptr_t>(raw_pod);
    const auto program = player_pod_program(pod);
    const auto bound = bound_aim(pod, program);
    ProgramScope scope;
    if (bound) {
      scope.target = bound->target;
      scope.point = bound->point;
    }
    kit_press.running(kit_game, program, [&] {
      struct Scoped {
        explicit Scoped(ProgramScope *scope) { program_scope = scope; }
        ~Scoped() { program_scope = nullptr; }
      } scoped(bound ? &scope : nullptr);
      called = true;
      original_program_update(raw_pod);
    });
    if (bound)
      note_aim(*bound, scope.sites);
  } catch (...) {
    note_hook_error("program update");
  }
  if (!called)
    original_program_update(raw_pod);
}
// The aim of the Pod whose Hammer this hand is.
static std::optional<ProgramAim> hand_aim(uintptr_t hand) {
  uintptr_t entity{};
  uint32_t own{};
  if (!read_at(hand + 0x610, entity) || !entity || !read_at(entity + 0x30, own) || !own)
    return std::nullopt;
  for (const auto &pod : owned_pods(local_behavior.load())) {
    uint32_t held{};
    if (pod.at && read_at(pod.at + 0x3a88, held) && held && !((held ^ own) & 0xffffff00))
      return bound_aim(pod.at, neur::hammer);
  }
  return std::nullopt;
}
// Hammer's hand stands where the android stands and strikes in the android's direction.
// Hers strikes toward her target instead. The game takes the hand's three angles from the
// android's matrix, where an android that faces -z has half a turn in the other two, so
// all three are set. Its last step here builds the hand's matrix from its position and
// angles, so it is done once more.
static void WINAPI skill_hand_update_hook(void *raw_hand) {
  original_skill_hand_update(raw_hand);
  try {
    const auto hand = reinterpret_cast<uintptr_t>(raw_hand);
    uint32_t owner{}, state{};
    std::array<float, 4> at{};
    if (!program_aim_installed || !read_at(hand + 0x830, owner) || !owner ||
        owner != local_handle.load() || !read_at(hand + 0x864, state) || (state & 0x100) ||
        !read_at(hand + 0x50, at))
      return;
    const auto bound = hand_aim(hand);
    const auto yaw = bound ? neur::yaw_to(at, bound->point) : std::nullopt;
    uintptr_t vtable{}, build_matrix{};
    if (!yaw || !read_at(hand, vtable) || !read_at(vtable + 8, build_matrix) || !build_matrix ||
        !write_at(hand + 0x90, std::array<float, 3>{0, *yaw, 0}))
      return;
    reinterpret_cast<SkillHandUpdate>(build_matrix)(raw_hand);
    note_aim(*bound, hammer_site);
  } catch (...) {
    note_hook_error("Hammer's hand");
  }
}
