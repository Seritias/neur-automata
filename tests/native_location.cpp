#include "location.hpp"

#include <cassert>
#include <vector>

using neur::RoomEntry;
using neur::StreamState;

static void a_trip_is_reported_while_it_loads_and_only_then() {
  neur::TripWatch watch;
  uint64_t now = 1000;
  const auto see = [&](neur::TripWatch::Sample sample) {
    return std::string(watch.step(sample, now += 100));
  };
  // The name of a trip before the adapter came is still there.
  assert(see({.picked = "", .last = "ft_RC"}).empty());
  assert(see({.picked = "", .last = "ft_RC", .loading = true}).empty()); // an ordinary load
  assert(see({.picked = "", .last = "ft_RC"}).empty());
  // Picked in the menu, consumed, and loaded some seconds later: the same place again.
  assert(see({.picked = "ft_RC", .last = "ft_RC"}).empty());
  assert(see({.picked = "", .last = "ft_RC"}).empty());
  now += 800;
  assert(see({.picked = "", .last = "ft_RC", .loading = true}) == "ft_RC");
  assert(see({.picked = "", .last = "ft_RC", .loading = true}) == "ft_RC");
  assert(see({.picked = "", .last = "ft_RC"}).empty());
  assert(see({.picked = "", .last = "ft_RC", .loading = true}).empty()); // the next load
  assert(see({.picked = "", .last = "ft_RC"}).empty());
  // The pick was missed: the name of the trip changes.
  assert(see({.picked = "", .last = "ft_PV"}).empty());
  assert(see({.picked = "", .last = "ft_PV", .loading = true}) == "ft_PV");
  assert(see({.picked = "", .last = "ft_PV"}).empty());
  // A place that the story moves to is no trip.
  assert(see({.picked = "", .last = "re_tower_start"}).empty());
  assert(see({.picked = "", .last = "re_tower_start", .loading = true}).empty());
  assert(see({.picked = "", .last = "re_tower_start"}).empty());
  // The flag, on the trips that set it.
  assert(see({.picked = "", .last = "ft_CC", .travelling = true, .loading = true}) == "ft_CC");
}

static void a_pick_without_its_load_is_forgotten() {
  const neur::TripWatch::Sample idle{.picked = "", .last = "ft_RC"},
      pick{.picked = "ft_CC", .last = "ft_RC"},
      load{.picked = "", .last = "ft_RC", .loading = true},
      dead{.picked = "", .last = "ft_RC", .dead = true},
      reload{.picked = "", .last = "ft_RC", .loading = true, .dead = true};
  neur::TripWatch died;
  died.step(idle, 1000), died.step(pick, 1100), died.step(dead, 1200);
  assert(died.step(reload, 1300).empty() && died.step(load, 1400).empty());
  neur::TripWatch away; // nobody looked for a while
  away.step(idle, 1000), away.step(pick, 1100);
  assert(away.step(load, 5000).empty());
  neur::TripWatch waited;
  waited.step(idle, 1000), waited.step(pick, 1100);
  for (uint64_t now = 1200; now < 40000; now += 500)
    waited.step(idle, now);
  assert(waited.step(load, 40100).empty());
}

int main() {
  a_trip_is_reported_while_it_loads_and_only_then();
  a_pick_without_its_load_is_forgotten();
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
