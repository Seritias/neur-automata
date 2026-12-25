#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace neur {

// The game's static room table, read by its room lookup 7e6610:
// each room lists up to 16 inclusive ranges of streaming-cell codes.
struct RoomRange {
  uint32_t lo, hi;
};
struct RoomEntry {
  uint32_t room;
  std::array<RoomRange, 16> ranges;
};
static_assert(sizeof(RoomEntry) == 0x84);

// Open-world streaming cell (x, z) as the game encodes it (7bab40): two
// decimal digits each, stored as BCD under a 0x10000 prefix.
constexpr std::optional<uint32_t> cell_code(int32_t x, int32_t z) {
  if (x < 0 || x > 99 || z < 0 || z > 99)
    return std::nullopt;
  return 0x10000u | uint32_t(x / 10) << 12 | uint32_t(x % 10) << 8 | uint32_t(z / 10) << 4 |
         uint32_t(z % 10);
}

inline std::optional<uint32_t> room_for(uint32_t code, std::span<const RoomEntry> table) {
  for (const auto &entry : table)
    for (const auto &range : entry.ranges)
      if (range.lo && range.lo <= code && code <= range.hi)
        return entry.room;
  return std::nullopt;
}

struct StreamState {
  uint32_t open_world; // 1 in the streamed open world
  int32_t x, z;        // the player's streaming cell
  uint32_t valid;
  uint32_t enabled;
  uint32_t phase;
  uint32_t first_slot; // room of loaded-room slot 0
  uint32_t first_used; // slot 0 is in use
};

// The room the player is in, following the game's 7e66f0. Closed areas load
// a single room into slot 0; low and special phases have no room.
inline std::optional<uint32_t> current_room(const StreamState &s,
                                            std::span<const RoomEntry> table) {
  if (s.open_world != 1) {
    if (s.phase < 0x100 || s.phase == 0xe01 || s.phase == 0xe03)
      return std::nullopt;
    if (!s.first_used || s.first_slot < 0x100 || s.first_slot > 0xfff)
      return std::nullopt;
    return s.first_slot;
  }
  if (s.enabled != 1 || s.valid != 1)
    return std::nullopt;
  const auto code = cell_code(s.x, s.z);
  return code ? room_for(*code, table) : std::nullopt;
}

// An access point the player picked from the fast-travel list ("ft_RC").
// Scripted story relocations use "re_" names and do not count.
constexpr bool access_point_id(std::string_view name) {
  if (name.size() > 31 || !name.starts_with("ft_"))
    return false;
  for (const char c : name)
    if (c < 0x21 || c > 0x7e)
      return false;
  return true;
}

// The access point of a trip, from the choice in the menu to the end of the load. The
// flag STA_FAST_TRAVEL is not set on these trips. The game keeps the name picked in the
// menu until it starts the trip a few seconds before the load, and then the name of the
// last trip for good. So only a name that has just appeared in one of the two is a trip.
class TripWatch {
public:
  struct Sample {
    std::string_view picked, last;
    bool travelling{}; // STA_FAST_TRAVEL
    bool loading{};
    bool dead{};       // or on the way back from a death, which is a load too
  };

  // The access point being travelled to, while the trip loads.
  std::string_view step(const Sample &now_seen, uint64_t now) {
    const bool watched = seen && now - seen <= gap_ms;
    const bool new_pick = watched && now_seen.picked != picked;
    const bool new_trip = watched && !now_seen.last.empty() && now_seen.last != last;
    seen = now;
    picked = now_seen.picked;
    if (!now_seen.last.empty())
      last = now_seen.last;
    if (!watched || now_seen.dead || (loading && !now_seen.loading) ||
        (!now_seen.loading && now - since > wait_ms))
      trip.clear();
    if (!now_seen.dead && !loading) {
      if (new_pick && access_point_id(picked))
        trip = picked, since = now;
      else if (new_trip && access_point_id(last))
        trip = last, since = now;
    }
    if (now_seen.travelling && access_point_id(last))
      trip = last, since = now;
    loading = now_seen.loading;
    return loading ? std::string_view(trip) : std::string_view();
  }

private:
  static constexpr uint64_t gap_ms = 1000, wait_ms = 30000;
  std::string picked, last, trip;
  uint64_t seen{}, since{};
  bool loading{};
};

// The game's string hash (2892d0): standard CRC-32, as in zlib.
constexpr uint32_t crc32(std::string_view text) {
  uint32_t crc = ~0u;
  for (char c : text) {
    crc ^= static_cast<uint8_t>(c);
    for (int bit = 0; bit < 8; ++bit)
      crc = crc & 1 ? (crc >> 1) ^ 0xedb88320u : crc >> 1;
  }
  return ~crc;
}

// The scene flag the game checks before it names Pascal's Village; until it
// is set, the map and the fast-travel list show "???".
constexpr uint32_t pascal_named_flag = crc32("UI_namePV");

// hap::SceneState keeps the set flags in a vector of 32-byte entries
// sorted by name hash; SceneStateSystem.has (338330) is a lower_bound on it.
// hash_at(i) reads entry i's hash, or nothing when the read fails.
template <class HashAt>
std::optional<bool> scene_flag_set(uint64_t count, uint32_t flag, HashAt hash_at) {
  uint64_t first = 0;
  for (uint64_t left = count; left;) {
    const auto half = left / 2;
    const std::optional<uint32_t> probe = hash_at(first + half);
    if (!probe)
      return std::nullopt;
    if (*probe < flag) {
      first += half + 1;
      left -= half + 1;
    } else {
      left = half;
    }
  }
  if (first == count)
    return false;
  const std::optional<uint32_t> found = hash_at(first);
  if (!found)
    return std::nullopt;
  return *found == flag;
}

} // namespace neur
