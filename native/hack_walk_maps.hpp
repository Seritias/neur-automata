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
// Where another sight holds: from this z on.
struct Zone {
  float from_z;
  Sight sight;
};
// A room with fights: a polygon with equal sides, and a door in each side where a way leaves it.
struct Room {
  Vec at;
  float half; // from its middle to a side
  int sides;
};
struct WalkMap {
  int32_t stage;
  Sight sight;
  std::span<const MapPoint> points;
  std::span<const std::array<uint8_t, 2>> edges;
  // For a space with fights, in which the ship flies freely: its outline, and what of that is
  // solid.
  Vec low{}, high{};
  std::span<const Wall> walls{};
  // The rooms in which the ship can be shut in with enemies.
  std::span<const Room> rooms{};
  // Half the width of the ways, for a space that is outlined by its rooms and ways alone.
  float way_half{};
  // How far the camera is from the ship once its move at the start of the scene is over, in
  // metres. She is not asked before that. 0 when there is no such move.
  float camera{};
  bool cores{}; // the hack is won when every core is destroyed
  // Edges that the game can shut with walls that the board does not name. Each leads through one
  // and hardly farther, because the walls are looked for by rays from end to end.
  std::span<const std::array<uint8_t, 2>> doors{};
  std::span<const Zone> zones{};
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
// The hall in which 9S restarts: a long room with three pairs of arms.
inline constexpr MapPoint hall_points[]{
    {{0.0f, -14.2f}, 1}, {{0.0f, -11.5f}, 1}, {{3.5f, -14.2f}, 1}, {{-3.5f, -14.2f}, 1},
    {{7.0f, -14.2f}, 2}, {{17.4f, -14.2f}, 2}, {{-7.0f, -14.2f}, 3}, {{-17.4f, -14.2f}, 3},
    {{0.0f, 0.9f}, 4}, {{0.0f, -1.5f}, 4}, {{0.0f, 3.3f}, 4}, {{3.5f, 0.9f}, 4},
    {{-3.5f, 0.9f}, 4}, {{7.0f, 0.9f}, 5}, {{17.4f, 0.9f}, 5}, {{-7.0f, 0.9f}, 6},
    {{-17.4f, 0.9f}, 6}, {{0.0f, 16.1f}, 7}, {{0.0f, 13.7f}, 7}, {{0.0f, 18.4f}, 7},
    {{3.5f, 16.1f}, 7}, {{-3.5f, 16.1f}, 7}, {{7.0f, 16.1f}, 8}, {{17.4f, 16.1f}, 8},
    {{-7.0f, 16.1f}, 9}, {{-17.4f, 16.1f}, 9}, {{0.0f, 29.0f}, 10}, {{0.0f, 37.9f}, 10},
};
inline constexpr std::array<uint8_t, 2> hall_edges[]{
    {0, 1}, {0, 2}, {0, 3}, {1, 9}, {2, 4}, {3, 6}, {4, 5}, {6, 7}, {8, 9}, {8, 10}, {8, 11},
    {8, 12}, {10, 18}, {11, 13}, {12, 15}, {13, 14}, {15, 16}, {17, 18}, {17, 19}, {17, 20},
    {17, 21}, {19, 26}, {20, 22}, {21, 24}, {22, 23}, {24, 25}, {26, 27},
};
inline constexpr Vec hall_low{-18, -15.9f}, hall_high{18, 38.5f};
inline constexpr Wall hall_walls[]{
    {{10.4f, -6.6f}, {7.6f, 5.9f}},  {{-10.4f, -6.6f}, {7.6f, 5.9f}}, {{10.4f, 8.5f}, {7.6f, 5.9f}},
    {{-10.4f, 8.5f}, {7.6f, 5.9f}}, {{10.4f, 28.1f}, {7.6f, 10.4f}}, {{-10.4f, 28.1f}, {7.6f, 10.4f}},
};
} // namespace maps
} // namespace neur::hack

#include "hack_walk_maps_abd.hpp"
#include "hack_walk_maps_ad1.hpp"
#include "hack_walk_maps_aba.hpp"
#include "hack_walk_maps_ab6.hpp"

namespace neur::hack {
namespace maps {
inline constexpr WalkMap all[]{
    {0xab5, {11, 9, 6}, ab5_points, ab5_edges},
    {0xac8, {11.5f, 9, 5}, hall_points, hall_edges, hall_low, hall_high, hall_walls},
    {0xaea, {10, 10, 5}, hall_points, hall_edges, hall_low, hall_high, hall_walls, {}, 0, 0, true},
    abd,
    ad1,
    abb,
    aba,
    ab6,
};
} // namespace maps

// Whether nothing is left to order: the last node is open, the last core gone or the end of the way
// reached, and only texts and voices follow until the stage ends.
inline bool decided(int32_t stage, uint32_t opened, const Board &board) {
  if (stage == 0xaea)
    return std::ranges::none_of(board.enemies, [](const Enemy &e) { return e.kind == Kind::core; });
  if (stage == 0xabd)
    return board.ship.z > 215;
  return (stage == 0xab5 && opened >= 5) || (stage == 0xac8 && opened >= 6) ||
         (stage == 0xabb && opened >= 1) || (stage == 0xab6 && opened >= 13);
}

// The map of a stage, or null for one that is a single arena or that the human flies.
constexpr const WalkMap *walk_map(int32_t stage) {
  for (const auto &map : maps::all)
    if (map.stage == stage)
      return &map;
  return nullptr;
}
// The same for a ship at this place. The arenas that belong to a stage lie far from its map.
constexpr const WalkMap *walk_map(int32_t stage, Vec ship) {
  constexpr float around = 30; // m
  const auto *map = walk_map(stage);
  if (map)
    for (const auto &[at, place] : map->points)
      if (std::max(at.x - ship.x, ship.x - at.x) < around &&
          std::max(at.z - ship.z, ship.z - at.z) < around)
        return map;
  return nullptr;
}

// The board of a stage does not name the walls of the space itself. Where that is made of rooms
// and ways it is too large for one board, which then is the part around the ship.
inline void add_walls(const WalkMap &map, Board &board) {
  board.low = map.low;
  board.high = map.high;
  board.walls.insert(board.walls.end(), map.walls.begin(), map.walls.end());
  if (!map.way_half)
    return;
  constexpr float around = 27, thick = 0.5f; // m; half the thickness of a wall
  board.low = board.ship - Vec{around, around};
  board.high = board.ship + Vec{around, around};
  // A wall whose inner side goes from a to b.
  const auto add = [&](Vec a, Vec b, Vec outwards) {
    const Vec along = b - a;
    const float part = std::clamp(dot(board.ship - a, along) / dot(along, along), 0.f, 1.f);
    if (length(a + along * part - board.ship) < around * 1.5f)
      board.walls.push_back({(a + b) * 0.5f + outwards * thick,
                             {thick, length(along) / 2}, std::atan2(along.x, along.z), false, true});
  };
  const auto place = [&](uint8_t i) { return map.points[i].place; };
  for (const auto &room : map.rooms) {
    if (length(room.at - board.ship) > room.half * 1.1f + around * 1.5f)
      continue;
    const float turn = 6.2831853f / static_cast<float>(room.sides);
    const float wide = room.half * std::tan(turn / 2);
    for (int k = 0; k < room.sides; ++k) {
      const Vec out{std::sin(turn * static_cast<float>(k)), std::cos(turn * static_cast<float>(k))};
      const Vec middle = room.at + out * room.half, along{out.z, -out.x};
      const bool door = std::ranges::any_of(
          map.points, [&](const MapPoint &p) { return length(p.at - middle) < 0.5f; });
      if (door) {
        add(middle - along * wide, middle - along * map.way_half, out);
        add(middle + along * map.way_half, middle + along * wide, out);
      } else {
        add(middle - along * wide, middle + along * wide, out);
      }
    }
  }
  for (const auto &[a, b] : map.edges) {
    if (place(a) && place(a) == place(b))
      continue;
    const Vec from = map.points[a].at, to = map.points[b].at, along = unit(to - from);
    for (const Vec out : {Vec{along.z, -along.x}, Vec{-along.z, along.x}})
      add(from + out * map.way_half, to + out * map.way_half, out);
  }
}

} // namespace neur::hack
