#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <numbers>
#include <optional>
#include <tuple>
#include <utility>
#include <vector>

// Flies the ship of a hacking minigame from Neuro's orders. The orders say what
// to go for and how close; the pilot finds the way, aims and dodges.
namespace neur::hack {

// Metres in the plane of the board; +z is up the screen. A yaw of 0 looks along
// +z and grows towards +x.
struct Vec {
  float x{}, z{};
  bool operator==(const Vec &) const = default;
};
constexpr Vec operator+(Vec a, Vec b) { return {a.x + b.x, a.z + b.z}; }
constexpr Vec operator-(Vec a, Vec b) { return {a.x - b.x, a.z - b.z}; }
constexpr Vec operator*(Vec a, float k) { return {a.x * k, a.z * k}; }
constexpr float dot(Vec a, Vec b) { return a.x * b.x + a.z * b.z; }
inline float length(Vec a) { return std::sqrt(dot(a, a)); }
inline Vec unit(Vec a) {
  const float n = length(a);
  return n > 1e-6f ? a * (1 / n) : Vec{};
}

enum class Kind {
  core,
  infantry,
  armoured,
  turret,
  missile_turret,
  missile,
  mine,
  bomb,
  block,
  other,
  headline, // the names in the credits of ending E, wide boxes that shoot
  job,
  staff,
  eve // the figure that fights in the hack inside Eve
};
// Whether an order can name it.
constexpr bool can_be_attacked(Kind kind) {
  return kind != Kind::other && kind != Kind::missile;
}
// Whether a hack is won, or a way opened, by destroying it.
constexpr bool decides(Kind kind) { return kind == Kind::core || kind == Kind::eve; }

struct Enemy {
  uint32_t handle{};
  Kind kind{Kind::other};
  Vec at, velocity; // m/s
  float yaw{}, radius{};
  bool open{true}; // takes damage
  int life{1};
  Vec half{}; // of a wide box along the axes of the board; 0 for a round enemy.
              // `radius` is what hurts on touch: 0 for a name
};

// The part of a wide box that is nearest to a place, on its middle line. For a round
// enemy that is its middle.
inline float thickness(Vec half) { return std::min(half.x, half.z); }
inline Vec nearest_part(Vec at, Vec half, Vec from) {
  const Vec line = half - Vec{thickness(half), thickness(half)};
  return at + Vec{std::clamp(from.x - at.x, -line.x, line.x),
                  std::clamp(from.z - at.z, -line.z, line.z)};
}

struct Bullet {
  Vec at, velocity; // m/s
  float radius{};
  bool black{}; // cannot be shot down
};

struct Wall {
  Vec at, half; // half.z lies along the yaw, half.x across it
  float yaw{};
  bool deadly{}; // touching it costs a life; `half` is then the box that hurts
  bool edge{};   // the end of the floor: the picture shows no wall there
};

struct Board {
  double now{}; // s
  Vec ship;
  float ship_radius{0.3f}; // its body, which walls stop
  float hurt_radius{0.3f}; // where bullets, enemies and deadly walls hit it
  Vec low, high; // the arena; both the same when its size is not known
  std::vector<Enemy> enemies;
  std::vector<Bullet> bullets;
  std::vector<Wall> walls;
};

// How the ship attacks: before the target, at a distance from it, or from behind it.
enum class Tactic { close, far, flank };

struct Order {
  bool attack{};
  Kind kind{Kind::core}; // for an attack: all of this kind, nearest first
  Vec place{};           // for a move: -1 to 1 of the half arena
  Tactic tactic{};       // for an attack
  bool operator==(const Order &) const = default;
};

struct Control {
  Vec stick;                // length 0 to 1
  uint32_t aim{};           // handle of the target, 0 for none
  std::optional<float> yaw; // where the ship points; goes before `aim`, it leads a moving target
  bool fire{};
  bool hold{}; // the interact button, on a node
};

// The ship's own numbers in the game.
constexpr float ship_speed = 6, shot_speed = 12, shot_radius = 0.36f;
constexpr float bullet_tail = 0.55f; // a bullet hurts from its middle to this far behind it

// The ship turns half the way to where it should point in a frame of the game, and at most
// 15 degrees, as it does by the human's stick.
inline float turned(float from, float to, float frames) {
  constexpr float pi = std::numbers::pi_v<float>;
  const float way = std::remainder(to - from, 2 * pi) * std::min(0.5f * frames, 1.0f);
  const float most = frames * pi / 12;
  return std::remainder(from + std::clamp(way, -most, most), 2 * pi);
}

// How well the ship is flown: like a decent human player, not like a machine.
struct Skill {
  float reaction; // s until it reacts to a new bullet or a change of direction; less is stronger
  float berth;    // m it wants to keep clear of what would hurt it; more is stronger
  float settle;   // s until the aim is on a new target; less is stronger
};
constexpr Skill skill{0.5f, 0.3f, 0.4f};

// How an attack is flown. The ship stays at `distance`, dodges what would touch
// it within `foresight` seconds and keeps `room` from every enemy.
struct Style {
  float distance, foresight, room;
};
constexpr Style close_style{3.5f, 0.3f, 1.3f}, far_style{6, 0.5f, 2.7f},
    flank_style{3, 0.3f, 1.3f};
constexpr Style style_of(Tactic tactic) {
  return tactic == Tactic::far ? far_style : tactic == Tactic::flank ? flank_style : close_style;
}
// close stays in front of its target, up to this many rad to a side. far circles it. flank flies
// the shorter way to its back and stays there; a target that turns along is circled.
constexpr float before_it = 0.8f, off_its_nose = 0.17f;
constexpr float beside_back = 2.2f; // rad off its nose where a flank from further off comes in
// When nothing has landed on an open target for `patience` seconds, close and flank grow
// bolder: every second they come a metre nearer, down to `nearest_bold`, look 0.1 s less
// ahead and keep a metre less room. Else they stay before a gap that is under fire.
// far never does. To come nearer is Neuro's decision.
constexpr float patience = 1.5f, nearest_bold = 1.5f, least_foresight = 0.1f;
constexpr float dodge_foresight = 0.5f; // s, on a move and without orders

// m to keep from an enemy without a target: nearer, its shots come too fast to react to.
constexpr float from_guns = 1.7f;
// The same on the way through a larger space, which can be narrow.
constexpr float pass_room = 0.8f;
constexpr float open_ways = 5;  // how much a way with room ahead counts against the danger on it
constexpr float stay = 3;       // how much the way it already flies counts
constexpr double rethink = 0.1; // s it keeps to one way of dodging
constexpr float horizon = 1;    // s over which it compares the ways to dodge

constexpr float throw_time = 0.12f; // s the stick takes from its middle to its edge
constexpr float go_on = 0.3f; // of the stick across the target decides which way round it goes
constexpr float approach = 3; // m outside its distance from which it flies straight in

constexpr float from_edge = 1;     // m to the edge of the screen when it waits under a name
constexpr float shield_radius = 1; // m around a shielded enemy in which it stops shots
constexpr float missile_near = 6; // m within which it shoots at a missile without an open target
constexpr float defended = 5;     // m within which it shoots at the others without a target
constexpr float pointed = 0.1f;   // rad off its aim within which it shoots at a bullet
constexpr float in_vain = 5;      // m an enemy counts as farther away when shots at it do nothing
constexpr double move_limit = 3;  // s after which a place counts as reached, or
constexpr float move_slack = 1.5f; // this many times what the straight flight there takes
constexpr float pass_over = 6;    // s without damage, then another of the kind has its turn

// The walls of one frame, with one question: how far is the way free?
class Walls {
public:
  // `seconds` since the last frame; walls that moved in it are taken to go on.
  void read(const Board &board, float seconds) {
    before_.swap(boxes_);
    boxes_.clear();
    low_ = board.low;
    high_ = board.high;
    deadly_margin_ = board.hurt_radius + 0.1f - board.ship_radius;
    bounded_ = high_.x > low_.x && high_.z > low_.z;
    for (const auto &w : board.walls)
      add(w, 0);
    if (seconds > 0 && before_.size() >= boxes_.size())
      for (size_t i = 0; i < boxes_.size(); ++i)
        if (const Vec moved = boxes_[i].at - before_[i].at; length(moved) < 0.5f)
          boxes_[i].velocity = moved * (1 / seconds);
    for (const auto &e : board.enemies)
      if (e.kind == Kind::block)
        add({e.at, {e.radius, e.radius}, e.yaw, false}, e.handle);
  }
  void add(const Wall &w, uint32_t handle) {
    boxes_.push_back({w.at, w.half, {}, std::sin(w.yaw), std::cos(w.yaw), w.deadly, w.edge,
                      handle});
  }

  // The part of the way from a to b, 0 to 1, that something of this radius can
  // go. A wall it already touches is in the way unless it flies off from it.
  // `except` is the handle of an enemy that is itself a wall. Walls move on during
  // the `seconds` of the way. A shot flies on over the edge of the floor.
  float free(Vec a, Vec b, float radius, uint32_t except = 0, float seconds = 0,
             bool shot = false) const {
    float part = bounded_ && !shot ? inside(a, b, radius) : 1;
    for (const auto &box : boxes_) {
      if ((box.handle && box.handle == except) || (shot && box.edge))
        continue;
      const Vec from = box.local(a), to = box.local(b - box.velocity * seconds);
      const float margin = std::max(0.f, radius - touching) + (box.deadly ? deadly_margin_ : 0);
      const float enters = enter(from, to, box.half + Vec{margin, margin});
      if (enters > 0 || !leaves(from, to, box.half))
        part = std::min(part, enters);
    }
    return part;
  }
  bool clear(Vec a, Vec b, float radius, uint32_t except = 0) const {
    return free(a, b, radius, except) >= 1;
  }

  // Calls `each` with the parts of the way from a to b, 0 to 1, at which it enters and leaves each
  // wall that it goes through.
  template <class Each> void through(Vec a, Vec b, Each &&each) const {
    for (const auto &box : boxes_)
      if (const float in = enter(box.local(a), box.local(b), box.half); in < 1)
        each(in, 1 - enter(box.local(b), box.local(a), box.half));
  }

  // The part of `seconds` until a moving deadly wall reaches something that stands here,
  // starting `later` seconds from now.
  float untouched(Vec at, float radius, float later, float seconds) const {
    float part = 1;
    const Vec margin{radius + deadly_margin_, radius + deadly_margin_};
    for (const auto &box : boxes_)
      if (box.deadly && dot(box.velocity, box.velocity) > 0.01f)
        part = std::min(part, enter(box.local(at - box.velocity * later),
                                    box.local(at - box.velocity * (later + seconds)),
                                    box.half + margin));
    return part;
  }

  // Marks the cells of a grid something of this radius cannot stand on.
  template <class Mark> void cover(float radius, uint32_t except, Mark &&mark) const {
    for (const auto &box : boxes_) {
      if (box.handle && box.handle == except)
        continue;
      const float margin = radius + (box.deadly ? deadly_margin_ : 0);
      const Vec half = box.half + Vec{margin, margin};
      const Vec reach{std::abs(box.cos) * half.x + std::abs(box.sin) * half.z,
                      std::abs(box.sin) * half.x + std::abs(box.cos) * half.z};
      mark(box.at - reach, box.at + reach, [&](Vec p) { return within(box.local(p), half); });
    }
  }

private:
  // m. Without it a ship right at the corner of a wall could not fly off in any direction.
  static constexpr float touching = 0.002f;
  struct Box {
    Vec at, half, velocity;
    float sin, cos;
    bool deadly, edge;
    uint32_t handle;
    Vec local(Vec p) const {
      const Vec d = p - at;
      return {d.x * cos - d.z * sin, d.x * sin + d.z * cos};
    }
  };

  static bool within(Vec p, Vec half) {
    return std::abs(p.x) < half.x && std::abs(p.z) < half.z;
  }
  // Whether the way leads off the box, and not only past its corner.
  static bool leaves(Vec from, Vec to, Vec half) {
    const auto gap = [&](Vec p) {
      return std::max(std::abs(p.x) - half.x, std::abs(p.z) - half.z);
    };
    return gap(from + unit(to - from) * 0.01f) > gap(from) + 0.002f;
  }
  // Where the way enters a box around the origin; 1 when it does not.
  static float enter(Vec from, Vec to, Vec half) {
    float in = 0, out = 1;
    for (const auto &[a, b, h] :
         {std::array{from.x, to.x, half.x}, std::array{from.z, to.z, half.z}}) {
      const float d = b - a;
      if (std::abs(d) < 1e-6f) {
        if (std::abs(a) >= h)
          return 1;
        continue;
      }
      const float t0 = (-h - a) / d, t1 = (h - a) / d;
      in = std::max(in, std::min(t0, t1));
      out = std::min(out, std::max(t0, t1));
    }
    return in < out ? in : 1;
  }
  // The part of the way that stays inside the arena.
  float inside(Vec a, Vec b, float radius) const {
    float part = 1;
    for (const auto &[from, to, low, high] : {std::array{a.x, b.x, low_.x, high_.x},
                                              std::array{a.z, b.z, low_.z, high_.z}}) {
      if (to > high - radius && to > from)
        part = std::min(part, std::max(0.f, (high - radius - from) / (to - from)));
      if (to < low + radius && to < from)
        part = std::min(part, std::max(0.f, (low + radius - from) / (to - from)));
    }
    return part;
  }

  std::vector<Box> boxes_, before_;
  Vec low_, high_;
  bool bounded_{};
  float deadly_margin_{}; // what a deadly wall needs on top of the ship's body
};

// The way round walls: a flood over a grid from the ship until it meets the goal.
class Route {
public:
  void forget() { points_.clear(), searched_ = -1, whole_ = true; }
  // Whether the last way found leads all the way to its goal.
  bool whole() const { return whole_; }

  // Where to fly now to get to the goal, or as near to it as the walls allow.
  Vec next(const Board &board, const Walls &walls, Vec goal, uint32_t except) {
    const float radius = board.ship_radius + 0.02f;
    if (walls.clear(board.ship, goal, radius, except)) {
      forget();
      return goal;
    }
    if (searched_ < 0 || board.now >= searched_ + 0.25) {
      searched_ = board.now;
      whole_ = search(board, walls, goal, radius, except, 0.25f) ||
               search(board, walls, goal, radius, except, 0.125f); // there may be a narrow gap
    }
    while (points_.size() > 1 &&
           (length(points_.back() - board.ship) < 0.03f ||
            walls.clear(board.ship, points_[points_.size() - 2], radius, except)))
      points_.pop_back();
    return points_.empty() ? goal : points_.back();
  }

private:
  static constexpr int most = 160; // cells along one side
  static constexpr int unseen = -1;

  Vec middle(int cell) const {
    return low_ + Vec{static_cast<float>(cell % wide_), static_cast<float>(cell / wide_)} * size_;
  }
  int column(float x) const {
    return std::clamp(static_cast<int>(std::lround((x - low_.x) / size_)), 0, wide_ - 1);
  }
  int row(float z) const {
    return std::clamp(static_cast<int>(std::lround((z - low_.z) / size_)), 0, deep_ - 1);
  }

  void lay_grid(const Board &board, const Walls &walls, Vec goal, float radius, uint32_t except,
                float size) {
    Vec low = board.low + Vec{radius, radius}, high = board.high - Vec{radius, radius};
    if (!(high.x > low.x && high.z > low.z)) { // unknown: the ship, the goal and all walls
      low = high = board.ship;
      const auto hold = [&](Vec at, float room) {
        low = {std::min(low.x, at.x - room), std::min(low.z, at.z - room)};
        high = {std::max(high.x, at.x + room), std::max(high.z, at.z + room)};
      };
      hold(board.ship, 2), hold(goal, 2);
      for (const auto &w : board.walls)
        hold(w.at, length(w.half) + 2);
    }
    // Whole multiples of the cell, so that a gap between two blocks has a row of cells.
    size_ = std::max(size, std::max(high.x - low.x, high.z - low.z) / (most - 2));
    low_ = {std::ceil(low.x / size_) * size_, std::ceil(low.z / size_) * size_};
    wide_ = std::max(1, static_cast<int>((high.x - low_.x) / size_) + 1);
    deep_ = std::max(1, static_cast<int>((high.z - low_.z) / size_) + 1);
    solid_.assign(static_cast<size_t>(wide_ * deep_), false);
    walls.cover(radius + 0.01f, except, [&](Vec from, Vec to, auto &&covers) {
      for (int z = row(from.z); z <= row(to.z); ++z)
        for (int x = column(from.x); x <= column(to.x); ++x) {
          const int cell = z * wide_ + x;
          if (covers(middle(cell)))
            solid_[static_cast<size_t>(cell)] = true;
        }
    });
  }

  // Whether there is a way to the goal; without one it leads as near as it can.
  bool search(const Board &board, const Walls &walls, Vec goal, float radius, uint32_t except,
              float size) {
    lay_grid(board, walls, goal, radius, except, size);
    const int start = nearest_free(board, walls, radius);
    const int end = row(goal.z) * wide_ + column(goal.x);
    from_.assign(solid_.size(), unseen);
    cost_.assign(solid_.size(), 1 << 30);
    for (auto &ring : rings_)
      ring.clear();
    cost_[static_cast<size_t>(start)] = 0;
    rings_[0].push_back(start);
    int nearest = start;
    float best = length(middle(start) - goal);
    // Steps cost 5 straight and 7 across, so eight rings hold every open cell.
    for (int cost = 0, empty = 0; empty < 8 && nearest != end; ++cost) {
      auto &ring = rings_[static_cast<size_t>(cost % 8)];
      empty = ring.empty() ? empty + 1 : 0;
      for (const int cell : ring) {
        if (cost_[static_cast<size_t>(cell)] != cost)
          continue;
        if (const float left = length(middle(cell) - goal); cell == end || left < best)
          nearest = cell, best = left;
        if (nearest == end)
          break;
        spread(cell, cost);
      }
      ring.clear();
    }
    points_.clear();
    for (int cell = nearest; cell != unseen; cell = from_[static_cast<size_t>(cell)])
      points_.push_back(middle(cell));
    return nearest == end;
  }

  // Where the search starts: a ship right at a wall first has to leave it.
  int nearest_free(const Board &board, const Walls &walls, float radius) const {
    const int x = column(board.ship.x), z = row(board.ship.z);
    int best = z * wide_ + x;
    float least = 1e9f;
    for (int z1 = std::max(0, z - 4); z1 <= std::min(deep_ - 1, z + 4); ++z1)
      for (int x1 = std::max(0, x - 4); x1 <= std::min(wide_ - 1, x + 4); ++x1) {
        const int cell = z1 * wide_ + x1;
        const float far = length(middle(cell) - board.ship);
        if (!solid_[static_cast<size_t>(cell)] && far < least &&
            walls.clear(board.ship, middle(cell), radius))
          best = cell, least = far;
      }
    return best;
  }

  // Opens the cells round this one.
  void spread(int cell, int cost) {
    const int x = cell % wide_, z = cell / wide_;
    const auto solid = [&](int x1, int z1) {
      return solid_[static_cast<size_t>(z1 * wide_ + x1)] != 0;
    };
    for (int dz = -1; dz <= 1; ++dz)
      for (int dx = -1; dx <= 1; ++dx) {
        const int x1 = x + dx, z1 = z + dz;
        if ((!dx && !dz) || x1 < 0 || z1 < 0 || x1 >= wide_ || z1 >= deep_)
          continue;
        if (solid(x1, z1) || (dx && dz && (solid(x1, z) || solid(x, z1))))
          continue;
        const int next = z1 * wide_ + x1, price = cost + (dx && dz ? 7 : 5);
        if (price >= cost_[static_cast<size_t>(next)])
          continue;
        cost_[static_cast<size_t>(next)] = price;
        from_[static_cast<size_t>(next)] = cell;
        rings_[static_cast<size_t>(price % 8)].push_back(next);
      }
  }

  std::vector<Vec> points_; // the next one last
  double searched_{-1};
  bool whole_{true};
  Vec low_;
  float size_{0.25f};
  int wide_{}, deep_{};
  std::vector<uint8_t> solid_; // cells the ship cannot stand on
  std::vector<int> from_, cost_;
  std::array<std::vector<int>, 8> rings_;
};

// What stands between the ship and an enemy. Blocks that it can shoot away count when nothing else
// stands on the straight way, or when there is no way round everything.
enum class Between { nothing, blocks, wall };
inline Between between(const Board &board, const Walls &walls, Vec at, uint32_t handle,
                       bool look_for_ways) {
  if (walls.free(board.ship, at, 0, handle) >= 1)
    return Between::nothing;
  const auto shootable = [](const Enemy &e) { return e.kind == Kind::block && e.open; };
  if (std::ranges::none_of(board.enemies, shootable))
    return Between::wall;
  Board bare = board;
  std::erase_if(bare.enemies, shootable);
  Walls solid;
  solid.read(bare, 0);
  if (solid.free(board.ship, at, 0, handle) >= 1)
    return Between::blocks;
  if (!look_for_ways)
    return Between::wall;
  Route round, through;
  round.next(board, walls, at, handle);
  if (round.whole())
    return Between::wall;
  through.next(board, solid, at, handle);
  return through.whole() ? Between::blocks : Between::wall;
}

class Pilot {
public:
  // A new list replaces the old one and starts at its first entry. One that only adds
  // to the entry being carried out goes on with it, so a move keeps its time limit.
  void give(std::vector<Order> orders) {
    const bool goes_on = entry_ == 0 && orders.size() > orders_.size() &&
                         orders.front() == orders_.front();
    if (orders.empty() || orders_.empty() || !(orders.front() == orders_.front()))
      fruitless_ = 0, passed_over_ = 0, given_ = true;
    orders_ = std::move(orders);
    done_.assign(orders_.size(), false);
    if (!goes_on)
      entry_.reset();
  }

  // `goal` is where to fly for somebody who knows the way there.
  Control step(const Board &board, std::optional<Vec> goal = {}) {
    look(board);
    glance(board);
    const Enemy *target = choose(board);
    Control control;
    const Enemy *aimed = target;
    if (!target || !target->open)
      if (const Enemy *other = meanwhile(board, goal, target))
        aimed = other;
    const auto dig = target ? way_through_blocks(board, *target) : std::nullopt;
    const Enemy *block = dig ? block_before(board, *dig) : nullptr;
    if (block)
      aimed = block;
    const Enemy *faces = aimed;
    Vec want;
    float foresight = dodge_foresight, room = from_guns;
    if (dig) {
      Vec place = *dig;
      const bool free = block && sees(board.ship, *block);
      // Something takes the shots. A search that finds nothing is long, so not in every frame.
      if (block && (!free || fruitless_ > patience) && now_ >= search_again_) {
        if (const auto found = place_to_shoot_from(board, *block, free ? 0.3f : 0.1f))
          place = *found;
        else
          search_again_ = now_ + 0.25;
      }
      want = towards(board, place);
    } else if (target) {
      const Tactic tactic = orders_[static_cast<size_t>(*entry_)].tactic;
      const Style style = style_of(tactic);
      const float bolder = tactic == Tactic::far ? 0 : std::max(0.f, fruitless_ - patience);
      want = fight(board, *target, std::max(nearest_bold, style.distance - bolder), tactic);
      foresight = std::max(least_foresight, style.foresight - 0.1f * bolder);
      room = std::max(0.f, style.room - bolder);
      // No shot from here: as near as it takes for one.
      if (fruitless_ > patience && !sees(board.ship, *target))
        foresight = least_foresight, room = std::min(room, pass_room);
    } else if (goal || entry_) {
      want = towards(board, goal ? past_enemies(board, *goal)
                                 : route_.next(board, walls_, place_, 0));
      if (goal)
        room = pass_room;
      if (!aimed)
        control.yaw = std::atan2(want.x, want.z);
    } else if (const Enemy *near = in_sight(board, far_style.distance + approach,
                                              [](const Enemy &) { return true; })) {
      // It waits for an order in motion, round the nearest enemy. Eve does not come after it but
      // aims fan after fan at it. Flying round her it meets each at another angle and finds no gap,
      // so it only backs away from her and steps aside.
      const Vec off = board.ship - near->at;
      want = near->kind != Kind::eve             ? fight(board, *near, far_style.distance, Tactic::far)
             : length(off) < far_style.distance ? unit(off)
                                                : Vec{};
      room = far_style.room;
      if (!aimed)
        faces = near;
    }
    want = slide(board, want);
    line_.reset();
    const bool may_decide = target && decides(target->kind);
    // With nothing better to shoot at it breaks through the orange bullets in its way.
    const Thing *bullet =
        aimed && aimed->open && sees(board.ship, *aimed) ? nullptr : in_the_way(board, want);
    if (bullet) {
      const Vec to = meets(expected(*bullet) - board.ship, bullet->velocity);
      const float yaw = swing(0, std::atan2(to.x, to.z));
      const Vec way{std::sin(yaw), std::cos(yaw)};
      control.yaw = yaw;
      // Not while it still turns there, across whatever stands between.
      control.fire = std::abs(std::remainder(yaw - points_, 6.2831853f)) < pointed &&
                     (may_decide || spares(board, way));
      if (control.fire && now_ - aimed_since_ >= skill.settle)
        line_ = way;
    } else if (faces) {
      control.yaw = aim(board.ship, *faces);
      if (aimed)
        control.aim = aimed->handle, control.fire = aimed->open;
    }
    if (control.yaw)
      points_ = turned(points_, *control.yaw, frame_ * 60);
    // What no order named is not shot at while the ship points at a core.
    if (!target && !goal && !spares(board, {std::sin(points_), std::cos(points_)}))
      control.fire = false;
    want = dodge(board, want, foresight, room);
    thumb_ = thumb_ + unit(want - thumb_) * std::min(length(want - thumb_), frame_ / throw_time);
    control.stick = stick_ = stop_at_walls(board, slide(board, thumb_));
    return control;
  }

  // The first block that a shot can destroy on the ship's straight way there.
  static const Enemy *block_before(const Board &board, Vec goal) {
    const Enemy *first = nullptr;
    float nearest = 1;
    for (const auto &e : board.enemies)
      if (e.kind == Kind::block && e.open) {
        Walls block;
        block.add({e.at, {e.radius, e.radius}, e.yaw, false}, e.handle);
        if (const float part = block.free(board.ship, goal, board.ship_radius + 0.02f); part < nearest)
          nearest = part, first = &e;
      }
    return first;
  }

  // The entry of the list under way; none when nothing of it is on the board.
  std::optional<int> entry() const { return entry_; }

  // Seconds since a shot last did damage, since the list came, or since there was nothing on
  // the board that a shot could damage.
  std::optional<double> no_damage_for() const {
    if (orders_.empty())
      return std::nullopt;
    return now_ - damaged_;
  }

private:
  struct Thing {
    uint32_t handle; // 0 for a bullet
    Vec at, velocity;
    float radius;
    Vec half;
    bool black{}; // no shot stops it
  };
  struct Glance {
    double at{-1};
    std::vector<Thing> things;
  };
  struct Threat {
    Vec from, velocity; // from the ship
    float reach;        // touches the ship within this distance
  };

  // What this frame changed: time, damage, walls.
  void look(const Board &board) {
    frame_ = static_cast<float>(board.now - now_);
    if (frame_ < 0 || frame_ > 1) { // another board, or a pause
      route_.forget(), through_.forget();
      lives_.clear();
      damaged_ = board.now;
      leave_.reset();
      frame_ = fruitless_ = 0;
      unseen_ = {};
      stick_ = thumb_ = {};
      glances_ = {};
      next_glance_ = 0;
      aimed_at_ = passed_over_ = 0;
      aside_.reset();
      decided_ = -1;
    }
    now_ = board.now;
    walls_.read(board, frame_);
    feel(board);
    bool damage = false;
    for (const auto &[handle, life] : lives_) {
      const auto same = std::find_if(board.enemies.begin(), board.enemies.end(),
                                     [&](const Enemy &e) { return e.handle == handle; });
      damage |= same == board.enemies.end() || same->life < life;
    }
    lives_.clear();
    for (const auto &e : board.enemies)
      if (e.kind != Kind::missile) // they also go off by themselves
        lives_.emplace_back(e.handle, e.life);
    if (damage)
      fruitless_ = 0;
    const bool target = std::any_of(board.enemies.begin(), board.enemies.end(), [](const Enemy &e) {
      return e.open && can_be_attacked(e.kind);
    });
    if (damage || !target || std::exchange(given_, false))
      damaged_ = now_;
  }

  // A ship that is held although nothing is known there has met a wall the board
  // does not show, such as the edge of an arena of unknown size. It is remembered
  // for a while, so that the ship turns round or finds a way past it.
  void feel(const Board &board) {
    const Vec way = unit(stick_);
    const float asked = length(stick_) * ship_speed * frame_;
    const bool held = length(stick_) > 0.5f && dot(board.ship - ship_, way) < asked * 0.2f &&
                      walls_.clear(board.ship, board.ship + way * 0.1f, board.ship_radius + 0.02f);
    held_ = held ? held_ + frame_ : 0;
    if (held_ > 0.15f) {
      const Vec at = board.ship + way * (board.ship_radius + 0.15f);
      unseen_[next_unseen_++ % unseen_.size()] = {
          {at, {0.3f, 0.1f}, std::atan2(way.x, way.z), false}, now_ + 10};
      held_ = 0;
    }
    ship_ = board.ship;
    for (const auto &[wall, until] : unseen_)
      if (now_ < until)
        walls_.add(wall, 0);
  }

  // Keeps this frame for later and finds the one the pilot reacts to now. What
  // appeared since then it has not seen yet, what moved it expects to have flown on.
  void glance(const Board &board) {
    if (now_ >= next_glance_) {
      next_glance_ = now_ + glance_every;
      auto &now = glances_[glance_++ % glances_.size()];
      now.at = now_;
      now.things.clear();
      for (const auto &b : board.bullets)
        now.things.push_back({0, b.at, b.velocity, b.radius, {}, b.black});
      for (const auto &e : board.enemies)
        if (e.kind != Kind::block)
          now.things.push_back({e.handle, e.at, e.velocity, e.radius, e.half, true});
    }
    seen_ = nullptr;
    for (const auto &old : glances_)
      if (old.at >= 0 && old.at <= now_ - skill.reaction && (!seen_ || old.at > seen_->at))
        seen_ = &old;
  }

  // Finds the first entry that can be done now. Returns the target of an attack.
  const Enemy *choose(const Board &board) {
    for (size_t i = 0; i < orders_.size(); ++i) {
      if (done_[i])
        continue;
      const bool new_entry = entry_ != static_cast<int>(i);
      if (orders_[i].attack) {
        if (const Enemy *target = nearest(board, orders_[i].kind)) {
          entry_ = static_cast<int>(i);
          return within_reach(board, target);
        }
      } else {
        if (new_entry || !leave_) {
          place_ = free_spot(board, orders_[i].place);
          const float straight = length(place_ - board.ship) / ship_speed;
          leave_ = now_ + std::max<double>(move_limit, straight * move_slack);
        }
        if (now_ < *leave_ && length(place_ - board.ship) > 0.3f) {
          entry_ = static_cast<int>(i);
          return nullptr;
        }
        done_[i] = true;
      }
    }
    entry_.reset();
    return nullptr;
  }

  // The target, or another of its kind when nothing lands on it for long: it may
  // be out of reach.
  const Enemy *within_reach(const Board &board, const Enemy *target) {
    if (target->open)
      fruitless_ += frame_;
    if (fruitless_ < pass_over)
      return target;
    passed_over_ = target->handle, turn_ = now_ + pass_over;
    const Enemy *other = nearest(board, target->kind);
    if (other != target)
      fruitless_ = 0;
    return other;
  }

  // Open ones go first, the one that was passed over goes last. An armoured one that
  // looks at the ship counts as farther away, because shots from the front do nothing,
  // and so does one behind the shield of another.
  const Enemy *nearest(const Board &board, Kind kind) const {
    const Enemy *best = nullptr;
    const auto after = [&](const Enemy &e) {
      const Vec to = nearest_part(e.at, e.half, board.ship) - board.ship;
      float vain = behind_shield(board, e) ? 1 : 0;
      if (e.kind == Kind::block && !sees(board.ship, e))
        vain = 1;
      if (e.kind == Kind::armoured)
        vain = std::max(vain, -dot(unit(to), {std::sin(e.yaw), std::cos(e.yaw)}));
      return std::tuple{!e.open, e.handle == passed_over_ && now_ < turn_,
                        length(to) - thickness(e.half) + vain * in_vain};
    };
    for (const auto &e : board.enemies)
      if (e.kind == kind && (!best || after(e) < after(*best)))
        best = &e;
    return best;
  }

  // Whether the shield of another enemy stops the ship's shots at this one.
  static bool behind_shield(const Board &board, const Enemy &target) {
    const Vec way = target.at - board.ship;
    return std::any_of(board.enemies.begin(), board.enemies.end(), [&](const Enemy &e) {
      if (e.open || e.kind == Kind::block || e.handle == target.handle)
        return false;
      const float along = dot(e.at - board.ship, way) / std::max(dot(way, way), 1e-6f);
      const Vec nearest = board.ship + way * std::clamp(along, 0.f, 1.f);
      return length(e.at - nearest) < shield_radius + shot_radius;
    });
  }

  // What the ship shoots at while it has no open target: a missile that comes at it, and on a
  // move or between two orders an open enemy that is near. The rest is Neuro's to order: no core
  // falls without an attack, and no guard while its core is the target, else careless orders win
  // as often as good ones. A way through a larger space is long, so there it shoots at all it sees
  // except the core, and at the blocks in its way last.
  const Enemy *meanwhile(const Board &board, std::optional<Vec> goal, const Enemy *target) const {
    if (const Enemy *missile = incoming(board))
      return missile;
    if (goal) {
      const Enemy *enemy =
          in_sight(board, 1e9f, [](const Enemy &e) { return e.open && !decides(e.kind); });
      return enemy ? enemy : block_before(board, *goal);
    }
    return target ? nullptr : in_sight(board, defended, [](const Enemy &e) {
      return e.open && !decides(e.kind);
    });
  }

  // The nearest enemy in sight and within reach that an order can name and that fits.
  template <class Fits>
  const Enemy *in_sight(const Board &board, float reach, Fits fits) const {
    const Enemy *best = nullptr;
    for (const auto &e : board.enemies) {
      const float distance =
          length(nearest_part(e.at, e.half, board.ship) - board.ship) - thickness(e.half);
      if (distance < reach && can_be_attacked(e.kind) && e.kind != Kind::block && fits(e) &&
          sees(board.ship, e))
        best = &e, reach = distance;
    }
    return best;
  }

  // The nearest missile that comes at the ship and that the pilot has noticed. The
  // other enemies are Neuro's to order.
  const Enemy *incoming(const Board &board) const {
    const Enemy *best = nullptr;
    float least = missile_near;
    for (const auto &e : board.enemies) {
      const Vec to = board.ship - e.at;
      if (e.kind == Kind::missile && length(to) < least && dot(e.velocity, to) >= 0 &&
          noticed(e.handle) && sees(board.ship, e))
        best = &e, least = length(to);
    }
    return best;
  }
  const Thing *noticed(uint32_t handle) const {
    if (seen_)
      for (const auto &thing : seen_->things)
        if (thing.handle == handle)
          return &thing;
    return nullptr;
  }

  // The place of a move, brought towards the middle until the ship fits there. In an arena
  // of unknown size it lies that way from the ship.
  Vec free_spot(const Board &board, Vec place) const {
    const bool known = board.low.x < board.high.x;
    const Vec middle = known ? (board.low + board.high) * 0.5f : board.ship;
    const Vec half = known ? (board.high - board.low) * 0.5f : Vec{8, 7};
    const Vec out{place.x * half.x, place.z * half.z};
    for (float part = 1; part > 0; part -= 0.1f)
      if (const Vec spot = middle + out * part;
          walls_.clear(spot, spot + Vec{0, 0.01f}, board.ship_radius + 0.05f))
        return spot;
    return middle;
  }

  // Full speed to a point, less in the frame that would fly past it.
  Vec towards(const Board &board, Vec point) const {
    const Vec way = point - board.ship;
    return way * (1 / std::max({length(way), ship_speed * frame_, 1e-6f}));
  }

  // Where to fly now to get to the goal, round the enemies that stand in the way.
  Vec past_enemies(const Board &board, Vec goal) {
    Walls all = walls_;
    for (const auto &e : board.enemies)
      if (e.kind != Kind::block && e.kind != Kind::missile)
        all.add({e.at, Vec{1, 1} * (e.radius + pass_room), 0, false}, e.handle);
    return route_.next(board, all, goal, 0);
  }

  // Where to fly to a target that nothing but blocks which the ship can shoot away shut off.
  std::optional<Vec> way_through_blocks(const Board &board, const Enemy &target) {
    if (sees(board.ship, target))
      return std::nullopt;
    route_.next(board, walls_, target.at, target.handle);
    if (route_.whole())
      return std::nullopt;
    Board bare = board;
    std::erase_if(bare.enemies, [](const Enemy &e) { return e.kind == Kind::block && e.open; });
    Walls walls;
    walls.read(bare, 0);
    const Vec next = through_.next(board, walls, target.at, target.handle);
    return through_.whole() ? std::optional(next) : std::nullopt;
  }

  // The nearest place, at least `far` away, that the ship can fly straight to and hit the target
  // from.
  std::optional<Vec> place_to_shoot_from(const Board &board, const Enemy &target,
                                         float far) const {
    for (; far < 2; far += 0.1f)
      for (float turn = 0; turn < 6.28f; turn += 0.3927f) {
        const Vec there = board.ship + Vec{std::sin(turn), std::cos(turn)} * far;
        if (walls_.clear(board.ship, there, board.ship_radius) && sees(there, target))
          return there;
      }
    return std::nullopt;
  }

  // Which way to fly to fight the target from this distance.
  Vec fight(const Board &board, const Enemy &target, float keep, Tactic tactic) {
    if (target.half.x > 0)
      return under(board, target, keep);
    const Vec to = target.at - board.ship;
    const float distance = length(to);
    // How far the ship is off its nose, and which way round that is.
    const float turn = std::remainder(std::atan2(-to.x, -to.z) - target.yaw, 6.2831853f);
    if (!sees(board.ship, target) || distance > keep + approach) {
      if (tactic == Tactic::flank) // straight to the target would lead before its nose
        for (const float side : {turn > 0 ? beside_back : -beside_back,
                                 turn > 0 ? -beside_back : beside_back}) {
          const float yaw = target.yaw + side;
          const Vec place = target.at + Vec{std::sin(yaw), std::cos(yaw)} * keep;
          if (sees(place, target) && walls_.clear(place, place, board.ship_radius) &&
              length(place - board.ship) > 0.5f)
            return towards(board, route_.next(board, walls_, place, 0));
        }
      return towards(board, route_.next(board, walls_, target.at, target.handle));
    }
    std::optional<float> side;
    if (tactic == Tactic::close && std::abs(turn) > before_it && std::abs(turn) < 2 * before_it)
      side = turn > 0 ? -1.f : 1.f;
    else if (tactic == Tactic::flank && std::abs(turn) > off_its_nose)
      side = turn > 0 ? 1.f : -1.f;
    const float off = distance - keep; // the farther out, the straighter it comes in
    return circle(board, target, unit(to), std::max(-1.f, off / std::max(approach - off, 0.3f)),
                  tactic == Tactic::far && off < -1 && length(target.velocity) < 0.1f, side);
  }

  // Below a name of the credits. New ones come in at the top, on whoever is there.
  Vec under(const Board &board, const Enemy &name, float keep) const {
    const Vec edge{from_edge, from_edge}, low = board.low + edge, high = board.high - edge;
    float x = nearest_part(name.at, name.half, board.ship).x;
    if (board.ship.z > name.at.z) { // round the nearer end that has room
      const float past = name.half.x + from_edge + board.ship_radius;
      const float side = board.ship.x < name.at.x ? -past : past;
      x = name.at.x + side;
      if (x < low.x || x > high.x)
        x = name.at.x - side;
    }
    const float z = name.at.z - name.half.z - keep;
    const Vec place{std::clamp(x, low.x, high.x), std::clamp(z, low.z, high.z)};
    return length(place - board.ship) > 0.5f ? towards(board, place) : Vec{};
  }

  bool sees(Vec from, const Enemy &target) const {
    return walls_.free(from, target.at, shot_radius, target.handle, 0, true) >= 1;
  }

  // Round the target to this side, or the way it already flies. Before a wall it first bends in or out,
  // then it goes the other way round. When it is `too_near`, it bends in only if nothing else is
  // left: along a wall that leads right up to the target. This is for targets that stand still.
  // From one that comes after the ship, room to fly helps more than distance.
  Vec circle(const Board &board, const Enemy &target, Vec towards, float pull, bool too_near,
             std::optional<float> side) {
    if (const float flies = dot(thumb_, {-towards.z, towards.x}); std::abs(flies) > go_on)
      side_ = flies > 0 ? 1.f : -1.f;
    if (side)
      side_ = *side;
    for (const float room : {1.5f, 0.4f})
      for (int turn = 0; turn < (too_near ? 4 : 2); ++turn, side_ = -side_)
        for (const float inwards : {pull, 0.f, 1.f, -1.f}) {
          if (too_near && (inwards == 1) != (turn > 1))
            continue;
          const Vec way = unit(Vec{-towards.z, towards.x} * side_ + towards * inwards);
          const Vec there = board.ship + way * room;
          if (walls_.clear(board.ship, there, board.ship_radius) && sees(there, target))
            return way;
        }
    // Too narrow for that. When its shots do nothing from here either, it flies straight on.
    return fruitless_ > patience ? towards : Vec{};
  }

  // Where to point so that shot and target meet, as far as the pilot can tell.
  float aim(Vec ship, const Enemy &target) {
    Vec at = target.at;
    if (const Thing *thing = noticed(target.handle)) {
      const float turns = turning(*thing), since = static_cast<float>(now_ - seen_->at);
      for (int i = 0; i < 4; ++i) {
        const float flight = length(nearest_part(at, target.half, ship) - ship) / shot_speed;
        at = thing->at + bent(thing->velocity, turns, since + flight);
      }
    }
    const Vec to = nearest_part(at, target.half, ship) - ship;
    return swing(target.handle, std::atan2(to.x, to.z));
  }
  // How fast its flight bent when the pilot last looked, in rad/s. One core flies in a tight circle.
  float turning(const Thing &thing) const {
    const Glance *before = nullptr;
    for (const auto &old : glances_)
      if (old.at >= 0 && old.at <= seen_->at - 0.1 && (!before || old.at > before->at))
        before = &old;
    if (!before || length(thing.velocity) < 1)
      return 0;
    for (const auto &old : before->things)
      if (old.handle == thing.handle && length(old.velocity) >= 1)
        return std::remainder(std::atan2(thing.velocity.x, thing.velocity.z) -
                                  std::atan2(old.velocity.x, old.velocity.z),
                              6.2831853f) /
               static_cast<float>(seen_->at - before->at);
    return 0;
  }
  // How far something gets that flies on in the same bend.
  static Vec bent(Vec velocity, float turns, float seconds) {
    const float angle = turns * seconds;
    if (std::abs(angle) < 0.01f)
      return velocity * seconds;
    const float along = std::sin(angle) / turns, aside = (1 - std::cos(angle)) / turns;
    return velocity * along + Vec{velocity.z, -velocity.x} * aside;
  }
  // The aim swings over from the last target. All bullets count as one, with handle 0.
  float swing(uint32_t handle, float yaw) {
    if (handle != aimed_at_)
      aimed_at_ = handle, aimed_since_ = now_, yaw_before_ = yaw_;
    const float settled = static_cast<float>(now_ - aimed_since_) / skill.settle;
    yaw_ = yaw;
    if (settled < 1)
      yaw_ = yaw_before_ + std::remainder(yaw - yaw_before_, 6.2831853f) * settled;
    return yaw_;
  }

  // The orange bullet that would be the first to touch the ship on this way. A shot destroys it.
  const Thing *in_the_way(const Board &board, Vec way) const {
    const Thing *first = nullptr;
    float soonest = horizon;
    if (seen_)
      for (const auto &thing : seen_->things) {
        if (thing.black)
          continue;
        const Vec from = expected(thing) - board.ship;
        const float reach = board.hurt_radius + thing.radius + skill.berth;
        const float time = touch(from, thing.velocity - way * ship_speed, reach, soonest, horizon);
        if (time < soonest && arrives(board, meets(from, thing.velocity)))
          first = &thing, soonest = time;
      }
    return first;
  }
  // Where from the ship a shot meets what is there and moves so.
  static Vec meets(Vec from, Vec velocity) {
    Vec at = from;
    for (int i = 0; i < 4; ++i)
      at = from + velocity * (length(at) / shot_speed);
    return at;
  }
  // Whether a shot this way leaves alone what decides the hack.
  static bool spares(const Board &board, Vec way) {
    return std::ranges::none_of(board.enemies, [&](const Enemy &e) {
      const Vec to = e.at - board.ship;
      const float along = dot(to, way);
      return e.open && decides(e.kind) && along > 0 &&
             length(to - way * along) < shield_radius + shot_radius;
    });
  }
  // Whether nothing stops a shot before it is there, seen from the ship.
  bool arrives(const Board &board, Vec there) const {
    return walls_.free(board.ship, board.ship + there, shot_radius, 0, 0, true) >= 1 &&
           std::ranges::none_of(board.enemies, [&](const Enemy &e) {
             if (e.kind == Kind::block)
               return false; // one of the walls
             const float part = dot(e.at - board.ship, there) / std::max(dot(there, there), 1e-6f);
             const Vec passes = board.ship + there * std::clamp(part, 0.f, 1.f);
             const float stops = e.open ? std::max(e.radius, thickness(e.half)) : shield_radius;
             return length(nearest_part(e.at, e.half, passes) - passes) < stops;
           });
  }
  // Whether the shots that fly along `line_` destroy it.
  bool shot_down(const Board &board, Vec from, const Thing &thing) const {
    if (!line_ || thing.black)
      return false;
    const Vec moves = thing.velocity - *line_ * shot_speed;
    const float nearing = -dot(from, moves);
    if (nearing <= 0) // beside or behind the ship
      return false;
    const float time = nearing / dot(moves, moves);
    return length(from + moves * time) < shot_radius + thing.radius &&
           arrives(board, *line_ * (shot_speed * time));
  }

  // The ship slows down before a wall, because some walls cost a life.
  Vec stop_at_walls(const Board &board, Vec stick) const {
    return stick * walls_.free(board.ship, next_place(board, stick), board.ship_radius);
  }
  // Along a wall that is in the way.
  Vec slide(const Board &board, Vec stick) const {
    for (const float turn : {0.f, 0.4f, -0.4f, 0.8f, -0.8f, 1.2f, -1.2f}) {
      const float s = std::sin(turn), c = std::cos(turn);
      const Vec way{stick.x * c + stick.z * s, stick.z * c - stick.x * s};
      if (walls_.clear(board.ship, next_place(board, way), board.ship_radius))
        return way;
    }
    return stick;
  }
  Vec next_place(const Board &board, Vec stick) const {
    return board.ship + stick * (ship_speed * std::max(frame_, 1 / 60.f) * 1.5f);
  }

  // Where a thing should be by now.
  Vec expected(const Thing &thing) const {
    return thing.at + thing.velocity * static_cast<float>(now_ - seen_->at);
  }

  // The way the ship wants to go, or a step aside when something would touch it there
  // within `foresight`: the way that stays clear longest, and of those the one
  // closest to where it wants to go and where it already goes. It keeps `room` from
  // enemies, and from bullets at most the berth.
  Vec dodge(const Board &board, Vec want, float foresight, float room) {
    if (now_ < decided_ + rethink)
      return aside_.value_or(want);
    decided_ = now_;
    threats_.clear();
    if (seen_)
      for (const auto &thing : seen_->things) {
        const Vec from = nearest_part(expected(thing), thing.half, board.ship) - board.ship;
        if (shot_down(board, from, thing))
          continue;
        const float hurts = board.hurt_radius + thing.radius + thickness(thing.half);
        // The way round a wall to where shots land can be a narrow one past the enemy behind it.
        const bool behind = thing.handle && fruitless_ > patience &&
                            !walls_.clear(board.ship, board.ship + from, 0, thing.handle);
        const float keep = !thing.handle ? skill.berth : behind ? pass_room : room;
        const float wanted = hurts + std::min(room, keep);
        // What is nearer already must not come nearer still.
        const float reach = std::clamp(length(from) - 0.05f, hurts, wanted);
        if (length(from) > reach + bullet_tail + (length(thing.velocity) + ship_speed) * horizon)
          continue;
        threats_.push_back({from, thing.velocity, reach});
        if (!thing.handle)
          threats_.push_back({from - unit(thing.velocity) * bullet_tail, thing.velocity, reach});
      }
    // Once aside it stays aside until the way is clear for longer.
    if (safe_for(board, want) >= (aside_ ? std::min(2 * foresight, horizon) : foresight)) {
      aside_.reset();
      return want;
    }
    const Vec liked = want + thumb_ * stay;
    Vec best;
    float most = -1e9f;
    const auto consider = [&](Vec way) {
      // A tenth of a second more counts as much as flying the other way. Corners are
      // traps, so a way with room ahead counts too. To stay counts as one: a ship that
      // stays where it is safe loses far fewer lives than one that always flies on.
      const Vec ahead = board.ship + way * (ship_speed * horizon);
      const float open = walls_.free(board.ship, ahead, board.ship_radius);
      const float worth = safe_for(board, way) * 20 + dot(way, liked) + open * open_ways;
      if (worth > most)
        best = way, most = worth;
    };
    consider({});
    for (int i = 0; i < 16; ++i)
      consider({std::sin(i * 0.3926991f), std::cos(i * 0.3926991f)});
    aside_ = best;
    return best;
  }

  // Seconds until something touches the ship that flies this way until a wall stops it.
  // At most `horizon`.
  float safe_for(const Board &board, Vec way) const {
    const float ahead = ship_speed * horizon;
    const float flies = horizon * walls_.free(board.ship, board.ship + way * ahead,
                                                board.ship_radius, 0, horizon);
    const float stands = horizon - flies;
    float safe = flies + stands * walls_.untouched(board.ship + way * (ship_speed * flies),
                                                   board.ship_radius, flies, stands);
    for (const auto &t : threats_) {
      const Vec closing = t.velocity - way * ship_speed;
      safe = std::min(safe, touch(t.from, closing, t.reach, flies, horizon));
      if (flies < horizon)
        safe = std::min(safe, flies + touch(t.from + closing * flies, t.velocity, t.reach,
                                            stands, horizon));
    }
    return safe;
  }

  // When a thing that moves so comes within reach, `never` if not before `end`.
  static float touch(Vec from, Vec velocity, float reach, float end, float never) {
    const float nearing = -dot(from, velocity), speed2 = dot(velocity, velocity);
    if (nearing <= 0 || speed2 < 1e-6f)
      return never;
    const float inside = dot(from, from) - reach * reach;
    if (inside <= 0)
      return 0;
    const float root = nearing * nearing - speed2 * inside;
    if (root < 0)
      return never;
    const float time = (nearing - std::sqrt(root)) / speed2;
    return time < end ? time : never;
  }

  std::vector<Order> orders_;
  std::vector<bool> done_; // moves that were made
  std::optional<int> entry_;
  bool given_{};
  double now_{}, damaged_{};
  float frame_{};   // s since the last step
  float fruitless_{}; // s of attacking an open target without damage
  uint32_t passed_over_{};
  double turn_{};   // when that one counts again
  float side_{1};   // which way round
  std::optional<double> leave_; // when the move under way ends
  Vec place_;
  Vec ship_, stick_; // of the last step
  Vec thumb_;        // where the stick is on its way to
  float held_{};     // s the ship has not moved although it should
  std::array<std::pair<Wall, double>, 32> unseen_{}; // walls it ran into, and until when they count
  size_t next_unseen_{};
  std::vector<std::pair<uint32_t, int>> lives_;
  static constexpr double glance_every = 0.01; // s at least, for a game with many frames
  std::array<Glance, 64> glances_;
  static_assert(skill.reaction < 0.6f, "glances_ holds no older frames");
  double next_glance_{};
  size_t glance_{};
  const Glance *seen_{}; // what the pilot reacts to
  uint32_t aimed_at_{};
  double aimed_since_{};
  float yaw_{}, yaw_before_{};
  float points_{}; // where the ship points: it turns there only so fast
  std::optional<Vec> line_; // on which its shots at a bullet fly
  double search_again_{};    // when it may look for a place to shoot a block from
  double decided_{-1};       // when it last looked for a way to dodge
  std::optional<Vec> aside_; // and the way it found, none when it needs none
  std::vector<Threat> threats_;
  Walls walls_;
  Route route_, through_; // round the blocks, and through them
};

} // namespace neur::hack
