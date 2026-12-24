#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace neur {

// Every address the adapter uses, as an RVA, one table per supported build of
// the game. Struct offsets are the same in both builds and stay next to the code
// that reads them. Addresses in comments elsewhere in native/ are build 7020666's.
struct Addresses {
  // Functions the adapter hooks or calls.
  uint32_t render_text; // the UI text renderer shared by many windows
  uint32_t raycast; // collision raycast; forwards to raycast_query with collision_world
  uint32_t raycast_query;
  uint32_t raycast_method; // slot +20 of collider_vtable
  uint32_t copy_vec4;
  uint32_t pod_aim_point;
  uint32_t pod_aim_entity;
  uint32_t bullet_update; // slot +40 of bullet_vtable
  uint32_t beam_update; // BehaviorPodLaser, Pod B's beam
  uint32_t r010_update; // the Laser program
  uint32_t choice_confirm;
  uint32_t compose_text; // message composer
  // Instructions inside functions.
  uint32_t special_press; // ProcessButtons, program button
  uint32_t special_held;
  uint32_t special_decay;
  uint32_t special_consumer;
  uint32_t primary_press; // ProcessButtons, fire button
  uint32_t primary_consumer;
  uint32_t beam_copy_call; // beam_update's copy of the raw beam end
  std::array<uint32_t, 7> r010_copy_calls; // r010_update's copies of the aim point, ascending
  std::array<uint32_t, 16> text_callers; // return addresses, in the order of text_caller_channels
  // Class vtables.
  uint32_t string_vtable; // sys::String descriptor
  uint32_t bullet_vtable; // BehaviorBullet
  uint32_t lockon_vtable; // ExLockOn
  uint32_t collider_vtable; // cCollisionDataObjectImpl
  // Globals.
  uint32_t stream_x; // the player's streaming cell
  uint32_t stream_z;
  uint32_t stream_valid;
  uint32_t stream_enabled;
  uint32_t open_world;
  uint32_t room_table;
  uint32_t room_slot; // room of loaded-room slot 0
  uint32_t room_slot_used;
  uint32_t phase; // story phase
  uint32_t subphase; // its name
  uint32_t fast_travel_destination; // interned name of the picked access point
  uint32_t scene_flags; // hap::SceneState's vector: begin
  uint32_t scene_flag_count;
  uint32_t charname_table; // 0x30 bytes per language
  uint32_t lockon_type;
  uint32_t camera; // cCameraGame's data
  uint32_t flags_sta; // see neur::flags
  uint32_t flags_stop;
  uint32_t flags_stop2;
  uint32_t flags_game;
  uint32_t scene_state;
  uint32_t continue_state;
  uint32_t game_mode;
  uint32_t area; // current area code
  uint32_t collision_world;
  uint32_t location_manager; // map marker pools
  uint32_t message_manager; // the static cUINormalMessageWindow
  std::array<uint32_t, 2> text_windows; // radio and banter
  uint32_t boss_bar; // big boss bar HUD object
  uint32_t subtitle_manager; // cutscene and movie subtitles
  uint32_t item_slots; // slots 0-255
  uint32_t more_item_slots; // slots 256-455
  uint32_t equipped_programs; // per Pod type
};
static_assert(sizeof(Addresses) % sizeof(uint32_t) == 0);

inline constexpr Addresses build_7020666{
    .render_text = 0x12eac0,
    .raycast = 0x7ba470,
    .raycast_query = 0x1ba940,
    .raycast_method = 0x1b9000,
    .copy_vec4 = 0x25e3c0,
    .pod_aim_point = 0x637910,
    .pod_aim_entity = 0x6379c0,
    .bullet_update = 0x66de00,
    .beam_update = 0x6c9f80,
    .r010_update = 0x6ee900,
    .choice_confirm = 0x88a490,
    .compose_text = 0x8b8320,
    .special_press = 0x52432b,
    .special_held = 0x524372,
    .special_decay = 0x524b08,
    .special_consumer = 0x49944b,
    .primary_press = 0x524426,
    .primary_consumer = 0x499276,
    .beam_copy_call = 0x6ca896,
    .r010_copy_calls = {0x6eecaa, 0x6eece9, 0x6eeeca, 0x6ef193, 0x6ef307, 0x6ef347, 0x6ef6d1},
    .text_callers = {0x8ffb38, 0x8d1e51, 0x9a1316, 0x9a88c8, 0x8ff84e, 0x8d1f0d, 0x8ffc78,
                     0x8fbd8d, 0x8fbdc4, 0x900430, 0x96d06c, 0x8ff8d4, 0x900b40, 0x8ffbd8,
                     0x8ffa9f, 0x8ff7c6},
    .string_vtable = 0xc27338,
    .bullet_vtable = 0xc584d8,
    .lockon_vtable = 0xc834b0,
    .collider_vtable = 0xda15a0,
    .stream_x = 0xf498b0,
    .stream_z = 0xf498b4,
    .stream_valid = 0xf498bc,
    .stream_enabled = 0xf498c4,
    .open_world = 0x11d6d84,
    .room_table = 0xf518b0,
    .room_slot = 0x12ff410,
    .room_slot_used = 0x12ff414,
    .phase = 0xf57a80,
    .subphase = 0xf57a88,
    .fast_travel_destination = 0xfb2e20,
    .scene_flags = 0xfb5398,
    .scene_flag_count = 0xfb53a0,
    .charname_table = 0xfb5aa0,
    .lockon_type = 0x1000384,
    .camera = 0x10137e0,
    .flags_sta = 0x101c6d0,
    .flags_stop = 0x101c6e0,
    .flags_stop2 = 0x101c6e4,
    .flags_game = 0x101c700,
    .scene_state = 0x101cf38,
    .continue_state = 0x11dfa4c,
    .game_mode = 0x11dfa5c,
    .area = 0x1487584,
    .collision_world = 0x12437b8,
    .location_manager = 0x1250e80,
    .message_manager = 0x14071b8,
    .text_windows = {0x1407548, 0x14078f0},
    .boss_bar = 0x1408eb0,
    .subtitle_manager = 0x1409a80,
    .item_slots = 0x147f3b4,
    .more_item_slots = 0x1480254,
    .equipped_programs = 0x1487578,
};

inline constexpr Addresses build_26534214{
    .render_text = 0x12eba0,
    .raycast = 0x7c2b90,
    .raycast_query = 0x1bba60,
    .raycast_method = 0x1ba120,
    .copy_vec4 = 0x263f80,
    .pod_aim_point = 0x63eb90,
    .pod_aim_entity = 0x63ec40,
    .bullet_update = 0x675350,
    .beam_update = 0x6d1a60,
    .r010_update = 0x6f6600,
    .choice_confirm = 0x8930c0,
    .compose_text = 0x8c1100,
    .special_press = 0x52aa7b,
    .special_held = 0x52aac2,
    .special_decay = 0x52b268,
    .special_consumer = 0x49f4cb,
    .primary_press = 0x52ab76,
    .primary_consumer = 0x49f2f6,
    .beam_copy_call = 0x6d2376,
    .r010_copy_calls = {0x6f69aa, 0x6f69e9, 0x6f6bca, 0x6f6e93, 0x6f7007, 0x6f7047, 0x6f73d1},
    .text_callers = {0x9088b8, 0x8dab61, 0x9aa2a6, 0x9b1858, 0x9085ce, 0x8dac1d, 0x9089f8,
                     0x904a9d, 0x904ad4, 0x9091b0, 0x975ffc, 0x908654, 0x9098c0, 0x908958,
                     0x90881f, 0x908546},
    .string_vtable = 0xc32378,
    .bullet_vtable = 0xc52370,
    .lockon_vtable = 0xc8e4d0,
    .collider_vtable = 0xdac990,
    .stream_x = 0xf568c0,
    .stream_z = 0xf568c4,
    .stream_valid = 0xf568cc,
    .stream_enabled = 0xf568d4,
    .open_world = 0x12504ac,
    .room_table = 0xf5e8d0,
    .room_slot = 0x130c890,
    .room_slot_used = 0x130c894,
    .phase = 0xf64aa0,
    .subphase = 0xf64aa8,
    .fast_travel_destination = 0xfc01a0,
    .scene_flags = 0xfc2718,
    .scene_flag_count = 0xfc2720,
    .charname_table = 0xfc2e20,
    .lockon_type = 0x100d7b4,
    .camera = 0x1020c10,
    .flags_sta = 0x1029b00,
    .flags_stop = 0x1029b10,
    .flags_stop2 = 0x1029b14,
    .flags_game = 0x1029b30,
    .scene_state = 0x102a368,
    .continue_state = 0x11eac1c,
    .game_mode = 0x11eac2c,
    .area = 0x1494a04,
    .collision_world = 0x1250c38,
    .location_manager = 0x125e300,
    .message_manager = 0x1414648,
    .text_windows = {0x14149d8, 0x1414d80},
    .boss_bar = 0x1416340,
    .subtitle_manager = 0x1416ef0,
    .item_slots = 0x148c834,
    .more_item_slots = 0x148d6d4,
    .equipped_programs = 0x14949f8,
};

// The table for an executable's PE timestamp and image size, or null for any
// other build, including NieRAutomataCompat.exe (0x6ac89501, 0x18b0000).
constexpr const Addresses *addresses_for(uint32_t timestamp, uint64_t image_size) {
  if (timestamp == 0x60d3a8bf && image_size == 0x18e9000)
    return &build_7020666;
  if (timestamp == 0x6ac89519 && image_size == 0x18be000)
    return &build_26534214;
  return nullptr;
}

// Text reaches the shared UI text renderer from many windows; the return
// address identifies which. Only story-speech windows are forwarded.
enum class TextChannel {
  none, npc_body, npc_speaker, objective, cutscene, radio, radio_speaker,
  pod_talk, novel, pickup, quest, choice, choice_copy, count
};
inline constexpr std::array text_caller_channels{
    TextChannel::npc_body,      // cUINormalMessageWindow text
    TextChannel::npc_speaker,   // cUINormalMessageWindow name
    TextChannel::objective,     // quest objective HUD
    TextChannel::cutscene,      // UISubtitleEvent (cutscenes, movies)
    TextChannel::radio,         // cUIPlayableMessageWindow (radio, banter)
    TextChannel::radio_speaker, // cUIPlayableMessageWindow name
    TextChannel::pod_talk,      // cUIPodTalkWindow
    // cUINormalMessageWindow choice options (8fbd20) set each text on two parts.
    TextChannel::choice, TextChannel::choice_copy,
    TextChannel::pickup, TextChannel::pickup, // "<item> obtained.", "<N> G obtained."
    TextChannel::quest, TextChannel::quest,   // cUICenterMessageWindow, HUD quest log
    // cUINovelWindow (sound novel)
    TextChannel::novel, TextChannel::novel, TextChannel::novel,
};
static_assert(text_caller_channels.size() == Addresses{}.text_callers.size());

constexpr TextChannel text_channel(const Addresses &build, uint32_t return_address) {
  const auto &callers = build.text_callers;
  const auto found = std::find(callers.begin(), callers.end(), return_address);
  return found == callers.end() ? TextChannel::none
                                : text_caller_channels[found - callers.begin()];
}

} // namespace neur
