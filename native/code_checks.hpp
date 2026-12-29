#pragma once

#include "addresses.hpp"
#include <array>
#include <cstddef>
#include <cstdint>

// The code bytes the adapter expects before it hooks or calls anything.
// scripts/check_addresses.py checks them against an executable on disk.
namespace neur::code {

// Loaded-code scans; ? matches any byte.
inline constexpr char processed_scan[] = "C7 ? 90 07 00 00 14 00 00 00 48";
inline constexpr char held_scan[] = "48 89 81 40 07 00 00";
inline constexpr char entity_scan[] =
    "48 C1 E1 04 48 03 ? ? ? ? ? 8B 01 33 C2 A9 00 FF FF FF 75 0F 48 8B 41 08";
// The start of ProcessButtons, which is found by scan.
inline constexpr uint8_t process_buttons_entry[] = {
    0x48, 0x89, 0x5c, 0x24, 0x08, 0x57, 0x48, 0x83, 0xec, 0x60, 0x33, 0xc0, 0x0f, 0x29};

// Bytes that did not change between builds 7020666 and 26534214.
template <size_t N> struct Check {
  uint32_t Addresses::*site;
  uint8_t bytes[N];
};
template <size_t N>
Check(uint32_t Addresses::*, const uint8_t (&)[N]) -> Check<N>;

inline constexpr Check pod_aim_point{&Addresses::pod_aim_point, {
    0x48, 0x89, 0x5c, 0x24, 0x10, 0x48, 0x89, 0x74, 0x24, 0x20, 0x57, 0x48, 0x83, 0xec, 0x20}};
inline constexpr Check pod_aim_entity{&Addresses::pod_aim_entity, {
    0x48, 0x89, 0x5c, 0x24, 0x08, 0x48, 0x89, 0x74, 0x24, 0x10, 0x57, 0x48, 0x83, 0xec, 0x20}};
inline constexpr Check render_text{&Addresses::render_text, {
    0x48, 0x89, 0x5c, 0x24, 0x10, 0x48, 0x89, 0x6c, 0x24, 0x18, 0x48, 0x89, 0x74, 0x24, 0x20}};
inline constexpr Check choice_confirm{&Addresses::choice_confirm, {
    0x40, 0x53, 0x48, 0x83, 0xec, 0x20, 0x83, 0xb9, 0x68, 0x01, 0x00, 0x00, 0xff}};
inline constexpr Check raycast_query{&Addresses::raycast_query, {
    0x48, 0x89, 0x5c, 0x24, 0x18, 0x48, 0x89, 0x74, 0x24, 0x20, 0x57, 0x48, 0x81, 0xec,
    0xc0, 0x00, 0x00, 0x00}};
inline constexpr Check compose_text{&Addresses::compose_text, {
    0x48, 0x8b, 0xc4, 0x55, 0x56, 0x57, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56, 0x41, 0x57,
    0x48, 0x8d, 0xa8, 0x08, 0xfc, 0xff, 0xff}};
inline constexpr Check choice_highlight{&Addresses::choice_highlight, {
    0x4c, 0x8b, 0x91, 0x80, 0x03, 0x00, 0x00, 0x44, 0x8b, 0xda, 0x4d, 0x85, 0xd2, 0x74,
    0x5b, 0x41, 0xb9, 0x09, 0x00, 0x00, 0x00}};
inline constexpr Check novel_highlight{&Addresses::novel_highlight, {
    0x83, 0xb9, 0xb8, 0x03, 0x00, 0x00, 0x00, 0x74, 0x4c, 0x4c, 0x8b, 0x81, 0x80, 0x03,
    0x00, 0x00, 0x4d, 0x85, 0xc0}};
// Takes the window's panel and goes on in the function that does the work.
inline constexpr Check pod_highlight{&Addresses::pod_highlight, {
    0x48, 0x8b, 0x89, 0x78, 0x03, 0x00, 0x00, 0x48, 0x85, 0xc9, 0x0f, 0x85, 0xe0, 0xfc,
    0xff, 0xff, 0xc3}};
inline constexpr Check hack_end{&Addresses::hack_end, {
    0x48, 0x8b, 0xc4, 0x55, 0x57, 0x41, 0x54, 0x41, 0x56, 0x41, 0x57, 0x48, 0x8d, 0x68,
    0xa1, 0x48, 0x81, 0xec, 0xb0, 0x00, 0x00, 0x00, 0x48, 0xc7, 0x45, 0xb7, 0xfe, 0xff,
    0xff, 0xff, 0x48, 0x89, 0x58, 0x18, 0x48, 0x89, 0x70, 0x20, 0x0f, 0x29, 0x70, 0xc8}};
inline constexpr Check ship_update{&Addresses::ship_update, {
    0x48, 0x8b, 0xc4, 0x55, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56, 0x41, 0x57, 0x48, 0x8d,
    0xa8, 0xe8, 0xfd, 0xff, 0xff, 0x48, 0x81, 0xec, 0xf0, 0x02, 0x00, 0x00}};
inline constexpr Check ui_step{&Addresses::ui_step, {
    0x48, 0x8b, 0xc4, 0x57, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56, 0x41, 0x57, 0x48, 0x83,
    0xec, 0x40, 0x48, 0xc7, 0x40, 0xb8, 0xfe, 0xff, 0xff, 0xff, 0x48, 0x89, 0x58, 0x08,
    0x48, 0x89, 0x68, 0x18, 0x48, 0x89, 0x70, 0x20, 0x48, 0x8b, 0xf9, 0x8b, 0x05}};
inline constexpr Check r010_update{&Addresses::r010_update, {
    0x40, 0x55, 0x56, 0x41, 0x55, 0x48, 0x8d, 0xac, 0x24, 0x80, 0xfe, 0xff, 0xff}};
inline constexpr Check copy_vec4{&Addresses::copy_vec4, {
    0x0f, 0x10, 0x02, 0x0f, 0x11, 0x01, 0xc3}};
inline constexpr Check beam_update{&Addresses::beam_update, {
    0x48, 0x8b, 0xc4, 0x55, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56, 0x41, 0x57, 0x48, 0x8d,
    0xa8, 0xa8}};
// Human special input records both the bit and its buffered press counter.
inline constexpr Check special_press{&Addresses::special_press, {
    0x8b, 0x83, 0x90, 0x07, 0x00, 0x00, 0x83, 0x8b, 0x3c, 0x07, 0x00, 0x00, 0x10, 0x89,
    0x83, 0x80, 0x07, 0x00, 0x00}};
inline constexpr Check special_held{&Addresses::special_held, {
    0x83, 0x8b, 0x38, 0x07, 0x00, 0x00, 0x10}};
inline constexpr Check special_consumer{&Addresses::special_consumer, {
    0x8b, 0x89, 0x80, 0x07, 0x00}};
inline constexpr Check special_decay{&Addresses::special_decay, {
    0x8b, 0x81, 0x80, 0x07, 0x00, 0x00, 0x85, 0xc0, 0x7e, 0x08, 0xff, 0xc8, 0x89, 0x81,
    0x80, 0x07, 0x00, 0x00}};
inline constexpr Check primary_press{&Addresses::primary_press, {
    0x8b, 0x83, 0x90, 0x07, 0x00, 0x00, 0x83, 0x8b, 0x3c, 0x07, 0x00, 0x00, 0x40, 0x89,
    0x83, 0x88, 0x07, 0x00, 0x00}};
inline constexpr Check primary_consumer{&Addresses::primary_consumer, {
    0x8b, 0x91, 0x88, 0x07, 0x00, 0x00}};

// Longer code with displacements in it; ? matches any byte.
struct Pattern {
  uint32_t Addresses::*site;
  const char *bytes;
};
// The menu after a hack. It reads the count of options and its stage first.
inline constexpr Pattern hack_menu{&Addresses::hack_menu,
    "48 8B C4 56 57 41 56 48 83 EC 60 48 C7 40 B0 FE FF FF FF 48 89 58 10 48 89 68 18 "
    "48 8B 05 ? ? ? ? 48 33 C4 48 89 44 24 50 48 8B F9 83 B9 D0 02 00 00 01 8B 89 8C 00 00 00"};
// The functions behind a recovery item, and the Auto-Use Item chip's.
inline constexpr Pattern item_functions[] = {
    {&Addresses::auto_use_item,
     "40 53 48 81 EC A0 01 00 00 48 8B 05 ? ? ? ? 48 33 C4 48 89 84 24 40 01 00 00 48 8B 01 "
     "48 8B D9 FF 90 50 03 00 00"},
    {&Addresses::item_count,
     "48 89 5C 24 08 57 48 83 EC 20 8B FA 83 FA FF 74 49 48 8D 0D ? ? ? ? E8 ? ? ? ? 83 F8 07"},
    {&Addresses::item_usable,
     "48 89 5C 24 08 48 89 6C 24 10 56 57 41 56 48 83 EC 20 F7 05 ? ? ? ? 00 00 04 00 8B FA"},
    {&Addresses::use_item,
     "40 53 55 57 48 83 EC 60 0F 29 74 24 50 48 8B 05 ? ? ? ? 48 33 C4 48 89 44 24 40 "
     "48 63 DA 0F 28 F2"},
    {&Addresses::item_log,
     "40 57 48 83 EC 40 48 C7 44 24 30 FE FF FF FF 48 89 5C 24 50 8B D9 83 3D ? ? ? ? 00 74 5F"},
    {&Addresses::item_sound,
     "40 53 48 83 EC 20 8B D9 83 F9 FF 75 08 33 C0 48 83 C4 20 5B C3 8B D3 48 8D 0D ? ? ? ? "
     "E8 ? ? ? ? 48 8B C8 48 8D 15"},
};

// The HUD's quick items, which do not go by item_usable.
inline constexpr Pattern quick_items[] = {
    {&Addresses::quick_item,
     "40 53 48 83 EC 30 C7 81 20 01 00 00 00 00 70 42 48 8B D9 C7 81 1C 01 00 00 00 00 70 42 "
     "48 63 81 08 01 00 00 48 63 8C 81 E0 00 00 00 48 8D 04 49"},
    {&Addresses::hp_full,
     "40 57 48 83 EC 20 48 8D 15 ? ? ? ? 48 8D 4C 24 30 E8 ? ? ? ? 48 8B D0 48 8D 4C 24 38 "
     "E8 ? ? ? ? 48 8B C8 E8 ? ? ? ? 48 8B C8 E8 ? ? ? ? 48 8B F8 48 85 C0 74 33 48 8B 10 "
     "48 8B C8 48 89 5C 24 40 FF 92 F8 00 00 00 48 8B 17 48 8B CF 8B D8 FF 92 F0 00 00 00 3B D8"},
};

// What makes and drops a texture, for the title screen's logo.
inline constexpr Pattern title_logo[] = {
    {&Addresses::create_texture,
     "48 89 4C 24 08 55 56 57 41 54 41 55 41 56 41 57 48 8D 6C 24 F0 48 81 EC 10 01 00 00 "
     "48 C7 45 00 FE FF FF FF 48 89 9C 24 58 01 00 00 4D 8B E0 4C 8B F2 48 8B C1 48 8D 0D"},
    {&Addresses::destroy_texture,
     "41 56 48 83 EC 30 48 C7 44 24 20 FE FF FF FF 48 89 5C 24 40 48 89 74 24 48 "
     "48 89 7C 24 50 48 8B D9 48 8B 09 48 85 C9 74 07 48 8B 01 FF 50 10 90 48 8B 4B 08"},
    {&Addresses::fill_draw,
     "48 81 EC 98 00 00 00 48 8B 41 10 4C 8B C9 48 8B 11 0F 29 B4 24 80 00 00 00 "
     "0F 29 7C 24 70 48 8B 80 D8 00 00 00 48 89 42 50"},
    {&Addresses::place_draw,
     "48 89 5C 24 10 48 89 6C 24 18 56 57 41 56 48 83 EC 30 48 8B D9 4D 8B F1 "
     "0F B7 89 8E 00 00 00 49 8B F0 48 8B FA 66 83 F9 FD"},
};

// Reads the player and the lists of entities, and changes nothing.
inline constexpr Pattern person_near{&Addresses::person_near,
    "48 89 5C 24 08 57 48 83 EC 40 F6 05 ? ? ? ? 04 48 8B D9 0F 85 ? ? ? ? "
    "83 B9 24 70 01 00 00 0F 85 ? ? ? ? 83 B9 E4 1A 00 00 00"};

// The functions behind a program that no Pod carries.
inline constexpr Pattern program_kit[] = {
    {&Addresses::program_press,
     "4C 8B DC 57 48 81 EC A0 01 00 00 48 8B 05 ? ? ? ? 48 33 C4 48 89 84 24 50 01 00 00 "
     "83 B9 60 5B 01 00 00 48 8B F9"},
    {&Addresses::program_launch,
     "48 89 5C 24 20 57 48 83 EC 30 0F 57 C0 48 8B D9 0F 2F 81 58 78 01 00 0F 82 ? ? ? ? "
     "83 B9 64 0B 01 00 00"},
    {&Addresses::program_update,
     "48 89 5C 24 08 57 48 83 EC 30 8B 81 B4 39 00 00 48 8B D9 FF C8 0F 29 74 24 20 "
     "0F 57 F6 83 F8 17 0F 87"},
    {&Addresses::pod_scanning,
     "40 53 48 83 EC 20 83 B9 84 18 00 00 00 48 8B D9 74 74 F6 81 C0 05 00 00 01 74 6B "
     "83 B9 B4 39 00 00 18"},
    {&Addresses::charge_stop,
     "40 53 48 81 EC 40 01 00 00 48 8B 05 ? ? ? ? 48 33 C4 48 89 84 24 30 01 00 00 "
     "83 B9 D0 5E 01 00 00 48 8B D9"},
};

// What a program goes by when it aims.
inline constexpr Pattern program_aim[] = {
    {&Addresses::skill_hand_update,
     "40 53 48 83 EC 20 48 8B D9 E8 ? ? ? ? F7 83 64 08 00 00 00 01 00 00 75 5F "
     "48 8D 93 30 08 00 00"},
    {&Addresses::lockon_component,
     "48 83 EC 28 E8 ? ? ? ? 48 85 C0 74 3B 48 8B C8 48 89 5C 24 20 E8 ? ? ? ? 48 8B D8"},
    {&Addresses::entity_search,
     "48 8B C4 4C 89 40 18 48 89 48 08 55 56 57 41 54 41 55 41 56 41 57 48 8D 68 98 "
     "48 81 EC 30 01 00 00"},
};

// What places the player, for the DLL of `build_native.py --move`.
inline constexpr Pattern player_placement[] = {
    {&Addresses::place_player,
     "48 8B C4 55 56 57 41 54 41 55 48 8D 68 A9 48 81 EC A0 00 00 00 81 B9 70 06 00 00 "
     "D3 00 00 00 45 8B E9 49 8B F8 4C 8B E2 48 8B F1"},
    {&Addresses::ground_loaded,
     "48 83 EC 38 83 3D ? ? ? ? 00 75 0A B8 01 00 00 00 48 83 C4 38 C3 4C 8B C9 "
     "4C 8D 44 24 48 48 8D 4C 24 20 48 8D 54 24 50"},
};

// What ends 9S's hacking minigame. It reads the phase first, and sets the next one.
inline constexpr Pattern minigame_end{&Addresses::minigame_end,
    "48 83 EC 38 83 3D ? ? ? ? 00 0F 85 C2 00 00 00 83 3D ? ? ? ? 01 8B 05 ? ? ? ? "
    "C7 05 ? ? ? ? 05 00 00 00 C7 05 ? ? ? ? 00 00 00 00 75 10 0F BA E8 0E"};

// What starts the minigame with a board of any number, when none runs.
inline constexpr Pattern start_hack{&Addresses::start_hack,
    "40 55 56 48 83 EC 48 83 3D ? ? ? ? 00 8B EA 8B F1 0F 85 ? ? ? ? 83 3D ? ? ? ? 00 "
    "0F 85 ? ? ? ? F7 05 ? ? ? ? 00 00 80 00"};

// A frame of the ship in the credits of ending E.
inline constexpr Pattern credits_ship_update{&Addresses::credits_ship_update,
    "40 55 53 57 41 56 48 8D AC 24 58 FE FF FF 48 81 EC A8 02 00 00 48 8B 05 ? ? ? ? "
    "48 33 C4 48 89 85 00 01 00 00 48 8B 01 48 8B F9 C7 81 D4 26 01 00 04 00 00 00"};
// What waits for the human's Yes or No in a box of the game's own.
inline constexpr Pattern box_choice{&Addresses::box_choice,
    "48 89 5C 24 08 48 89 74 24 10 57 48 83 EC 20 8B 71 48 48 8B D9 48 8B 49 60 E8 ? ? ? ? "
    "BF 02 00 00 00 85 C0 74 3C 48 8B 4B 60 E8 ? ? ? ? 83 F8 01 8D 47 FF 75 02 8B C7 89 43 48"};

// What switches the network on, and what starts a story phase, for the same DLL.
inline constexpr Pattern go_online{&Addresses::go_online,
    "48 83 EC 58 83 3D ? ? ? ? 00 0F 84 ? ? ? ? 83 3D ? ? ? ? 00 0F 85 ? ? ? ? 33 C0 "
    "48 C7 44 24 38 01 00 00 00 48 89 44 24 20 48 8D 4C 24 20"};
inline constexpr Pattern go_to_phase{&Addresses::go_to_phase,
    "48 83 EC 48 33 C0 48 C7 44 24 28 78 00 00 00 4C 8D 4C 24 20 48 89 44 24 20 "
    "48 89 44 24 30 E8 ? ? ? ?"};

// What fills a document's window, and the lookup of a text.
inline constexpr Pattern document_functions[] = {
    {&Addresses::document_open,
     "40 53 48 81 EC 80 00 00 00 48 8B 05 ? ? ? ? 48 33 C4 48 89 44 24 60 48 8B D9 "
     "E8 ? ? ? ? 85 C0 0F 84 ? ? ? ? 81 4B 24 00 00 80 00"},
    {&Addresses::game_text,
     "4C 8B C9 41 83 F8 25 77 13 85 D2 74 0F 49 63 C0 48 6B C8 58 49 03 C9 E9 ? ? ? ? 33 C0 C3"},
};

// What shows an ending's title, what starts the credits, and the lookup of their texts.
inline constexpr Pattern ending_functions[] = {
    {&Addresses::ending_card,
     "40 57 48 83 EC 20 48 8B F9 E8 ? ? ? ? 85 C0 75 06 48 83 C4 20 5F C3 "
     "81 4F 24 00 00 00 40 48 8D 0D ? ? ? ? 81 4F 28 00 00 00 40"},
    {&Addresses::ending_credits,
     "48 8B C4 55 41 56 41 57 48 8B EC 48 83 EC 50 48 C7 45 F0 FE FF FF FF 48 89 58 10 "
     "48 89 70 18 48 89 78 20 4C 8B F2 48 8B F9 81 0D ? ? ? ? 00 00 42 60"},
    {&Addresses::ui_resource,
     "48 8B 15 ? ? ? ? 48 8B 05 ? ? ? ? 4C 8D 04 D2 4A 8D 14 80 48 3B C2 74 12 "
     "0F 1F 44 00 00 3B 08 74 10 48 83 C0 24"},
};

// Code with relative displacements differs per build, so it is computed.
inline constexpr uint32_t call_size = 5;
// The displacement of an instruction that ends at `next` and refers to `target`.
template <size_t N>
constexpr void put_rel32(std::array<uint8_t, N> &code, size_t at, uint32_t next,
                         uint32_t target) {
  const uint32_t displacement = target - next;
  for (size_t i = 0; i < 4; ++i)
    code[at + i] = static_cast<uint8_t>(displacement >> (8 * i));
}
constexpr std::array<uint8_t, call_size> call(uint32_t site, uint32_t target) {
  std::array<uint8_t, call_size> code{0xe8};
  put_rel32(code, 1, site + call_size, target);
  return code;
}
// The whole getter: mov eax, [partner_stance_setting]; ret.
constexpr std::array<uint8_t, 7> partner_stance_getter(const Addresses &build) {
  std::array<uint8_t, 7> code{0x8b, 0x05, 0, 0, 0, 0, 0xc3};
  put_rel32(code, 2, build.partner_stance_getter + 6, build.partner_stance_setting);
  return code;
}
// The whole raycast wrapper: it loads collision_world and calls raycast_query.
constexpr std::array<uint8_t, 35> raycast(const Addresses &build) {
  std::array<uint8_t, 35> code{
      0x48, 0x83, 0xec, 0x38, 0x4c, 0x89, 0x4c, 0x24, 0x20, 0x4d, 0x8b, 0xc8,
      0x4c, 0x8b, 0xc2, 0x48, 0x8b, 0xd1, 0x48, 0x8d, 0x0d, 0,    0,    0,
      0,    0xe8, 0,    0,    0,    0,    0x48, 0x83, 0xc4, 0x38, 0xc3};
  put_rel32(code, 21, build.raycast + 25, build.collision_world);
  put_rel32(code, 26, build.raycast + 30, build.raycast_query);
  return code;
}
// The start of the two-stick read, up to its third flag test's jump.
constexpr std::array<uint8_t, 40> self_destruct_input(const Addresses &build) {
  std::array<uint8_t, 40> code{
      0x48, 0x83, 0xec, 0x28, 0xf7, 0x05, 0,    0,    0,    0,    0x00, 0x00, 0x20, 0x00,
      0x75, 0x51, 0xf7, 0x05, 0,    0,    0,    0,    0x00, 0x00, 0x00, 0x20, 0x75, 0x45,
      0xf7, 0x05, 0,    0,    0,    0,    0x00, 0x40, 0x00, 0x00, 0x75, 0x39};
  put_rel32(code, 6, build.self_destruct_input + 14, build.flags_stop);
  put_rel32(code, 18, build.self_destruct_input + 26, build.flags_stop2);
  put_rel32(code, 30, build.self_destruct_input + 38, build.flags_game);
  return code;
}
// The lock-on update's difficulty test: the call, `cmp eax, 2` and the cmovge
// that drops the lock.
constexpr std::array<uint8_t, 21> lockon_test(const Addresses &build) {
  std::array<uint8_t, 21> code{0xe8, 0,    0,    0,    0,    0x8b, 0x97, 0x70, 0x06, 0x00, 0x00,
                               0x83, 0xf8, 0x02, 0x8b, 0xc6, 0x8b, 0xce, 0x0f, 0x4d, 0xde};
  put_rel32(code, 1, build.lockon_difficulty + call_size, build.difficulty_getter);
  return code;
}
// The difficulty test of a hit on the ship: the call, `cmp eax, 3` and jne.
constexpr std::array<uint8_t, 9> ship_hit_test(const Addresses &build, uint32_t site) {
  std::array<uint8_t, 9> code{0xe8, 0, 0, 0, 0, 0x83, 0xf8, 0x03, 0x75};
  put_rel32(code, 1, site + call_size, build.difficulty_getter);
  return code;
}
// The whole difficulty getter: mov eax, [difficulty]; ret.
constexpr std::array<uint8_t, 7> difficulty_getter(const Addresses &build) {
  std::array<uint8_t, 7> code{0x8b, 0x05, 0, 0, 0, 0, 0xc3};
  put_rel32(code, 2, build.difficulty_getter + 6, build.difficulty);
  return code;
}

} // namespace neur::code
