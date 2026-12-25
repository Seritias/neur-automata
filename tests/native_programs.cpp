#include "programs.hpp"
#include <cassert>
#include <cstring>
#include <initializer_list>

using namespace neur;

int main() {
  assert(std::strcmp(program_info(1)->name, "Laser") == 0 && program_info(1)->neuro_aimed);
  assert(std::strcmp(program_info(12)->name, "Repair") == 0 && !program_info(12)->neuro_aimed);
  // The bridge asks for a program by its name.
  for (const auto &program : programs)
    assert(program_named(program.name) == &program);
  assert(!program_named("Missile burst") && !program_named("") && !program_named("laser"));
  assert(program_named("Scanner")->id == scanner);
  // Unequippable dispatcher variants and empty slots are not programs.
  for (uint32_t id : {0u, 13u, 14u, 16u, 17u, 18u, 20u, 23u, 0xffffffffu})
    assert(!program_info(id));
  int aimed = 0;
  for (const auto &program : programs)
    aimed += program.neuro_aimed;
  assert(aimed == 1);
  assert(pod_type(0) == PodType::gatling && pod_type(2) == PodType::missiles);
  assert(pod_type(3) == PodType::none && pod_type(0xffffffff) == PodType::none);
  for (const auto type : {PodType::gatling, PodType::laser, PodType::missiles})
    assert(pod_named(pod_name(type)) == type);
  assert(pod_named("") == PodType::none && pod_named("D") == PodType::none);
  assert(aims_independently(PodType::gatling) && aims_independently(PodType::missiles));
  assert(!aims_independently(PodType::laser) && !aims_independently(PodType::none));
}
