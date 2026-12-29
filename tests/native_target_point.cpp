#include "target_point.hpp"

#include <cassert>
#include <cstring>
#include <limits>
#include <map>
#include <vector>

struct Memory {
  std::map<uintptr_t, std::vector<unsigned char>> values;
  template <class T> void put(uintptr_t address, T value) {
    auto &bytes = values[address];
    bytes.resize(sizeof(T));
    std::memcpy(bytes.data(), &value, sizeof(T));
  }
  template <class T> bool read(uintptr_t address, T &value) const {
    auto entry = values.find(address);
    if (entry == values.end() || entry->second.size() != sizeof(T))
      return false;
    std::memcpy(&value, entry->second.data(), sizeof(T));
    return true;
  }
};

using Point = std::array<float, 4>;
constexpr const auto &build = neur::build_26534214;
constexpr uintptr_t image = 0x140000000, entity = 0x10000, container = 0x20000,
                    table = 0x30000, component = 0x40000, link = 0x50000,
                    model = 0x60000, lookup = 0x70000, nodes = 0x80000;
const std::array<float, 16> matrix{
    0, 0, -1, 0, 0, 2, 0, 0, 1, 0, 0, 0, 100, 80, 300, 1};

static Memory fixture() {
  Memory m;
  m.put(image + build.lockon_type, uint32_t{421});
  m.put(entity + 0x60, container);
  m.put(container + 0x6b8, table);
  m.put(container + 0x6c0, uint64_t{2});
  m.put(table, uint32_t{17});
  m.put(table + 16, uint32_t{421});
  m.put(table + 24, component);
  m.put(component, image + build.lockon_vtable);
  m.put(component + 0xc8, uint32_t{0});
  m.put(component + 8, link);
  m.put(link, model);
  m.put(component + 0x14, int32_t{0x123});
  m.put(component + 0x20, Point{1, 2, 3, 1});
  m.put(model + 0x558, lookup);
  m.put(lookup + 1 * 2, uint16_t{16});
  m.put(lookup + (16 + 2) * 2, uint16_t{32});
  m.put(lookup + (32 + 3) * 2, uint16_t{4});
  m.put(model + 0x568, uint32_t{5});
  m.put(model + 0x560, nodes);
  m.put(nodes + 4 * 0xb0, matrix);
  return m;
}

static bool point(const Memory &m, Point &result) {
  return neur::read_lockon_point(image, build, entity, result,
                                 [&m](uintptr_t address, auto &value) {
                                   return m.read(address, value);
                                 });
}

static void rejects(const Memory &m) {
  Point result{9, 8, 7, 1};
  assert(!point(m, result));
  assert((result == Point{9, 8, 7, 1}));
}

static bool refused(const Memory &m) {
  return neur::lockon_refused(image, build, entity, [&m](uintptr_t address, auto &value) {
    return m.read(address, value);
  });
}

int main() {
  auto m = fixture();
  assert(!refused(m)); // unreadable is no refusal
  m.put(component + 0x10, uint32_t{1});
  assert(!refused(m));
  m.put(component + 0x10, uint32_t{0});
  assert(refused(m));
  Point result{};
  assert(point(m, result));
  assert((result == Point{103, 84, 299, 1}));

  // Valid world origin must be distinguishable from the engine's failure fallback.
  m.put(component + 0x14, int32_t{-1});
  m.put(component + 0x20, Point{0, 0, 0, 1});
  m.put(model + 0x10, std::array<float, 16>{1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1});
  assert(point(m, result));
  assert((result == Point{0, 0, 0, 1}));

  m = fixture();
  m.put(component + 0xc8, uint32_t{1});
  m.put(component + 0xd0, Point{15, 95, -7, 1});
  m.values.erase(component + 8);
  assert(point(m, result));
  assert((result == Point{15, 95, -7, 1}));
  for (float invalid : {std::numeric_limits<float>::infinity(),
                        std::numeric_limits<float>::quiet_NaN()}) {
    m.put(component + 0xd0, Point{invalid, 95, -7, 1});
    rejects(m);
  }
  m.put(component + 0xd0, Point{15, 95, -7, 0});
  rejects(m);

  m = fixture();
  m.put(component, image + 0xc4c668);
  rejects(m);
  m = fixture();
  m.put(table + 16, uint32_t{422});
  rejects(m);
  m = fixture();
  m.put(container + 0x6c0, uint64_t{129});
  rejects(m);

  for (uintptr_t address : {entity + 0x60, component + 8, link, model + 0x558,
                            model + 0x560}) {
    m = fixture();
    m.put(address, uintptr_t{0});
    rejects(m);
  }
  for (auto [address, sentinel] :
       {std::pair{lookup + 2, uint16_t{0xffff}},
        std::pair{lookup + 36, uint16_t{0xffff}},
        std::pair{lookup + 70, uint16_t{0xfff}}}) {
    m = fixture();
    m.put(address, sentinel);
    rejects(m);
  }
  m = fixture();
  m.put(lookup + 70, uint16_t{5});
  rejects(m);
  m = fixture();
  m.values.erase(nodes + 4 * 0xb0);
  rejects(m);

  for (float w : {0.0f, std::numeric_limits<float>::quiet_NaN()}) {
    m = fixture();
    auto bad = matrix;
    bad[15] = w;
    m.put(nodes + 4 * 0xb0, bad);
    rejects(m);
  }
  m = fixture();
  auto homogeneous = matrix;
  homogeneous[15] = 2;
  m.put(nodes + 4 * 0xb0, homogeneous);
  assert(point(m, result));
  assert((result == Point{51.5f, 42, 149.5f, 1}));
}
