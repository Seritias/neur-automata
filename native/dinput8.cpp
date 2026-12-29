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
static HMODULE self_module{};
static HMODULE system_dinput{};
static std::once_flag system_dinput_once;
static std::mutex log_mutex;
static FILE *log_file{};
static std::atomic<bool> running{true};
static std::string session;
static uint64_t sequence{};
static uint64_t last_revision{};
static uint64_t last_control_seq{};
static bool diagnostic_dump{};
static bool enable_pod_control{};
static std::atomic<neur::ray::Cast> game_ray{};
static std::atomic<bool> speaker_hook_installed{};
static std::atomic<bool> laser_hooks_installed{};
static std::atomic<bool> program_aim_installed{}; // the hooks of install_program_aim_hooks
static std::atomic<bool> aim_hook_installed{};
static std::atomic<bool> bullet_hook_installed{};
static std::atomic<bool> input_hook_installed{};
static std::atomic<bool> stance_hook_installed{};
// This build's addresses; null when the adapter does not support it.
static const neur::Addresses *build{};
static bool observe_ui_text{};
static bool record_observations{true};
static neur::ObservationQueue observations;
static std::atomic<uint64_t> native_observation_seq{};
static std::atomic<uint64_t> observation_transport_dropped{};
static uint64_t entity_list_failures{}, entity_descriptor_failures{},
    entity_behavior_failures{}, entity_position_failures{};
static bool dump_entity_state{};
static bool enable_probe{};
static bool player_valid{};
static bool light_on{};
static uintptr_t exe_base{};
static size_t exe_size{};
static std::atomic<uint64_t> connection_number{};
static uintptr_t process_buttons_entry{};
static uintptr_t entity_list_global{};
static uintptr_t entity_count_global{};
static std::atomic<uintptr_t> local_behavior{};
static std::atomic<uint32_t> local_handle{};
static std::atomic<uint32_t> shot_object_handle{}; // of the last snapshot, or 0
// The android that this run of play began with, which names the scene. A script can hand the
// human the other android in the middle of a fight: it is the same play as long as the
// android that was played last still exists.
static uint32_t scene_handle{};
static std::atomic<uint64_t> last_player_input{};
static std::mutex order_mutex;
static neur::Order native_order;
static neur::Order current_order() {
  std::lock_guard<std::mutex> lock(order_mutex);
  return native_order;
}
static void publish_order(const neur::Order &order) {
  std::lock_guard<std::mutex> lock(order_mutex);
  native_order = order;
}
// End the lease: the Pod's buttons and light are the human's again.
static void clear_control() {
  neur::Order none;
  none.epoch = connection_number;
  publish_order(none);
}
// A program is queued until its Pod is the active one and the button goes down,
// charging while the button is held for a charge, and sent from the press or the
// release until the launch shows. A Pod switch goes from queued to activated.
enum class ProgramStatus { idle, queued, charging, sent, activated, rejected };
// What the program button sets off: a Pod's program on foot, the flight unit's
// missile burst in flight.
enum class ProgramKind { pod_program, flight_burst };
struct ProgramAttempt {
  uint64_t epoch{}, nonce{}, revision{};
  neur::PressWait wait; // for the button to go down
  uint64_t launches{}; // the game's launches when the button went down
  uintptr_t player{};
  uint32_t player_handle{}, target{};
  neur::PodSlot pod; // the Pod the program is on; the active one in flight
  ProgramStatus status{ProgramStatus::idle};
  ProgramKind kind{ProgramKind::pod_program};
  std::array<float, 4> point{};
  uint32_t program_id{};
  bool kit{}; // the Pod does not carry it, see KitPress
  neur::Aiming aiming{}; // whether her target takes the place of the program's own aim
  int charge{}; // the level she asked for
  neur::PodSwitch mover;
  neur::PodPress press;
  std::string reason;

  bool pending() const {
    return status == ProgramStatus::queued || status == ProgramStatus::charging ||
           status == ProgramStatus::sent;
  }
};
static ProgramAttempt program_attempt; // Protected by program_state_mutex.
// Neuro's aim for a program that goes at her target, from its press to its end, by Pod
// slot. It outlives the attempt, so another program can be asked for while a beam runs.
struct ProgramAim {
  uint64_t epoch{}, nonce{};
  uintptr_t player{};
  neur::PodSlot pod;
  uint32_t target{}, program_id{}; // no target: the game aims it
  bool charged{}; // the other Pods that run the program fire along with it
  std::array<float, 4> point{};
  uint32_t sites_seen{}; // where it has taken the place of the game's own aim
};
static std::array<std::optional<ProgramAim>, 3> program_aims; // Under program_state_mutex.
// Her request to make another Pod the active one.
struct SwitchAttempt {
  uint64_t epoch{}, high_water{};
  neur::PodType pod{neur::PodType::none};
  ProgramStatus status{ProgramStatus::idle};
  neur::PodSwitch mover;
  std::string reason;
};
static SwitchAttempt switch_attempt; // Under program_state_mutex.
static neur::ProgramLaunches program_launches; // Under program_state_mutex.
// The scan she asked for, from its press to the frame its button is let go.
static neur::ScanHold scan_hold; // Under program_state_mutex.
static std::atomic<uint64_t> scan_nonce{}; // its request, for the snapshot; 0 for none
// The program latch (+15ea0) is that scan's: from its press until the game clears it.
static std::atomic<bool> scan_latched{};
// Her request to taunt: queued until the last flash, then activated.
struct TauntAttempt {
  uint64_t epoch{}, high_water{};
  uintptr_t player{};
  ProgramStatus status{ProgramStatus::idle};
  neur::TauntFlashes flashes;
  std::string reason;
};
static TauntAttempt taunt_attempt; // Under program_state_mutex.
// The creature that the Pod points at during the flashes; 0 leaves it to the game.
static std::atomic<uint32_t> taunt_target{};
static neur::program::WireThrow wire_throw; // Her last Wire. Under program_state_mutex.
static std::mutex program_state_mutex;
static std::mutex program_feedback_mutex;
struct ProgramFeedback {
  uint64_t epoch{}, nonce{};
  ProgramStatus status{ProgramStatus::idle};
  std::string reason;
  int charge{}; // the level a charged program was launched at
  neur::program::WireThrow::Result wire{};
};
// Under program_feedback_mutex.
static ProgramFeedback program_feedback, switch_feedback, taunt_feedback;
static void publish_program_feedback() {
  std::lock_guard<std::mutex> lock(program_feedback_mutex);
  program_feedback = {program_attempt.epoch, program_attempt.nonce, program_attempt.status,
                      program_attempt.reason, program_attempt.press.reached, wire_throw.result};
}
static void publish_switch_feedback() {
  std::lock_guard<std::mutex> lock(program_feedback_mutex);
  switch_feedback = {switch_attempt.epoch, switch_attempt.high_water, switch_attempt.status,
                     switch_attempt.reason};
}
static void publish_taunt_feedback() {
  std::lock_guard<std::mutex> lock(program_feedback_mutex);
  taunt_feedback = {taunt_attempt.epoch, taunt_attempt.high_water, taunt_attempt.status,
                    taunt_attempt.reason};
}
static const char *program_status_name(ProgramStatus s) {
  switch (s) {
  case ProgramStatus::queued: return "queued";
  case ProgramStatus::charging: return "charging";
  case ProgramStatus::sent: return "sent";
  case ProgramStatus::activated: return "activated";
  case ProgramStatus::rejected: return "rejected";
  default: return "idle";
  }
}
static std::atomic<uint64_t> injected_frames{};
static std::atomic<bool> applied_ownership{}, applied_fire{};
// The selected owned Pod and its type (pod+0x187c). The input hook and the
// snapshot both write it, so the two are one word: the type plus one is in the
// low bits of the address, which the game's allocator leaves zero.
struct SelectedPod {
  uintptr_t at{};
  neur::PodType type{neur::PodType::none};
};
static std::atomic<uintptr_t> selected_pod_word{};
static SelectedPod selected_pod() {
  const auto word = selected_pod_word.load(std::memory_order_acquire);
  return {word & ~uintptr_t{3}, static_cast<neur::PodType>(static_cast<int>(word & 3) - 1)};
}
static std::atomic<uint64_t> aimed_frames{};
using PodAimPoint = uintptr_t(WINAPI *)(void *, const void *);
static PodAimPoint original_pod_aim_point{}, original_pod_aim_entity{};
using BulletUpdate = uintptr_t(WINAPI *)(void *);
static BulletUpdate original_bullet_update{};
static std::atomic<uint64_t> redirected_bullets{};
static std::atomic<uint64_t> intercept_shots{};
// Until when Neuro's fire lease was last in use; set on the game thread, so a
// kill credited a snapshot later still knows the beam was hers.
static std::atomic<uint64_t> neuro_fire_until{};
// Bullets this adapter sent toward Neuro's targets, so a kill can be credited
// to her: an enemy's hit record names the bullet that hit it.
static std::mutex neuro_bullet_mutex;
static std::array<uint32_t, 512> neuro_bullets{};
static size_t neuro_bullet_next{};
static std::atomic<bool> her_decoy{}; // a Pod runs a Decoy that she launched
// Enemy shots near the android that the Pod gun can destroy: the ones heading at it,
// soonest first, then the others, nearest first.
// Written by the snapshot thread, read by the bullet hook on the game thread.
struct Threat {
  uint32_t handle{};
  neur::Vec3 spawn{};
};
static std::mutex threat_mutex;
static std::vector<Threat> threats;
static std::unordered_map<uint32_t, uint64_t> threat_reserved; // handle -> until ms
struct EntitySample {
  uintptr_t behavior{};
  uint32_t handle{};
  uint32_t flags{}, object_id{}, behavior_flags{};
  std::string name, type;
  std::array<float, 4> position{};
  int32_t health{}, max_health{};
  uint32_t model{};
  neur::Aggression aggression{neur::Aggression::unknown};
  uint32_t combat_mode{}, combat_target{};
  bool combat_target_known{};
  // Wildlife only (machines use combat_mode and combat_target).
  neur::Animal animal{neur::Animal::none};
  neur::Attacking animal_attacking{neur::Attacking::unknown};
  // Machines only. side_unknown: the ally fields could not be read.
  bool ally{}, side_unknown{};
  bool body_part{};
  std::optional<int> level;
  uint32_t variant{};
  bool shielded{}, carries_shield{};
  bool training{};
  std::optional<neur::Taunt> taunt; // empty when unread, as for every animal
};
static EntitySample player_sample;
static std::vector<EntitySample> entity_samples;
// Both bodies of each machine that has two, body -> other body. From each snapshot.
static std::unordered_map<uint32_t, uint32_t> second_bodies;
static uint32_t other_body(uint32_t handle) {
  const auto found = second_bodies.find(handle);
  return found == second_bodies.end() ? 0 : found->second;
}
static uint32_t machine_name(uint32_t handle) {
  return neur::machine_name(handle, other_body(handle));
}
static std::unordered_map<std::string, std::string> creature_names;
struct DialogueEvent {
  std::string id, text, speaker;
  uint64_t created{};
  uint64_t menu{}; // for the option picked in a dialogue choice: which menu
  bool failed{};   // for a quest notice: the quest has failed
  bool more{};     // another page of the same call or conversation follows
};
static std::mutex dialogue_mutex;
static std::deque<DialogueEvent> dialogue_events;
static std::deque<DialogueEvent> pickup_events; // under dialogue_mutex
static std::deque<DialogueEvent> quest_events;  // under dialogue_mutex
static neur::ChoiceMenu choice_menu;            // under dialogue_mutex
static neur::WindowText novel_text, pod_text;   // under dialogue_mutex
// The document that opened last.
struct DocumentEvent {
  std::string id, title, text;
  uint64_t created{};
};
static std::optional<DocumentEvent> document_event; // under dialogue_mutex
// The ending that the game reached last.
struct EndingEvent {
  std::string id, title;
  int32_t index{};
  uint64_t created{};
};
static std::optional<EndingEvent> ending_event; // under dialogue_mutex
// The story phase last seen, except the one of the credits; 0 before the first.
static std::atomic<uint32_t> phase_before_credits{};
// Quest notices share their window with other center messages; keep only the
// game's quest lines: "<name>" accepted. / complete. / updated!, Reported "<name>".
static bool quest_notice(const std::string &line) {
  return (line.starts_with('"') && (line.ends_with("\" accepted.") ||
                                    line.ends_with("\" complete.") ||
                                    line.ends_with("\" updated!"))) ||
         (line.starts_with("Reported \"") && line.ends_with("\"."));
}
static neur::OpenWindow open_dialogue;          // under dialogue_mutex
static uint64_t dialogue_counter{};
static std::string observed_objective; // the last one the HUD drew, under dialogue_mutex
// The current one, once the game's own number and text are known; also under dialogue_mutex.
static std::optional<std::string> game_objective;
static std::atomic<bool> game_text_ready{}; // game_text may be called
static std::atomic<bool> render_hook_installed{};
static std::atomic<uint64_t> render_read_failures{}, render_utf8_failures{};
using RenderText = uintptr_t(WINAPI *)(void *, const wchar_t *, uint32_t,
                                       const void *);
static RenderText original_render_text{};
using ProcessButtons = uintptr_t(WINAPI *)(void *);
static ProcessButtons original_process_buttons{};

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
// Creation code assigns +15b60/+15b64 only for a validated BehaviorFlightUnit.
static bool piloting_flight_unit(uintptr_t player) {
  uint32_t attached{}, handle{};
  if (!build || !player || !read_at(player + 0x15b60, attached) || !attached ||
      !read_at(player + 0x15b64, handle))
    return false;
  const auto unit = behavior_for_handle(handle);
  return unit && behavior_type(unit) == ".?AVBehaviorFlightUnit@@";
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
using neur::TextChannel;
static std::string utf8(const wchar_t *drawn, size_t length) {
  if (length && drawn[length - 1] >= 0xd800 && drawn[length - 1] <= 0xdbff)
    --length;
  std::wstring text(drawn, length);
  for (auto &c : text)
    c = static_cast<wchar_t>(neur::plain_letter(static_cast<char16_t>(c)));
  std::string out(length * 3, '\0');
  const int size = length ? WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(),
                                                static_cast<int>(length), out.data(),
                                                static_cast<int>(out.size()), nullptr, nullptr)
                          : 0;
  out.resize(std::max(size, 0));
  return out;
}
static std::string speaker_suffix(const std::string &id) {
  const auto at = id.find_last_of('_');
  return at == std::string::npos ? std::string() : id.substr(at + 1, 24);
}
// Cutscene and movie lines are SMD records: wchar id[0x40] at +0, index at
// +0x80, text at +0x88. The renderer gets record+0x88. The id ends in the
// speaker code (M1040_S0500_H0030_001_op60 -> op60).
static std::string event_subtitle_speaker(uintptr_t text) {
  const auto manager = exe_base + build->subtitle_manager;
  const auto record = text - 0x88;
  int32_t slot{};
  uint32_t count{};
  if (!read_at(manager + 0x2d50, slot) || slot < 0 || slot >= 10 ||
      !read_at(manager + 0x488ull * slot + 0x480, count) || !count || count > 128)
    return {};
  bool listed = false;
  for (uint32_t i = 0; i < count && !listed; ++i) {
    uintptr_t entry{};
    listed = read_at(manager + 0x488ull * slot + 0x80 + 8ull * i, entry) && entry == record;
  }
  wchar_t id[0x41]{};
  if (!listed || !read_bytes(record, id, 0x80))
    return {};
  const auto code = speaker_suffix(utf8(id, wcsnlen(id, 0x40)));
  return hidden_speaker(code) ? std::string() : code;
}
// A NUL-terminated string from game memory, read in small steps so the read
// never runs past the end of its allocation's page.
static bool read_cstr(uintptr_t address, char *out, size_t capacity) {
  size_t length = 0;
  while (address && length + 1 < capacity) {
    char chunk[16];
    const auto step = std::min(sizeof(chunk), 16 - (address + length) % 16);
    if (!read_bytes(address + length, chunk, step))
      return false;
    for (size_t i = 0; i < step && length + 1 < capacity; ++i) {
      out[length] = chunk[i];
      if (!chunk[i])
        return true;
      ++length;
    }
  }
  out[length] = '\0';
  return length > 0;
}
// The access point being travelled to. The menu stores the name that was picked, and
// FastTravel.travel (352bd0) the name of the trip, which stays there.
static std::string fast_travel_target(const neur::GameFlags &flags, bool loading) {
  static neur::TripWatch watch;
  if (!flags.read)
    return {};
  uintptr_t pick{}, node{}, text{};
  char picked[33]{}, last[33]{};
  if (!read_at(exe_base + build->fast_travel_pick, pick) ||
      !read_cstr(pick, picked, sizeof(picked)))
    picked[0] = '\0';
  if (!read_at(exe_base + build->fast_travel_destination, node) || !node ||
      !read_at(node + 0x28, text) || !read_cstr(text, last, sizeof(last)))
    last[0] = '\0';
  const auto target = std::string(watch.step(
      {picked, last, (flags.sta & neur::flags::sta_fast_travel) != 0, loading,
       (flags.sta & neur::flags::sta_continue) != 0 || flags.continue_state != 0},
      now_ms()));
  static std::string logged;
  if (const auto state = std::string("fast travel picked=") + neur::printable(picked, 32) +
                         " last=" + neur::printable(last, 32) + " loading to=" + target;
      std::exchange(logged, state) != state)
    log_line(state);
  return target;
}
// Whether a scene flag of the story is set, or nothing when that cannot be read.
// Entry +10 of hap::SceneState's vector points to the flag's interned name, whose hash is at +20.
static std::optional<bool> scene_flag(uint32_t flag) {
  uintptr_t begin{};
  uint64_t count{};
  if (!build || !read_at(exe_base + build->scene_flags, begin) ||
      !read_at(exe_base + build->scene_flag_count, count) ||
      count > 0x10000 || (count && !begin))
    return std::nullopt;
  return neur::scene_flag_set(count, flag, [&](uint64_t i) -> std::optional<uint32_t> {
    uintptr_t node{};
    uint32_t hash{};
    if (!read_at(begin + i * 0x20 + 0x10, node))
      return std::nullopt;
    if (!node)
      return 0u;
    return read_at(node + 0x20, hash) ? std::optional<uint32_t>(hash) : std::nullopt;
  });
}
// Whether the story has named Pascal's Village yet.
static json pascal_named() {
  const auto named = scene_flag(neur::pascal_named_flag);
  return named ? json(*named) : json(nullptr);
}
// The rule of the arena fight that runs or is about to begin.
static json arena_trial() {
  for (const auto &trial : neur::arena_trials)
    if (scene_flag(trial.flag).value_or(false))
      return trial.name;
  return nullptr;
}
// The game's own English name for a speaker code: CharName table,
// language slot 1 (English) whatever the game language. Entries are 16
// bytes {u32 hash, u64 name handle} sorted by hash; the text is at handle+28.
static std::string charname_english(const std::string &code) {
  const auto slot = exe_base + build->charname_table + 0x30;
  const auto hash = neur::charname_hash(code);
  uintptr_t data{};
  uint64_t count{};
  if (!hash || !read_at(slot + 0x08, data) || !data || !read_at(slot + 0x10, count) ||
      !count || count > 4096)
    return {};
  struct Entry {
    uint32_t hash, pad;
    uintptr_t name;
  };
  std::vector<Entry> entries(count);
  if (!read_bytes(data, entries.data(), count * sizeof(Entry)))
    return {};
  const auto found = std::lower_bound(entries.begin(), entries.end(), hash,
                                      [](const Entry &e, uint32_t h) { return e.hash < h; });
  uintptr_t text{};
  char name[96]{};
  if (found == entries.end() || found->hash != hash || !found->name ||
      !read_at(found->name + 0x28, text) || !read_cstr(text, name, sizeof(name)))
    return {};
  return name;
}
// Radio and banter windows: the composer hook records who speaks each
// message; see compose_hook.
static std::mutex speaker_mutex;
static std::array<neur::SpeakerLog, 2> speaker_logs;
static int speaker_window(uintptr_t window) {
  return window == exe_base + build->text_windows[0]   ? 0
         : window == exe_base + build->text_windows[1] ? 1
                                                       : -1;
}
// Offset of the window's raw buffer end; some reads give an end pointer. A
// window that has not composed anything yet has no buffer: offset 0.
static bool raw_buffer(uintptr_t window, uintptr_t &data, uint64_t &size) {
  if (!read_at(window + 0x28, data) || !read_at(window + 0x30, size))
    return false;
  if (!data) {
    size = 0;
    return true;
  }
  if (size > data)
    size -= data;
  return size <= 16384;
}
// Opts values (8b8320): a string is char* [[[entry+10]]+28] under the
// sys::String descriptor; a bool (type 1) is the byte at +10.
static bool opt_string(uintptr_t entry, char *out, size_t capacity) {
  uintptr_t descriptor{}, vtable{}, cell{}, handle{}, chars{};
  return read_at(entry + 0x08, descriptor) && read_at(descriptor, vtable) &&
         vtable == exe_base + build->string_vtable && read_at(entry + 0x10, cell) && cell &&
         read_at(cell, handle) && handle && read_at(handle + 0x28, chars) &&
         read_cstr(chars, out, capacity);
}
static bool opt_true(uintptr_t entry) {
  uintptr_t descriptor{};
  uint32_t type{};
  uint8_t value{};
  return read_at(entry + 0x08, descriptor) && read_at(descriptor + 0x08, type) &&
         type == 1 && read_at(entry + 0x10, value) && value;
}
using Compose = void(WINAPI *)(void *, void *, void *, int);
static Compose original_compose{};
static void WINAPI compose_hook(void *window, void *text, void *opts, int append) {
  const auto w = reinterpret_cast<uintptr_t>(window);
  int slot = -1;
  uint64_t before{};
  neur::SpeakerRecord record;
  try {
    slot = speaker_window(w);
    uintptr_t data{}, entries{};
    uint64_t count{};
    if (slot >= 0 && raw_buffer(w, data, before) &&
        read_at(reinterpret_cast<uintptr_t>(opts) + 0x08, entries) &&
        read_at(reinterpret_cast<uintptr_t>(opts) + 0x10, count) && count <= 64) {
      char id[96]{}, xti[48]{};
      for (uint64_t i = 0; i < count; ++i) {
        const uintptr_t entry = entries + 0x18 * i;
        uintptr_t key{}, key_text{};
        char name[8]{};
        if (!read_at(entry, key) || !key || !read_at(key + 0x28, key_text) ||
            !read_cstr(key_text, name, sizeof(name)))
          continue;
        if (!strcmp(name, "id"))
          record.has_id = opt_string(entry, id, sizeof(id));
        else if (!strcmp(name, "xti"))
          opt_string(entry, xti, sizeof(xti));
        else if (!strcmp(name, "mask"))
          record.masked = opt_true(entry);
      }
      // The composer consults xti only for messages with an id.
      if (record.has_id) {
        record.code = neur::speaker_code(id, xti);
        record.masked = record.masked || hidden_speaker(record.code);
        if (!record.masked)
          record.name = charname_english(std::string(neur::english_code(record.code)));
      }
    } else
      slot = -1;
  } catch (...) {
    note_hook_error("compose");
    slot = -1;
  }
  original_compose(window, text, opts, append);
  if (slot < 0)
    return;
  try {
    uintptr_t data{};
    uint64_t after{};
    if (!raw_buffer(w, data, after) || after <= before)
      return;
    record.from = before;
    record.to = after;
    if (record_observations)
      log_line("compose window=" + std::to_string(slot) + " bytes=" + std::to_string(before) +
               ".." + std::to_string(after) + " code=" + record.code +
               " name=" + record.name + " masked=" + std::to_string(record.masked));
    std::lock_guard<std::mutex> lock(speaker_mutex);
    speaker_logs[slot].add(std::move(record));
  } catch (...) {
    note_hook_error("compose");
  }
}
// The part of a message window's buffer that it shows now.
struct Page {
  uint32_t start{}, end{};
  uint64_t size{}; // of the whole buffer
};
// The page of this window, if it holds the line.
static std::optional<Page> page_with(uintptr_t window, const std::string &line) {
  uintptr_t data{};
  Page page;
  if (!raw_buffer(window, data, page.size) || !data || !read_at(window + 0x13c, page.start) ||
      !read_at(window + 0x140, page.end) || page.start >= page.end || page.end > page.size)
    return std::nullopt;
  std::string text(page.end - page.start, '\0');
  if (!read_bytes(data + page.start, text.data(), text.size()) ||
      text.find(line.substr(0, std::min<size_t>(line.size(), 24))) == std::string::npos)
    return std::nullopt;
  return page;
}
// Whether the window that shows this line has another page after it. The game puts all
// lines of a call into the buffer before it shows the first, and the last page ends where
// the buffer does.
static bool more_pages(std::span<const uint32_t> windows, const std::string &line) {
  for (const auto window : windows)
    if (const auto page = page_with(exe_base + window, line))
      return page->end < page->size;
  return false;
}
// The speaker of the page a radio or banter window is drawing. With the
// composer hook, an unmatched line names nobody rather than falling back to
// the voice tag, which spells out speakers the game hides.
static std::string recorded_speaker(const std::string &line) {
  for (const auto window_rva : build->text_windows) {
    const auto window = exe_base + window_rva;
    const auto page = page_with(window, line);
    if (!page)
      continue;
    std::lock_guard<std::mutex> lock(speaker_mutex);
    if (const auto *record = speaker_logs[speaker_window(window)].find(page->start))
      return neur::spoken_speaker(*record);
  }
  return {};
}
// Radio and banter windows keep their raw tagged message, where each line's
// voice tag <VO_M1040_S0038_G0030_001_a9s> names the speaker.
static std::string radio_speaker(const std::string &line) {
  if (speaker_hook_installed)
    return recorded_speaker(line);
  for (const auto window_rva : build->text_windows) {
    const auto window = exe_base + window_rva;
    uintptr_t data{};
    uint64_t size{};
    if (!raw_buffer(window, data, size) || !data || !size)
      continue;
    std::string buffer(size, '\0');
    if (!read_bytes(data, buffer.data(), size)) continue;
    auto at = buffer.find(line.substr(0, std::min<size_t>(line.size(), 24)));
    if (at == std::string::npos) continue;
    auto speaker = neur::voice_speaker(buffer, at);
    if (speaker.empty() && record_observations) {
      // Unvoiced, or a tag format not seen yet; keep the evidence.
      const auto from = at > 160 ? at - 160 : 0;
      log_line("radio speaker unknown before=" +
               json(neur::printable(buffer.substr(from, at - from), 160)).dump() +
               " line=" + json(neur::printable(line, 40)).dump());
    }
    if (speaker.empty()) continue;
    return speaker;
  }
  return {};
}
static void push_dialogue(const char *prefix, const std::string &speaker,
                          const std::string &text, std::string &dialogue_id,
                          uint64_t menu = 0, bool more = false) {
  dialogue_id = prefix + std::to_string(++dialogue_counter);
  dialogue_events.push_back({dialogue_id, text, speaker, now_ms(), menu, false, more});
  if (dialogue_events.size() > 32)
    dialogue_events.pop_front();
  log_line("dialogue " + dialogue_id + (more ? " more" : "") + " speaker=" + speaker +
           " text=" + text);
}
static uint64_t bodies_recovered{};      // under dialogue_mutex
static std::string body_recovered_line; // what the game says then, also under dialogue_mutex
static uintptr_t render_text_unguarded(void *parts, const wchar_t *text, uint32_t flags,
                                       const void *position, uintptr_t caller,
                                       uintptr_t &result_out, bool &called) {
  const auto result = result_out = original_render_text(parts, text, flags, position);
  called = true;
  const auto callsite = static_cast<uint32_t>(caller - exe_base);
  const auto channel = neur::text_channel(*build, callsite);
  if (channel == TextChannel::none && !observe_ui_text && !record_observations)
    return result;
  wchar_t line[neur::drawn_text_limit + 1]{};
  MEMORY_BASIC_INFORMATION region{};
  const auto address = reinterpret_cast<uintptr_t>(text);
  if (!address || !VirtualQuery(text, &region, sizeof(region))) {
    ++render_read_failures;
    return result;
  }
  const auto end =
      reinterpret_cast<uintptr_t>(region.BaseAddress) + region.RegionSize;
  const auto bytes =
      std::min(sizeof(line) - 2, static_cast<size_t>(end - address));
  if (!read_bytes(address, line, bytes)) {
    ++render_read_failures;
    return result;
  }
  const size_t length = wcsnlen(line, neur::drawn_text_limit);
  if (!length)
    return result;
  const std::string value = utf8(line, length);
  if (value.empty()) {
    ++render_utf8_failures;
    return result;
  }
  const char *outcome = "unknown_caller";
  std::string dialogue_id;
  if (channel != TextChannel::none) {
    std::lock_guard<std::mutex> lock(dialogue_mutex);
    const auto now = now_ms();
    // One remembered line per channel suppresses re-renders of the same text.
    constexpr auto channels = static_cast<size_t>(TextChannel::count);
    static std::string last_text[channels];
    static uint64_t last_seen[channels]{};
    const auto index = static_cast<size_t>(channel);
    const bool blank = value.find_first_not_of(" \t\r\n") == std::string::npos;
    // A pickup popup is drawn once, so two identical lines are two pickups;
    // other channels redraw the same text every frame.
    const uint64_t window =
        channel == TextChannel::pickup || channel == TextChannel::quest ? 100 : 1500;
    const bool repeat = value == last_text[index] &&
                        (now - last_seen[index] <= window ||
                         (channel == TextChannel::npc_body && open_dialogue.since_last_text()));
    if (channel == TextChannel::npc_body)
      open_dialogue.drawn();
    const std::string before = std::exchange(last_text[index], value);
    last_seen[index] = now;
    outcome = repeat ? "duplicate" : blank ? "blank" : "promoted";
    if (channel == TextChannel::npc_body && !blank)
      choice_menu.ask(value, now);
    if (channel == TextChannel::novel && !blank)
      novel_text.drawn(value);
    std::vector<neur::PodLine> pod_lines;
    if (channel == TextChannel::pod_talk && !blank) {
      pod_lines = neur::new_pod_lines(before, value);
      pod_text.drawn(pod_lines.back().text);
    }
    switch (channel) {
    case TextChannel::objective:
      observed_objective = value.substr(0, utf8_prefix(value, 240));
      outcome = "objective";
      break;
    case TextChannel::novel_choice:
    case TextChannel::pod_choice:
      choice_menu.ask((channel == TextChannel::pod_choice ? pod_text : novel_text).text(), now);
      [[fallthrough]];
    case TextChannel::choice:
      choice_menu.add(value.substr(0, utf8_prefix(value, 240)), now);
      outcome = "choice";
      break;
    case TextChannel::choice_copy:
      outcome = "choice";
      break;
    case TextChannel::dialog:
      outcome = "dialog";
      if (!repeat && value == body_recovered_line) {
        ++bodies_recovered;
        outcome = "body_recovered";
        log_line("body recovered, count=" + std::to_string(bodies_recovered));
      }
      break;
    case TextChannel::npc_speaker:
    case TextChannel::radio_speaker: {
      const char *prefix = channel == TextChannel::npc_speaker ? "npc-" : "say-";
      outcome = "speaker_unattached";
      if (!dialogue_events.empty()) {
        auto &event = dialogue_events.back();
        if (event.id.starts_with(prefix) && now - event.created < 1000 &&
            value.size() <= 80) {
          event.speaker = value;
          dialogue_id = event.id;
          outcome = "speaker_attached";
        }
      }
      break;
    }
    default:
      if (repeat || blank)
        break;
      if (channel == TextChannel::npc_body)
        push_dialogue("npc-", "", value, dialogue_id, 0,
                      more_pages(std::array{build->message_manager}, value));
      else if (channel == TextChannel::cutscene)
        push_dialogue("sub-", event_subtitle_speaker(address), value, dialogue_id);
      else if (channel == TextChannel::radio)
        push_dialogue("say-", radio_speaker(value), value, dialogue_id, 0,
                      more_pages(build->text_windows, value));
      else if (channel == TextChannel::pod_talk)
        for (const auto &line : pod_lines)
          push_dialogue("pod-", line.speaker, line.text, dialogue_id);
      else if (channel == TextChannel::quest) {
        const auto end = value.find_last_not_of(" \t\r\n");
        const auto line = end == std::string::npos ? std::string() : value.substr(0, end + 1);
        if (quest_notice(line)) {
          dialogue_id = "qst-" + std::to_string(++dialogue_counter);
          // Read now, because a script can leave the FAIL state a moment later.
          const bool failed = neur::quest_failed(
              line, [](uint32_t flag) { return scene_flag(flag).value_or(false); });
          quest_events.push_back(
              {dialogue_id, line.substr(0, utf8_prefix(line, 200)), "", now_ms(), 0, failed});
          if (quest_events.size() > 8)
            quest_events.pop_front();
        }
      } else if (channel == TextChannel::pickup) {
        // The same popup also says "<item> used." and "<item> capacity full.".
        if (value.ends_with(" obtained.")) {
          dialogue_id = "get-" + std::to_string(++dialogue_counter);
          pickup_events.push_back(
              {dialogue_id, value.substr(0, utf8_prefix(value, 200)), "", now_ms()});
          if (pickup_events.size() > 16)
            pickup_events.pop_front();
        }
      }
      else
        push_dialogue("nov-", "", value, dialogue_id);
    }
  }
  observe_text(callsite, value, outcome, dialogue_id);
  if (!observe_ui_text)
    return result;
  static std::mutex mutex;
  static std::deque<std::pair<uintptr_t, std::string>> recent;
  std::lock_guard<std::mutex> lock(mutex);
  for (const auto &seen : recent)
    if (seen.first == caller && seen.second == value)
      return result;
  recent.push_back({caller, value});
  if (recent.size() > 256)
    recent.pop_front();
  log_line("UI text caller=" + hex(caller - exe_base) + " text=" + value);
  return result;
}
static uintptr_t WINAPI render_text_hook(void *parts, const wchar_t *text,
                                         uint32_t flags, const void *position) {
  const auto caller = reinterpret_cast<uintptr_t>(__builtin_return_address(0));
  uintptr_t result{};
  bool called = false;
  try {
    return render_text_unguarded(parts, text, flags, position, caller, result, called);
  } catch (...) {
    note_hook_error("UI text");
  }
  return called ? result : original_render_text(parts, text, flags, position);
}
// A text in the game's memory, up to its zero.
static std::string wide_text(uintptr_t address) {
  std::wstring text;
  // In steps that end where a page can end, like read_cstr.
  while (address && text.size() < neur::documents::text_limit) {
    wchar_t chunk[128];
    const auto count = (sizeof(chunk) - address % sizeof(chunk)) / sizeof(wchar_t);
    if (!count || !read_bytes(address, chunk, count * sizeof(wchar_t)))
      return {};
    const auto length = wcsnlen(chunk, count);
    text.append(chunk, length);
    if (length < count)
      break;
    address += count * sizeof(wchar_t);
  }
  return utf8(text.data(), std::min(text.size(), neur::documents::text_limit));
}
// A text of the game in its own language. Only on the game's thread: the lookup writes
// the text to a buffer that the game reads.
static std::string game_text(uint32_t key, uint32_t group) {
  using GameText = uintptr_t(WINAPI *)(void *, uint32_t, uint32_t);
  return wide_text(reinterpret_cast<GameText>(exe_base + build->game_text)(
      reinterpret_cast<void *>(exe_base + build->text_groups), key, group));
}
// The window of a document opens: this fills it, on the game's thread. The low half of
// the result says whether it did, and the game shows the window only then.
using DocumentOpen = uintptr_t(WINAPI *)(void *);
static DocumentOpen original_document_open{};
static void document_opened(uintptr_t window) {
  using namespace neur::documents;
  int32_t row{};
  uintptr_t name{};
  char id[8]{};
  if (!read_at(window + window_row, row) || row < 0 || row >= row_limit ||
      !read_at(exe_base + build->documents + row * row_size, name) ||
      !read_cstr(name, id, sizeof(id)) || !valid_id(id)) {
    log_line("a document opened that could not be read, row " + std::to_string(row));
    return;
  }
  DocumentEvent event{"", game_text(title_key(id), title_group),
                      game_text(body_key(id), text_group), now_ms()};
  log_line("document " + std::string(id) + " \"" + event.title + "\", " +
           std::to_string(event.text.size()) + " bytes");
  if (event.text.empty())
    return;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  event.id = "doc-" + std::to_string(++dialogue_counter);
  document_event = std::move(event);
}
static uintptr_t WINAPI document_open_hook(void *window) {
  const auto filled = original_document_open(window);
  try {
    if (static_cast<uint32_t>(filled))
      document_opened(reinterpret_cast<uintptr_t>(window));
  } catch (...) {
    note_hook_error("document");
  }
  return filled;
}
// The title of an ending in the game's language, or nothing while its texts are not
// loaded. Only on the game's thread: the lookup walks the game's list of resources.
static std::string ending_title(int32_t index) {
  using UiResource = uintptr_t(WINAPI *)(uint32_t);
  const auto resource =
      reinterpret_cast<UiResource>(exe_base + build->ui_resource)(neur::endings::resource);
  uintptr_t file{};
  if (!resource || !read_at(resource + neur::endings::resource_messages, file))
    return {};
  const auto text = neur::endings::mcd_text(
      file, neur::documents::text_key(neur::endings::title_name(index)), read_bytes);
  if (!text)
    return {};
  const std::wstring wide(text->begin(), text->end());
  return utf8(wide.data(), std::min<size_t>(wide.size(), 60));
}
static void ending_reached(int32_t index, neur::endings::Sign sign) {
  static std::optional<neur::endings::Seen> last; // on the game's thread
  const neur::endings::Seen seen{index, sign, now_ms()};
  const bool repeated = neur::endings::repeats(last, seen);
  EndingEvent event{"", ending_title(index), index, seen.at};
  log_line(std::string("ending ") + neur::endings::letter(index) + " by its " +
           neur::endings::name(sign) + (repeated ? ", known already" : "") +
           " title=" + event.title);
  if (repeated)
    return;
  last = seen;
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  event.id = "ending-" + std::to_string(++dialogue_counter);
  ending_event = std::move(event);
}
// The credits can begin before their texts are loaded.
static bool awaits_title(const EndingEvent &event) {
  return event.title.empty() && now_ms() - event.created < 2000;
}
static void watch_ending_title() {
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  if (ending_event && awaits_title(*ending_event))
    ending_event->title = ending_title(ending_event->index);
}
// The card with the title of an ending. The game calls this until its picture is loaded,
// and shows the card from then on. Calls that go on after that are the same card.
using EndingCard = uintptr_t(WINAPI *)(void *);
static EndingCard original_ending_card{};
static uintptr_t WINAPI ending_card_hook(void *card) {
  const auto started = original_ending_card(card);
  try {
    static uint64_t last_started{};
    int32_t index{};
    if (static_cast<uint32_t>(started)) {
      const bool same = last_started && now_ms() - last_started < 1000;
      last_started = now_ms();
      if (!same && read_at(reinterpret_cast<uintptr_t>(card) + neur::endings::card_index, index) &&
          index >= 0 && index < neur::endings::count)
        ending_reached(index, neur::endings::Sign::card);
    }
  } catch (...) {
    note_hook_error("ending card");
  }
  return started;
}
// The phase with the credits of A to D. They can begin without a card.
using EndingCredits = uintptr_t(WINAPI *)(void *, void *);
static EndingCredits original_ending_credits{};
static uintptr_t WINAPI ending_credits_hook(void *phase, void *request) {
  char subphase[33]{};
  read_bytes(reinterpret_cast<uintptr_t>(request) + neur::endings::credits_subphase, subphase, 32);
  const auto result = original_ending_credits(phase, request);
  try {
    int32_t route = -1;
    read_at(reinterpret_cast<uintptr_t>(phase) + neur::endings::credits_route, route);
    const auto before = phase_before_credits.load();
    log_line("credits phase subphase=" + std::string(subphase) + " route=" +
             std::to_string(route) + " after=" + hex(before));
    if (const auto index = neur::endings::credited(subphase, route, before))
      ending_reached(*index, neur::endings::Sign::credits);
  } catch (...) {
    note_hook_error("ending credits");
  }
  return result;
}
#include "choice_hooks.hpp"
#include "credits_hooks.hpp"
// The message windows' update runs once a frame in the UI step, the one place
// from which a window may be written.
using UiStep = uintptr_t(WINAPI *)(void *);
static UiStep original_ui_step{};
static std::atomic<bool> ui_step_hook_installed{};
static uintptr_t message_windows() { return exe_base + build->message_manager - 8; }
// Look up the text of the current objective when its number changes. The HUD draws it only
// then, and not again after a retry that brings back an older one.
static void watch_objective() {
  static int32_t known_id{-2}, known_language{-2};
  static uint64_t next_try{};
  int32_t id{}, language{};
  if (!read_at(exe_base + build->objective, id) ||
      !read_at(exe_base + build->text_language, language))
    return;
  const auto now = now_ms();
  const bool changed = id != known_id || language != known_language;
  if (!changed && (!next_try || now < next_try))
    return;
  known_id = id;
  known_language = language;
  next_try = 0;
  std::optional<std::string> text = "";
  if (neur::objective::shown(id)) {
    text = game_text(neur::objective::text_key(id), neur::objective::text_group(id));
    text->resize(utf8_prefix(*text, 240));
    if (text->empty()) { // not loaded, perhaps not yet
      text.reset();
      next_try = now + 1000;
    }
  }
  if (changed || text)
    log_line("objective " + std::to_string(id) + " text=" + text.value_or("(none found)"));
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  game_objective = std::move(text);
}
// Look up the text that says that the chips of an earlier body are back. Here and not while
// a box is drawn, because the lookup could write over the text of that box.
static void watch_body_text() {
  static int32_t known_language{-2};
  static uint64_t next_try{};
  int32_t language{};
  const auto now = now_ms();
  if (!read_at(exe_base + build->text_language, language) ||
      (language == known_language && (!next_try || now < next_try)))
    return;
  known_language = language;
  auto text = game_text(neur::documents::text_key(neur::documents::body_recovered_text),
                        neur::documents::body_recovered_group);
  next_try = text.empty() ? now + 1000 : 0; // not loaded, perhaps not yet
  std::lock_guard<std::mutex> lock(dialogue_mutex);
  body_recovered_line = std::move(text);
}
static uintptr_t WINAPI ui_step_hook(void *self) {
  try {
    run_choice();
  } catch (...) {
    note_hook_error("dialogue choice");
    release_choice();
  }
  const auto result = original_ui_step(self);
  try {
    if (reinterpret_cast<uintptr_t>(self) == message_windows()) {
      {
        std::lock_guard<std::mutex> lock(dialogue_mutex);
        open_dialogue.observe(conversation_open());
        novel_text.observe(novel_open());
        pod_text.observe(pod_talk_open());
      }
      if (game_text_ready.load()) {
        watch_objective();
        watch_body_text();
      }
      watch_ending_title();
    }
  } catch (...) {
    note_hook_error("UI step");
  }
  return result;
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
static std::wstring module_dir() {
  wchar_t buf[MAX_PATH]{};
  GetModuleFileNameW(self_module, buf, MAX_PATH);
  std::wstring path(buf);
  return path.substr(0, path.find_last_of(L"\\/"));
}
static bool load_config() {
  auto path = module_dir() + L"\\neur-automata-native.json";
  FILE *file = _wfopen(path.c_str(), L"rb");
  if (!file)
    return false;
  std::string contents;
  char block[4096];
  size_t size{};
  while ((size = fread(block, 1, sizeof(block), file)) > 0) {
    if (contents.size() + size > 65536) {
      fclose(file);
      log_line("config exceeds 64KiB");
      return false;
    }
    contents.append(block, size);
  }
  fclose(file);
  try {
    auto j = json::parse(contents);
    diagnostic_dump = j.value("dump_loaded_text", false);
    observe_ui_text = j.value("observe_ui_text", false);
    record_observations = j.value("record_observations", true);
    dump_entity_state = j.value("dump_entity_state", false);
    enable_probe = j.value("probe", false);
    // Without a readable config the adapter only observes.
    enable_pod_control = true;
    return true;
  } catch (...) {
    enable_pod_control = false;
    log_line("config parse failed; all controls disabled");
    return false;
  }
}
static void load_creature_names() {
  auto path = module_dir() + L"\\neur-automata-catalog.json";
  FILE *file = _wfopen(path.c_str(), L"rb");
  if (!file) {
    log_line("creature catalog missing; using model identifiers");
    return;
  }
  std::string contents;
  char block[4096];
  size_t size{};
  while ((size = fread(block, 1, sizeof(block), file)) > 0) {
    if (contents.size() + size > 1024 * 1024) {
      fclose(file);
      log_line("creature catalog exceeds 1MiB");
      return;
    }
    contents.append(block, size);
  }
  fclose(file);
  try {
    auto catalog = json::parse(contents);
    if (catalog.at("schema") != 1 || !catalog.at("em_ids").is_object() ||
        catalog.at("em_ids").size() > 2048)
      throw std::runtime_error("unsupported catalog");
    std::unordered_map<std::string, std::string> parsed;
    for (auto &[id, entry] : catalog.at("em_ids").items()) {
      if (id.size() != 6 || !id.starts_with("em") ||
          id.find_first_not_of("0123456789abcdef", 2) != std::string::npos)
        throw std::runtime_error("invalid creature id");
      const auto name = entry.at("name").get<std::string>();
      if (name.empty() || name.size() > 80)
        continue;
      for (unsigned char c : name)
        if (c < 32 || c == 127)
          throw std::runtime_error("invalid creature name");
      parsed.emplace(id, name);
    }
    creature_names = std::move(parsed);
    log_line("loaded game-derived creature names: " + std::to_string(creature_names.size()));
  } catch (const std::exception &e) {
    log_line(std::string("creature catalog rejected: ") + e.what());
  }
}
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
#include "android_hooks.hpp"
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
#include "hacking_hooks.hpp"
static std::optional<neur::CameraAxes> camera_axes();
#include "hack_board_hooks.hpp"
#include "item_hooks.hpp"
#include "title_logo_hooks.hpp"
#include "probe_hooks.hpp"
static bool find_loaded_image(int attempt) {
  exe_base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
  IMAGE_DOS_HEADER dos{};
  if (!read_at(exe_base, dos) || dos.e_magic != IMAGE_DOS_SIGNATURE ||
      dos.e_lfanew <= 0 || dos.e_lfanew > 0x1000)
    return false;
  IMAGE_NT_HEADERS64 pe{};
  if (!read_at(exe_base + dos.e_lfanew, pe) ||
      pe.Signature != IMAGE_NT_SIGNATURE)
    return false;
  exe_size = pe.OptionalHeader.SizeOfImage;
  build = neur::addresses_for(pe.FileHeader.TimeDateStamp, exe_size);
  if (attempt == 0)
    log_line("loaded exe base=" + hex(exe_base) + " image_size=" +
             hex(exe_size) + " timestamp=" + hex(pe.FileHeader.TimeDateStamp));
  const auto sections = exe_base + dos.e_lfanew + sizeof(DWORD) +
                        sizeof(IMAGE_FILE_HEADER) +
                        pe.FileHeader.SizeOfOptionalHeader;
  for (unsigned i = 0; i < pe.FileHeader.NumberOfSections; ++i) {
    IMAGE_SECTION_HEADER section{};
    if (!read_at(sections + i * sizeof(section), section))
      return false;
    if (strncmp(reinterpret_cast<const char *>(section.Name), ".text", 5))
      continue;
    const auto start = exe_base + section.VirtualAddress;
    const auto length = static_cast<size_t>(section.Misc.VirtualSize);
    if (attempt == 0)
      log_line("loaded .text start=" + hex(start) + " size=" + hex(length));
    auto processed =
        scan_text(start, length, neur::code::processed_scan);
    if (processed.size() != 1 && attempt < 15) {
      if (attempt == 0)
        log_line(
            "waiting for decrypted loaded .text; processed signature absent");
      return false;
    }
    if (diagnostic_dump) {
      std::wstring out = module_dir() + L"\\neur-automata-loaded-text.bin";
      FILE *f = _wfopen(out.c_str(), L"wb");
      std::vector<uint8_t> memory(length);
      if (f) {
        if (read_bytes(start, memory.data(), length)) {
          fwrite(memory.data(), 1, length, f);
          log_line("loaded .text dumped to neur-automata-loaded-text.bin");
        }
        fclose(f);
      }
    }
    auto held = scan_text(start, length, neur::code::held_scan);
    auto entities = scan_text(start, length, neur::code::entity_scan);
    log_line("signatures processed=" + std::to_string(processed.size()) +
             " held=" + std::to_string(held.size()) +
             " entity=" + std::to_string(entities.size()));
    if (processed.size() == 1)
      log_line("processed match=" + hex(processed[0]));
    if (processed.size() == 1) {
      uintptr_t candidate{};
      const auto lower =
          processed[0] > start + 0x1000 ? processed[0] - 0x1000 : start;
      for (auto a = processed[0] - 3; a >= lower; --a) {
        uint8_t b[3]{};
        if (read_bytes(a, b, sizeof(b)) && b[0] == 0xCC && b[1] == 0xCC &&
            b[2] == 0xCC) {
          candidate = a + 3;
          break;
        }
        if (a == lower)
          break;
      }
      size_t local_held = 0;
      for (const auto address : held)
        if (address >= candidate && address < processed[0])
          ++local_held;
      if (candidate && local_held == 1 &&
          code_is(candidate, neur::code::process_buttons_entry)) {
        process_buttons_entry = candidate;
        log_line("validated ProcessButtons entry=" + hex(candidate) +
                 " local held matches=1");
      } else
        log_line("ProcessButtons candidate rejected: entry or local held "
                 "signature mismatch");
    }
    // The scan finds the list in a build of the game without a table too. Nothing may be read
    // there by the offsets of another build, so without a table there is no player and no
    // creature, and all that is left is to tell the bridge that no hook stands.
    if (!build)
      log_line("this build of the game is not supported: the game runs as without the mod");
    if (build && entities.size() == 1) {
      uint8_t preceding[2]{};
      int32_t list_disp{}, count_disp{};
      if (read_bytes(entities[0] - 8, preceding, sizeof(preceding)) &&
          preceding[0] == 0x3B && preceding[1] == 0x0D &&
          read_at(entities[0] + 7, list_disp) &&
          read_at(entities[0] - 6, count_disp)) {
        entity_list_global = entities[0] + 11 + list_disp;
        entity_count_global = entities[0] - 2 + count_disp;
        log_line("entity list pointer global=" + hex(entity_list_global) +
                 " count global=" + hex(entity_count_global));
      }
    }
    return processed.size() == 1;
  }
  return false;
}
static void install_input_observer() {
  if (!enable_pod_control) {
    log_line("input observer disabled by config");
    return;
  }
  if (!build || !process_buttons_entry || !entity_list_global ||
      !entity_count_global) {
    log_line(
        "input observer refused: signatures or entity globals unavailable");
    return;
  }
  const auto init = MH_Initialize();
  if (init != MH_OK && init != MH_ERROR_ALREADY_INITIALIZED) {
    log_line("MinHook initialization failed status=" + std::to_string(init));
    return;
  }
  const auto created =
      MH_CreateHook(reinterpret_cast<void *>(process_buttons_entry),
                    reinterpret_cast<void *>(&process_buttons_hook),
                    reinterpret_cast<void **>(&original_process_buttons));
  if (created != MH_OK || !original_process_buttons) {
    log_line("ProcessButtons hook creation failed status=" +
             std::to_string(created));
    return;
  }
  const auto enabled =
      MH_EnableHook(reinterpret_cast<void *>(process_buttons_entry));
  if (enabled != MH_OK) {
    log_line("ProcessButtons hook enable failed status=" +
             std::to_string(enabled));
    return;
  }
  input_hook_installed = true;
  log_line("ProcessButtons hook installed at " + hex(process_buttons_entry));
}
static void install_game_hooks() {
  if (!build)
    return;
  auto init = MH_Initialize();
  if (init != MH_OK && init != MH_ERROR_ALREADY_INITIALIZED)
    return;
  auto install = [](uintptr_t address, void *hook, void **original) {
    return MH_CreateHook(reinterpret_cast<void *>(address), hook, original) ==
               MH_OK &&
           MH_EnableHook(reinterpret_cast<void *>(address)) == MH_OK;
  };
#ifdef NEUR_PROBE_MOVE
  probe_live::credits_lab::block_network(install);
#endif
  if (enable_pod_control)
    logo::install(install);
  if (enable_pod_control) {
    if (code_matches(neur::code::pod_aim_point) && code_matches(neur::code::pod_aim_entity)) {
      const bool a = install(exe_base + build->pod_aim_point,
                  reinterpret_cast<void *>(&pod_aim_point_hook),
                  reinterpret_cast<void **>(&original_pod_aim_point));
      const bool b = install(exe_base + build->pod_aim_entity,
                  reinterpret_cast<void *>(&pod_aim_entity_hook),
                  reinterpret_cast<void **>(&original_pod_aim_entity));
      aim_hook_installed = a && b;
      log_line("Pod target setters installed=" + std::to_string(aim_hook_installed));
    }
    if (input_hook_installed)
      items::install(install);
  }
  if (enable_pod_control) {
    uintptr_t entry{};
    // Exact RTTI-backed BehaviorBullet vtable for this supported build.
    if (read_at(exe_base + build->bullet_vtable + 0x40, entry) &&
        entry == exe_base + build->bullet_update) {
      bullet_hook_installed = install(entry, reinterpret_cast<void *>(&bullet_update_hook),
                    reinterpret_cast<void **>(&original_bullet_update));
      log_line("local Pod projectile hook=" + std::to_string(bullet_hook_installed));
    }
  }
  if (enable_pod_control) {
    const auto getter = exe_base + build->partner_stance_getter;
    if (code_is(getter, neur::code::partner_stance_getter(*build)) &&
        std::ranges::all_of(build->partner_stance_calls, [&](uint32_t call) {
          return code_is(exe_base + call, neur::code::call(call, build->partner_stance_getter));
        }))
      stance_hook_installed = install(getter, reinterpret_cast<void *>(&partner_stance_hook),
                                      reinterpret_cast<void **>(&original_partner_stance));
    log_line("partner stance hook=" + std::to_string(stance_hook_installed));
  }
  if (code_matches(neur::code::render_text)) {
    render_hook_installed = install(exe_base + build->render_text,
                            reinterpret_cast<void *>(&render_text_hook),
                            reinterpret_cast<void **>(&original_render_text));
    log_line("UI text observer=" + std::to_string(render_hook_installed));
  }
  if (render_hook_installed && code_matches(neur::code::choice_confirm)) {
    choice_hook_installed = install(exe_base + build->choice_confirm,
                                    reinterpret_cast<void *>(&choice_confirm_hook),
                                    reinterpret_cast<void **>(&original_choice_confirm));
    dialogue_window.hold_ready =
        choice_hook_installed && code_matches(neur::code::choice_highlight);
    novel_window.hold_ready = choice_hook_installed && code_matches(neur::code::novel_highlight);
    pod_window.hold_ready = choice_hook_installed && code_matches(neur::code::pod_highlight);
    log_line("dialogue choice observer=" + std::to_string(choice_hook_installed) +
             " hold=" + std::to_string(dialogue_window.hold_ready) +
             " novel=" + std::to_string(novel_window.hold_ready) +
             " pod=" + std::to_string(pod_window.hold_ready));
  }
  {
    // The wrapper forwards to raycast_query with the collision world; its only
    // collider class's raycast slot is raycast_method. Any mismatch leaves rays off.
    uintptr_t slot{};
    if (code_is(exe_base + build->raycast, neur::code::raycast(*build)) &&
        code_matches(neur::code::raycast_query) &&
        read_at(exe_base + build->collider_vtable + 0x20, slot) &&
        slot == exe_base + build->raycast_method)
      game_ray = reinterpret_cast<neur::ray::Cast>(exe_base + build->raycast);
    log_line("line-of-sight raycast=" + std::to_string(game_ray.load() != nullptr));
  }
  if (input_hook_installed &&
      std::ranges::all_of(neur::code::program_kit, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      })) {
    charge_stop = reinterpret_cast<ChargeStop>(exe_base + build->charge_stop);
    kit_ready = install(exe_base + build->program_press,
                        reinterpret_cast<void *>(&program_press_hook),
                        reinterpret_cast<void **>(&original_program_press)) &&
                install(exe_base + build->program_launch,
                        reinterpret_cast<void *>(&program_launch_hook),
                        reinterpret_cast<void **>(&original_program_launch)) &&
                install(exe_base + build->program_update,
                        reinterpret_cast<void *>(&program_update_hook),
                        reinterpret_cast<void **>(&original_program_update)) &&
                install(exe_base + build->pod_scanning,
                        reinterpret_cast<void *>(&pod_scanning_hook),
                        reinterpret_cast<void **>(&original_pod_scanning));
  }
  log_line("program kit=" + std::to_string(kit_ready.load()));
  if (input_hook_installed &&
      code_matches(build->*neur::code::person_near.site, neur::code::person_near.bytes))
    person_near = reinterpret_cast<PersonNear>(exe_base + build->person_near);
  log_line("person test=" + std::to_string(person_near.load() != nullptr));
  if (render_hook_installed && code_matches(neur::code::compose_text)) {
    speaker_hook_installed = install(exe_base + build->compose_text,
                                     reinterpret_cast<void *>(&compose_hook),
                                     reinterpret_cast<void **>(&original_compose));
    log_line("message composer observer=" + std::to_string(speaker_hook_installed));
  }
  game_text_ready = std::ranges::all_of(neur::code::document_functions, [](const auto &function) {
    return code_matches(build->*function.site, function.bytes);
  });
  if (game_text_ready)
    log_line("document observer=" +
             std::to_string(install(exe_base + build->document_open,
                                    reinterpret_cast<void *>(&document_open_hook),
                                    reinterpret_cast<void **>(&original_document_open))));
  if (std::ranges::all_of(neur::code::ending_functions, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      })) {
    const bool card = install(exe_base + build->ending_card,
                              reinterpret_cast<void *>(&ending_card_hook),
                              reinterpret_cast<void **>(&original_ending_card));
    const bool credits = install(exe_base + build->ending_credits,
                                 reinterpret_cast<void *>(&ending_credits_hook),
                                 reinterpret_cast<void **>(&original_ending_credits));
    log_line("ending observer card=" + std::to_string(card) +
             " credits=" + std::to_string(credits));
  }
  if (code_matches(neur::code::hack_end))
    log_line("hack observer=" +
             std::to_string(install(exe_base + build->hack_end,
                                    reinterpret_cast<void *>(&hack_end_hook),
                                    reinterpret_cast<void **>(&original_hack_end))));
  if (code_matches(build->*neur::code::hack_menu.site, neur::code::hack_menu.bytes))
    hack_menu_installed = install(exe_base + build->hack_menu,
                                  reinterpret_cast<void *>(&hack_menu_hook),
                                  reinterpret_cast<void **>(&original_hack_menu));
  log_line("hacking menu hook=" + std::to_string(hack_menu_installed));
  if (code_matches(neur::code::ship_update))
    hack_board::hack_ship.installed =
        install(exe_base + build->ship_update, reinterpret_cast<void *>(&hack_board::hack_hook),
                reinterpret_cast<void **>(&hack_board::hack_ship.original));
  log_line("hacking ship hook=" + std::to_string(hack_board::hack_ship.installed));
  if (code_matches(build->*neur::code::credits_ship_update.site,
                   neur::code::credits_ship_update.bytes))
    hack_board::credits_ship.installed =
        install(exe_base + build->credits_ship_update,
                reinterpret_cast<void *>(&hack_board::credits_hook),
                reinterpret_cast<void **>(&hack_board::credits_ship.original));
  if (code_matches(build->*neur::code::box_choice.site, neur::code::box_choice.bytes))
    box_hook_installed = install(exe_base + build->box_choice,
                                 reinterpret_cast<void *>(&box_choice_hook),
                                 reinterpret_cast<void **>(&original_box_choice));
  log_line("ending E ship hook=" + std::to_string(hack_board::credits_ship.installed) +
           " offer to connect=" + std::to_string(box_hook_installed));
  if (code_matches(neur::code::ui_step))
    ui_step_hook_installed = install(exe_base + build->ui_step,
                                     reinterpret_cast<void *>(&ui_step_hook),
                                     reinterpret_cast<void **>(&original_ui_step));
  log_line("UI step hook=" + std::to_string(ui_step_hook_installed));
}
static void install_laser_hooks() {
  if (!enable_pod_control || !build || !input_hook_installed ||
      !aim_hook_installed)
    return;
  if (!code_matches(neur::code::r010_update) || !code_matches(neur::code::copy_vec4)) {
    log_line("R010 hook signatures do not match");
    return;
  }
  if (!code_matches(neur::code::special_press) || !code_matches(neur::code::special_held) ||
      !code_matches(neur::code::special_consumer) || !code_matches(neur::code::special_decay) ||
      !code_matches(neur::code::primary_press) || !code_matches(neur::code::primary_consumer)) {
    log_line("R010 special input signatures do not match");
    return;
  }
  for (const auto site : build->r010_copy_calls) {
    if (!calls_copy_vec4(site)) {
      log_line("R010 aim copy site mismatch at " + hex(site));
      return;
    }
  }
  const auto update = reinterpret_cast<void *>(exe_base + build->r010_update);
  const auto copy = reinterpret_cast<void *>(exe_base + build->copy_vec4);
  if (MH_CreateHook(copy, reinterpret_cast<void *>(&copy_vec4_hook),
                    reinterpret_cast<void **>(&original_copy_vec4)) != MH_OK ||
      MH_CreateHook(update, reinterpret_cast<void *>(&update_r010_hook),
                    reinterpret_cast<void **>(&original_update_r010)) != MH_OK ||
      MH_EnableHook(copy) != MH_OK || MH_EnableHook(update) != MH_OK) {
    MH_DisableHook(copy);
    MH_DisableHook(update);
    log_line("R010 hooks unavailable");
    return;
  }
  laser_hooks_installed = true;
  log_line("R010 scoped aim hooks installed");
  // Pod B's beam reuses the copy hook: redirect its raw end inside the laser update.
  const auto laser_update = reinterpret_cast<void *>(exe_base + build->beam_update);
  if (!code_matches(neur::code::beam_update) || !calls_copy_vec4(build->beam_copy_call) ||
      !calls_copy_vec4(build->charged_beam_copy)) {
    log_line("Pod B beam signatures do not match");
    return;
  }
  if (MH_CreateHook(laser_update, reinterpret_cast<void *>(&laser_update_hook),
                    reinterpret_cast<void **>(&original_laser_update)) != MH_OK ||
      MH_EnableHook(laser_update) != MH_OK) {
    MH_DisableHook(laser_update);
    log_line("Pod B beam hook unavailable");
    return;
  }
  beam_hook_installed = true;
  log_line("Pod B beam aim hook installed");
}
static void install_program_aim_hooks() {
  if (!kit_ready || !laser_hooks_installed)
    return;
  const auto calls = [](uint32_t site, uint32_t function) {
    return code_is(exe_base + site, neur::code::call(site, function));
  };
  if (!std::ranges::all_of(neur::code::program_aim, [](const auto &function) {
        return code_matches(build->*function.site, function.bytes);
      }) ||
      !std::ranges::all_of(build->program_lockon_calls, [&](uint32_t site) {
        return calls(site, build->lockon_component);
      }) ||
      !calls(build->bomb_aim_copy, build->copy_vec4) ||
      !calls(build->volt_search_call, build->entity_search)) {
    log_line("program aim signatures do not match");
    return;
  }
  const auto install = [](uint32_t function, void *hook, void **original) {
    auto *at = reinterpret_cast<void *>(exe_base + function);
    return MH_CreateHook(at, hook, original) == MH_OK && MH_EnableHook(at) == MH_OK;
  };
  program_aim_installed =
      install(build->lockon_component, reinterpret_cast<void *>(&lockon_component_hook),
              reinterpret_cast<void **>(&original_lockon_component)) &&
      install(build->entity_search, reinterpret_cast<void *>(&entity_search_hook),
              reinterpret_cast<void **>(&original_entity_search)) &&
      install(build->skill_hand_update, reinterpret_cast<void *>(&skill_hand_update_hook),
              reinterpret_cast<void **>(&original_skill_hand_update));
  log_line("program aim=" + std::to_string(program_aim_installed.load()));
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
