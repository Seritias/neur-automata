#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>

// The game's collision raycast 7ba470(hit, from, to, filter): the closest hit
// against level colliders. Enemies, wildlife and bullets add no colliders, so
// a target never blocks its own ray.
namespace neur::ray {

struct alignas(16) Vec4 {
  float x, y, z, w;
};

struct Filter {
  uint32_t exclude_collider; // compared with collider +34 (0 excludes nothing)
  uint32_t groups;           // & collider +38
  uint32_t include;          // & collider +30 and part +30
  uint32_t exclude;          // part +30 must not match
  uint32_t front_faces_only;
};
static_assert(sizeof(Filter) == 0x14);

// What Pod and player bullets sweep against each frame (5e27a5).
inline constexpr Filter pod_bullet{0, 0xffffffffu, 0xff000040u, 0, 1};
// What stops the ship of a hacking minigame. Its shots fly through walls that stop it.
inline constexpr Filter hacking_ship{0, 0xf, 1, 0, 1};

struct alignas(16) Hit {
  Vec4 point;
  Vec4 normal;
  float distance; // metres from `from`
  uint32_t pad24;
  const uint32_t *owner; // {object id, handle} of the blocking object
  uint64_t owner_size;
  uint32_t surface;
  int32_t material_a, material_b;
  uint8_t pad44[0x60 - 0x44];
};
static_assert(sizeof(Hit) == 0x60 && offsetof(Hit, distance) == 0x20 &&
              offsetof(Hit, owner) == 0x28 && offsetof(Hit, surface) == 0x38);

using Cast = int (*)(Hit *, const Vec4 *from, const Vec4 *to, const Filter *);

// The cost grows with the segment's bounding box, so long rays are cast in
// pieces of at most `longest` metres, nearest first. None for a ray that is too long to
// cast in a frame: a lock-on point can be anywhere until the game has worked it out.
inline int pieces(float length, float longest = 8.0f) {
  constexpr float farthest = 400;
  if (!(length <= farthest))
    return 0;
  return std::max(1, static_cast<int>(std::ceil(length / longest)));
}

} // namespace neur::ray
