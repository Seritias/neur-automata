#include "partner_stance.hpp"
#include "code_checks.hpp"
#include <cassert>
#include <cstring>

using namespace neur;

static void the_menus_names_stand_for_the_games_values() {
  constexpr const char *names[] = {"Balanced",   "Close-range", "Long-range",
                                   "Aggressive", "Cautious",    "Passive"};
  for (int32_t raw = 0; raw < 6; ++raw) {
    assert(!std::strcmp(partner_stance_name(raw), names[raw]));
    assert(partner_stance_named(names[raw]) == raw);
  }
  assert(!partner_stance_name(-1) && !partner_stance_name(6));
  assert(!partner_stance_named("") && !partner_stance_named("balanced"));
}

static void hers_is_given_to_the_partner_only_under_the_lease() {
  Order order;
  order.expires = 1000;
  assert(partner_stance(order, 500, true, false, 2) == 2); // she set none
  order.partner_stance = 5;
  assert(partner_stance(order, 999, true, false, 2) == 5);
  assert(partner_stance(order.without_target(), 999, true, false, 2) == 5);
  assert(partner_stance(order, 1000, true, false, 2) == 2); // the lease has run out
  assert(partner_stance(order, 999, false, false, 2) == 2); // a pause or a cutscene
  assert(partner_stance(order, 999, true, true, 2) == 2);   // the settings menu
  order.partner_stance = 0;                                 // Balanced is a stance too
  assert(partner_stance(order, 999, true, false, 2) == 0);
}

static void the_getter_is_checked_against_the_table() {
  using Getter = std::array<uint8_t, 7>;
  assert((code::partner_stance_getter(build_26534214) ==
          Getter{0x8b, 0x05, 0xde, 0xae, 0xac, 0x00, 0xc3}));
}

int main() {
  the_menus_names_stand_for_the_games_values();
  hers_is_given_to_the_partner_only_under_the_lease();
  the_getter_is_checked_against_the_table();
}
