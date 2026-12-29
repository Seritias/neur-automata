// What several areas of the adapter share: its settings and counters, Neuro's order, her
// attempts at programs, the last samples and the lines of dialogue, each beside its lock.
// dinput8.cpp includes it once, before every other file with statics of the adapter.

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
