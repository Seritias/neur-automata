#include "location.hpp"

#include <cassert>
#include <vector>

using neur::RoomEntry;
using neur::StreamState;

int main() {
  assert(neur::cell_code(14, 20) == 0x11420u);
  assert(neur::cell_code(6, 22) == 0x10622u);
  assert(!neur::cell_code(-1, 5) && !neur::cell_code(5, 100));

  // A slice of the game's table: the camp is one cell inside City Ruins' rows.
  std::vector<RoomEntry> table(3);
  table[0].room = 0x100;
  table[0].ranges[0] = {0x11415, 0x11419};
  table[1].room = 0x110;
  table[1].ranges[0] = {0x11420, 0x11420};
  table[2].room = 0x160;
  table[2].ranges[0] = {0x11409, 0x11414};
  table[2].ranges[1] = {0x11508, 0x11514};
  assert(neur::room_for(0x11420, table) == 0x110u);
  assert(neur::room_for(0x11512, table) == 0x160u);
  assert(!neur::room_for(0x11421, table));

  StreamState forest{.open_world = 1, .x = 15, .z = 12, .valid = 1, .enabled = 1,
                     .phase = 0x100, .first_slot = 0x100, .first_used = 1};
  assert(neur::current_room(forest, table) == 0x160u);
  // Not settled yet after entering the open world.
  auto settling = forest;
  settling.valid = 0;
  assert(!neur::current_room(settling, table));
  // Closed areas: the room in slot 0 (the Bunker), unless the phase is special.
  StreamState bunker{.open_world = 0, .x = -1, .z = -1, .valid = 0, .enabled = 0,
                     .phase = 0x600, .first_slot = 0x550, .first_used = 1};
  assert(neur::current_room(bunker, table) == 0x550u);
  // A slot being unloaded still holds the old room.
  auto unloading = bunker;
  unloading.first_used = 0;
  assert(!neur::current_room(unloading, table));
  auto special = bunker;
  special.phase = 0xe01;
  assert(!neur::current_room(special, table));
  special.phase = 0x90;
  assert(!neur::current_room(special, table));

  assert(neur::access_point_id("ft_RC"));
  assert(neur::access_point_id("ft_AP_T2"));
  assert(!neur::access_point_id("re_tower_start"));
  assert(neur::access_point_id("ft_4567890123456789012345678901"));
  assert(!neur::access_point_id("ft_45678901234567890123456789012"));
  assert(!neur::access_point_id("ft_R C"));
  assert(!neur::access_point_id("ft_\x80"));
  assert(!neur::access_point_id(""));

  // Hashes taken from the game: its ft_PV constant and the UI_namePV flag.
  static_assert(neur::crc32("ft_PV") == 0x6b5e8223u);
  static_assert(neur::pascal_named_flag == 0x14ccef58u);
  const std::vector<uint32_t> flags{0x0100u, 0x14ccef58u, 0x90000000u, 0xffff0000u};
  const auto in = [](const std::vector<uint32_t> &set, uint32_t flag) {
    return neur::scene_flag_set(set.size(), flag,
                                [&](uint64_t i) { return std::optional<uint32_t>(set.at(i)); });
  };
  assert(in(flags, neur::pascal_named_flag) == true);
  for (uint32_t flag : {0x0100u, 0x90000000u, 0xffff0000u})
    assert(in(flags, flag) == true);
  for (uint32_t flag : {0x00ffu, 0x14ccef57u, 0x14ccef59u, 0xffffffffu})
    assert(in(flags, flag) == false);
  assert(in({}, neur::pascal_named_flag) == false);
  const auto unreadable = neur::scene_flag_set(
      flags.size(), neur::pascal_named_flag,
      [](uint64_t) { return std::optional<uint32_t>(); });
  assert(!unreadable);
  return 0;
}
