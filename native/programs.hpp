#pragma once

#include <cstdint>
#include <string_view>

namespace neur {

// Pod program IDs, as in the per-Pod table Addresses::equipped_programs
// (indexed by pod+0x187c) and the active program at pod+0x39b4.
// Activation is the same special press for every program; the Scanner runs only
// while the button stays down (scanner.hpp).
struct ProgramInfo {
  uint32_t id;
  const char *name;
  // Neuro's own target substitutes the aim (R010 scoped aim copies). The others
  // aim themselves: at the human's lock-on target, at a spot or around the android.
  bool neuro_aimed;
};

// Mirage, Wave, Wire and Missile move the android: it performs them in an action
// of its own (0xa7 to 0xaa).
inline constexpr ProgramInfo programs[] = {
    {1, "Laser", true},     {2, "Mirage", false},   {3, "Hammer", false}, {4, "Blade", false},
    {5, "Spear", false},    {6, "M Shield", false}, {7, "P Shield", false}, {8, "Wave", false},
    {9, "Wire", false},     {10, "Decoy", false},   {11, "Slow", false},  {12, "Repair", false},
    {15, "Bomb", false},    {19, "Gravity", false}, {21, "Volt", false},  {22, "Missile", false},
    {24, "Scanner", false},
};
// The only program the button does not charge: holding it is what makes it run.
inline constexpr uint32_t scanner = 24;

constexpr const ProgramInfo *program_info(uint32_t id) {
  for (const auto &program : programs)
    if (program.id == id)
      return &program;
  return nullptr;
}
constexpr const ProgramInfo *program_named(std::string_view name) {
  for (const auto &program : programs)
    if (name == program.name)
      return &program;
  return nullptr;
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

constexpr PodType pod_named(std::string_view name) {
  return name == "A" ? PodType::gatling : name == "B" ? PodType::laser
         : name == "C" ? PodType::missiles : PodType::none;
}

} // namespace neur
