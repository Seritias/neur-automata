#include "credits_shooter.hpp"

#include <cassert>
#include <cstring>
#include <map>
#include <string_view>

using namespace neur;
using namespace neur::credits;

// The game's memory, byte by byte.
struct Memory {
  std::map<uintptr_t, uint8_t> bytes;
  template <class T> void put(uintptr_t at, const T &value) {
    const auto *from = reinterpret_cast<const uint8_t *>(&value);
    for (size_t i = 0; i < sizeof(T); ++i)
      bytes[at + i] = from[i];
  }
  template <class T> bool get(uintptr_t at, T &value) const {
    auto *to = reinterpret_cast<uint8_t *>(&value);
    for (size_t i = 0; i < sizeof(T); ++i) {
      const auto byte = bytes.find(at + i);
      if (byte == bytes.end())
        return false;
      to[i] = byte->second;
    }
    return true;
  }
  auto reader() const {
    return [this](uintptr_t at, auto &value) { return get(at, value); };
  }
  auto writer() {
    return [this](uintptr_t at, const auto &value) {
      put(at, value);
      return true;
    };
  }
  int32_t number(uintptr_t at) const {
    int32_t value{};
    assert(get(at, value));
    return value;
  }
};

static void the_phase_is_read_only_in_ending_e() {
  constexpr uintptr_t at = 0x100, object = 0x1000;
  Memory m;
  assert(!read_phase(at, m.reader()));
  m.put(at, uintptr_t{});
  assert(!read_phase(at, m.reader()));
  m.put(at, object);
  m.put(object + 8, int32_t{0xf30});
  for (const uint32_t field : {0x138, 0x13c, 0x170, 0x174, 0x178})
    m.put(object + field, int32_t{});
  assert(!read_phase(at, m.reader()));
  m.put(object + 8, phase);
  m.put(object + 0x138, Phase::lost);
  m.put(object + 0x13c, int32_t{6});
  const auto p = read_phase(at, m.reader());
  assert(p && p->state == Phase::lost && p->step == 6);
}

static void each_question_is_told_by_the_step_of_the_phase() {
  assert(about({Phase::pods, 3}) == std::string_view("pods"));
  assert(about({Phase::lost, 6}) == std::string_view("give-up"));
  assert(about({Phase::lost, 7}) == std::string_view("help"));
  assert(!about({Phase::lost, 4}) && !about({Phase::shooter, 6}) && !about({Phase::cleared, 0}));
  const Phase offer{Phase::lost, 4, 1, 1, 12};
  assert(offers_to_connect(offer, 12) && !offers_to_connect(offer, 13));
  assert(!offers_to_connect({Phase::lost, 4, 0, 1, 12}, 12));
  assert(!offers_to_connect({Phase::shooter, 4, 1, 1, 12}, 12));
}

static void the_part_goes_by_the_checkpoints() {
  assert(part(0) == 1 && part(61) == 1 && part(62) == 2);
  assert(part(525) == 8 && part(526) == 9 && part(9999) == 9);
}

static void helpers_are_counted_and_a_lost_one_named() {
  constexpr uintptr_t player = 0x100000, list = 0x100, records = 0x1000;
  Memory m;
  Helpers helpers;
  std::array<uint32_t, Helpers::places> ships{0x100, 0x200, 0x300};
  std::array<float, Helpers::places> dying{};
  const auto there = [](uint32_t handle) { return handle != 0x300; }; // one is gone
  const auto frame = [&](uint64_t count) {
    m.put(player + Helpers::ships_at, ships);
    m.put(player + Helpers::dying_at, dying);
    m.put(list + 8, count);
    helpers.frame(player, list, m.reader(), there);
  };
  m.put(list, records);
  for (uint16_t i = 0; i < 5; ++i) {
    Helpers::Name name{'P', static_cast<uint16_t>('0' + i)};
    m.put(records + i * Helpers::record_size, name);
  }
  m.put(player + Helpers::on_at, int32_t{0});
  frame(5);
  assert(helpers.flying() == 0);
  m.put(player + Helpers::on_at, int32_t{1});
  frame(5);
  assert(helpers.flying() == 2 && !helpers.lost()[0]);

  // One takes a hit: the last record is its player's.
  dying[1] = 180;
  frame(4);
  assert(helpers.flying() == 1 && helpers.lost()[1] == '4');
  dying[1] = 179;
  frame(4);
  assert(helpers.lost()[1] == '4');
  // It is over and another flies in its place. The next loss has another name.
  dying[1] = 0;
  frame(4);
  assert(helpers.flying() == 2);
  dying[0] = 180;
  frame(3);
  assert(helpers.lost()[1] == '3');
  // Without a record there is no name.
  dying = {0, 180};
  frame(3);
  assert(helpers.flying() == 1 && !helpers.lost()[0]);
  helpers.end();
  assert(helpers.flying() == 0);
}

// The game's box with the offer open, and what the hook does with it.
struct OpenBox {
  static constexpr uintptr_t box = 0x1000, window = 0x2000, text = 0x3000;
  Memory m;
  Offer offer;
  uint64_t menus = 40;
  OpenBox() {
    m.put(box + Box::state_at, uint64_t{Box::choosing});
    m.put(box + Box::text_at, text);
    m.put(box + Box::cursor_at, Box::no);
    m.put(box + Box::result_at, int32_t{0});
    m.put(box + Box::window_at, window);
    m.put(box + Box::confirmed_at, int32_t{0});
    m.put(window + Box::flags_at, uint32_t{Box::shown | 3});
    m.put(window + Box::highlight_at[0], int32_t{0});
    m.put(window + Box::highlight_at[1], int32_t{1});
  }
  bool run(uint64_t now, const ChoiceLease &lease, bool key = false, bool holdable = true) {
    return offer.run(
        box, m.reader(), m.writer(), [this] { return ++menus; },
        [](uintptr_t at) { return at == text ? std::string("Connect?") : std::string(); },
        holdable, key, lease, now);
  }
  bool open() const { return m.number(box + Box::state_at) == Box::choosing; }
};

static void the_offer_is_the_humans_without_a_lease() {
  OpenBox b;
  const auto before = b.m.bytes;
  assert(!b.run(1000, {}) && b.m.bytes == before);
  const auto open = b.offer.open(1000);
  assert(open && open->menu == 41 && open->question == "Connect?" && open->cursor == 1);
  assert(open->options.size() == 2 && open->options[0] == "Yes" && open->options[1] == "No");
  assert(b.offer.hold() == std::string_view("free"));
  // A lease for another menu, and a game in which nothing may be held.
  assert(!b.run(1016, {9000, 40, 0}) && b.m.bytes == before);
  assert(!b.run(1032, {9000, 41, 0}, false, false) && b.m.bytes == before);
  // It closed. The next one is another menu.
  b.m.put(OpenBox::box + Box::state_at, uint64_t{0});
  assert(!b.run(1048, {}) && !b.offer.open(1048));
  b.m.put(OpenBox::box + Box::state_at, uint64_t{Box::choosing});
  assert(!b.run(1064, {}) && b.offer.open(1064)->menu == 42);
  // Nor is it open any more when the game stops running it.
  assert(!b.offer.open(1064 + Offer::gone_ms));
}

static void answer(int option, int32_t result) {
  OpenBox b;
  b.run(1000, {});
  assert(b.run(1016, {9000, 41, {}}) && b.open()); // hers, and not answered yet
  assert(b.offer.hold() == std::string_view("held"));
  for (uint64_t now = 1032; now < 2032; now += 100) {
    assert(b.run(now, {9000, 41, option}) && b.open());
    assert(b.m.number(OpenBox::box + Box::cursor_at) == result);
    assert(b.m.number(OpenBox::window + Box::highlight_at[0]) == (result == Box::yes));
    assert(b.m.number(OpenBox::window + Box::highlight_at[1]) == (result == Box::no));
  }
  assert(b.run(2032, {9000, 41, option}));
  assert(b.m.number(OpenBox::box + Box::state_at) == static_cast<int32_t>(Box::closing));
  assert(b.m.number(OpenBox::box + Box::state_at + 4) == 0);
  assert(b.m.number(OpenBox::box + Box::result_at) == result);
  assert(b.m.number(OpenBox::box + Box::confirmed_at) == (result == Box::yes));
  assert(b.m.number(OpenBox::window + Box::flags_at) == 3);
  assert(!b.offer.open(2032));
}

static void f8_and_a_lost_bridge_give_the_offer_back() {
  OpenBox b;
  b.run(1000, {});
  assert(b.run(1016, {1100, 41, {}}));
  assert(!b.run(1100, {1100, 41, {}})); // the lease ran out
  assert(b.run(1116, {9000, 41, {}}));
  assert(!b.run(1132, {9000, 41, 0}, true) && b.offer.hold() == std::string_view("taken"));
  for (uint64_t now = 1148; now < 4000; now += 100)
    assert(!b.run(now, {9000, 41, 0}) && b.open());
}

int main() {
  the_phase_is_read_only_in_ending_e();
  each_question_is_told_by_the_step_of_the_phase();
  the_part_goes_by_the_checkpoints();
  helpers_are_counted_and_a_lost_one_named();
  the_offer_is_the_humans_without_a_lease();
  answer(0, Box::yes);
  answer(1, Box::no);
  f8_and_a_lost_bridge_give_the_offer_back();
}
