#include "player_state.hpp"
#include "pod_state.hpp"

#include <cassert>
#include <cmath>
#include <cstring>
#include <map>
#include <string_view>

using namespace neur;

// Memory by address, in words; anything else fails to read.
struct Memory {
  std::map<uintptr_t, uint32_t> words;
  void put(uintptr_t at, uint32_t value) { words[at] = value; }
  void put(uintptr_t at, float value) { std::memcpy(&words[at], &value, 4); }
  template <class T> bool operator()(uintptr_t at, T &out) const {
    static_assert(sizeof(T) % 4 == 0);
    for (size_t i = 0; i < sizeof(T) / 4; ++i) {
      const auto word = words.find(at + i * 4);
      if (word == words.end())
        return false;
      std::memcpy(reinterpret_cast<char *>(&out) + i * 4, &word->second, 4);
    }
    return true;
  }
};

constexpr uintptr_t player = 0x100000, table = 0x900000;
constexpr uint32_t me = 0x1010500;
static uintptr_t resolve(uint32_t handle) { return handle < 0x1000 ? handle * 0x10000 : 0; }

// Pods A, B and C behind the handles 0x20, 0x21 and 0x22.
static Memory three_pods() {
  Memory m;
  for (uint32_t i = 0; i < 3; ++i) {
    const auto pod = resolve(0x20 + i);
    m.put(player + 0x10810 + i * 4, 0x20 + i);
    m.put(player + 0x16a30 + i * 8, 0.0f);
    m.put(player + 0x16a34 + i * 8, 0.0f);
    m.put(pod + 0xc80, me);
    m.put(pod + 0x187c, i);
    m.put(pod + 0x3b70, 0u);
    m.put(table + i * 4, 1 + i);
  }
  return m;
}
static bool all_found(PodType) { return true; }
static auto pods(const Memory &m) { return read_pods(player, me, table, m, resolve, all_found); }

static void every_owned_pod_is_read() {
  auto m = three_pods();
  m.put(player + 0x16a38, 22.0f); // Pod B: 22 s, 3.21 left
  m.put(player + 0x16a3c, 3.21f);
  m.put(resolve(0x20) + 0x3b70, 2u);
  const auto all = pods(m);
  assert(all && all->size() == 3);
  assert((*all)[0].slot.type == PodType::gatling && (*all)[2].slot.type == PodType::missiles);
  assert((*all)[1].slot.index == 1 && (*all)[1].slot.handle == 0x21);
  assert((*all)[0].charge == 2 && (*all)[0].cooldown_left == 0.0 && (*all)[0].equipped == 1u);
  assert((*all)[1].cooldown_left == 3.3 && (*all)[1].charge == 0);
}

static void a_pod_the_player_does_not_own_is_left_out() {
  auto m = three_pods();
  m.put(player + 0x10814, 0u);            // no handle
  m.put(resolve(0x22) + 0xc80, 0x999u);   // someone else's
  assert(pods(m)->size() == 1);
  m.put(player + 0x10810, 0x5000u);       // a stale handle
  assert(pods(m)->empty());
}

// The game creates all three Pods before the player has found the other two.
static void a_pod_that_was_not_found_yet_is_left_out() {
  // The names' hashes as the game's code has them.
  static_assert(found_flag(PodType::laser) == 0x7c6c1775u);
  static_assert(found_flag(PodType::missiles) == 0x0b6b27e3u);
  static_assert(!found_flag(PodType::gatling));
  const auto m = three_pods();
  const auto read = [&](PodType missing) {
    return *read_pods(player, me, table, m, resolve,
                      [&](PodType type) { return type != missing; });
  };
  assert(read(PodType::laser).size() == 2);
  assert(read(PodType::laser)[1].slot.type == PodType::missiles);
  assert(read(PodType::laser)[1].slot.index == 2);
}

static void unreadable_and_implausible_values_are_unknown() {
  auto m = three_pods();
  m.words.erase(table);
  m.words.erase(resolve(0x20) + 0x3b70);
  m.put(player + 0x16a34, NAN);
  m.put(resolve(0x21) + 0x3b70, 3u);
  m.put(player + 0x16a38, 20.0f);
  m.put(player + 0x16a3c, -1.0f);
  m.put(player + 0x16a40, 1e9f);
  m.put(player + 0x16a44, 1e9f);
  m.put(resolve(0x22) + 0x3b70, ~0u);
  const auto all = pods(m);
  assert(all->size() == 3 && !(*all)[0].equipped);
  for (const auto &pod : *all)
    assert(!pod.cooldown_left && !pod.charge);
  // A Pod type the game does not have.
  m.put(resolve(0x21) + 0x187c, 3u);
  assert(pods(m)->size() == 2);
  // No player, or no handles.
  assert(!read_pods(0, me, table, m, resolve, all_found));
  assert(!read_pods(player, 0, table, m, resolve, all_found));
  m.words.erase(player + 0x10814);
  assert(!pods(m));
}

static void only_a_timer_that_ran_out_reads_zero() {
  assert(tenths(0, 10) == 0.0 && tenths(-1, 10) == 0.0);
  assert(tenths(1e-6f, 10) == 0.1 && tenths(0.4f, 10) == 0.4 && tenths(0.41f, 10) == 0.5);
  assert(!tenths(10.5f, 10) && !tenths(INFINITY, 10) && !tenths(NAN, 10));
  assert(cooldown_left(0, 0) == 0.0 && cooldown_left(11, 11) == 11.0);
  assert(!cooldown_left(INFINITY, 5));
}

static void actions_and_settings_have_names() {
  assert(std::string_view(player_action_name(0x37)) == "self_destruct");
  assert(std::string_view(player_action_name(0x38)) == "self_destruct_final");
  assert(std::string_view(player_action_name(0x39)) == "berserk");
  assert(std::string_view(player_action_name(0xd1)) == "pat");
  assert(*player_action_name(0) == 0 && *player_action_name(0x10) == 0);
  assert(std::string_view(difficulty_name(1)) == "normal");
  assert(std::string_view(difficulty_name(2)) == "hard");
  assert(!difficulty_name(-1) && !difficulty_name(4));
}

int main() {
  every_owned_pod_is_read();
  a_pod_the_player_does_not_own_is_left_out();
  a_pod_that_was_not_found_yet_is_left_out();
  unreadable_and_implausible_values_are_unknown();
  only_a_timer_that_ran_out_reads_zero();
  actions_and_settings_have_names();
}
