#include "hack_pilot.hpp"
#include <cassert>
#include <functional>
#include <random>

using namespace neur::hack;

// A small hacking board: the pilot sees it, flies in it and shoots.
struct Game {
  struct Gun {
    uint32_t owner;
    float every, speed, next;
  };
  struct Shot {
    Vec at, velocity;
    int frames;
  };

  Board board;
  bool edge_known{true};
  Vec low{-8, -7}, high{8, 7};
  std::vector<Gun> guns;
  std::vector<Shot> shots;
  std::function<void(Game &, float)> moves; // what else happens in a frame
  Pilot pilot;
  int hits{};
  float points{};
  double safe_until{}, next_shot{};

  Game() {
    board.ship = {0, -4};
    board.hurt_radius = 0.05f;
  }

  uint32_t enemy(Kind kind, Vec at, int life = 4) {
    const auto handle = static_cast<uint32_t>(100 + ++made_);
    board.enemies.push_back({handle, kind, at, {}, 0, 0.5f, true, life});
    return handle;
  }
  void wall(Vec at, Vec half = {0.5f, 0.5f}, float yaw = 0, bool deadly = false) {
    board.walls.push_back({at, half, yaw, deadly});
  }
  bool there(uint32_t handle) const {
    return std::any_of(board.enemies.begin(), board.enemies.end(),
                       [&](const Enemy &e) { return e.handle == handle; });
  }

  static Vec inside(const Wall &w, Vec p) {
    const Vec d = p - w.at;
    return {std::abs(d.x * std::cos(w.yaw) - d.z * std::sin(w.yaw)) - w.half.x,
            std::abs(d.x * std::sin(w.yaw) + d.z * std::cos(w.yaw)) - w.half.z};
  }
  bool solid(Vec p, float radius, bool deadly_too = true) const {
    if (p.x < low.x + radius || p.x > high.x - radius || p.z < low.z + radius ||
        p.z > high.z - radius)
      return true;
    return std::any_of(board.walls.begin(), board.walls.end(), [&](const Wall &w) {
      const Vec d = inside(w, p);
      return (deadly_too || !w.deadly) && d.x < radius && d.z < radius;
    });
  }
  bool burnt() const {
    return std::any_of(board.walls.begin(), board.walls.end(), [&](const Wall &w) {
      const Vec d = inside(w, board.ship);
      return w.deadly && d.x < board.hurt_radius && d.z < board.hurt_radius;
    });
  }
  void hit() {
    if (board.now >= safe_until)
      ++hits, safe_until = board.now + 1;
  }

  Control frame(float seconds = 1 / 60.f) {
    board.now += seconds;
    board.low = edge_known ? low : Vec{};
    board.high = edge_known ? high : Vec{};
    const Control c = pilot.step(board);
    assert(std::isfinite(c.stick.x) && std::isfinite(c.stick.z) && length(c.stick) < 1.001f);
    fly(c.stick);
    if (c.yaw)
      points = turned(points, *c.yaw, seconds * 60);
    if (c.fire && board.now >= next_shot) {
      const Vec way{std::sin(points), std::cos(points)};
      shots.push_back({board.ship, way * shot_speed, 90});
      next_shot = board.now + 0.1;
    }
    // Everything else in steps of a frame, so that nothing jumps over a wall.
    for (float left = seconds; left > 1e-4f; left -= 1 / 60.f)
      pass(std::min(left, 1 / 60.f));
    if (moves)
      moves(*this, seconds);
    return c;
  }
  // Until the enemy is gone; false when it is still there after this time.
  bool destroys(uint32_t handle, double within, float seconds = 1 / 60.f) {
    for (const double end = board.now + within; board.now < end && there(handle);)
      frame(seconds);
    return !there(handle);
  }

private:
  void fly(Vec stick) {
    const Vec from = board.ship, step = stick * ship_step; // however long the frame is
    const auto stands = [&](Vec p) { // solid walls stop it, deadly ones do not
      return solid(p, board.ship_radius, false) && !solid(from, board.ship_radius, false);
    };
    if (!stands(from + step))
      board.ship = from + step;
    else if (!stands(from + Vec{step.x, 0}))
      board.ship.x += step.x;
    else if (!stands(from + Vec{0, step.z}))
      board.ship.z += step.z;
  }
  void pass(float seconds) {
    for (auto &gun : guns)
      if ((gun.next -= seconds) <= 0)
        for (const auto &e : board.enemies)
          if (e.handle == gun.owner) {
            gun.next = gun.every;
            board.bullets.push_back({e.at, unit(board.ship - e.at) * gun.speed, 0.3f, true});
          }
    for (auto &b : board.bullets)
      b.at = b.at + b.velocity * seconds;
    std::erase_if(board.bullets, [&](const Bullet &b) {
      const Vec way = unit(b.velocity);
      const float behind = std::clamp(dot(b.at - board.ship, way), 0.f, bullet_tail);
      const bool hurts =
          length(b.at - way * behind - board.ship) < b.radius + board.hurt_radius;
      if (hurts)
        hit();
      return hurts || solid(b.at, 0);
    });
    std::erase_if(shots, [&](Shot &s) {
      for (int step = 0; step < 10; ++step) { // so that it does not jump over a corner
        s.at = s.at + s.velocity * (seconds / 10);
        std::erase_if(board.bullets, [&](const Bullet &b) {
          return !b.black && length(b.at - s.at) < b.radius + shot_radius;
        });
        for (auto &e : board.enemies)
          if (length(e.at - s.at) < e.radius + 0.1f) {
            e.life -= e.open ? 2 : 0;
            return true;
          }
        if (solid(s.at, 0))
          return true;
      }
      return --s.frames < 0;
    });
    for (auto &e : board.enemies) {
      e.at = e.at + e.velocity * seconds;
      if (length(e.at - board.ship) < e.radius + board.hurt_radius)
        hit();
    }
    std::erase_if(board.enemies, [](const Enemy &e) { return e.life <= 0; });
    if (burnt())
      hit();
  }
  int made_{};
};

static Order attack(Kind kind, Tactic tactic = Tactic::close) { return {true, kind, {}, tactic}; }
static Order move(float x, float z) { return {false, Kind::other, {x, z}}; }

static void a_lone_core_is_never_lost() {
  for (const bool far : {false, true})
    for (int i = 0; i < 12; ++i) {
      Game g;
      const uint32_t core = g.enemy(Kind::core, {std::sin(i * 0.5f) * 5, std::cos(i * 0.5f) * 5});
      g.board.ship = {0, 0};
      g.guns = {{core, 0.5f, 4.8f, 0.5f}};
      g.pilot.give({attack(Kind::core, far ? Tactic::far : Tactic::close)});
      assert(g.destroys(core, 3) && g.hits == 0);
    }
}

static void the_first_entry_on_the_board_counts() {
  Game g;
  const uint32_t core = g.enemy(Kind::core, {5, 4}, 1000);
  assert(!g.pilot.entry() && !g.pilot.no_damage_for());
  g.pilot.give({attack(Kind::infantry), attack(Kind::core)});
  assert(g.frame().aim == core && g.pilot.entry() == 1);
  // Infantry that comes later goes first, the nearest of them before the others.
  g.enemy(Kind::infantry, {-7, 6});
  const uint32_t near = g.enemy(Kind::infantry, {-5, -4});
  assert(g.frame().aim == near && g.pilot.entry() == 0);
  assert(g.destroys(near, 5));
  for (int i = 0; i < 600; ++i)
    g.frame();
  assert(g.pilot.entry() == 1);
  // A new list with nothing of it on the board: the ship holds its fire.
  g.pilot.give({attack(Kind::turret)});
  Control c = g.frame();
  assert(!c.fire);
  for (int i = 0; i < 10; ++i)
    c = g.frame();
  assert(!g.pilot.entry() && !c.fire && c.aim == 0);
}

static void at_a_shielded_target_it_waits() {
  Game g;
  const uint32_t core = g.enemy(Kind::core, {0, 4});
  g.board.enemies.front().open = false;
  g.pilot.give({attack(Kind::core)});
  assert(!g.destroys(core, 8));
  assert(g.pilot.entry() == 0 && !g.frame().fire);
  // It waits for the guard that she has not named, and says that nothing takes damage.
  g.enemy(Kind::infantry, {7, -6}, 1000);
  for (int i = 0; i < 180; ++i)
    g.frame();
  assert(*g.pilot.no_damage_for() > 3);
  assert(length(g.board.ship - Vec{0, 4}) < 5);
  g.board.enemies.front().open = true;
  assert(g.destroys(core, 3));
}

// Else careless orders win as often as good ones.
static void shots_without_damage_are_counted_until_the_next_order() {
  Game g;
  g.enemy(Kind::armoured, {0, 4});
  g.pilot.give({attack(Kind::armoured)});
  g.moves = [](Game &game, float) { game.board.enemies.front().life = 4; };
  for (int i = 0; i < 300; ++i)
    g.frame();
  assert(*g.pilot.no_damage_for() > 3);
  g.pilot.give({attack(Kind::armoured, Tactic::flank)});
  g.frame();
  assert(*g.pilot.no_damage_for() < 0.1);
}

static void what_she_did_not_order_is_left_alone() {
  const std::vector<std::vector<Order>> each{{attack(Kind::core)}, {move(0, 0.6f)}, {}};
  for (const auto &orders : each)
    for (const bool behind : {false, true}) { // one stands behind the core
      const bool attacks = !orders.empty() && orders.front().attack;
      Game g;
      g.board.ship = {0, -2};
      const uint32_t core = g.enemy(Kind::core, {0, 3.5f}, 1);
      g.board.enemies.front().open = !attacks;
      const uint32_t guard = g.enemy(Kind::infantry, {2.5f, 1}, 1);
      const uint32_t other = g.enemy(Kind::infantry, behind ? Vec{0, 5} : Vec{-7, -6.5f}, 1);
      g.pilot.give(orders);
      for (int i = 0; i < 90; ++i)
        g.frame();
      assert(g.there(core) && g.there(guard) == attacks);
      assert(g.there(other) || (!attacks && behind)); // near and clear of the core once it is past
    }
}

static void it_shoots_down_missiles_while_it_waits() {
  for (const bool ordered : {true, false}) {
    Game g;
    const uint32_t core = g.enemy(Kind::core, {0, 4}, 1000);
    g.board.enemies.front().open = false;
    if (ordered)
      g.pilot.give({attack(Kind::core)});
    for (int i = 0; i < 60; ++i)
      assert(!g.frame().fire);
    const uint32_t missile = g.enemy(Kind::missile, g.board.ship + Vec{5, 1}, 1);
    g.moves = [=](Game &w, float) {
      for (auto &e : w.board.enemies)
        if (e.handle == missile)
          e.velocity = unit(w.board.ship - e.at) * 4;
    };
    assert(g.destroys(missile, 6) && g.hits == 0);
    assert(!g.frame().fire && g.there(core));
  }
}

static void a_move_is_made_once() {
  Game g;
  const uint32_t core = g.enemy(Kind::core, {0, 5}, 1000);
  g.pilot.give({move(-0.6f, 0.6f), attack(Kind::core)});
  g.frame();
  assert(g.pilot.entry() == 0);
  while (g.pilot.entry() == 0)
    g.frame();
  assert(length(g.board.ship - Vec{-4.8f, 4.2f}) < 0.4f && g.board.now < 3);
  for (int i = 0; i < 300; ++i)
    g.frame();
  assert(g.pilot.entry() == 1 && g.there(core));
  // A place that cannot be reached is given up after 3 s, also when an order for
  // afterwards comes on the way.
  for (float x = -8; x <= 8; x += 1)
    g.wall({x, 0});
  g.board.ship = {0, -4};
  g.pilot.give({move(0, 0.6f)});
  const double start = g.board.now;
  while (g.board.now - start < 2)
    g.frame();
  g.pilot.give({move(0, 0.6f), attack(Kind::core)});
  do
    g.frame();
  while (g.pilot.entry() == 0);
  assert(g.board.now - start > 2.9 && g.board.now - start < 3.1);
  // In a large arena the ship has the time to get there.
  Game large;
  large.low = {-30, -30}, large.high = {30, 30};
  large.board.ship = {-18, -18};
  large.pilot.give({move(0.6f, 0.6f)});
  do
    large.frame();
  while (large.pilot.entry() == 0);
  assert(length(large.board.ship - Vec{18, 18}) < 0.4f);
}

static void a_core_nearby_does_not_hold_the_ship() {
  { // a move past the core that it has just attacked
    Game g;
    g.enemy(Kind::core, {0, -2.5f}, 100000);
    g.pilot.give({move(0, 0.5f)});
    while (g.pilot.entry() || g.board.now < 0.1)
      g.frame();
    assert(length(g.board.ship - Vec{0, 3.5f}) < 0.5f);
  }
  { // the only way to the target leads past another
    Game g;
    g.wall({-5, 0}, {4, 0.5f}), g.wall({5, 0}, {4, 0.5f});
    g.low = {-9, -9}, g.high = {9, 9};
    const uint32_t turret = g.enemy(Kind::turret, {-6, 5}, 8);
    g.enemy(Kind::core, {1.5f, 3});
    g.board.enemies.back().open = false;
    g.pilot.give({attack(Kind::turret)});
    assert(g.destroys(turret, 20));
  }
}

static void without_an_order_it_waits_in_motion_round_what_is_near() {
  for (const bool near : {true, false}) {
    Game g;
    g.board.ship = {0, 0};
    g.enemy(Kind::core, {0, near ? 5.f : 11.f}, 1000);
    float way = 0;
    for (int i = 0; i < 300; ++i) {
      const Vec before = g.board.ship;
      assert(!g.frame().fire);
      way += length(g.board.ship - before);
      const float distance = length(g.board.enemies.front().at - g.board.ship);
      assert(distance > 4 && distance < 11.1f);
    }
    assert(near ? way > 10 : way < 0.1f); // it does not go anywhere by itself
  }
}

static void far_keeps_away_from_the_others_too() {
  float least[2]{100, 100};
  for (const bool far : {false, true}) {
    Game g;
    g.enemy(Kind::core, {0, 5}, 100000);
    const uint32_t other = g.enemy(Kind::infantry, {5, -4}, 100000);
    g.pilot.give({attack(Kind::core, far ? Tactic::far : Tactic::close)});
    g.moves = [&](Game &game, float) { // it follows the ship
      Enemy &e = game.board.enemies.back();
      assert(e.handle == other);
      e.velocity = unit(game.board.ship - e.at) * 1.2f;
      least[far] = std::min(least[far], length(game.board.ship - e.at));
    };
    for (int i = 0; i < 900; ++i)
      g.frame();
  }
  assert(least[true] > 2.5f && least[false] < least[true]);
}

static void flank_stays_behind_and_close_in_front() {
  for (const Tactic tactic : {Tactic::flank, Tactic::close}) {
    Game g;
    g.enemy(Kind::armoured, {1, 1}, 100000);
    g.pilot.give({attack(Kind::armoured, tactic)});
    int in_front = 0; // of the frames after it got there
    g.board.enemies.front().yaw = std::numbers::pi_v<float>;
    g.moves = [&](Game &game, float seconds) { // it turns with the ship
      Enemy &e = game.board.enemies.front();
      const Vec to = game.board.ship - e.at;
      const float off = std::remainder(std::atan2(to.x, to.z) - e.yaw, 6.2831853f);
      e.yaw += std::clamp(off, -0.52f * seconds, 0.52f * seconds);
      in_front += game.board.now > 2 && std::abs(off) < 1.5f;
    };
    for (int i = 0; i < 600; ++i)
      g.frame();
    assert(tactic == Tactic::flank ? in_front < 50 : in_front > 430);
  }
}

static void a_block_that_shuts_the_way_round_is_shot() {
  Game g;
  g.low = {-20, -20}, g.high = {20, 20};
  g.enemy(Kind::armoured, {0, 6}, 100000);
  g.board.enemies.front().yaw = std::numbers::pi_v<float>;
  g.wall({-12, 6}, {8, 1}), g.wall({12, 6}, {8, 1}); // it stands in the only gap to its back
  for (const float x : {-3.5f, -2.5f, -1.5f, 1.5f, 2.5f, 3.5f})
    g.enemy(Kind::block, {x, 6});
  g.pilot.give({attack(Kind::armoured, Tactic::flank)});
  while (g.board.ship.z < 7 && g.board.now < 15)
    g.frame();
  assert(g.board.now < 15);
}

static void a_guard_in_the_gap_is_not_flown_at() {
  for (const Tactic tactic : {Tactic::far, Tactic::close, Tactic::flank}) {
    Game g;
    g.low = {-12, -10}, g.high = {12, 14};
    g.wall({-8, 0}, {4, 0.5f}), g.wall({8, 0}, {4, 0.5f});
    for (const float x : {-3.5f, -2.5f, -1.5f, 1.5f, 2.5f, 3.5f})
      g.enemy(Kind::block, {x, 0});
    g.enemy(Kind::armoured, {0, 0}, 100000);
    g.board.enemies.back().yaw = std::numbers::pi_v<float>;
    const uint32_t core = g.enemy(Kind::core, {0, 7.5f}, 20);
    g.pilot.give({attack(Kind::core, tactic)});
    assert(g.destroys(core, 8));
  }
}

static void close_dodges_on_the_way_there() {
  Game g;
  g.low = {-30, -30}, g.high = {30, 30}, g.board.ship = {0, -28};
  const uint32_t turret = g.enemy(Kind::turret, {0, 28}, 100000);
  g.guns.push_back({turret, 8, 0.5f, 0.5f});
  g.pilot.give({attack(Kind::turret, Tactic::close)});
  while (length(g.board.enemies.front().at - g.board.ship) > 9 && g.board.now < 60)
    g.frame();
  assert(g.board.now < 20 && g.hits == 0);
}

static void a_core_that_flies_in_a_tight_circle_is_hit() {
  Game g;
  const uint32_t core = g.enemy(Kind::core, {0, 5}, 20);
  g.pilot.give({attack(Kind::core)});
  g.moves = [](Game &game, float) { // round 0, 3 in 2 s
    if (game.board.enemies.empty())
      return;
    const float angle = static_cast<float>(game.board.now) * 3.14f;
    game.board.enemies.front().velocity = Vec{std::cos(angle), -std::sin(angle)} * 6.28f;
  };
  assert(g.destroys(core, 6));
}

static void walls_are_flown_round() {
  // A maze of two long walls with a gap at either end.
  Game maze;
  for (float x = -7.5f; x < 6; x += 1)
    maze.wall({x, -1}), maze.wall({-x, 2});
  const uint32_t behind = maze.enemy(Kind::core, {-6, 5});
  maze.board.ship = {-6, -5};
  maze.pilot.give({attack(Kind::core)});
  assert(maze.destroys(behind, 12));

  // A gap of one metre between blocks, turned by 30 degrees.
  Game gap;
  for (int i = -9; i <= 9; ++i)
    if (i != 2)
      gap.wall(Vec{std::cos(0.52f), -std::sin(0.52f)} * static_cast<float>(i), {0.5f, 0.5f}, 0.52f);
  const uint32_t across = gap.enemy(Kind::core, {-5, 6});
  gap.pilot.give({attack(Kind::core)});
  assert(gap.destroys(across, 10));

  // A target in a corner between two blocks, and a ship that starts right at a wall.
  Game corner;
  corner.wall({6, 6.5f}), corner.wall({6, 5.5f}), corner.wall({0, -3.2f});
  const uint32_t hidden = corner.enemy(Kind::core, {7.3f, 6.3f});
  corner.pilot.give({attack(Kind::core, Tactic::far)});
  assert(corner.destroys(hidden, 10));
}

// A wall from side to side, whose only gap is shut by blocks that the ship can shoot away.
// A block that is next to shoot lies behind the corner of a solid one, as it did on two boards of
// the game: the ship pushed against the solid one until the time was up.
static void it_goes_round_a_corner_to_shoot_a_block() {
  Game g;
  g.low = {-2.5f, 4}, g.high = {2.5f, 12};
  for (const Vec at : {Vec{-2, 4}, Vec{1, 5}, Vec{-1, 6}, Vec{-2, 7}, Vec{2, 7}})
    g.wall(at);
  for (const Vec at : {Vec{0, 4}, Vec{1, 4}, Vec{2, 4}, Vec{-2, 5}, Vec{2, 5}, Vec{-2, 6}, Vec{1, 6},
                       Vec{2, 6}, Vec{-1, 7}, Vec{0, 7}, Vec{1, 7}})
    g.enemy(Kind::block, at, 8);
  g.board.ship = {0.2f, 5.108f};
  const uint32_t core = g.enemy(Kind::core, {0, 10});
  g.pilot.give({attack(Kind::core)});
  assert(g.destroys(core, 12));
}
// In the game the ship slid along a slanted wall into the corner next to a turret, 3.6 m from it.
static void far_does_not_slide_along_a_wall_up_to_a_turret() {
  const Vec at{6.3f, 0};
  Game g;
  g.low = {-9, -9}, g.high = {9, 9};
  g.wall({6.6f, 6.8f}, {0.5f, 3.6f}, 2.356f), g.wall({9.3f, 2.8f}, {0.5f, 1.1f});
  for (const Vec block : {Vec{3.6f, 3}, Vec{2.8f, 3.8f}, Vec{1.9f, 4.7f}})
    g.enemy(Kind::block, block, 9);
  const uint32_t turret = g.enemy(Kind::turret, at, 99);
  g.board.ship = {3.6f, 5.2f};
  g.pilot.give({attack(Kind::turret, Tactic::far)});
  for (int i = 0; i < 180; ++i) {
    g.frame();
    assert(i < 60 || length(g.board.ship - at) > 4.2f);
  }
  assert(g.there(turret));
}
static void it_digs_through_blocks_when_there_is_no_way_round() {
  Game g;
  for (float x = -7.5f; x < 8; x += 1)
    if (x != 3.5f)
      g.wall({x, 0}), g.wall({x, 1});
  g.enemy(Kind::block, {3.5f, 0}), g.enemy(Kind::block, {3.5f, 1});
  const uint32_t core = g.enemy(Kind::core, {-5.5f, 5});
  g.pilot.give({attack(Kind::core)});
  assert(g.destroys(core, 12));
}

static void it_passes_over_all_that_it_cannot_hit() {
  Game g;
  for (const float x : {-1.5f, 1.5f}) { // the two nearest, with walls all round
    g.enemy(Kind::block, {x, 0});
    g.wall({x, 0.8f}, {1.1f, 0.3f}), g.wall({x, -0.8f}, {1.1f, 0.3f});
    g.wall({x - 0.8f, 0}, {0.3f, 0.5f}), g.wall({x + 0.8f, 0}, {0.3f, 0.5f});
  }
  const uint32_t other = g.enemy(Kind::block, {0, 6});
  g.pilot.give({attack(Kind::block)});
  assert(g.destroys(other, 8));
}

static void it_goes_back_to_one_that_comes_in_sight() {
  Game g;
  g.high.z = 20;
  for (float x = -7.5f; x < 8; x += 1)
    g.wall({x, 4});
  const uint32_t near = g.enemy(Kind::infantry, {0, 2});
  g.wall({0, 0.8f}, {1.5f, 0.3f});
  g.wall({-1.2f, 2}, {0.3f, 1.5f}), g.wall({1.2f, 2}, {0.3f, 1.5f});
  g.enemy(Kind::infantry, {0, 15}); // behind the long wall for good
  g.pilot.give({attack(Kind::infantry)});
  while (g.board.now < 2.5)
    g.frame();
  g.board.walls.resize(g.board.walls.size() - 3); // the walls round the near one go
  assert(g.destroys(near, 1.5));
}

static void a_guard_behind_the_gap_does_not_hold_it_up() {
  Game g;
  for (float x = -7.5f; x < 8; x += 1)
    if (x != 3.5f)
      g.wall({x, 0});
  for (float x = -7.5f; x < 8; x += 1) // a second row, further on
    g.enemy(Kind::block, {x, 6});
  g.high.z = 12;
  const uint32_t guard = g.enemy(Kind::infantry, {3.5f, 2.6f}, 100000);
  const uint32_t core = g.enemy(Kind::core, {3.5f, 9});
  g.moves = [&](Game &game, float) { // it stays in front of the ship
    for (auto &e : game.board.enemies)
      if (e.handle == guard)
        e.at.x = game.board.ship.x;
  };
  g.pilot.give({attack(Kind::core)});
  assert(g.destroys(core, 12));
}

// It swaps between two cores that it cannot hit, both more than 9 m away, and still grows bolder
// at the guard in front of it.
static void a_guard_does_not_hold_it_up_on_the_way_to_far_cores() {
  Game g;
  g.high.z = 24;
  for (float x = -7.5f; x < 8; x += 1) {
    if (x != 3.5f)
      g.wall({x, 0});
    g.enemy(Kind::block, {x, 6}), g.enemy(Kind::block, {x, 9});
  }
  g.enemy(Kind::armoured, {3.5f, 2.2f});
  const uint32_t core = g.enemy(Kind::core, {3.5f, 14});
  g.enemy(Kind::core, {-3.5f, 16});
  g.moves = [](Game &game, float) { // no shot from the front hurts the guard
    for (auto &e : game.board.enemies)
      if (e.kind == Kind::armoured)
        e.life = 4;
  };
  g.pilot.give({attack(Kind::core)});
  assert(g.destroys(core, 12));
}

// It stood before every row of guards on its way through blocks, though the gaps are wide enough.
static void rows_of_guards_do_not_hold_it_up_while_it_digs() {
  Game g;
  g.high.z = 30;
  for (float x = -7.5f; x < 8; x += 1)
    for (const float z : {1.f, 2.f, 7.f, 8.f, 13.f, 14.f})
      g.enemy(Kind::block, {x, z});
  for (const float z : {4.5f, 10.5f, 16.5f})
    for (const float x : {-7.5f, -4.5f, -1.5f, 1.5f, 4.5f, 7.5f})
      g.enemy(Kind::infantry, {x, z}, 100000);
  const uint32_t core = g.enemy(Kind::core, {0, 24});
  g.pilot.give({attack(Kind::core)});
  assert(g.destroys(core, 8));
}

// The way to the last blocks led close past a shielded core, and the ship stood before it until
// the time was up.
static void it_gets_past_a_shielded_core_to_the_last_blocks() {
  Game g;
  g.low = {-4.25f, -5.25f}, g.high = {4.25f, 5.25f};
  g.board.ship = {-1, 0.8f};
  for (const float x : {-2.f, 2.f})
    g.wall({x, 0}), g.wall({x, 4});
  g.enemy(Kind::core, {0, 2});
  g.board.enemies.front().open = false;
  const uint32_t block = g.enemy(Kind::block, {0, 4}), other = g.enemy(Kind::block, {-1, 4});
  g.moves = [](Game &game, float) {
    if (game.board.now < 1) // until it has noticed the core
      game.board.ship = {-1, 0.8f};
    if (game.board.ship.z < 2) // the shield stops shots past the core, too
      for (auto &e : game.board.enemies)
        e.life = 4;
  };
  g.pilot.give({attack(Kind::block)});
  assert(g.destroys(block, 15) && g.destroys(other, 5));
}

static void deadly_walls_are_not_touched() {
  for (const float seconds : {1 / 60.f, 0.04f, 0.1f}) {
    Game g;
    for (float x = -7.5f; x < 8; x += 1)
      if (x != 2.5f && x != 3.5f)
        g.wall({x, 0}, {0.5f, 0.5f}, 0, true);
    g.wall({0, -5.2f}, {2, 0.5f}, 0.2f, true); // a tilted one close to the start
    const uint32_t core = g.enemy(Kind::core, {-4, 4});
    g.pilot.give({attack(Kind::core)});
    assert(g.destroys(core, 10, seconds) && g.hits == 0);
  }
}

static void a_bullet_is_dodged_without_orders() {
  for (const float frames : {60.f, 30.f}) {
    Game g;
    g.guns = {{g.enemy(Kind::turret, {0, 4}, 100000), 0.4f, 4.8f, 0.5f}};
    for (int i = 0; i < 20 * frames; ++i)
      g.frame(1 / frames);
    assert(g.hits == 0);
  }
}

// The first volleys on Hard. In the game they cost a life before Neuro's first order.
static void the_first_fans_of_eve_are_dodged_without_orders() {
  Game g;
  g.low = {-13, -10}, g.high = {13, 10};
  g.board.ship = {0, 0};
  g.enemy(Kind::eve, {-0.4f, 5.2f}, 1000);
  int fans = 0;
  g.moves = [&](Game &game, float) {
    if (fans == 7 || game.board.now < 1.3 + fans * 0.133)
      return;
    const Vec eve = game.board.enemies.front().at, to = game.board.ship - eve;
    const int first = fans++ % 2 ? -1 : -4; // ten degrees apart, more to one side and then the other
    for (int i = first; i < first + 6; ++i) {
      const float yaw = std::atan2(to.x, to.z) + i * 0.1745f;
      const Vec way{std::sin(yaw), std::cos(yaw)};
      game.board.bullets.push_back({eve + way, way * 6, 0.3f, true});
    }
  };
  for (int i = 0; i < 240; ++i)
    g.frame();
  assert(fans == 7 && g.hits == 0);
}

// Rows without a gap come down from a shielded core. In the game such bullets drove the ship to the
// edge of the room, and it did not shoot.
static void it_breaks_through_orange_bullets_only() {
  for (const bool black : {false, true}) {
    Game g;
    g.high.z = 16;
    const uint32_t core = g.enemy(Kind::core, {0, 5}, 1);
    g.board.enemies.front().open = false;
    g.pilot.give({attack(Kind::core, Tactic::far)});
    float next = 0;
    g.moves = [&](Game &game, float seconds) {
      if ((next -= seconds) > 0)
        return;
      next = 1.5f;
      for (float x = -7.8f; x < 8; x += 0.8f)
        game.board.bullets.push_back({{x, 15.9f}, {0, -4.8f}, 0.3f, black});
    };
    bool fired = false;
    for (int i = 0; i < 900; ++i)
      fired |= g.frame().fire;
    assert(fired != black && (g.hits == 0) != black);
    // An open core stays whole without an order.
    g.board.enemies.front().open = true;
    g.pilot.give({}), g.shots.clear();
    for (int i = 0; i < 300; ++i)
      g.frame();
    assert(g.there(core));
  }
}

// On the way to a shielded core the ship stood in front of a mine at a wall for 20 s.
static void it_goes_round_what_stands_in_the_way_to_a_shielded_core() {
  Game g;
  g.low = {-20, -4.2f}, g.high = {40, 4.2f}, g.edge_known = false;
  g.board.ship = {-2.5f, 3.3f};
  for (const Vec at : {Vec{1.8f, -3.6f}, Vec{1.8f, 3.4f}, Vec{9.6f, -3.6f}, Vec{9.6f, 3.4f}})
    g.enemy(Kind::mine, at);
  g.enemy(Kind::core, {24, -0.1f});
  g.board.enemies.back().open = false;
  g.pilot.give({attack(Kind::core)});
  for (int i = 0; i < 300; ++i)
    g.frame();
  assert(g.board.ship.x > 10);
  assert(*g.pilot.no_damage_for() > 1); // it is there, and its order does nothing
}
// In the game the ship stood before the first blocks for a minute, and in a field full of blocks a
// move was over at once.
static void a_move_digs_through_blocks() {
  for (const float last : {1.f, 7.f}) {
    Game g;
    for (float x = -7.5f; x < 8; x += 1)
      for (float z = 0; z <= last; z += 1)
        g.enemy(Kind::block, {x, z}, 8);
    g.pilot.give({move(0, 0.6f)});
    const float from = g.board.ship.z;
    for (int i = 0; i < 480 && (i == 0 || g.pilot.entry()); ++i)
      g.frame();
    assert(g.board.ship.z > (last == 1 ? 3 : from + 3));
  }
}
// The place can lie in a wall that stays. The ship once waited before the first blocks then.
static void a_move_digs_as_near_as_it_can() {
  Game g;
  for (float x = -7.5f; x < 8; x += 1)
    g.enemy(Kind::block, {x, 0}, 8);
  g.wall({0, 4}, {8, 1.5f});
  g.pilot.give({move(0, 0.6f)});
  for (int i = 0; i < 480 && (i == 0 || g.pilot.entry()); ++i)
    g.frame();
  assert(g.board.ship.z > 1);
}

// It shoots at bullets from all sides. While it turns from one to the next it can point at the core.
static void without_an_order_no_stray_shot_hits_the_core() {
  std::mt19937 random{7};
  std::uniform_real_distribution<float> part{0, 1};
  for (int start = 0; start < 30; ++start) {
    Game g;
    g.high.z = 16;
    const uint32_t core = g.enemy(Kind::core, {0, 5}, 1);
    float next = 0;
    g.moves = [&](Game &game, float seconds) {
      if ((next -= seconds) > 0)
        return;
      next = 0.1f + 0.3f * part(random);
      const float yaw = 6.2831853f * part(random), far = 3 + 4 * part(random);
      const Vec way{std::sin(yaw), std::cos(yaw)};
      game.board.bullets.push_back({game.board.ship + way * far, way * -6, 0.3f, false});
    };
    for (int i = 0; i < 1200; ++i)
      g.frame();
    assert(g.there(core));
  }
}

static void a_line_of_bullets_is_crossed_unhurt() {
  for (int start = 0; start < 40; ++start) {
    Game g;
    float next = start * 0.015f;
    g.moves = [&](Game &game, float seconds) {
      if ((next -= seconds) <= 0)
        next = 0.6f, game.board.bullets.push_back({{-7.9f, 0}, {6, 0}, 0.3f, true});
    };
    for (int i = 0; i < 100; ++i) // the line fills up
      g.frame();
    g.pilot.give({move(0, 0.6f), move(0, -0.6f), move(0, 0.6f)});
    for (int i = 0; i < 600; ++i)
      g.frame();
    assert(!g.pilot.entry() && g.board.ship.z > 2 && g.hits == 0);
  }
}

static void an_arena_of_unknown_size_does_not_trap_it() {
  for (const bool far : {false, true}) {
    Game g;
    g.edge_known = false;
    g.low = {-4, -5}, g.high = {4, 5};
    g.wall({0, 1}, {3, 0.5f});
    const uint32_t core = g.enemy(Kind::core, {0, 4});
    g.guns = {{core, 0.4f, 4.8f, 0.5f}};
    g.pilot.give({attack(Kind::core, far ? Tactic::far : Tactic::close)});
    assert(g.destroys(core, 12) && g.hits < 3);
  }
}

static void slow_and_uneven_frames_are_fine() {
  std::mt19937 random{7};
  std::uniform_real_distribution<float> seconds{0.016f, 0.034f}; // longest in the game
  Game g;
  for (const float x : {-3.f, 0.f, 3.f})
    g.wall({x, 0});
  uint32_t last = 0;
  for (int i = 0; i < 6; ++i) {
    last = g.enemy(Kind::infantry, {i * 2.f - 5, 4}, 1);
    g.board.enemies.back().velocity = {i % 2 ? 0.8f : -0.8f, 0};
  }
  g.enemy(Kind::core, {0, 6});
  g.pilot.give({attack(Kind::infantry), attack(Kind::core, Tactic::far)});
  for (int i = 0; i < 800 && !g.board.enemies.empty(); ++i) {
    g.frame(seconds(random));
    if (i == 20) // one is gone without a shot
      std::erase_if(g.board.enemies, [&](const Enemy &e) { return e.handle == last; });
  }
  assert(g.board.enemies.empty());
}

int main() {
  a_lone_core_is_never_lost();
  the_first_entry_on_the_board_counts();
  at_a_shielded_target_it_waits();
  shots_without_damage_are_counted_until_the_next_order();
  what_she_did_not_order_is_left_alone();
  it_shoots_down_missiles_while_it_waits();
  a_move_is_made_once();
  a_core_nearby_does_not_hold_the_ship();
  without_an_order_it_waits_in_motion_round_what_is_near();
  far_keeps_away_from_the_others_too();
  flank_stays_behind_and_close_in_front();
  a_block_that_shuts_the_way_round_is_shot();
  a_guard_in_the_gap_is_not_flown_at();
  close_dodges_on_the_way_there();
  a_core_that_flies_in_a_tight_circle_is_hit();
  walls_are_flown_round();
  it_digs_through_blocks_when_there_is_no_way_round();
  a_guard_behind_the_gap_does_not_hold_it_up();
  a_guard_does_not_hold_it_up_on_the_way_to_far_cores();
  it_passes_over_all_that_it_cannot_hit();
  it_goes_back_to_one_that_comes_in_sight();
  it_goes_round_what_stands_in_the_way_to_a_shielded_core();
  a_move_digs_through_blocks();
  a_move_digs_as_near_as_it_can();
  it_goes_round_a_corner_to_shoot_a_block();
  far_does_not_slide_along_a_wall_up_to_a_turret();
  rows_of_guards_do_not_hold_it_up_while_it_digs();
  it_gets_past_a_shielded_core_to_the_last_blocks();
  deadly_walls_are_not_touched();
  a_bullet_is_dodged_without_orders();
  the_first_fans_of_eve_are_dodged_without_orders();
  it_breaks_through_orange_bullets_only();
  without_an_order_no_stray_shot_hits_the_core();
  a_line_of_bullets_is_crossed_unhurt();
  an_arena_of_unknown_size_does_not_trap_it();
  slow_and_uneven_frames_are_fine();
}
