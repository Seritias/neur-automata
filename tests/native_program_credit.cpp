#include "program_credit.hpp"
#include <cassert>
#include <string_view>

using namespace neur;

constexpr uint32_t player = 0x100, pod = 0x200, beam = 0x300, bullet = 0x400, machine = 0x500,
                   spear = 0x600, partner = 0x700;
constexpr uint32_t shot = 0x400;

// Records as the game's attack code writes them.
constexpr HitRecord laser{0x28, 0, player, player};
constexpr HitRecord sword{8, 0, player, player};
constexpr HitRecord pod_bullet{0x3c, shot, bullet, player};
constexpr HitRecord pod_beam{3, shot, beam, player};

static void the_attack_type_names_the_program() {
  assert(program_of(laser, player, 0) == 1);
  assert(program_of({0x29, 0, spear, player}, player, 0) == 5);
  assert(program_of({0x2a, 0, player, player}, player, 0) == 3);
  assert(program_of({0x2b, 0, pod, player}, player, 0) == 4);
  assert(program_of({0x2e, shot, bullet, player}, player, 0) == 15);
  assert(program_of({0x4b, shot, bullet, player}, player, 0) == 8);
}

static void other_hits_are_no_program() {
  assert(program_of(sword, player, 0) == 0);
  assert(program_of(pod_bullet, player, 0) == 0);
  assert(program_of(pod_beam, player, 0) == 0);
  assert(program_of({0x28, 0, machine, machine}, player, 0) == 0); // a machine's own laser
  assert(program_of(HitRecord{}, player, 0) == 0);                 // nothing hit it yet
  assert(program_of({0x28, 0, 0, 0}, 0, 0) == 0);                  // no android
}

static void a_hit_during_mirage_or_missile_is_the_programs() {
  constexpr HitRecord body{0xe, 0, player, player};
  MoveWatch watch;
  watch.sample(0xa7, 1000);
  assert(program_of(sword, player, watch.program()) == 0); // from before the move
  watch.sample(0xa7, 1100);
  assert(program_of(sword, player, watch.program()) == 2);
  assert(program_of(body, player, watch.program()) == 0);
  assert(program_of(pod_bullet, player, watch.program()) == 0);
  assert(program_of({8, 0, machine, machine}, player, watch.program()) == 0);
  watch.sample(6, 1200); // the last blow falls as the move ends
  assert(program_of(sword, player, watch.program()) == 2);
  watch.sample(6, 1300);
  assert(program_of(sword, player, watch.program()) == 0);
  watch.sample(0xaa, 1400);
  watch.sample(6, 1500);
  assert(program_of(body, player, watch.program()) == 22);
  watch.sample(0xa7, 1600);
  watch.sample(6, 9000); // no samples in between
  assert(program_of(sword, player, watch.program()) == 0);
}

static void a_program_is_hers_for_a_while_after_she_launched_it() {
  ProgramLaunches launches;
  assert(!launches.recent(1, 1000)); // the human fired it before she connected
  launches.launched(1, 1000);
  launches.launched(15, 2000);
  assert(launches.recent(1, 3000) && launches.recent(15, 3000) && !launches.recent(3, 3000));
  assert(!launches.recent(1, 1000 + ProgramLaunches::credit_ms));
  assert(!launches.recent(0, 3000)); // a hit that is no program
  launches.launched(99, 3000);
  assert(!launches.recent(99, 3000));
}

static void a_program_stays_hers_while_a_pod_runs_it() {
  ProgramLaunches launches;
  launches.running(4, 1000); // the human launched it
  assert(!launches.recent(4, 1000));
  launches.launched(4, 2000);
  for (uint64_t now = 2100; now <= 14000; now += 100)
    launches.running(4, now);
  assert(launches.recent(4, 14500)); // the last blow of a Blade
}

static std::string_view by(const HitRecord &hit, uint32_t program, const Shot &known) {
  return killer(hit, player, partner, program, known);
}

static void a_kill_goes_to_who_landed_the_last_hit() {
  const Shot plain{.bullets_known = true};
  assert(by(laser, 1, plain) == "neuro");
  assert(by(laser, 0, plain) == "human"); // launched before she connected
  assert(by(sword, 0, {.neuro_firing = true, .bullets_known = true}) == "human");
  assert(by({8, 0, machine, machine}, 0, plain) == "other");
  assert(by(pod_bullet, 0, {.neuro_bullet = true, .bullets_known = true}) == "neuro");
  assert(by(pod_bullet, 0, plain) == "human");
  assert(by(pod_bullet, 0, {}) == "other"); // whose bullets they are is not known
}

static void the_partners_kills_are_the_partners() {
  assert(by({8, 0, partner, partner}, 0, {}) == "partner");
  assert(by({0x3c, shot, bullet, partner}, 0, {.neuro_firing = true}) == "partner");
  // Without a partner a hit that names nobody is nobody's.
  assert(killer({8, 0, 0, 0}, player, 0, 0, {}) == std::string_view("other"));
}

static void the_flight_units_shots_are_hers_while_she_has_its_guns() {
  const HitRecord gun{0x24, shot, bullet, player}, burst{0x27, shot, bullet, player};
  assert(flight_unit_shot(gun) && flight_unit_shot(burst));
  assert(!flight_unit_shot(sword) && !flight_unit_shot(pod_bullet));
  assert(program_of(gun, player, 0) == 0 && program_of(burst, player, 0) == 0);
}

static void the_beam_of_pod_b_belongs_to_who_fires_the_gun() {
  // The game names the player for it.
  assert(by(pod_beam, 0, {.pod_beam = true, .neuro_firing = true, .bullets_known = true}) ==
         "neuro");
  assert(by(pod_beam, 0, {.pod_beam = true, .bullets_known = true}) == "human");
}

int main() {
  the_attack_type_names_the_program();
  other_hits_are_no_program();
  a_hit_during_mirage_or_missile_is_the_programs();
  a_program_is_hers_for_a_while_after_she_launched_it();
  a_program_stays_hers_while_a_pod_runs_it();
  a_kill_goes_to_who_landed_the_last_hit();
  the_partners_kills_are_the_partners();
  the_flight_units_shots_are_hers_while_she_has_its_guns();
  the_beam_of_pod_b_belongs_to_who_fires_the_gun();
}
