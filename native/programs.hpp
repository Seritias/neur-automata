#pragma once

#include <cstdint>
#include <string_view>

namespace neur {

// How a program of hers finds its aim.
enum class Aiming {
  by_itself, // around the android, at a target of the game's choice, or none at all. For
             // Wire and Missile also at the human's lock-on, because they move the android.
  at_target, // at her target if she has one, otherwise where the game aims it: at the
             // human's lock-on, or in front of the android (program_aim.hpp), and Volt at
             // the entity closest to the middle of the picture
  needs_target, // only at her target
};

// Pod program IDs, as in the per-Pod table Addresses::equipped_programs
// (indexed by pod+0x187c) and the active program at pod+0x39b4.
// Activation is the same special press for every program; the Scanner runs only
// while the button stays down (scanner.hpp).
struct ProgramInfo {
  uint32_t id;
  const char *name;
  Aiming aiming;
};

// Mirage, Wave, Wire and Missile move the android: it performs them in an action
// of its own (0xa7 to 0xaa).
inline constexpr ProgramInfo programs[] = {
    {1, "Laser", Aiming::needs_target}, {2, "Mirage", Aiming::by_itself},
    {3, "Hammer", Aiming::at_target},   {4, "Blade", Aiming::by_itself},
    {5, "Spear", Aiming::at_target},    {6, "M Shield", Aiming::by_itself},
    {7, "P Shield", Aiming::by_itself}, {8, "Wave", Aiming::at_target},
    {9, "Wire", Aiming::by_itself},     {10, "Decoy", Aiming::by_itself},
    {11, "Slow", Aiming::at_target},    {12, "Repair", Aiming::by_itself},
    {15, "Bomb", Aiming::at_target},    {19, "Gravity", Aiming::at_target},
    {21, "Volt", Aiming::at_target},    {22, "Missile", Aiming::by_itself},
    {24, "Scanner", Aiming::by_itself},
};
inline constexpr uint32_t hammer = 3;
// The only program the button does not charge: holding it is what makes it run.
inline constexpr uint32_t wire = 9;
inline constexpr uint32_t decoy = 10;
inline constexpr uint32_t scanner = 24;

constexpr const ProgramInfo *program_info(uint32_t id) {
  for (const auto &program : programs)
    if (program.id == id)
      return &program;
  return nullptr;
}
constexpr Aiming aiming(uint32_t id) {
  const auto *program = program_info(id);
  return program ? program->aiming : Aiming::by_itself;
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
