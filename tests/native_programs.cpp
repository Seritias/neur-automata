#include "programs.hpp"
#include <cassert>
#include <cstring>
#include <initializer_list>

using namespace niero;

int main() {
  assert(std::strcmp(program_info(1)->name, "Laser") == 0 && program_info(1)->neuro_aimed);
  assert(usable_program(12) && std::strcmp(usable_program(12)->name, "Repair") == 0);
  assert(!usable_program(12)->neuro_aimed);
  // Movement programs and Scanner stay with the human.
  assert(program_info(9) && !usable_program(9));
  assert(program_info(22) && !usable_program(22));
  assert(program_info(24) && !usable_program(24));
  // Unequippable dispatcher variants and empty slots are not programs.
  for (uint32_t id : {0u, 13u, 14u, 16u, 17u, 18u, 20u, 23u, 0xffffffffu})
    assert(!program_info(id));
  int aimed = 0;
  for (const auto &program : programs)
    aimed += program.neuro_aimed;
  assert(aimed == 1);
  assert(pod_type(0) == PodType::gatling && pod_type(2) == PodType::missiles);
  assert(pod_type(3) == PodType::none && pod_type(0xffffffff) == PodType::none);
  assert(std::strcmp(pod_name(PodType::laser), "B") == 0);
  assert(aims_independently(PodType::gatling) && aims_independently(PodType::missiles));
  assert(!aims_independently(PodType::laser) && !aims_independently(PodType::none));
}
