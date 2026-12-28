#include "addresses.hpp"
#include "code_checks.hpp"
#include "lock_on.hpp"
#include <bit>
#include <cassert>
#include <initializer_list>

using namespace neur;

// The table is nothing but RVAs, so it can be checked as a list of words.
using Words = std::array<uint32_t, sizeof(Addresses) / sizeof(uint32_t)>;

constexpr bool every_address_set_once(const Addresses &build) {
  auto words = std::bit_cast<Words>(build);
  std::sort(words.begin(), words.end());
  return words.front() != 0 &&
         std::adjacent_find(words.begin(), words.end()) == words.end();
}
static_assert(every_address_set_once(build_26534214));

// copy_vec4_hook rejects callers outside the first and last site.
static_assert(std::is_sorted(build_26534214.r010_copy_calls.begin(),
                             build_26534214.r010_copy_calls.end()));

static void builds_are_picked_by_timestamp_and_size() {
  assert(addresses_for(0x6ac89519, 0x18be000) == &build_26534214);
  assert(!addresses_for(0x6ac89501, 0x18b0000)); // NieRAutomataCompat.exe
  assert(!addresses_for(0x60d3a8bf, 0x18e9000)); // build 7020666, no longer supported
  assert(!addresses_for(0x60d3a8bf, 0x18be000));
  assert(!addresses_for(0x6ac89519, 0x18e9000));
  assert(!addresses_for(0, 0));
}

static void text_callers_name_their_channel() {
  struct Row {
    uint32_t caller;
    TextChannel channel;
  };
  for (const auto &row : std::initializer_list<Row>{
           {0x9088b8, TextChannel::npc_body},
           {0x8dab61, TextChannel::npc_speaker},
           {0x9aa2a6, TextChannel::objective},
           {0x9b1858, TextChannel::cutscene},
           {0x9085ce, TextChannel::radio},
           {0x8dac1d, TextChannel::radio_speaker},
           {0x9089f8, TextChannel::pod_talk},
           {0x904a9d, TextChannel::choice},
           {0x904ad4, TextChannel::choice_copy},
           {0x904b8e, TextChannel::novel_choice},
           {0x904c71, TextChannel::novel_choice},
           {0x904e0a, TextChannel::pod_choice},
           {0x9091b0, TextChannel::pickup},
           {0x975ffc, TextChannel::pickup},
           {0x908654, TextChannel::center},
           {0x9098c0, TextChannel::quest},
           {0x908958, TextChannel::novel},
           {0x90881f, TextChannel::novel},
           {0x908546, TextChannel::novel},
           {0x908409, TextChannel::dialog}}) {
    assert(text_channel(build_26534214, row.caller) == row.channel);
  }
  assert(text_channel(build_26534214, 0) == TextChannel::none);
}

static void displacements_are_computed_from_the_table() {
  using Call = std::array<uint8_t, 5>;
  using Raycast = std::array<uint8_t, 35>;
  const auto &build = build_26534214;
  assert((code::call(build.r010_copy_calls[6], build.copy_vec4) ==
          Call{0xe8, 0xaa, 0xcb, 0xb6, 0xff}));
  assert((code::call(0x1000, 0x2005) == Call{0xe8, 0x00, 0x10, 0x00, 0x00}));
  assert((code::raycast(build) ==
          Raycast{0x48, 0x83, 0xec, 0x38, 0x4c, 0x89, 0x4c, 0x24, 0x20, 0x4d, 0x8b, 0xc8,
                  0x4c, 0x8b, 0xc2, 0x48, 0x8b, 0xd1, 0x48, 0x8d, 0x0d, 0x8f, 0xe0, 0xa8,
                  0x00, 0xe8, 0xb2, 0x8e, 0x9f, 0xff, 0x48, 0x83, 0xc4, 0x38, 0xc3}));
  // The byte the lock-on lever writes is the 2 of `cmp eax, 2`.
  const auto test = code::lockon_test(build);
  assert(test[lock_on::level_offset - 2] == 0x83 && test[lock_on::level_offset - 1] == 0xf8);
  assert(test[lock_on::level_offset] == lock_on::hard);
  // The same for a hit on the ship and the 3 of `cmp eax, 3`.
  for (const auto site : build.ship_hit_difficulty)
    assert(code::ship_hit_test(build, site)[lock_on::hit_level_offset] == lock_on::very_hard);
}

int main() {
  builds_are_picked_by_timestamp_and_size();
  text_callers_name_their_channel();
  displacements_are_computed_from_the_table();
}
