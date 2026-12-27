#pragma once

// The map of ab6 for hack_walk_maps.hpp, which includes this after its types: 9S's self check in
// a hall, a bridge, and the Bunker's server, a ring with two ways round it. Its three nodes each
// lead to an arena of its own.
namespace neur::hack::maps {

inline constexpr MapPoint ab6_points[]{
    {{0.0f, -14.2f}, 1}, {{0.0f, -11.5f}, 1}, {{3.5f, -14.2f}, 1}, {{-3.5f, -14.2f}, 1},
    {{7.0f, -14.2f}, 2}, {{17.4f, -14.2f}, 2}, {{-7.0f, -14.2f}, 3}, {{-17.4f, -14.2f}, 3},
    {{0.0f, 0.9f}, 4}, {{0.0f, -1.5f}, 4}, {{0.0f, 3.3f}, 4}, {{3.5f, 0.9f}, 4},
    {{-3.5f, 0.9f}, 4}, {{7.0f, 0.9f}, 5}, {{17.4f, 0.9f}, 5}, {{-7.0f, 0.9f}, 6},
    {{-17.4f, 0.9f}, 6}, {{0.0f, 17.2f}, 7}, {{0.0f, 13.7f}, 7}, {{0.0f, 19.4f}, 7},
    {{3.5f, 16.1f}, 7}, {{-3.5f, 16.1f}, 7}, {{7.0f, 16.1f}, 8}, {{17.4f, 16.1f}, 8},
    {{-7.0f, 16.1f}, 9}, {{-17.4f, 16.1f}, 9}, {{0.0f, 31.5f}, 10}, {{0.0f, 29.9f}, 10},
    {{1.6f, 32.8f}, 10}, {{1.6f, 35.0f}, 10}, {{0.0f, 37.6f}, 10}, {{0.0f, 27.9f}},
    {{0.0f, 39.9f}}, {{0.0f, 60.0f}}, {{0.0f, 80.0f}}, {{0.0f, 98.4f}}, {{0.0f, 101.3f}, 11},
    {{0.0f, 100.5f}, 11}, {{39.1f, 140.0f}, 12}, {{-39.1f, 140.0f}, 13}, {{0.1f, 179.3f}, 14},
    {{10.1f, 177.7f}}, {{19.5f, 173.8f}}, {{27.6f, 167.6f}}, {{33.8f, 159.5f}}, {{37.7f, 150.1f}},
    {{37.7f, 129.9f}}, {{33.8f, 120.5f}}, {{27.6f, 112.4f}}, {{19.5f, 106.2f}}, {{10.1f, 102.3f}},
    {{-10.1f, 102.3f}}, {{-19.5f, 106.2f}}, {{-27.6f, 112.4f}}, {{-33.8f, 120.5f}},
    {{-37.7f, 129.9f}}, {{-37.7f, 150.1f}}, {{-33.8f, 159.5f}}, {{-27.6f, 167.6f}},
    {{-19.5f, 173.8f}}, {{-10.1f, 177.7f}},
};
inline constexpr std::array<uint8_t, 2> ab6_edges[]{
    {0, 1}, {0, 2}, {0, 3}, {1, 9}, {2, 4}, {3, 6}, {4, 5}, {6, 7}, {8, 9}, {8, 10}, {8, 11},
    {8, 12}, {10, 18}, {11, 13}, {12, 15}, {13, 14}, {15, 16}, {17, 18}, {17, 19}, {17, 20},
    {17, 21}, {19, 31}, {20, 22}, {21, 24}, {22, 23}, {24, 25}, {26, 27}, {26, 28}, {27, 31},
    {28, 29}, {29, 30}, {30, 32}, {32, 33}, {33, 34}, {34, 35}, {35, 37}, {36, 37}, {36, 50},
    {36, 51}, {38, 45}, {38, 46}, {39, 55}, {39, 56}, {40, 41}, {40, 60}, {41, 42}, {42, 43},
    {43, 44}, {44, 45}, {46, 47}, {47, 48}, {48, 49}, {49, 50}, {51, 52}, {52, 53}, {53, 54},
    {54, 55}, {56, 57}, {57, 58}, {58, 59}, {59, 60},
};
// Behind the last node of the hall, in front of the bridge, and behind the bridge.
inline constexpr std::array<uint8_t, 2> ab6_doors[]{
    {31, 27}, {30, 32}, {35, 37},
};
// On the bridge and in the ring the camera is low and looks along the floor. These two are worked
// out from its settings and have not been measured in the game.
inline constexpr Zone ab6_zones[]{{45, {7, 25, 3}}, {99, {9.5f, 9.5f, 9.5f}}};
inline constexpr WalkMap ab6{.stage = 0xab6,
                             .sight = {12, 16, 3},
                             .points = ab6_points,
                             .edges = ab6_edges,
                             .doors = ab6_doors,
                             .zones = ab6_zones};

} // namespace neur::hack::maps
