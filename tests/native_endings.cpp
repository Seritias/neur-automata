#include "endings.hpp"

#include <cassert>
#include <vector>

using namespace neur::endings;

// An MCD file with one text of two lines: "a [B]" and "a".
static std::vector<uint8_t> file(uint32_t key) {
  std::vector<uint8_t> bytes;
  const auto put = [&](auto... values) {
    const uint32_t at = static_cast<uint32_t>(bytes.size());
    const auto one = [&](auto value) {
      const auto *raw = reinterpret_cast<const uint8_t *>(&value);
      bytes.insert(bytes.end(), raw, raw + sizeof(value));
    };
    (one(values), ...);
    return at;
  };
  using u32 = uint32_t;
  using u16 = uint16_t;
  for (int i = 0; i < 10; ++i)
    put(u32{0});
  const u32 first = put(u16{0}, u16{0}, u16{0x8001}, u16{1}, u16{1}, u16{0}, u16{2}, u16{0},
                        u16{3}, u16{0}, u16{0x8000});
  const u32 second = put(u16{0}, u16{0}, u16{0x8000});
  const u32 lines = put(first, u32{0}, u32{11}, u32{11}, 0.f, 0.f, second, u32{0}, u32{3},
                        u32{3}, 0.f, 0.f);
  const u32 texts = put(lines, u32{2}, u32{0}, u32{0}, u32{1});
  const u32 messages = put(texts, u32{1}, u32{5}, key);
  const u32 symbols = put(u16{1}, u'a', u32{0}, u16{1}, u'[', u32{1}, u16{1}, u'B', u32{2},
                          u16{1}, u']', u32{3});
  const u32 events = put(key + 1, u32{7});
  bytes.resize(bytes.size() + 32);
  put(key, u32{0});
  bytes.resize(bytes.size() + 32);
  const u32 header[10] = {messages, 1, symbols, 4, 0, 0, 0, 0, events, 2};
  std::memcpy(bytes.data(), header, sizeof(header));
  return bytes;
}

int main() {
  assert(letter(0) == 'A' && letter(count - 1) == 'Z');
  assert(title_name(0) == "CREDIT_END_TITLE_01" && title_name(25) == "CREDIT_END_TITLE_26");

  // The credits of A to D begin after play, and not when a save resumes behind them.
  static_assert(credited("EndRoll_A", 0, 0x100) == 0);
  static_assert(credited("BackTitle_B", 1, 0x200) == 1);
  static_assert(credited("EndRoll_CD", 2, 0x300) == 2);
  static_assert(credited("EndRoll_CD", 3, 0x300) == 3);
  static_assert(!credited("BackTitle_B", 1, title_screen_phase));
  static_assert(!credited("BackTitle_B", 1, 0));
  static_assert(!credited("BackTitle_A", 0, 0x100));
  static_assert(!credited("BackTitle_CD", 2, 0x300));
  static_assert(!credited("EndRoll_CD", -1, 0x300));

  // A card and the credits of one ending are told once, a second run of it again.
  constexpr Seen card{3, Sign::card, 1000};
  static_assert(!repeats(std::nullopt, card));
  static_assert(repeats(card, {3, Sign::credits, 60'000}));
  static_assert(repeats(Seen{0, Sign::credits, 1000}, {0, Sign::card, 5000}));
  static_assert(!repeats(card, {3, Sign::card, 60'000}));
  static_assert(!repeats(card, {2, Sign::credits, 60'000}));
  static_assert(!repeats(card, {3, Sign::credits, 1'000'000}));

  // Ending D's credits, F to Z, and A to D as the code has them; then play and the title.
  assert(shows_ending(0xf31) && shows_ending(0xf30) && shows_ending(credits_phase));
  assert(!shows_ending(0x300) && !shows_ending(title_screen_phase) && !shows_ending(0));

  const uint32_t key = 0x1234;
  const auto good = file(key);
  const auto text = [](const std::vector<uint8_t> &bytes, uint32_t wanted) {
    constexpr uintptr_t base = 0x1000;
    return mcd_text(base, wanted, [&](uintptr_t address, void *out, size_t size) {
      if (address < base || address - base + size > bytes.size())
        return false;
      std::memcpy(out, bytes.data() + (address - base), size);
      return true;
    });
  };
  assert(text(good, key) == u"a [B] a");
  assert(!text(good, 0x9999));
  // Whatever is cut off or overwritten gives no text, never a wrong read.
  for (size_t size = 0; size < good.size(); ++size)
    text({good.begin(), good.begin() + static_cast<ptrdiff_t>(size)}, key);
  assert(!text({good.begin(), good.end() - 40}, key));
  for (size_t at = 0; at < good.size(); ++at) {
    auto broken = good;
    broken[at] ^= 0xff;
    text(broken, key);
  }
  return 0;
}
