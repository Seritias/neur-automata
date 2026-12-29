// The adapter's log, and the helpers that reach into the game: its memory, creatures, flags,
// windows, Pods and code. dinput8.cpp includes it once, after shared_state.hpp.

static void log_line(const std::string &s) {
  std::lock_guard<std::mutex> lock(log_mutex);
  if (log_file) {
    SYSTEMTIME t{};
    GetLocalTime(&t);
    fprintf(log_file, "%04u-%02u-%02u %02u:%02u:%02u.%03u %s\n", t.wYear, t.wMonth, t.wDay,
            t.wHour, t.wMinute, t.wSecond, t.wMilliseconds, s.c_str());
    fflush(log_file);
  }
}
static std::string hex(uintptr_t v) {
  std::ostringstream o;
  o << "0x" << std::hex << v;
  return o.str();
}
static std::string creature_id(uint32_t handle) {
  return "e-" + hex(machine_name(handle)).substr(2);
}
static uint64_t now_ms() { return GetTickCount64(); }
// Byte length of the longest prefix of at most `limit` bytes that does not
// split a UTF-8 sequence (JSON serialization rejects broken sequences).
static size_t utf8_prefix(const std::string &value, size_t limit) {
  if (value.size() <= limit)
    return value.size();
  while (limit > 0 && (static_cast<unsigned char>(value[limit]) & 0xc0) == 0x80)
    --limit;
  return limit;
}
static void copy_observation(char *target, size_t capacity,
                             const std::string &value) {
  const auto size = utf8_prefix(value, capacity - 1);
  memcpy(target, value.data(), size);
  target[size] = 0;
}
static void observe_text(uint32_t caller_rva, const std::string &value,
                         const char *outcome, const std::string &dialogue_id) {
  if (!record_observations) return;
  neur::Observation event;
  event.seq = ++native_observation_seq;
  event.tick_ms = now_ms();
  event.caller_rva = caller_rva;
  copy_observation(event.text, sizeof(event.text), value);
  copy_observation(event.outcome, sizeof(event.outcome), outcome);
  copy_observation(event.dialogue_id, sizeof(event.dialogue_id), dialogue_id);
  observations.try_push(event);
}
// Hooks run on game threads: an exception must never unwind into game code.
static std::atomic<uint64_t> hook_errors{};
static void note_hook_error(const char *where) noexcept {
  if (hook_errors.fetch_add(1) < 8) {
    try {
      log_line(std::string("hook error in ") + where);
    } catch (...) {
    }
  }
}
static std::wstring module_dir() {
  wchar_t buf[MAX_PATH]{};
  GetModuleFileNameW(self_module, buf, MAX_PATH);
  std::wstring path(buf);
  return path.substr(0, path.find_last_of(L"\\/"));
}
template <class T> static bool read_at(uintptr_t addr, T &out) {
  SIZE_T copied{};
  return addr &&
         ReadProcessMemory(GetCurrentProcess(),
                           reinterpret_cast<const void *>(addr), &out,
                           sizeof(T), &copied) &&
         copied == sizeof(T);
}
static bool read_bytes(uintptr_t addr, void *out, size_t size) {
  SIZE_T copied{};
  return addr && size &&
         ReadProcessMemory(GetCurrentProcess(),
                           reinterpret_cast<const void *>(addr), out, size,
                           &copied) &&
         copied == size;
}
template <class T> static bool write_at(uintptr_t addr, const T &value) {
  SIZE_T copied{};
  return WriteProcessMemory(GetCurrentProcess(), reinterpret_cast<void *>(addr),
                            &value, sizeof(T), &copied) &&
         copied == sizeof(T);
}
static std::string behavior_type(uintptr_t behavior) {
  uintptr_t vtable{}, locator{};
  int32_t type_rva{};
  char name[96]{};
  if (!read_at(behavior, vtable) || !read_at(vtable - 8, locator) ||
      !read_at(locator + 12, type_rva) || type_rva <= 0 ||
      static_cast<size_t>(type_rva) + 0x30 >= exe_size ||
      !read_bytes(exe_base + type_rva + 0x10, name, sizeof(name)))
    return {};
  name[sizeof(name) - 1] = '\0';
  return name;
}
static bool is_pl0000(uintptr_t behavior) {
  const auto type = behavior_type(behavior);
  return type == ".?AVPl0000@@" || type == ".?AUPl0000@@";
}
// The game's own record of the android that the human plays, 0 when it cannot be read.
static uint32_t played_handle() {
  uint32_t handle{};
  return build && read_at(exe_base + build->played, handle) ? handle : 0;
}
// What the chips add to an android's base maximum HP at +85c.
static int32_t max_hp_bonus(uintptr_t android) {
  int32_t bonus{};
  return read_at(android + 0x16948, bonus) && bonus >= 0 && bonus < 10000000 ? bonus : 0;
}
// Em-looking names include objects that do not inherit EmBase. Verify the
// MSVC class hierarchy before reading its larger AI structure. Cache by vtable,
// which is immutable for this executable, not by recycled entity address.
static bool derives_em_base(uintptr_t vtable) {
  uintptr_t locator{};
  auto in_image = [](uint32_t rva, size_t size) {
    return rva > 0 && size < exe_size && rva <= exe_size - size;
  };
  uint32_t hierarchy{}, count{}, bases{};
  if (read_at(vtable - 8, locator) && locator >= exe_base &&
      locator < exe_base + exe_size - 20 &&
      read_at(locator + 16, hierarchy) && in_image(hierarchy, 16) &&
      read_at(exe_base + hierarchy + 8, count) && count > 0 && count <= 128 &&
      read_at(exe_base + hierarchy + 12, bases) && in_image(bases, count * 4)) {
    for (uint32_t i = 0; i < count; ++i) {
      uint32_t descriptor{}, type{};
      char name[32]{};
      if (read_at(exe_base + bases + i * 4ull, descriptor) &&
          in_image(descriptor, 4) && read_at(exe_base + descriptor, type) &&
          in_image(type, 16 + sizeof(name)) &&
          read_bytes(exe_base + type + 16, name, sizeof(name))) {
        name[sizeof(name) - 1] = 0;
        if (!strcmp(name, ".?AVEmBase@@"))
          return true;
      }
    }
  }
  return false;
}
static bool is_em_base(uintptr_t behavior) {
  static std::unordered_map<uintptr_t, bool> classes;
  uintptr_t vtable{};
  if (!build || !read_at(behavior, vtable) ||
      vtable < exe_base + 8 || vtable >= exe_base + exe_size)
    return false;
  // The bridge's thread asks for every entity, and the game's thread at the end of a hack.
  static std::mutex mutex;
  std::lock_guard<std::mutex> lock(mutex);
  if (const auto found = classes.find(vtable); found != classes.end())
    return found->second;
  const bool derived = derives_em_base(vtable);
  classes.emplace(vtable, derived);
  return derived;
}
static uintptr_t behavior_for_handle(uint32_t handle) {
  uintptr_t list{}, entity{}, behavior{};
  uint32_t count{}, found{};
  const uint32_t index = (handle >> 8) & 0xffff;
  if (!handle || !read_at(entity_list_global, list) || !list ||
      !read_at(entity_count_global, count) || index >= count || count > 65536 ||
      !read_at(list + index * 16ull, found) ||
      ((found ^ handle) & 0xffffff00) ||
      !read_at(list + index * 16ull + 8, entity) || !entity ||
      !read_at(entity + 0x48, behavior))
    return 0;
  return behavior;
}
// A bullet moves +df0 times its frame time (+c80) times its speed scale
// (+e58) each frame (5e6310).
static bool step_scale(uintptr_t b, float &scale) {
  float dt{}, speed{};
  if (!read_at(b + 0xc80, dt) || !read_at(b + 0xe58, speed))
    return false;
  scale = dt * speed;
  return std::isfinite(scale) && scale >= 0 && scale <= 10;
}
// Enemy shots are aimed at the android's chest, about 1 m above its origin.
static neur::Vec3 chest_of(const std::array<float, 4> &origin) {
  return {origin[0], origin[1] + 1.0f, origin[2]};
}
// An enemy shot's fields, its position, and its movement per frame.
static bool read_orb(uintptr_t b, neur::OrbFields &o, neur::Vec3 &position,
                     neur::Vec3 &step) {
  std::array<float, 4> position4{};
  float scale{};
  if (!read_at(b + 0xdc8, o.side) || o.side != 0 || !read_at(b + 0x674, o.state) ||
      o.state != 1 || !read_at(b + 0xc84, o.kind) || !read_at(b + 0xdc0, o.attack_type) ||
      !read_at(b + 0x10a8, o.hp) || !read_at(b + 0x1678, o.yellow) ||
      !read_at(b + 0x11b0, o.range_gate) || !read_at(b + 0x1670, o.shoot_range) ||
      !read_at(b + 0x50, position4) || !read_at(b + 0xdf0, step) || !step_scale(b, scale))
    return false;
  uintptr_t receiver{}, owner{};
  int32_t receivers{};
  std::array<uint32_t, 4> allow{}, deny{};
  if (read_at(b + 0x1050, receivers) && receivers >= 1 && read_at(b + 0x1048, receiver) &&
      receiver && read_at(receiver + 0x260, owner) && owner == b &&
      read_at(receiver + 0x2c8, allow) && read_at(receiver + 0x2d8, deny)) {
    o.allow0 = allow[0];
    o.deny0 = deny[0];
    o.allow_any = allow[0] | allow[1] | allow[2] | allow[3];
  }
  for (int i = 0; i < 3; ++i) {
    position[i] = position4[i];
    step[i] *= scale;
    if (!std::isfinite(position[i]) || !std::isfinite(step[i]))
      return false;
  }
  return true;
}
// Creatures that fight as a boss without the bar, from each snapshot.
static std::array<std::atomic<uint32_t>, 4> bosses_without_bar{};
// The other bodies of the two bosses that the bar tracks, from each snapshot.
static std::array<std::atomic<uint32_t>, 2> boss_bodies{};
// The big boss bar shows while +280 is set and
// tracks up to two bosses by handle.
static bool boss(uint32_t handle) {
  uint64_t gauge{};
  std::array<uint32_t, 2> bosses{};
  for (const auto &other : bosses_without_bar)
    if (handle && other.load() == handle)
      return true;
  return handle && build &&
         read_at(exe_base + build->boss_bar + 0x280, gauge) && gauge &&
         read_at(exe_base + build->boss_bar + 0x274, bosses) &&
         neur::on_boss_bar(handle, bosses, {boss_bodies[0].load(), boss_bodies[1].load()});
}
// Set from each snapshot, like gameplay_now.
static std::atomic<bool> flying_now{};
// Creatures farther than this are left out, except a boss under the boss bar:
// an Engels's root stands over 80 m from the platforms it is fought from.
static bool in_range(uint32_t handle, float squared) {
  const float range = flying_now.load() ? neur::flight::flight_creature_range
                                        : neur::flight::world_creature_range;
  return squared <= range * range || boss(handle);
}
static bool truck_drives(uintptr_t truck) {
  uint32_t action{};
  return read_at(truck + neur::shot_object::action, action) &&
         action == neur::shot_object::driving;
}
// Whether a shot at the steel frame or Emil's truck would do something now.
static bool shot_object_in_reach(uintptr_t player) {
  const auto object = behavior_for_handle(shot_object_handle.load());
  if (!object)
    return false;
  if (behavior_type(object) != neur::shot_object::emils_truck) {
    uint32_t in_reach{};
    return read_at(object + neur::shot_object::steel_frame_in_reach, in_reach) && in_reach;
  }
  std::array<float, 4> at{}, from{};
  return truck_drives(object) && read_at(object + 0x50, at) && read_at(player + 0x50, from) &&
         std::hypot(at[0] - from[0], at[1] - from[1], at[2] - from[2]) <=
             neur::shot_object::truck_reach;
}
static bool target_stands(uint32_t handle, uintptr_t behavior) {
  uint32_t health = 0x858;
  if (handle == shot_object_handle.load()) {
    if (behavior_type(behavior) == neur::shot_object::emils_truck)
      return truck_drives(behavior);
    health = neur::shot_object::steel_frame_hp;
  }
  int32_t hp{};
  return read_at(behavior + health, hp) && hp > 0;
}
static bool target_position(uint32_t handle, uintptr_t player,
                            std::array<float, 4> &position) {
  if (!build)
    return false;
  const auto behavior = behavior_for_handle(handle);
  uintptr_t entity{};
  uint32_t flags{}, actual_handle{};
  std::array<float, 4> origin{};
  if (!behavior || !read_at(behavior + 0x610, entity) || !entity ||
      !read_at(entity + 0x30, actual_handle) ||
      ((actual_handle ^ handle) & 0xffffff00) ||
      !read_at(entity + 0x2c, flags) || (flags & 3) ||
      !target_stands(handle, behavior) || !read_at(behavior + 0x50, position) ||
      !read_at(player + 0x50, origin))
    return false;
  float squared = 0;
  for (int i = 0; i < 3; ++i) {
    if (!std::isfinite(position[i]) || !std::isfinite(origin[i]))
      return false;
    const float delta = position[i] - origin[i];
    squared += delta * delta;
  }
  if (!in_range(handle, squared))
    return false;
  if (!neur::read_lockon_point(exe_base, *build, entity, position,
                                [](uintptr_t address, auto &value) {
                                  return read_at(address, value);
                                }))
    return false;
  uintptr_t current_entity{};
  return behavior_for_handle(handle) == behavior &&
         read_at(behavior + 0x610, current_entity) && current_entity == entity &&
         read_at(entity + 0x30, actual_handle) &&
         !((actual_handle ^ handle) & 0xffffff00);
}
// The live NPC dialogue panel is allocated for speech and choices, then
// cleared on close. Pausing retains it, so this is independent of input ticks.
static bool conversation_open() {
  uintptr_t panel{};
  return build &&
         read_at(exe_base + build->message_manager + 0x378, panel) && panel != 0;
}
// The same for the novel window, which has a second panel for the screen after a load.
static bool novel_open() {
  std::array<uintptr_t, 2> panels{};
  return build && read_at(exe_base + build->novel_window + 0x378, panels) &&
         (panels[0] || panels[1]);
}
// The same for the Pods' window.
static bool pod_talk_open() {
  uintptr_t panel{};
  return build && read_at(exe_base + build->pod_talk_window + 0x378, panel) && panel;
}
// Whether the game shows a text screen, a talk of the Pods or an ending's credits. The
// player's update stands still then, as in a pause.
static bool text_screen_open() {
  uint32_t phase{};
  return novel_open() || pod_talk_open() ||
         (build && read_at(exe_base + build->phase, phase) && neur::endings::shows_ending(phase));
}
// How long the last frame took: 1 at 60 frames a second, 2 at 30. The game's timers go by it.
static float frame_time() {
  float time{};
  return build && read_at(exe_base + build->frame_time, time) && time > 0 && time < 10 ? time : 1;
}
static neur::GameFlags read_game_flags() {
  neur::GameFlags f;
  if (!build)
    return f;
  f.read = read_at(exe_base + build->flags_sta, f.sta) &&
           read_at(exe_base + build->flags_stop, f.stop) &&
           read_at(exe_base + build->flags_stop2, f.stop2) &&
           read_at(exe_base + build->flags_game, f.game) &&
           read_at(exe_base + build->game_mode, f.game_mode) &&
           read_at(exe_base + build->scene_state, f.scene_state) &&
           read_at(exe_base + build->continue_state, f.continue_state) &&
           read_at(exe_base + build->area, f.area);
  return f;
}
// 9S remote-controlling a hacked machine (Pl0000 +12a68; the machine's
// handle is at +12a6c).
static bool controlling_machine(uintptr_t player) {
  uint32_t controlling{};
  return read_at(player + 0x12a68, controlling) && controlling != 0;
}
// The character the story lets the human walk as, or 0. 71f590 begins it in one of two ways.
// The android keeps the input and is moved along with the character (+12aa4 and the handle at
// +12aa8, cleared by 488d70), or it is hidden without input (+10b64, +164e8, undone by 702dd0).
static uint32_t character_played(uintptr_t player) {
  uint32_t along{}, local{}, handle{};
  if (read_at(player + 0x12aa4, along) && along)
    read_at(player + 0x12aa8, handle);
  else if (read_at(player + 0x10b64, local) && !local)
    read_at(player + 0x164e8, handle);
  return behavior_for_handle(handle) ? handle : 0;
}
// Creation code assigns +15b60/+15b64 only for a validated BehaviorFlightUnit. In a shooting
// section only the handle is set.
static bool has_flight_unit(uintptr_t android) {
  uint32_t handle{};
  if (!build || !android || !read_at(android + 0x15b64, handle))
    return false;
  const auto unit = behavior_for_handle(handle);
  return unit && behavior_type(unit) == ".?AVBehaviorFlightUnit@@";
}
static bool piloting_flight_unit(uintptr_t player) {
  uint32_t attached{};
  return player && read_at(player + 0x15b60, attached) && attached && has_flight_unit(player);
}
// Set from each snapshot; the bridge-control path uses the latest classification.
static std::atomic<bool> gameplay_now{};
static neur::PodInputSources input_sources(uintptr_t player) {
  if (!build)
    return {};
  return neur::read_pod_input_sources(
      player, [](uintptr_t address, auto &value) { return read_at(address, value); });
}
// The Pod behind a handle, or 0.
static uintptr_t pod_behind(uint32_t handle) {
  const auto pod = behavior_for_handle(handle);
  return pod && behavior_type(pod) == ".?AVBehaviorFunnel@@" ? pod : 0;
}
static std::optional<bool> scene_flag(uint32_t flag);
// Whether the player has found this Pod. One whose flag cannot be read counts as found.
static bool pod_found(neur::PodType type) {
  const auto flag = neur::found_flag(type);
  return !flag || scene_flag(flag).value_or(true);
}
static bool adam_eve_hidden() {
  return scene_flag(neur::adam_eve_hidden_flag).value_or(false);
}
static bool hidden_speaker(std::string_view code) {
  return (code == "adam" || code == "eve") && adam_eve_hidden();
}
static std::vector<neur::PodSlot> owned_pods(uintptr_t player) {
  return neur::pod_slots(
             player, local_handle.load(),
             [](uintptr_t address, auto &value) { return read_at(address, value); }, pod_behind,
             pod_found)
      .value_or(std::vector<neur::PodSlot>{});
}
// The Pod in slot `index`, or one with a null `at`.
static neur::PodSlot pod_in(const std::vector<neur::PodSlot> &pods, uint32_t index) {
  for (const auto &pod : pods)
    if (pod.index == index)
      return pod;
  return {};
}
static neur::PodSlot pod_of(const std::vector<neur::PodSlot> &pods, neur::PodType type) {
  for (const auto &pod : pods)
    if (pod.type == type)
      return pod;
  return {};
}
static neur::PodSlot active_pod(uintptr_t player, const std::vector<neur::PodSlot> &pods) {
  uint32_t index{};
  return read_at(player + 0x10820, index) ? pod_in(pods, index) : neur::PodSlot{};
}
static uintptr_t selected_word(const neur::PodSlot &pod) {
  return pod.at ? pod.at | static_cast<uintptr_t>(static_cast<int>(pod.type) + 1) : 0;
}
static std::vector<int> parse_pattern(const char *s) {
  std::vector<int> out;
  std::istringstream in(s);
  std::string byte;
  while (in >> byte)
    out.push_back(byte == "?"
                      ? -1
                      : static_cast<int>(strtoul(byte.c_str(), nullptr, 16)));
  return out;
}
static std::vector<uintptr_t> scan_text(uintptr_t start, size_t length,
                                        const char *pattern) {
  const auto bytes = parse_pattern(pattern);
  std::vector<uintptr_t> found;
  if (bytes.empty() || bytes.size() > length)
    return found;
  std::vector<uint8_t> memory(length);
  if (!read_bytes(start, memory.data(), length))
    return found;
  const auto *p = memory.data();
  for (size_t i = 0; i + bytes.size() <= length; ++i) {
    size_t j = 0;
    for (; j < bytes.size(); ++j)
      if (bytes[j] >= 0 && p[i + j] != bytes[j])
        break;
    if (j == bytes.size())
      found.push_back(start + i);
  }
  return found;
}
static bool code_is(uintptr_t address, std::span<const uint8_t> expected) {
  std::vector<uint8_t> actual(expected.size());
  return read_bytes(address, actual.data(), actual.size()) &&
         std::equal(actual.begin(), actual.end(), expected.begin());
}
template <size_t N> static bool code_matches(const neur::code::Check<N> &check) {
  return code_is(exe_base + build->*check.site, check.bytes);
}
static bool calls_copy_vec4(uint32_t site) {
  return code_is(exe_base + site, neur::code::call(site, build->copy_vec4));
}
static bool code_matches(uint32_t rva, const char *expected) {
  const auto pattern = parse_pattern(expected);
  std::vector<uint8_t> code(pattern.size());
  if (!read_bytes(exe_base + rva, code.data(), code.size()))
    return false;
  for (size_t i = 0; i < pattern.size(); ++i)
    if (pattern[i] >= 0 && code[i] != pattern[i])
      return false;
  return true;
}
// A function of the game, to call it.
template <class F> static F game(uint32_t rva) { return reinterpret_cast<F>(exe_base + rva); }
