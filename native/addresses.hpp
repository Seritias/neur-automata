#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace neur {

// Every address the adapter uses, as an RVA, one table per supported build of
// the game. Struct offsets did not change from build 7020666, the release the
// adapter was written against, and stay next to the code that reads them.
// Addresses in comments elsewhere in native/ are still build 7020666's.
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
  // (window, option): draws the highlight on an option, counted from the base.
  // The dialogue window's virtual function +e8, called through its vtable.
  uint32_t choice_highlight;
  uint32_t novel_highlight; // the same of the novel window
  uint32_t pod_highlight;   // and of the Pods' window
  uint32_t hack_end; // acts on the hacked machine and clears the globals under hacking_flags
  uint32_t hack_menu; // (menu): the update of the menu after a hack, see hacking_menu.hpp
  uint32_t ship_update; // (player), a frame of the ship in a hacking minigame
  uint32_t credits_ship_update; // the same in the credits of ending E
  uint32_t box_choice; // (box), a frame of a box with Yes and No that waits for the human
  uint32_t self_destruct_input; // whether both sticks are held; takes the controller
  uint32_t difficulty_getter;
  uint32_t partner_stance_getter; // how the partner's AI reads partner_stance_setting
  uint32_t auto_use_item; // the Auto-Use Item chip's per-frame function; takes the player
  uint32_t item_count; // (item_manager, id)
  uint32_t item_usable; // (inventory, id), the menus' own test
  uint32_t use_item; // (item_manager, id, float multiplier); 1 when it used one
  uint32_t item_log; // (id), the HUD line "used. (Remaining: n)"
  uint32_t item_sound; // (id)
  uint32_t create_texture; // (device, texture, source): a Direct3D texture from a DDS in memory
  uint32_t destroy_texture; // releases a texture's Direct3D views; takes them
  uint32_t fill_draw; // (draw): writes the numbers that a draw's shaders read
  uint32_t place_draw; // (object, command, command, thing, ..): its place in the drawing order
  // Two steps of the player's update, each called with the player.
  uint32_t program_press;  // latches a press of the program button, charges it, drops it
  uint32_t program_launch; // launches a latched press; 1 when it did
  // (player), whether the Pod keeps still because of a person: one that is locked onto or
  // can be talked to, or one within 2.5 m with no enemy within 50 m
  uint32_t person_near;
  uint32_t program_update; // (Pod), a frame of the program that it runs
  uint32_t pod_scanning; // (Pod), whether it runs the Scanner and has it equipped
  uint32_t skill_hand_update; // (hand), Hammer's hand follows the android until it strikes
  uint32_t lockon_component; // (handle), the ExLockOn of an entity, or null
  // (entities, direction, origin, range, angle, kind, ignored, count, rays): the entity
  // whose lock-on point is closest to that direction, or null
  uint32_t entity_search;
  uint32_t charge_stop; // (player), ends the sound or effect of a latched program press
  // Called only by the DLL of `build_native.py --move`, see move_hooks.hpp,
  // end_hack_hooks.hpp, hack_lab_hooks.hpp and credits_lab_hooks.hpp.
  uint32_t place_player;  // (player, position, angles, reset camera, seconds)
  uint32_t ground_loaded; // (position)
  uint32_t minigame_end;  // (won, show the menu, skip the ending, leave at once), in phase 0
  uint32_t start_hack;     // (board, by the player), starts the minigame with any board
  uint32_t go_online;      // the only function that switches the game's network on
  uint32_t go_to_phase;    // (phases, phase, name of its subphase)
  uint32_t ui_step;        // the message windows' update, inside the UI step
  uint32_t document_open;  // (window), fills a found document's window; 1 when it did
  uint32_t game_text;      // (text_groups, key, group), the text or null; on the game's thread
  uint32_t ending_card;    // (card), starts the card with an ending's title; 1 once it did
  uint32_t ending_credits; // (phase, request), starts the credits phase, see endings.hpp
  uint32_t ui_resource;    // (number), the texts of a part of the UI or null; on the game's thread
  // Instructions inside functions.
  uint32_t special_press; // ProcessButtons, program button
  uint32_t special_held;
  uint32_t special_decay;
  uint32_t special_consumer;
  uint32_t primary_press; // ProcessButtons, fire button
  uint32_t primary_consumer;
  uint32_t lockon_difficulty; // the lock-on update's call of difficulty_getter, see lock_on.hpp
  // The same call where a ship is hit, in a hack and in the credits of ending E:
  std::array<uint32_t, 2> ship_hit_difficulty;
  uint32_t beam_copy_call; // beam_update's copy of the raw beam end
  uint32_t charged_beam_copy; // Pod B's charged beam: the copy of the shared aim point
  uint32_t bomb_aim_copy; // Bomb's copy of the shared aim point
  uint32_t volt_search_call; // Volt's call of entity_search
  // The programs' look at the human's lock-on, by calls of lockon_component, ascending:
  // Spear, Gravity, Hammer twice, Wave three times, Slow, Bomb.
  std::array<uint32_t, 9> program_lockon_calls;
  std::array<uint32_t, 5> partner_stance_calls; // the partner's calls of partner_stance_getter
  std::array<uint32_t, 7> r010_copy_calls; // r010_update's copies of the aim point, ascending
  std::array<uint32_t, 17> text_callers; // return addresses, in the order of text_caller_channels
  std::array<uint32_t, 2> novel_choice_callers; // the options in the novel window's two layouts
  uint32_t pod_choice_caller; // the options in the Pods' window
  // Return addresses of what draws nothing but somebody's name: the entry of the player's own,
  // the rows of the save slots, and the bodies of players with their messages.
  std::array<uint32_t, 5> name_callers;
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
  uint32_t fast_travel_pick; // the name just confirmed in the access point's menu, or null
  uint32_t fast_travel_destination; // interned name of the access point of the last trip
  uint32_t scene_flags; // hap::SceneState's vector: begin
  uint32_t scene_flag_count;
  uint32_t charname_table; // 0x30 bytes per language
  uint32_t lockon_type;
  uint32_t camera; // cCameraGame's data
  uint32_t screen_size; // width, height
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
  uint32_t novel_window;    // the static cUINovelWindow, the text screens of the story
  uint32_t pod_talk_window; // the static cUIPodTalkWindow
  std::array<uint32_t, 2> text_windows; // radio and banter
  uint32_t boss_bar; // big boss bar HUD object
  uint32_t played;   // handle of the android the human plays
  uint32_t subtitle_manager; // cutscene and movie subtitles
  uint32_t item_slots; // slots 0-255
  uint32_t more_item_slots; // slots 256-455
  uint32_t item_manager;
  uint32_t inventory;
  uint32_t equipped_programs; // per Pod type
  uint32_t hidden_items; // what the Scanner searches: first node, then the end node at +8
  uint32_t difficulty; // 0 Easy to 3 Very Hard
  uint32_t partner_stance_setting; // "Partner NPC Combat Style", see partner_stance.hpp
  uint32_t self_destruct_setting; // whether 2B and 9S may self-destruct
  uint32_t choice_recorder; // nonzero while the game records or replays choice input
  uint32_t text_language; // 0 Japanese, 1 English, then the others
  uint32_t documents;     // the table of documents, see documents.hpp
  uint32_t text_groups;   // all texts of the game in its language, by group and key
  uint32_t player_name;   // wchar_t[17], what the player typed for a new game; in the save
  uint32_t typed_name;    // wchar_t[64], the same before it is confirmed
  uint32_t objective;     // the number of the current objective, see objective.hpp
  // The hacking manager, see hacking.hpp.
  uint32_t hacking_flags;
  uint32_t hacking_phase;
  uint32_t hacking_story; // which hack of the story, -1 for an ordinary one
  uint32_t hacking_target; // the machine's handle
  uint32_t hacking_option; // picked in the menu after a success, -1 for none
  uint32_t hacking_board;  // the number of the board that is played, 0xa21 for qa21
  uint32_t board_timers;   // the timers of a board's script, see hack_board.hpp
  uint32_t frame_time;     // of the last frame, 1 at 60 frames a second
  // The shooter in the credits of ending E, see credits_shooter.hpp.
  uint32_t running_phase; // the object of the story phase that runs
  uint32_t credits_waves; // sends the names, and knows the next line and how the try ended
  uint32_t credits_deaths; // tries lost, then the line a try starts at and whether help is on
  uint32_t other_players; // the messages of other players: records, their count, the room
  uint32_t box;           // the box with a question of the game's own
  uint32_t box_number;    // counts the boxes
  // Read or written only by the DLL of `build_native.py --move`.
  uint32_t phases;             // what go_to_phase takes
  uint32_t online;             // not 0 once the network is on
  uint32_t save_goes_online;   // u8, from the save: loading it switches the network on
  uint32_t other_players_lock; // a critical section, and whether it is in use at +28
};
static_assert(sizeof(Addresses) % sizeof(uint32_t) == 0);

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
    .choice_highlight = 0x8d5160,
    .novel_highlight = 0x8d51d0,
    .pod_highlight = 0x8d5280,
    .hack_end = 0x822d30,
    .hack_menu = 0x999850,
    .ship_update = 0x4bbff0,
    .credits_ship_update = 0x4afa00,
    .box_choice = 0x2f6140,
    .self_destruct_input = 0x49e630,
    .difficulty_getter = 0x9caab0,
    .partner_stance_getter = 0x9cab30,
    .auto_use_item = 0x50e580,
    .item_count = 0x7e3b90,
    .item_usable = 0x7ef2f0,
    .use_item = 0x844300,
    .item_log = 0x8c78f0,
    .item_sound = 0x890e10,
    .create_texture = 0x259e60,
    .destroy_texture = 0x252b60,
    .fill_draw = 0x237e10,
    .place_draw = 0x1ca650,
    .program_press = 0x529080,
    .program_launch = 0x4795b0,
    .person_near = 0x477ff0,
    .program_update = 0x6e6650,
    .pod_scanning = 0x5cfe50,
    .skill_hand_update = 0x5f7250,
    .lockon_component = 0x491320,
    .entity_search = 0x7ebed0,
    .charge_stop = 0x489b00,
    .place_player = 0x4f0fa0,
    .ground_loaded = 0x7c5560,
    .minigame_end = 0x8069b0,
    .start_hack = 0x808990,
    .go_online = 0x3f9740,
    .go_to_phase = 0x7613e0,
    .ui_step = 0x953b50,
    .document_open = 0x919fb0,
    .game_text = 0x9bd770,
    .ending_card = 0x918870,
    .ending_credits = 0x85c160,
    .ui_resource = 0x126e90,
    .special_press = 0x52aa7b,
    .special_held = 0x52aac2,
    .special_decay = 0x52b268,
    .special_consumer = 0x49f4cb,
    .primary_press = 0x52ab76,
    .primary_consumer = 0x49f2f6,
    .lockon_difficulty = 0x51b1b7,
    .ship_hit_difficulty = {0x471567, 0x471186},
    .beam_copy_call = 0x6d2376,
    .charged_beam_copy = 0x6fbd7e,
    .bomb_aim_copy = 0x6f3b2a,
    .volt_search_call = 0x6ec963,
    .program_lockon_calls = {0x6e9171, 0x6eb58d, 0x6ebf0d, 0x6ec51e, 0x6f1209, 0x6f16f6,
                             0x6f1820, 0x6f2c7b, 0x6f3b4b},
    .partner_stance_calls = {0x49d20d, 0x49d25d, 0x49d2ad, 0x49d2fd, 0x49d34d},
    .r010_copy_calls = {0x6f69aa, 0x6f69e9, 0x6f6bca, 0x6f6e93, 0x6f7007, 0x6f7047, 0x6f73d1},
    .text_callers = {0x9088b8, 0x8dab61, 0x9aa2a6, 0x9b1858, 0x9085ce, 0x8dac1d, 0x9089f8,
                     0x904a9d, 0x904ad4, 0x9091b0, 0x975ffc, 0x908654, 0x9098c0, 0x908958,
                     0x90881f, 0x908546, 0x908409},
    .novel_choice_callers = {0x904b8e, 0x904c71},
    .pod_choice_caller = 0x904e0a,
    .name_callers = {0x8dd1dc, 0x8dd261, 0x8de209, 0x8f325f, 0x917480},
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
    .fast_travel_pick = 0x1017b38,
    .fast_travel_destination = 0xfc01a0,
    .scene_flags = 0xfc2718,
    .scene_flag_count = 0xfc2720,
    .charname_table = 0xfc2e20,
    .lockon_type = 0x100d7b4,
    .camera = 0x1020c10,
    .screen_size = 0x177f600,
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
    .novel_window = 0x14154b0,
    .pod_talk_window = 0x1415870,
    .text_windows = {0x14149d8, 0x1414d80},
    .boss_bar = 0x1416340,
    .played = 0x12505dc,
    .subtitle_manager = 0x1416ef0,
    .item_slots = 0x148c834,
    .more_item_slots = 0x148d6d4,
    .item_manager = 0xf56120,
    .inventory = 0x133b890,
    .equipped_programs = 0x14949f8,
    .hidden_items = 0x12541f0,
    .difficulty = 0x1495a10,
    .partner_stance_setting = 0x1495a14,
    .self_destruct_setting = 0x1495a1c,
    .choice_recorder = 0xf6dae8,
    .text_language = 0xf7314c,
    .documents = 0xf668b0,
    .text_groups = 0x1420b10,
    .player_name = 0x145c2f8,
    .typed_name = 0xf64430,
    .objective = 0x1495638,
    .hacking_flags = 0x11ea244,
    .hacking_phase = 0x11ea248,
    .hacking_story = 0x11ea250,
    .hacking_target = 0x1253e48,
    .hacking_option = 0xf568f4,
    .hacking_board = 0x129a838,
    .board_timers = 0x1416920,
    .frame_time = 0x102a310,
    .running_phase = 0x13ecea8,
    .credits_waves = 0x13eb5a0,
    .credits_deaths = 0x13ecdfc,
    .other_players = 0xf6e588,
    .box = 0xf04090,
    .box_number = 0xfbf604,
    .phases = 0x102a360,
    .online = 0x13c979c,
    .save_goes_online = 0x1494ae1,
    .other_players_lock = 0x1416310,
};

// The table for an executable's PE timestamp and image size, or null for any
// other build, including NieRAutomataCompat.exe (0x6ac89501, 0x18b0000).
constexpr const Addresses *addresses_for(uint32_t timestamp, uint64_t image_size) {
  if (timestamp == 0x6ac89519 && image_size == 0x18be000)
    return &build_26534214;
  return nullptr;
}

// Text reaches the shared UI text renderer from many windows; the return
// address identifies which. Only story-speech windows are forwarded.
enum class TextChannel {
  none, npc_body, npc_speaker, objective, cutscene, radio, radio_speaker,
  pod_talk, novel, pickup, quest, choice, choice_copy, novel_choice, pod_choice,
  dialog, count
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
    TextChannel::dialog, // a box of the game's own, such as "Map information unlocked."
};
static_assert(text_caller_channels.size() == Addresses{}.text_callers.size());

constexpr TextChannel text_channel(const Addresses &build, uint32_t return_address) {
  const auto &options = build.novel_choice_callers;
  if (std::find(options.begin(), options.end(), return_address) != options.end())
    return TextChannel::novel_choice;
  if (return_address && return_address == build.pod_choice_caller)
    return TextChannel::pod_choice;
  const auto &callers = build.text_callers;
  const auto found = std::find(callers.begin(), callers.end(), return_address);
  return found == callers.end() ? TextChannel::none
                                : text_caller_channels[found - callers.begin()];
}

} // namespace neur
