#pragma once

// The factory: taking over a robot, and the network behind it. A part of hack_walk_maps.hpp,
// which includes it after the types.
namespace neur::hack::maps {

// Four rooms in a cross. Blocks keep the ship out of the two behind the robot.
inline constexpr MapPoint abb_points[]{
    {{0.0f, 0.0f}, 1}, {{8.8f, 0.0f}, 1}, {{50.0f, 0.0f}, 2}, {{41.2f, 0.0f}, 2},
    {{50.0f, 8.8f}, 2}, {{58.8f, 0.0f}, 2}, {{50.0f, 50.0f}, 3}, {{50.0f, 41.2f}, 3},
    {{100.0f, 0.0f}, 4}, {{91.2f, 0.0f}, 4}, {{25.0f, 0.0f}}, {{50.0f, 25.0f}}, {{75.0f, 0.0f}},
};
inline constexpr std::array<uint8_t, 2> abb_edges[]{
    {0, 1}, {1, 10}, {2, 3}, {2, 4}, {2, 5}, {3, 10}, {4, 11}, {5, 12}, {6, 7}, {7, 11}, {8, 9},
    {9, 12},
};
inline constexpr WalkMap abb{
    0xabb, {15, 24, 7}, abb_points, abb_edges, {}, {}, {}, {}, 0, 18};

// The main way leads along +z through two rooms with a gate, a crossing and a third gate to the
// large room at its end. Side ways lead to three rooms with a node. Red blocks move through the
// crossing, so there the ship stops at a door and not in the middle. The large room begins only where
// its fight does, or it would count as a dead end before that.
inline constexpr MapPoint aba_points[]{
    {{-1.7f, -2.2f}, 1}, {{-1.7f, 6.6f}, 1}, {{-1.7f, 47.8f}, 2}, {{-1.7f, 39.0f}, 2},
    {{-1.7f, 56.6f}, 2}, {{-10.5f, 47.8f}, 2}, {{-51.7f, 47.8f}, 3}, {{-42.9f, 47.8f}, 3},
    {{-1.7f, 97.8f}, 4}, {{-1.7f, 89.0f}, 4}, {{-1.7f, 106.6f}, 4}, {{-1.7f, 139.0f}, 5},
    {{-1.7f, 156.6f}, 5}, {{7.1f, 147.8f}, 5}, {{48.3f, 147.8f}, 6}, {{39.5f, 147.8f}, 6},
    {{48.3f, 139.0f}, 6}, {{54.5f, 154.0f}, 6}, {{48.3f, 97.8f}, 7}, {{48.3f, 106.6f}, 7},
    {{57.1f, 97.8f}, 7}, {{98.3f, 97.8f}, 8}, {{89.5f, 97.8f}, 8}, {{98.3f, 197.8f}, 9},
    {{92.1f, 191.6f}, 9}, {{-1.7f, 197.8f}, 10}, {{-1.7f, 189.0f}, 10}, {{-1.7f, 206.6f}, 10},
    {{-1.7f, 374.0f}, 11}, {{-1.7f, 368.5f}}, {{-1.7f, 22.8f}}, {{-26.7f, 47.8f}},
    {{-1.7f, 72.8f}}, {{-1.7f, 122.8f}}, {{23.3f, 147.8f}}, {{48.3f, 122.8f}}, {{73.3f, 97.8f}},
    {{73.3f, 172.8f}}, {{-1.7f, 172.8f}}, {{-1.7f, 233.6f}}, {{-1.7f, 260.6f}}, {{-1.7f, 287.6f}},
    {{-1.7f, 314.5f}}, {{-1.7f, 341.5f}}, {{-1.7f, 397.9f}, 11},
};
inline constexpr std::array<uint8_t, 2> aba_edges[]{
    {0, 1}, {1, 30}, {2, 3}, {2, 4}, {2, 5}, {3, 30}, {4, 32}, {5, 31}, {6, 7}, {7, 31}, {8, 9},
    {8, 10}, {9, 32}, {10, 33}, {11, 12}, {11, 13}, {11, 33}, {12, 13}, {12, 38}, {13, 34},
    {14, 15}, {14, 16}, {14, 17}, {15, 34}, {16, 35}, {17, 37}, {18, 19}, {18, 20}, {19, 35},
    {20, 36}, {21, 22}, {22, 36}, {23, 24}, {24, 37}, {25, 26}, {25, 27}, {26, 38}, {27, 39},
    {28, 29}, {28, 44}, {29, 43}, {39, 40}, {40, 41}, {41, 42}, {42, 43},
};
inline constexpr Room aba_rooms[]{
    {{-1.7f, -2.2f}, 8.8f, 8},
    {{-1.7f, 47.8f}, 8.8f, 8},
    {{-51.7f, 47.8f}, 8.8f, 8},
    {{-1.7f, 97.8f}, 8.8f, 8},
    {{-1.7f, 147.8f}, 8.8f, 8},
    {{48.3f, 147.8f}, 8.8f, 8},
    {{48.3f, 97.8f}, 8.8f, 8},
    {{98.3f, 97.8f}, 8.8f, 8},
    {{98.3f, 197.8f}, 8.8f, 8},
    {{-1.7f, 197.8f}, 8.8f, 8},
    {{-1.7f, 397.9f}, 29.4f, 16},
};
inline constexpr WalkMap aba{
    0xaba, {17, 25, 9.5f}, aba_points, aba_edges, {}, {}, {}, aba_rooms, 1.47f, 22};

} // namespace neur::hack::maps
