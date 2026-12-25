#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <optional>

// Where a developer's move puts the android, and when. Only the DLL of
// `build_native.py --move` moves the player; move_hooks.hpp is its half that
// touches the game, and scripts/teleport.py asks for the moves.
namespace neur::move {

struct Point {
  float x{}, y{}, z{};
};
inline float across(Point a, Point b) { return std::hypot(a.x - b.x, a.z - b.z); }
inline float apart(Point a, Point b) { return std::hypot(a.x - b.x, a.y - b.y, a.z - b.z); }
inline Point raised(Point p, float by) { return {p.x, p.y + by, p.z}; }
inline bool sane(Point p) {
  return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z) &&
         std::max({std::abs(p.x), std::abs(p.y), std::abs(p.z)}) < 1e5f;
}

struct Order {
  Point target;
  float stop{}; // metres to stay away from the target, on the ground plane
};
struct Spot {
  Point at;
  float yaw{};      // toward the target; 0 faces +z
  bool clear_way{}; // nothing solid between the spot and the target
};

inline Point toward(Point from, const Order &order, float turn = 0) {
  const float dx = from.x - order.target.x, dz = from.z - order.target.z;
  const float angle = (dx || dz ? std::atan2(dx, dz) : 0.0f) + turn;
  return {order.target.x + order.stop * std::sin(angle), order.target.y,
          order.target.z + order.stop * std::cos(angle)};
}
inline float facing(Point from, Point to) {
  return from.x == to.x && from.z == to.z ? 0.0f : std::atan2(to.x - from.x, to.z - from.z);
}

// `ray(a, b)` is the first solid point from a to b, or nothing. The game's
// colliders stop a ray only from their front, so a point inside a wall looks
// free from within; every test therefore casts both ways.
template <class Ray> bool open(const Ray &ray, Point a, Point b) {
  return !ray(a, b) && !ray(b, a);
}
template <class Ray> std::optional<Point> ground(const Ray &ray, Point p) {
  return ray(raised(p, 3), raised(p, -40));
}
// Room for the android's body on this ground.
template <class Ray> bool stands(const Ray &ray, Point ground) {
  if (!open(ray, raised(ground, 0.3f), raised(ground, 2.2f)))
    return false;
  const auto chest = raised(ground, 1);
  for (int i = 0; i < 4; ++i) {
    const float angle = static_cast<float>(i) * 1.5707963f;
    const Point side{chest.x + 0.7f * std::sin(angle), chest.y, chest.z + 0.7f * std::cos(angle)};
    if (!open(ray, chest, side))
      return false;
  }
  return true;
}

// The nearest place to `from` on the circle around the target that has ground
// about as high as the target's and room to stand, first with a clear way to
// the target, then without.
template <class Ray>
std::optional<Spot> choose(const Ray &ray, const Order &order, Point from) {
  const auto below = ground(ray, order.target);
  const auto target = below.value_or(order.target);
  if (order.stop <= 0)
    return below ? std::optional(Spot{*below, facing(from, *below), true}) : std::nullopt;
  std::optional<Spot> blocked;
  for (int i = 0; i < 24; ++i) {
    const float turn = static_cast<float>((i + 1) / 2) * (i % 2 ? 1 : -1) * 0.2617994f;
    auto place = toward(from, order, turn);
    place.y = target.y;
    const auto at = ground(ray, place);
    if (!at || std::abs(at->y - target.y) > std::max(2.0f, order.stop * 0.6f) ||
        !stands(ray, *at))
      continue;
    const Spot spot{*at, facing(*at, target), open(ray, raised(*at, 1.2f), raised(target, 1.2f))};
    if (spot.clear_way)
      return spot;
    if (!blocked)
      blocked = spot;
  }
  return blocked;
}

enum class Phase { idle, loading, placed, failed };
constexpr const char *phase_name(Phase phase) {
  switch (phase) {
  case Phase::loading: return "loading";
  case Phase::placed: return "placed";
  case Phase::failed: return "failed";
  default: return "idle";
  }
}

// One move, stepped once per input frame of the player. When the target's
// ground is not loaded it first puts the android roughly there, because the
// game streams the world around the player, and holds the android until the
// ground is solid. Without ground it takes the android back.
struct Move {
  static constexpr int settled = 30;    // frames; as long as the game waits after a load
  static constexpr int patience = 600;  // frames in which the world ran
  Order order;
  Point origin;
  Phase phase{Phase::idle};
  bool travelled{};
  int frames{}, steady{}, places{};
  std::optional<Spot> spot;

  void start(const Order &wanted, Point from) {
    *this = {};
    order = wanted;
    origin = from;
    phase = Phase::loading;
  }
  // Where to put the android in this frame, if anywhere.
  template <class Ray>
  std::optional<Spot> step(const Ray &ray, Point at, bool loaded) {
    if (phase != Phase::loading)
      return std::nullopt;
    const auto rough = raised(toward(origin, order), 0.5f);
    const auto put = [&](Spot where) {
      ++places;
      return std::optional(where);
    };
    if (!travelled && !loaded) {
      travelled = true;
      return put({rough, facing(rough, order.target), false});
    }
    ++frames;
    steady = loaded && (ground(ray, order.target) || ground(ray, rough)) ? steady + 1 : 0;
    // The search casts hundreds of rays, so it runs once in `settled` frames.
    if (steady && (travelled ? steady % settled == 0 : steady % settled == 1)) {
      spot = choose(ray, order, origin);
      if (spot) {
        phase = Phase::placed;
        return put(*spot);
      }
    }
    if (frames >= (travelled ? patience : 2 * settled)) {
      phase = Phase::failed;
      return travelled ? put({origin, facing(origin, order.target), false}) : std::nullopt;
    }
    if (travelled && apart(at, rough) > 1)
      return put({rough, facing(rough, order.target), false});
    return std::nullopt;
  }
};

} // namespace neur::move
