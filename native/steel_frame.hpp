#pragma once

#include <cstdint>
#include <string_view>

// The steel frame in the way into the Abandoned Factory. Shots bring it down, and it is then
// the bridge the story goes over. Of all objects that are no creatures it is the only one that
// can be locked on to and loses HP.
namespace neur::steel_frame {

inline constexpr std::string_view type = ".?AVBehaviorScaffolding@@";
inline constexpr uint32_t hp = 0xc6c;
// Nonzero while it stands and the android is within 40 m. Hits count only then.
inline constexpr uint32_t in_reach = 0xc70;

} // namespace neur::steel_frame
