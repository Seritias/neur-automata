#include "picture.hpp"

#include <cassert>
#include <cstring>
#include <map>
#include <vector>

struct Memory {
  std::map<uintptr_t, std::vector<unsigned char>> values;
  template <class T> void put(uintptr_t address, T value) {
    auto &bytes = values[address];
    bytes.resize(sizeof(T));
    std::memcpy(bytes.data(), &value, sizeof(T));
  }
};

constexpr const auto &build = neur::build_26534214;
constexpr uintptr_t image = 0x140000000, camera = image + 0x1020bb0, data = 0x10000;

// Looks down the -z axis from the origin, 90 degrees high, on a picture of 1600 x 900.
static Memory fixture() {
  Memory m;
  for (uintptr_t mode : {0x4cc, 0x4d4, 0x8564, 0x740})
    m.put(camera + mode, uint32_t{0});
  m.put(camera + 0x3f0, 0.0f);
  m.put(camera + 0x60, data);
  m.put(data, std::array<float, 16>{1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1});
  m.put(data + 0x40, std::array<float, 16>{0.5625f, 0, 0, 0, 0, 1, 0, 0,
                                           0, 0, -1.001f, -1, 0, 0, -0.1f, 0});
  m.put(data + 0x258, std::array<int32_t, 4>{0, 0, 1600, 900});
  m.put(image + build.screen_size, std::array<int32_t, 2>{1600, 900});
  return m;
}

static bool dropped(const Memory &m, float x, float y, float z) {
  const auto picture = neur::read_picture(image, build, [&](uintptr_t address, auto &value) {
    const auto entry = m.values.find(address);
    if (entry == m.values.end() || entry->second.size() != sizeof(value))
      return false;
    std::memcpy(&value, entry->second.data(), sizeof(value));
    return true;
  });
  return neur::hits_dropped(picture, {x, y, z, 1});
}

int main() {
  // The human's own camera: the game never looks at the picture.
  auto m = fixture();
  assert(!dropped(m, 0, 30, -10));

  // From above. The edge is at 10 m there, and the game's limit at 1.6 times that.
  m.put(camera + 0x4d4, uint32_t{1});
  assert(!dropped(m, 0, 15.9f, -10) && dropped(m, 0, 16.1f, -10) && dropped(m, 0, -16.1f, -10));
  assert(!dropped(m, 28.3f, 0, -10) && dropped(m, 28.6f, 0, -10));
  // Behind the camera the game cannot tell and lets the hit through.
  assert(!dropped(m, 0, 30, 10));

  // A camera that may tilt counts only while it looks down.
  m = fixture();
  m.put(camera + 0x740, uint32_t{1});
  assert(!dropped(m, 0, 30, -10));
  m.put(camera + 0x3f0, -0.9f);
  assert(dropped(m, 0, 30, -10));

  // Unreadable: nothing is left out.
  m.values.erase(data + 0x258);
  assert(!dropped(m, 0, 30, -10));
}
