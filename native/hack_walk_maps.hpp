#pragma once

#include "hack_pilot.hpp"
#include <span>

// Where the ship can fly in the hacks of the story that are larger than one arena. The points
// are our own: chosen and measured so that the ship's body can go straight along every edge,
// and that every spot it can reach has a point in sight.
namespace neur::hack {

struct MapPoint {
  Vec at;
  // A place is a room, a fork or a dead end: where there can be something to decide. Its number
  // is the same for all of its points, the doors among them, and the ship stops at the first.
  // Every node has to lie in one. 0 is a point on the way between two places.
  int place{};
};
// How far the picture shows around the ship for certain, in metres on the board. The camera lags
// behind a moving ship, so this is a metre less than measured.
struct Sight {
  float side, up, down;
};
struct WalkMap {
  int32_t stage;
  Sight sight;
  std::span<const MapPoint> points;
  std::span<const std::array<uint8_t, 2>> edges;
};

namespace maps {
// The machine network.
inline constexpr MapPoint ab5_points[]{
    {{-1.9f, 1.1f}, 1}, {{-2.4f, 21.9f}, 2}, {{-3.9f, 23.1f}, 2}, {{-1.2f, 12.9f}, 2},
    {{9.1f, 19.1f}, 3}, {{9.1f, 19.6f}, 3}, {{7.1f, 21.9f}, 3}, {{-23.9f, 37.1f}, 4},
    {{-20.4f, 35.1f}, 4}, {{-23.6f, 32.1f}, 4}, {{-14.4f, 37.9f}, 4}, {{-24.0f, -3.5f}, 5},
    {{-19.9f, -4.9f}, 5}, {{-33.9f, 1.1f}, 5}, {{-29.9f, -7.9f}, 5}, {{-18.6f, -6.9f}, 5},
    {{-25.1f, 2.1f}, 5}, {{-41.9f, 15.1f}, 6}, {{-40.4f, 13.6f}, 6}, {{18.1f, -8.9f}, 7},
    {{24.1f, -9.9f}, 7}, {{24.1f, 0.1f}, 7}, {{30.4f, 16.4f}, 8}, {{24.4f, 16.4f}, 9},
    {{21.0f, 36.6f}, 10}, {{11.1f, 33.1f}, 10}, {{29.9f, 36.6f}, 10}, {{-22.9f, 11.1f}},
    {{-3.9f, -15.9f}}, {{36.1f, 23.1f}}, {{30.1f, 11.1f}}, {{-0.9f, 8.1f}}, {{-38.9f, 3.1f}},
    {{-11.9f, 25.1f}}, {{-20.9f, 11.1f}}, {{-39.9f, 11.1f}}, {{35.6f, 36.6f}},
    {{36.1f, 36.1f}}, {{36.1f, 23.6f}}, {{35.6f, 23.1f}}, {{30.9f, 23.1f}}, {{30.4f, 22.6f}},
    {{30.1f, 11.4f}}, {{29.9f, 11.1f}}, {{24.6f, 10.9f}}, {{24.4f, 10.6f}}, {{18.1f, -11.6f}},
    {{18.1f, -12.9f}}, {{17.9f, -13.1f}}, {{2.6f, -13.1f}}, {{-12.9f, -13.1f}},
    {{-25.1f, 8.6f}}, {{-23.6f, 21.1f}}, {{-12.1f, 37.9f}}, {{-11.9f, 37.6f}},
    {{-11.6f, 30.4f}}, {{-36.4f, 2.9f}}, {{-38.4f, 2.9f}}, {{-38.9f, 10.6f}},
    {{-39.4f, 11.1f}}, {{-40.1f, 11.4f}},
};
inline constexpr std::array<uint8_t, 2> ab5_edges[]{
    {0, 31}, {1, 2}, {1, 3}, {1, 6}, {1, 55}, {2, 33}, {3, 31}, {4, 5}, {5, 6}, {7, 8}, {7, 9},
    {7, 10}, {8, 9}, {8, 10}, {9, 52}, {10, 53}, {11, 12}, {11, 13}, {11, 14}, {11, 15},
    {11, 16}, {11, 50}, {11, 56}, {12, 13}, {12, 14}, {12, 15}, {12, 16}, {13, 56}, {14, 15},
    {14, 16}, {15, 50}, {16, 51}, {17, 18}, {18, 60}, {19, 20}, {19, 21}, {19, 46}, {20, 21},
    {21, 45}, {22, 23}, {22, 41}, {22, 42}, {24, 25}, {24, 26}, {26, 36}, {27, 34}, {27, 51},
    {28, 49}, {29, 38}, {29, 39}, {30, 42}, {30, 43}, {32, 57}, {32, 58}, {33, 55}, {34, 51},
    {35, 59}, {35, 60}, {36, 37}, {37, 38}, {38, 39}, {39, 40}, {40, 41}, {42, 43}, {43, 44},
    {44, 45}, {46, 47}, {47, 48}, {48, 49}, {49, 50}, {51, 52}, {53, 54}, {54, 55}, {56, 57},
    {58, 59},
};
inline constexpr WalkMap all[]{
    {0xab5, {11, 9, 6}, ab5_points, ab5_edges},
};
} // namespace maps

// The map of a stage, or null for one that is a single arena or that the human flies.
constexpr const WalkMap *walk_map(int32_t stage) {
  for (const auto &map : maps::all)
    if (map.stage == stage)
      return &map;
  return nullptr;
}

} // namespace neur::hack
