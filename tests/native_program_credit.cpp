#include "program_credit.hpp"
#include <cassert>

using namespace neur;

static void a_program_is_told_from_the_gun() {
  constexpr uint32_t player = 0x100, pod = 0x200, beam = 0x300, bullet = 0x400;
  assert(program_hit(pod, bullet, pod, beam));
  assert(!program_hit(pod, beam, pod, beam));      // Pod B's own gun
  assert(!program_hit(player, bullet, pod, beam)); // a bullet, a missile or the sword
  assert(program_hit(pod, 0, pod, 0));             // a Pod without a beam
  assert(!program_hit(0, 0, 0, 0));                // nothing hit it yet
}

static void a_hit_belongs_to_the_last_program_of_its_pod() {
  ProgramCredit credit;
  assert(credit.program_of(0, 1000) == 0);
  credit.launched(0, 1, false, 1000);
  credit.launched(2, 15, false, 2000);
  assert(credit.program_of(0, 3000) == 1 && credit.program_of(2, 3000) == 15);
  assert(credit.program_of(1, 3000) == 0);
  assert(credit.program_of(0, 1000 + ProgramCredit::credit_ms) == 0);
  credit.launched(7, 1, true, 3000); // no such Pod
  assert(credit.program_of(7, 3000) == 0 && credit.program_of(1, 3000) == 0);
}

static void the_pods_that_join_a_charge_hit_with_its_program() {
  ProgramCredit credit;
  credit.launched(1, 6, false, 1000);
  credit.launched(0, 1, true, 5000);
  assert(credit.program_of(0, 6000) == 1 && credit.program_of(2, 6000) == 1);
  assert(credit.program_of(1, 6000) == 6); // still cooling down, so it did not join
  assert(credit.program_of(2, 5000 + ProgramCredit::credit_ms) == 0);
}

int main() {
  a_program_is_told_from_the_gun();
  a_hit_belongs_to_the_last_program_of_its_pod();
  the_pods_that_join_a_charge_hit_with_its_program();
}
