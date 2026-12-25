#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <vector>

namespace neur {

// One marker record (sLocation, 0x30 bytes) of the location manager.
// The "Current Destination" goals are the pool at +a980.
struct MarkerRecord {
  float x, y, z, w;
  uint64_t owner;
  int32_t action, pad1c;
  int32_t visible;  // +20; the minimap skips 0
  float radius;     // +24; an area goal when > 0
  int32_t pad28;
  int32_t special;  // +2c; shown only in the special world (STA 0x400000)
};
static_assert(sizeof(MarkerRecord) == 0x30 && offsetof(MarkerRecord, visible) == 0x20 &&
              offsetof(MarkerRecord, special) == 0x2c);

// The minimap's own predicate (8fd550).
inline bool marker_shown(const MarkerRecord &m, bool special_world) {
  return m.visible != 0 && (m.special != 0) == special_world && std::isfinite(m.x) &&
         std::isfinite(m.y) && std::isfinite(m.z) && std::abs(m.x) < 1e5f &&
         std::abs(m.y) < 1e5f && std::abs(m.z) < 1e5f && std::isfinite(m.radius) &&
         std::abs(m.radius) < 1e4f;
}

// Ground-plane camera axes: forward (-view.z) and screen right (view.x).
struct CameraAxes {
  float forward_x, forward_z, right_x, right_z;
};

struct GoalView {
  float distance; // horizontal metres
  float up;       // metres above the player
  float radius;   // > 0 for an area goal
  // Relative to the human's view, when the camera axes were readable.
  std::optional<float> ahead, right;
};

inline std::optional<CameraAxes> ground_axes(float fx, float fz, float rx, float rz) {
  const float f = std::hypot(fx, fz), r = std::hypot(rx, rz);
  if (!std::isfinite(f) || !std::isfinite(r) || f < 0.2f || r < 0.2f)
    return std::nullopt; // looking almost straight up or down
  return CameraAxes{fx / f, fz / f, rx / r, rz / r};
}

inline std::optional<GoalView> nearest_goal(std::span<const MarkerRecord> markers,
                                            bool special_world,
                                            const std::array<float, 3> &player,
                                            std::optional<CameraAxes> camera) {
  std::optional<GoalView> best;
  // Straight through the air: one above or below the player can be a long way off.
  float shortest{};
  for (const auto &m : markers) {
    if (!marker_shown(m, special_world))
      continue;
    const float dx = m.x - player[0], dz = m.z - player[2];
    const float distance = std::hypot(dx, dz), up = m.y - player[1];
    // The bridge accepts at most 100 km either way.
    const float reach = std::hypot(distance, up);
    if (!(distance <= 1e5f) || !(std::abs(up) <= 1e5f) || (best && reach >= shortest))
      continue;
    shortest = reach;
    GoalView view{distance, up, m.radius > 0 ? m.radius : 0, {}, {}};
    if (camera) {
      view.ahead = dx * camera->forward_x + dz * camera->forward_z;
      view.right = dx * camera->right_x + dz * camera->right_z;
    }
    best = view;
  }
  return best;
}

// The records of one pool, for a reader outside the game's thread. The game empties a
// pool and fills it again (816f60), so a read in between finds too few records or none.
// Fewer than before are believed when three reads in a row find them.
class MarkerPool {
public:
  std::span<const MarkerRecord> settle(std::vector<MarkerRecord> read, uint64_t now) {
    const bool recent = now - last_read <= gap_ms;
    last_read = now;
    if (recent && read.size() < kept.size() && ++fewer < reads)
      return kept;
    fewer = 0;
    kept = std::move(read);
    return kept;
  }

private:
  static constexpr uint64_t gap_ms = 300; // nothing is read during a load
  static constexpr int reads = 3;
  std::vector<MarkerRecord> kept;
  uint64_t last_read{};
  int fewer{};
};

} // namespace neur
