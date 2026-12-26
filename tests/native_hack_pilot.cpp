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
    fly(c.stick, seconds);
    if (c.fire && board.now >= next_shot) {
      const Vec way{std::sin(c.yaw.value()), std::cos(c.yaw.value())};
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
  void fly(Vec stick, float seconds) {
    const Vec from = board.ship, step = stick * (ship_speed * seconds);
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
      s.at = s.at + s.velocity * seconds;
      for (auto &e : board.enemies)
        if (length(e.at - s.at) < e.radius + 0.1f) {
          e.life -= e.open ? 2 : 0;
          return true;
        }
      return solid(s.at, 0) || --s.frames < 0;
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

static Order attack(Kind kind, bool far = false) { return {true, kind, {}, far}; }
static Order move(float x, float z) { return {false, Kind::other, {x, z}, false}; }

static void a_lone_core_is_never_lost() {
  for (const bool far : {false, true})
    for (int i = 0; i < 12; ++i) {
      Game g;
      const uint32_t core = g.enemy(Kind::core, {std::sin(i * 0.5f) * 5, std::cos(i * 0.5f) * 5});
      g.board.ship = {0, 0};
      g.guns = {{core, 0.5f, 4.8f, 0.5f}};
      g.pilot.give({attack(Kind::core, far)});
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
  // Nothing here can be damaged. With a guard that she has not named, something can.
  assert(*g.pilot.no_damage_for() == 0);
  g.enemy(Kind::infantry, {7, -6}, 1000);
  for (int i = 0; i < 180; ++i)
    g.frame();
  assert(*g.pilot.no_damage_for() > 2.9);
  assert(length(g.board.ship - Vec{0, 4}) < 5);
  g.board.enemies.front().open = true;
  assert(g.destroys(core, 3));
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

static void the_core_does_not_shut_it_in_a_corner() {
  for (const float side : {-1.f, 1.f})
    for (int i = 0; i < 6; ++i) {
      Game g;
      g.board.ship = {side * 7, -6};
      const uint32_t core = g.enemy(Kind::core, {side * 4.5f, -4.5f + i * 0.4f}, 1000);
      g.enemy(Kind::infantry, {side * (1 + i * 0.5f), -1}, 1000);
      g.board.enemies.front().open = false;
      g.moves = [=](Game &w, float) {
        for (auto &e : w.board.enemies)
          e.velocity = unit(w.board.ship - e.at) * (e.handle == core ? 1.2f : 0.5f);
      };
      g.pilot.give({attack(Kind::infantry, true), attack(Kind::core)});
      for (int k = 0; k < 1200; ++k)
        g.frame();
      assert(g.hits == 0);
    }
}

// The stick moves as fast as a thumb moves it, whatever happens on the board.
static void the_stick_does_not_jump() {
  Game g;
  std::vector<uint32_t> guards;
  for (int i = 0; i < 6; ++i) {
    guards.push_back(g.enemy(Kind::infantry, {i * 2 - 5.f, 4.f - i % 2}, 1000));
    g.guns.push_back({guards.back(), 0.8f, 4.8f, 0.5f + i * 0.1f});
  }
  g.low = {-30, -30}, g.high = {30, 30}; // no wall that stops it
  g.pilot.give({attack(Kind::infantry)});
  Vec before;
  float turned = 0;
  for (int i = 0; i < 1800; ++i) {
    const Vec stick = g.frame().stick;
    assert(length(stick - before) < 1 / 60.f / throw_time + 0.01f);
    turned += length(stick - before);
    before = stick;
  }
  assert(turned / 30 < 5); // full throws in a second
}

static void of_armoured_ones_the_open_side_goes_first() {
  Game g;
  const uint32_t faces = g.enemy(Kind::armoured, {1, 0}), aside = g.enemy(Kind::armoured, {-3, 0});
  g.board.enemies[0].yaw = 3.1f; // looks down the screen at the ship
  g.pilot.give({attack(Kind::armoured)});
  assert(g.frame().aim == aside && g.there(faces));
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
  // A place that cannot be reached is given up after 3 s.
  for (float x = -8; x <= 8; x += 1)
    g.wall({x, 0});
  g.board.ship = {0, -4};
  g.pilot.give({move(0, 0.6f), attack(Kind::core)});
  const double start = g.board.now;
  do
    g.frame();
  while (g.pilot.entry() == 0);
  assert(g.board.now - start > 2.9 && g.board.now - start < 3.1);
}

static void a_move_shoots_at_the_nearest_in_sight() {
  Game g;
  g.board.ship = {-6, -5};
  const uint32_t shielded = g.enemy(Kind::core, {-6, -2}, 1000);
  g.board.enemies.front().open = false;
  const uint32_t hidden = g.enemy(Kind::infantry, {-3, -6}, 1000);
  g.wall({-4.5f, -5.8f}, {0.3f, 0.8f});
  const uint32_t turret = g.enemy(Kind::turret, {0, 0}, 1000);
  g.enemy(Kind::infantry, {5, 6}, 1000);
  g.pilot.give({move(-0.8f, 0.8f)});
  const Control first = g.frame();
  assert(first.fire && first.aim == turret && first.aim != shielded && first.aim != hidden);
  while (g.pilot.entry() == 0)
    g.frame();
  assert(length(g.board.ship - Vec{-6.4f, 5.6f}) < 0.4f && g.board.now < 3);
  assert(g.board.enemies[2].life < 1000);
  assert(!g.frame().fire); // the move is done, and no order is left
  // Without anyone in sight it shoots ahead.
  Game alone;
  alone.pilot.give({move(0, 0.6f)});
  const Control ahead = alone.frame();
  assert(ahead.fire && !ahead.aim && std::abs(*ahead.yaw) < 0.1f);
}

static void without_an_open_target_it_defends_itself() {
  for (const bool ordered : {true, false}) { // the shielded core, or nothing
    Game g;
    g.board.ship = {0, 0};
    g.enemy(Kind::core, {0, 3.5f}, 1000);
    g.board.enemies.front().open = false;
    g.enemy(Kind::block, {0, -2}, 1000);
    const uint32_t open_core = g.enemy(Kind::core, {2, 0}, 1000);
    if (ordered)
      g.board.enemies.back().open = false;
    g.enemy(Kind::turret, {7.5f, -6.5f}, 1000);
    if (ordered)
      g.pilot.give({attack(Kind::core)});
    assert(!g.frame().fire); // a core, a block and one far away
    const uint32_t near = g.enemy(Kind::infantry, {-3, -1}, 1000);
    const Control c = g.frame();
    assert(c.fire && c.aim == near && c.aim != open_core);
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

static void another_order_starts_afresh() {
  Game g;
  g.board.ship = {0, -5};
  const uint32_t near = g.enemy(Kind::turret, {0, -1}, 100000);
  g.enemy(Kind::turret, {5, 5}, 100000);
  g.enemy(Kind::infantry, {0, 6}, 100000);
  g.moves = [](Game &game, float) {
    for (auto &e : game.board.enemies)
      e.life = 100000;
    game.board.ship = {0, -5};
  };
  g.pilot.give({attack(Kind::infantry, true)});
  for (int i = 0; i < 400; ++i)
    g.frame();
  g.pilot.give({attack(Kind::turret)});
  assert(g.frame().aim == near);
}

static void only_close_comes_nearer_when_nothing_lands() {
  for (const bool far : {false, true}) {
    Game g;
    g.board.ship = {0, -6};
    g.enemy(Kind::core, {0, 0}, 100000);
    g.pilot.give({attack(Kind::core, far)});
    g.moves = [](Game &game, float) { game.board.enemies.front().life = 100000; };
    float least = 100;
    for (int i = 0; i < 1200; ++i)
      g.frame(), least = std::min(least, length(g.board.ship));
    assert(g.hits == 0);
    assert(far ? least > 5 : least < 2.5f);
  }
}

static void far_keeps_away_from_the_others_too() {
  float least[2]{100, 100};
  for (const bool far : {false, true}) {
    Game g;
    g.enemy(Kind::core, {0, 5}, 100000);
    const uint32_t other = g.enemy(Kind::infantry, {5, -4}, 100000);
    g.pilot.give({attack(Kind::core, far)});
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

static void one_behind_a_shield_waits() {
  Game g;
  g.enemy(Kind::core, {0, -2}, 1000);
  g.board.enemies[0].open = false;
  const uint32_t behind = g.enemy(Kind::infantry, {0, 0}), aside = g.enemy(Kind::infantry, {5, -1});
  g.pilot.give({attack(Kind::infantry)});
  assert(g.frame().aim == aside && g.there(behind));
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
  corner.pilot.give({attack(Kind::core, true)});
  assert(corner.destroys(hidden, 10));
}

static void one_out_of_reach_does_not_keep_it_from_the_others() {
  Game g;
  const uint32_t walled_in = g.enemy(Kind::turret, {0, 0}, 3);
  for (const Vec at : {Vec{0, 1.2f}, Vec{0, -1.2f}, Vec{1.2f, 0}, Vec{-1.2f, 0}})
    g.wall(at, {1.2f, 1.2f});
  const uint32_t open = g.enemy(Kind::turret, {-6, 6}, 3);
  g.pilot.give({attack(Kind::turret)});
  assert(g.destroys(open, 12) && g.there(walled_in));
}

static void missiles_that_go_off_are_no_damage() {
  Game g;
  const uint32_t walled_in = g.enemy(Kind::turret, {0, 0}, 3);
  for (const Vec at : {Vec{0, 1.2f}, Vec{0, -1.2f}, Vec{1.2f, 0}, Vec{-1.2f, 0}})
    g.wall(at, {1.2f, 1.2f});
  const uint32_t open = g.enemy(Kind::turret, {-6, 6}, 3);
  uint32_t missile = 0;
  float next = 1;
  g.moves = [&](Game &game, float seconds) {
    if ((next -= seconds) > 0)
      return;
    next = 1;
    std::erase_if(game.board.enemies, [&](const Enemy &e) { return e.handle == missile; });
    missile = game.enemy(Kind::missile, {7, 6}, 1);
  };
  g.pilot.give({attack(Kind::turret)});
  for (int i = 0; i < 300; ++i)
    g.frame();
  assert(*g.pilot.no_damage_for() > 4.9);
  assert(g.destroys(open, 7) && g.there(walled_in));
}

// A wide name of the credits of ending E. It loses life all the time, so it is never passed over.
static uint32_t name(Game &g, Vec at, float width) {
  const uint32_t handle = g.enemy(Kind::job, at, 100000);
  g.moves = [](Game &game, float) { --game.board.enemies.front().life; };
  g.board.enemies.back().radius = 0, g.board.enemies.back().half = {width / 2, 0.25f};
  return handle;
}

static void it_aims_at_the_near_part_of_a_wide_name() {
  Game g;
  g.board.ship = {5, 0};
  const uint32_t wide = name(g, {0, 5}, 12), narrow = name(g, {5, -4.5f}, 1);
  g.pilot.give({attack(Kind::job)});
  Control c;
  for (int i = 0; i < 60; ++i) {
    c = g.frame();
    g.board.ship = {5, 0};
  }
  assert(c.aim == narrow); // 4.25 m to its edge, 4.75 m to the other
  std::erase_if(g.board.enemies, [&](const Enemy &e) { return e.handle == narrow; });
  for (int i = 0; i < 60; ++i) {
    c = g.frame();
    g.board.ship = {5, 0};
  }
  assert(c.aim == wide && c.fire && std::abs(*c.yaw) < 0.05f); // straight up, not at its middle
}

static void it_fights_a_name_from_below() {
  for (const bool far : {false, true})
    for (const float x : {-4.f, 0.f, 5.f}) {
      Game g;
      g.board.ship = {x, 6}; // above it, where the next names come in
      name(g, {0, 2}, 8);
      g.pilot.give({attack(Kind::job, far)});
      for (int i = 0; i < 180; ++i)
        g.frame();
      for (int i = 0; i < 600; ++i) {
        g.frame();
        const float below = 2 - 0.25f - g.board.ship.z;
        assert(below > (far ? 5 : 2) && below < (far ? 8 : 4.5f));
      }
    }
}

static void it_keeps_clear_of_a_name_that_comes_at_it() {
  Game g;
  g.board.ship = {0, -4};
  const uint32_t handle = name(g, {1, 4}, 6);
  g.board.enemies.front().velocity = {0, -1};
  float least = 100;
  for (int i = 0; i < 900; ++i) {
    g.frame();
    const Enemy &e = g.board.enemies.front();
    least = std::min(least, length(nearest_part(e.at, e.half, g.board.ship) - g.board.ship));
  }
  assert(least > 1 && g.there(handle));
}

static void it_defends_itself_against_the_near_end_of_a_name() {
  Game g;
  g.board.ship = {-7, 0};
  const uint32_t handle = name(g, {0, 4}, 10); // 7 m to its middle, 4 m to its end
  Control c;
  for (int i = 0; i < 60; ++i) {
    c = g.frame();
    g.board.ship = {-7, 0};
  }
  assert(c.fire && c.aim == handle);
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

static void a_deadly_wall_that_moves_is_dodged() {
  Game g;
  g.wall({-7, -4}, {0.5f, 2}, 0, true);
  g.moves = [](Game &game, float seconds) { game.board.walls[0].at.x += 2 * seconds; };
  for (int i = 0; i < 400; ++i)
    g.frame();
  assert(g.hits == 0);
}

static void it_leaves_in_time_before_a_deadly_wall() {
  Game g;
  g.board.ship = {0, 0};
  g.wall({-4, 0}, {0.5f, 2}, 0, true);
  g.moves = [](Game &game, float seconds) { game.board.walls[0].at.x += 2 * seconds; };
  const auto gap = [&] { return g.board.ship.x - g.board.walls[0].at.x - 0.5f; };
  while (length(g.frame().stick) == 0)
    assert(gap() > 0);
  assert(gap() / 2 > 0.4f); // s before the wall is there
}

static void a_bullet_is_dodged_without_orders() {
  for (const float frames : {60.f, 240.f}) {
    Game g;
    g.guns = {{g.enemy(Kind::turret, {0, 4}, 100000), 0.4f, 4.8f, 0.5f}};
    for (int i = 0; i < 20 * frames; ++i)
      g.frame(1 / frames);
    assert(g.hits == 0);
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
    g.pilot.give({attack(Kind::core, far)});
    assert(g.destroys(core, 12) && g.hits < 3);
  }
}

static void in_an_arena_of_unknown_size_a_place_lies_that_way() {
  Game g;
  g.edge_known = false;
  g.board.ship = {2, 1};
  g.pilot.give({move(0.6f, 0.6f)});
  while (g.frame(), g.pilot.entry())
    ;
  assert(g.board.ship.x > 5 && g.board.ship.z > 4);
}

static void slow_and_uneven_frames_are_fine() {
  std::mt19937 random{7};
  std::uniform_real_distribution<float> seconds{0.016f, 0.1f};
  Game g;
  for (const float x : {-3.f, 0.f, 3.f})
    g.wall({x, 0});
  uint32_t last = 0;
  for (int i = 0; i < 6; ++i) {
    last = g.enemy(Kind::infantry, {i * 2.f - 5, 4}, 1);
    g.board.enemies.back().velocity = {i % 2 ? 0.8f : -0.8f, 0};
  }
  g.enemy(Kind::core, {0, 6});
  g.pilot.give({attack(Kind::infantry), attack(Kind::core, true)});
  for (int i = 0; i < 400 && !g.board.enemies.empty(); ++i) {
    g.frame(seconds(random));
    if (i == 20) // one is gone without a shot
      std::erase_if(g.board.enemies, [&](const Enemy &e) { return e.handle == last; });
  }
  assert(g.board.enemies.empty());
}

static void the_clock_of_the_next_hack_may_start_again() {
  Game g;
  g.enemy(Kind::core, {0, 4}, 1000);
  g.pilot.give({attack(Kind::core)});
  for (int i = 0; i < 100; ++i)
    g.frame();
  g.board.now = 0.5;
  g.board.enemies.clear(), g.shots.clear();
  g.frame();
  assert(!g.pilot.entry() && *g.pilot.no_damage_for() == 0);
  const uint32_t core = g.enemy(Kind::core, {3, 3});
  assert(g.destroys(core, 3)); // the list is still in force
}

static void the_next_hack_passes_nobody_over() {
  Game g;
  for (const Vec at : {Vec{0, 1.2f}, Vec{0, -1.2f}, Vec{1.2f, 0}, Vec{-1.2f, 0}})
    g.wall(at, {1.2f, 1.2f});
  const uint32_t first = g.enemy(Kind::turret, {0, 0}, 1000);
  g.enemy(Kind::turret, {-6, 6}, 1000);
  g.board.now = 100;
  g.pilot.give({attack(Kind::turret)});
  while (g.frame().aim == first)
    ;
  g.board.now = 0; // the clock starts again, and the ship is beside the first one
  g.board.ship = {0, -3};
  assert(g.frame().aim == first);
}

int main() {
  a_lone_core_is_never_lost();
  the_first_entry_on_the_board_counts();
  at_a_shielded_target_it_waits();
  it_shoots_down_missiles_while_it_waits();
  the_core_does_not_shut_it_in_a_corner();
  the_stick_does_not_jump();
  of_armoured_ones_the_open_side_goes_first();
  a_move_is_made_once();
  a_move_shoots_at_the_nearest_in_sight();
  without_an_open_target_it_defends_itself();
  without_an_order_it_waits_in_motion_round_what_is_near();
  another_order_starts_afresh();
  only_close_comes_nearer_when_nothing_lands();
  far_keeps_away_from_the_others_too();
  one_behind_a_shield_waits();
  walls_are_flown_round();
  one_out_of_reach_does_not_keep_it_from_the_others();
  missiles_that_go_off_are_no_damage();
  it_aims_at_the_near_part_of_a_wide_name();
  it_fights_a_name_from_below();
  it_keeps_clear_of_a_name_that_comes_at_it();
  it_defends_itself_against_the_near_end_of_a_name();
  deadly_walls_are_not_touched();
  a_deadly_wall_that_moves_is_dodged();
  it_leaves_in_time_before_a_deadly_wall();
  a_bullet_is_dodged_without_orders();
  a_line_of_bullets_is_crossed_unhurt();
  an_arena_of_unknown_size_does_not_trap_it();
  in_an_arena_of_unknown_size_a_place_lies_that_way();
  slow_and_uneven_frames_are_fine();
  the_clock_of_the_next_hack_may_start_again();
  the_next_hack_passes_nobody_over();
}
