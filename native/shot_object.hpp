#pragma once

#include <cstdint>
#include <string_view>

// The objects that are no creatures, but that the game waits for a shot at. Both can be
// locked on to.
namespace neur::shot_object {

// The steel frame in the way into the Abandoned Factory. Shots bring it down, and it is then
// the bridge the story goes over.
inline constexpr std::string_view steel_frame = ".?AVBehaviorScaffolding@@";
inline constexpr uint32_t steel_frame_hp = 0xc6c;
// Nonzero while it stands and the android is within 40 m. Hits count only then.
inline constexpr uint32_t steel_frame_in_reach = 0xc70;

// The truck of Emil's shop in the City Ruins. One hit stops it (708200), and only then can
// anybody buy there or take his quests. It loses no HP.
inline constexpr std::string_view emils_truck = ".?AVPl1010@@";
inline constexpr uint32_t action = 0x670;
inline constexpr uint32_t driving = 0;
inline constexpr float truck_reach = 50;

} // namespace neur::shot_object
