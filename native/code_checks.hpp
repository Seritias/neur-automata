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
// The whole difficulty getter: mov eax, [difficulty]; ret.
constexpr std::array<uint8_t, 7> difficulty_getter(const Addresses &build) {
  std::array<uint8_t, 7> code{0x8b, 0x05, 0, 0, 0, 0, 0xc3};
  put_rel32(code, 2, build.difficulty_getter + 6, build.difficulty);
  return code;
}

} // namespace neur::code
