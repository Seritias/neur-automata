// The pilot of hack_pilot.hpp as a shared library, so that a simulation can fly
// with it. For tests only, not part of the adapter:
//   c++ -std=c++20 -O2 -shared -fPIC -I native tests/hack_pilot_library.cpp -o libhack_pilot.so
#include "hack_pilot.hpp"

using namespace neur::hack;

extern "C" {

struct EnemyRow {
  uint32_t handle;
  int32_t kind; // in the order of `Kind`
  float x, z, vx, vz, yaw, radius;
  int32_t open, life;
};
struct BulletRow {
  float x, z, vx, vz, radius;
  int32_t black;
};
struct WallRow {
  float x, z, half_x, half_z, yaw;
  int32_t deadly;
};
struct OrderRow {
  int32_t attack, kind;
  float x, z;
  int32_t far;
};
struct BoardRow {
  double now;
  float x, z, radius, hurt_radius, low_x, low_z, high_x, high_z;
  int32_t enemies, bullets, walls;
};
struct ControlRow {
  float x, z;
  uint32_t aim;
  int32_t has_yaw;
  float yaw;
  int32_t fire, entry; // entry -1 for none
  double no_damage_for; // -1 without orders
};

Pilot *pilot_new() { return new Pilot; }
void pilot_free(Pilot *pilot) { delete pilot; }

void pilot_give(Pilot *pilot, const OrderRow *orders, int32_t count) {
  std::vector<Order> list;
  for (const auto *o = orders; o < orders + count; ++o)
    list.push_back({o->attack != 0, static_cast<Kind>(o->kind), {o->x, o->z}, o->far != 0});
  pilot->give(std::move(list));
}

void pilot_step(Pilot *pilot, const BoardRow *b, const EnemyRow *enemies, const BulletRow *bullets,
                const WallRow *walls, ControlRow *out) {
  static thread_local Board board;
  board.now = b->now;
  board.ship = {b->x, b->z};
  board.ship_radius = b->radius;
  board.hurt_radius = b->hurt_radius;
  board.low = {b->low_x, b->low_z};
  board.high = {b->high_x, b->high_z};
  board.enemies.clear();
  for (const auto *e = enemies; e < enemies + b->enemies; ++e)
    board.enemies.push_back({e->handle, static_cast<Kind>(e->kind), {e->x, e->z}, {e->vx, e->vz},
                             e->yaw, e->radius, e->open != 0, e->life});
  board.bullets.clear();
  for (const auto *s = bullets; s < bullets + b->bullets; ++s)
    board.bullets.push_back({{s->x, s->z}, {s->vx, s->vz}, s->radius, s->black != 0});
  board.walls.clear();
  for (const auto *w = walls; w < walls + b->walls; ++w)
    board.walls.push_back({{w->x, w->z}, {w->half_x, w->half_z}, w->yaw, w->deadly != 0});
  const Control c = pilot->step(board);
  *out = {c.stick.x,  c.stick.z,           c.aim,
          c.yaw.has_value(), c.yaw.value_or(0.f), c.fire,
          pilot->entry().value_or(-1),      pilot->no_damage_for().value_or(-1)};
}
}
