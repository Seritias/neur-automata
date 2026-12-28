#include "projectiles.hpp"

#include <cassert>
#include <cmath>

using neur::OrbClass;
using neur::OrbFields;
using neur::Vec3;

static bool near(float a, float b) { return std::abs(a - b) < 1e-3f; }

int main() {
  const OrbFields orange{.side = 0, .state = 1, .kind = 1, .attack_type = 0x3c, .hp = 1};
  assert(neur::classify_orb(orange, 10) == OrbClass::interceptable);
  // Pod and partner shots, dying shots and ally (yellow) shots are not threats.
  auto changed = [&](auto edit) { auto o = orange; edit(o); return neur::classify_orb(o, 10); };
  assert(changed([](OrbFields &o) { o.side = 1; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.state = 2; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.yellow = 1; }) == OrbClass::ignore);
  // Purple: attack type 0x3d, or an allow-list that leaves out the gun.
  assert(changed([](OrbFields &o) { o.attack_type = 0x3d; o.hp = 99999; }) == OrbClass::unstoppable);
  assert(changed([](OrbFields &o) { o.allow_any = true; o.allow0 = 0x03ff0000; }) ==
         OrbClass::unstoppable);
  assert(changed([](OrbFields &o) { o.allow_any = true; o.allow0 = 0x80000000; }) ==
         OrbClass::interceptable);
  assert(changed([](OrbFields &o) { o.deny0 = 0x80000000; }) == OrbClass::unstoppable);
  // Beams without a hurtbox, and indestructible HP.
  assert(changed([](OrbFields &o) { o.hp = 0; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.hp = 99999; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.kind = 8; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.kind = 3; }) == OrbClass::interceptable);
  // Range gates: shootable only near the player.
  assert(changed([](OrbFields &o) { o.range_gate = 5; }) == OrbClass::ignore);
  assert(changed([](OrbFields &o) { o.range_gate = 12; }) == OrbClass::interceptable);
  assert(changed([](OrbFields &o) { o.shoot_range = 8; }) == OrbClass::ignore);

  // An orb 10 m away moving 0.25 m/frame straight at the player.
  const Vec3 player{0, 1, 0};
  auto head_on = neur::approach({10, 1, 0}, {-0.25f, 0, 0}, player);
  assert(head_on && near(head_on->eta, 40) && near(head_on->miss, 0));
  assert(neur::threatens(*head_on, 10));
  // Passing 3 m to the side, and moving away.
  auto wide = neur::approach({10, 1, 3}, {-0.25f, 0, 0}, player);
  assert(wide && near(wide->miss, 3) && !neur::threatens(*wide, 10.44f));
  assert(!neur::approach({10, 1, 0}, {0.25f, 0, 0}, player));
  assert(!neur::approach({10, 1, 0}, {0, 0, 0}, player));
  // Too far away to matter yet.
  assert(!neur::threatens({40, 0}, 16));

  // Shots heading at the player come first, by arrival, and the others by distance. A
  // slow homing shot is still ahead of every shot that flies past.
  assert(neur::shot_order(true, 10, 14) < neur::shot_order(true, 40, 3));
  assert(neur::shot_order(true, 400, 14) < neur::shot_order(false, 5, 0.5f));
  assert(neur::shot_order(false, 80, 2) < neur::shot_order(false, 5, 9));

  // Pod gun shots move 1.2 per frame. An orb crossing at 0.3 per frame, 6 m
  // ahead of the muzzle: the shot meets it where both arrive together.
  const Vec3 muzzle{0, 0, 0}, orb{6, 0, -2}, step{0, 0, 0.3f};
  auto point = neur::lead_point(muzzle, 1.2f, orb, step);
  assert(point);
  const auto to_point = neur::sub(*point, muzzle);
  const float shot_frames = std::sqrt(neur::dot(to_point, to_point)) / 1.2f;
  const float orb_frames = ((*point)[2] - orb[2]) / step[2];
  assert(near(shot_frames, orb_frames) && near((*point)[0], 6));
  // A stationary orb is hit where it is.
  auto still = neur::lead_point(muzzle, 1.2f, orb, {0, 0, 0});
  assert(still && near((*still)[2], -2));
  // An orb outrunning the shot directly away cannot be caught.
  assert(!neur::lead_point(muzzle, 0.5f, {6, 0, 0}, {1, 0, 0}));

  // The machine behind most of the incoming shots; unknown shooters don't count.
  assert(neur::dominant_shooter({0x500, 0x700, 0x700, 0, 0, 0}) == 0x700);
  assert(neur::dominant_shooter({0x500, 0x700}) == 0x500);
  assert(neur::dominant_shooter({0, 0}) == 0);
  assert(neur::dominant_shooter({}) == 0);

  // At her target go Pod A's bullets and charged shells, and Pod C's missiles, which also
  // home on it. The ring of a charged Pod C is hers and falls where the game puts it.
  using neur::PodType;
  using neur::Steering;
  assert(neur::steering(PodType::gatling, 1, 0, 1.44f) == Steering::turn);
  assert(neur::steering(PodType::gatling, 4, 0x1d, 1.0f) == Steering::turn);
  assert(neur::steering(PodType::gatling, 4, 0x1e, 0.98f) == Steering::turn);
  assert(neur::steering(PodType::missiles, 1, 0x20, 0.25f) == Steering::homing);
  assert(neur::steering(PodType::missiles, 6, 0x40, 0) == Steering::none);
  // A shot of a Pod that is not the selected one.
  assert(neur::steering(PodType::missiles, 4, 0x1d, 1.0f) == Steering::none);
  assert(neur::pod_shot(1, 0, 0, 1) && neur::pod_shot(4, 0x1e, 9, 1));
  assert(neur::pod_shot(6, 0x40, 0, 2) && neur::pod_shot(7, 0x40, 0, 1));
  assert(neur::pod_shot(1, 0x21, 0x18, 1) && neur::pod_shot(1, 0x22, 0x18, 1));
  // Not the gun's: another variant of the missile, and a shell that bursts.
  assert(!neur::pod_shot(1, 0x20, 1, 1) && !neur::pod_shot(4, 0x1d, 8, 2));
  return 0;
}
