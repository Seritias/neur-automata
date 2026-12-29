#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <vector>

#include "programs.hpp"

namespace neur {

using Vec3 = std::array<float, 3>;

constexpr float dot(const Vec3 &a, const Vec3 &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
constexpr Vec3 sub(const Vec3 &a, const Vec3 &b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
constexpr Vec3 add_scaled(const Vec3 &a, const Vec3 &b, float t) {
  return {a[0] + b[0] * t, a[1] + b[1] * t, a[2] + b[2] * t};
}

// BehaviorBullet fields of an enemy shot (offsets from the behavior pointer).
struct OrbFields {
  uint32_t side{};        // +dc8: 0 enemy, 1 player side
  uint32_t state{};       // +674: 1 flying, 2 dying
  uint32_t kind{};        // +c84
  uint32_t attack_type{}; // +dc0
  int32_t hp{};           // +10a8: shot-down HP; 0 means no hurtbox
  int32_t yellow{};       // +1678
  float range_gate{};     // +11b0: when > 0, shootable only nearer than this
  float shoot_range{};    // +1670: when > 0, shootable only within this
  // Receiver attack-type lists at hurtbox +2c8/+2d8, word 0 only (type 0).
  uint32_t allow0{}, deny0{};
  bool allow_any{};       // any allow-list word is nonzero
};

enum class OrbClass : int8_t { ignore, interceptable, unstoppable };

constexpr uint32_t gun_attack_type = 0;
constexpr uint32_t gun_type_bit = 0x80000000u >> gun_attack_type;

// Whether the Pod gun can shoot this enemy shot down, from the game's own
// shot-down check (584920) and attack filter (7c5560).
constexpr OrbClass classify_orb(const OrbFields &o, float distance) {
  if (o.side != 0 || o.state != 1 || o.yellow)
    return OrbClass::ignore;
  // Purple shots (attack type 0x3d) carry an allow-list without the gun's type.
  const bool gun_blocked = (o.allow_any && !(o.allow0 & gun_type_bit)) || (o.deny0 & gun_type_bit);
  if (o.attack_type == 0x3d || (o.hp > 0 && gun_blocked))
    return OrbClass::unstoppable;
  // Lasers and beams have no hurtbox (0); 99999 marks indestructible shots.
  if (o.hp < 1 || o.hp > 1000 || (o.kind != 1 && o.kind != 3))
    return OrbClass::ignore;
  if ((o.range_gate > 0 && distance >= o.range_gate) || (o.shoot_range > 0 && distance > o.shoot_range))
    return OrbClass::ignore;
  return OrbClass::interceptable;
}

struct Approach {
  float eta;  // frames until closest approach
  float miss; // closest distance in metres
};

// Straight-line closest approach of a shot moving `step` per frame.
inline std::optional<Approach> approach(const Vec3 &orb, const Vec3 &step, const Vec3 &target) {
  const auto r = sub(target, orb);
  const float vv = dot(step, step), rv = dot(r, step);
  if (!(vv > 1e-8f) || !(rv > 0))
    return std::nullopt;
  const float t = rv / vv;
  const auto closest = sub(r, Vec3{step[0] * t, step[1] * t, step[2] * t});
  return Approach{t, std::sqrt(dot(closest, closest))};
}

constexpr float threat_range = 15.0f, threat_frames = 90.0f, threat_miss = 1.5f;

inline bool threatens(const Approach &a, float distance) {
  return distance < threat_range && a.eta < threat_frames && a.miss < threat_miss;
}

// The order in which the gun takes enemy shots: the ones heading at the android by
// when they arrive, then the others by how near they are.
constexpr float shot_order(bool threat, float eta, float distance) {
  return threat ? std::min(eta, threat_frames) : threat_frames + 1 + distance;
}

// The machine that fired most of the shots heading at the android, so the
// bridge can name it. Ties go to the first seen; 0 when none is known.
inline uint32_t dominant_shooter(const std::vector<uint32_t> &shooters) {
  uint32_t best = 0;
  std::ptrdiff_t most = 0;
  for (const auto shooter : shooters) {
    const auto n = std::count(shooters.begin(), shooters.end(), shooter);
    if (shooter && n > most) {
      best = shooter;
      most = n;
    }
  }
  return best;
}

// Where a shot fired now from `muzzle` at `speed` per frame meets the orb.
inline std::optional<Vec3> lead_point(const Vec3 &muzzle, float speed, const Vec3 &orb,
                                      const Vec3 &step) {
  const auto d = sub(orb, muzzle);
  const float a = dot(step, step) - speed * speed, b = 2 * dot(d, step), c = dot(d, d);
  float t = -1;
  if (std::abs(a) < 1e-6f) {
    if (b < 0)
      t = -c / b;
  } else {
    const float disc = b * b - 4 * a * c;
    if (disc < 0)
      return std::nullopt;
    const float root = std::sqrt(disc);
    const float t1 = (-b - root) / (2 * a), t2 = (-b + root) / (2 * a);
    t = t1 > 0 && (t2 <= 0 || t1 < t2) ? t1 : t2;
  }
  if (!(t > 0) || !std::isfinite(t))
    return std::nullopt;
  return add_scaled(orb, step, t);
}

// What the gun of a Pod fires, by the bullet's kind (+c84), attack type (+dc0) and
// variant (+dc4), while it starts (state +674). Charged: Pod A's shell and the shots that
// the shell of level 4 throws, Pod B's beam, and Pod C's ring of bombs.
constexpr bool pod_shot(uint32_t kind, uint32_t attack_type, uint32_t variant, uint32_t state) {
  switch (kind) {
  case 1:
    return state == 1 &&
           (attack_type == 0 || attack_type == 0x1c || (attack_type == 0x20 && variant == 3) ||
            attack_type == 0x21 || attack_type == 0x22);
  case 4: return state == 1 && (attack_type == 0x1d || attack_type == 0x1e);
  case 5: return state == 1 && attack_type == 0x1f;
  // The first bomb of a ring starts without a delay and is one state further.
  case 6:
  case 7: return (state == 1 || state == 2) && attack_type == 0x40;
  default: return false;
  }
}

// How a new shot of the selected Pod is sent at Neuro's target: turned once, or turned and
// given the target to home on. Speeds are measured at launch, in metres a frame, squared.
// Pod C's ring falls around the Pod whoever fires it, so it is left alone.
enum class Steering : int8_t { none, turn, homing };
constexpr Steering steering(PodType pod, uint32_t kind, uint32_t attack_type, float speed2) {
  const auto between = [&](float low, float high) { return speed2 > low && speed2 < high; };
  if (pod == PodType::missiles && kind == 1 && attack_type == 0x20 && between(0.1f, 0.5f))
    return Steering::homing;
  if (pod != PodType::gatling)
    return Steering::none;
  const bool bullet = kind == 1 && attack_type == 0 && between(1.4f, 1.5f);
  const bool shell = ((kind == 1 && attack_type == 0x1c) ||
                      (kind == 4 && (attack_type == 0x1d || attack_type == 0x1e))) &&
                     between(0.9f, 1.1f);
  return bullet || shell ? Steering::turn : Steering::none;
}

} // namespace neur
