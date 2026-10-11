#pragma once

#include <cstdint>

namespace niero {

// Pod program IDs of build 7020666: the per-Pod equipped table at RVA
// 0x1487578 (indexed by pod+0x187c) and the active program at pod+0x39b4.
// Activation is the same single special press for every program.
struct ProgramInfo {
  uint32_t id;
  const char *name;
  // Programs that move the android (Wire, Missile) belong to the human;
  // Scanner has special-cased input handling and no combat use.
  bool neuro_allowed;
  // Neuro's own target substitutes the aim (R010 scoped aim copies).
  bool neuro_aimed;
};

inline constexpr ProgramInfo programs[] = {
    {1, "Laser", true, true},     {2, "Mirage", true, false},   {3, "Hammer", true, false},
    {4, "Blade", true, false},    {5, "Spear", true, false},    {6, "P Shield", true, false},
    {7, "M Shield", true, false}, {8, "Wave", true, false},     {9, "Wire", false, false},
    {10, "Decoy", true, false},   {11, "Slow", true, false},    {12, "Repair", true, false},
    {15, "Bomb", true, false},    {19, "Gravity", true, false}, {21, "Volt", true, false},
    {22, "Missile", false, false}, {24, "Scanner", false, false},
};

constexpr const ProgramInfo *program_info(uint32_t id) {
  for (const auto &program : programs)
    if (program.id == id)
      return &program;
  return nullptr;
}

constexpr const ProgramInfo *usable_program(uint32_t id) {
  const auto *program = program_info(id);
  return program && program->neuro_allowed ? program : nullptr;
}

// Pod type at pod+0x187c, fixed at creation: 0 gatling (A), 1 laser (B), 2 missiles (C).
enum class PodType : int8_t { none = -1, gatling = 0, laser = 1, missiles = 2 };

constexpr PodType pod_type(uint32_t raw) {
  return raw <= 2 ? static_cast<PodType>(raw) : PodType::none;
}

// Pods whose shots the Pod aim setters and the bullet redirect steer: A's bullets
// and C's missiles. Pod B's beam ignores those (live: turning the Pod made it curl
// away), so the beam's end point is redirected inside its own update instead
// (pod_beam.hpp, verified live on a Moose).
constexpr bool aims_independently(PodType type) {
  return type == PodType::gatling || type == PodType::missiles;
}

constexpr const char *pod_name(PodType type) {
  switch (type) {
  case PodType::gatling: return "A";
  case PodType::laser: return "B";
  case PodType::missiles: return "C";
  default: return "";
  }
}

} // namespace niero
