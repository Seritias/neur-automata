#pragma once

#include "hack_pilot.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <numeric>
#include <optional>

// The board of a hacking minigame, read from the game's own objects: the ship, what can be
// shot at, the shots of the enemies and the walls. The shooter in the credits of ending E is
// such a board too, with names for enemies.
namespace neur::hack {

// The game's objects by model, etXXXX = 4XXXX and baXXXX = fXXXX.
namespace model {
constexpr uint32_t bullet = 0x40002, name = 0x40009, wall = 0xf5100, deadly_wall = 0xf5101,
                   ground = 0xc5103, // a solid piece of the ground, as large as an arena
                   tube = 0xc5002, ball = 0xc5005, // the round ground of some hacks
                   node = 0x4002e, eve = 0x25000;
constexpr bool is_wall(uint32_t model) {
  return model == wall || model == deadly_wall || model == ground;
}
// The floor of an arena, with the edge that stops the ship. A board has one of the three.
constexpr bool is_floor(uint32_t model) {
  return model == 0xc5001 || model == 0xc5009 || model == 0xc500a;
}
constexpr Vec ground_half(Vec scale) { return {scale.x * 8.5f, scale.z * 7}; } // m
}
constexpr std::optional<Kind> enemy_kind(uint32_t model, int32_t variant) {
  switch (model) {
  case 0x4002a: return Kind::core;
  case 0x40013: return Kind::infantry;
  case 0x4001a: return Kind::armoured;
  case 0x40014: // variant 1 fires homing missiles
  case 0x4001b: // the same with a shield that turns
    return variant == 1 ? Kind::missile_turret : Kind::turret;
  case 0x40026:
  case 0x40003: return Kind::missile;
  case 0x40011: return Kind::mine;
  case 0x4001c: return Kind::bomb;
  case 0x40015:
  case 0x4002b:
  case 0x4002d: return Kind::block;
  case 0x40012:
  case 0x40016:
  case 0x40017:
  case 0x4001f:
  case 0x40020:
  case 0x40021:
  case 0x40022:
  case 0x40023:
  case 0x40024:
  case 0x40025:
  case 0x40027:
  case 0x40028: return Kind::other;
  default: return std::nullopt;
  }
}
// What a name in the credits is, by its +590.
constexpr std::optional<Kind> credit_kind(int32_t type) {
  switch (type) {
  case 0: return Kind::headline;
  case 1: return Kind::job;
  case 2: return Kind::staff;
  default: return std::nullopt;
  }
}
constexpr const char *kind_name(Kind kind) {
  switch (kind) {
  case Kind::core: return "core";
  case Kind::infantry: return "infantry";
  case Kind::armoured: return "armoured";
  case Kind::turret: return "turret";
  case Kind::missile_turret: return "missile-turret";
  case Kind::missile: return "missile";
  case Kind::mine: return "mine";
  case Kind::bomb: return "bomb";
  case Kind::block: return "block";
  case Kind::headline: return "headline";
  case Kind::job: return "job";
  case Kind::staff: return "staff";
  case Kind::eve: return "eve";
  default: return "other";
  }
}

// What an enemy is and does, beside what the pilot needs.
struct Detail {
  uint32_t model{};
  int32_t variant{}, state{}, move{}, gun{}, aim{}, pattern{}, shot{};
  float reload{}, shot_speed{}; // s, m a frame
  bool shield{}, contact{};     // whether touching it hurts
};
// What the ship opens in the hacks of the story, by holding the interact button on it.
struct Node {
  uint32_t handle{};
  Vec at;
  bool waiting{}; // not opened yet
};
// `details` belongs to `board.enemies`, one for one.
struct Scene {
  Board board;
  float height{}; // of the ship
  std::vector<Detail> details;
  std::vector<Node> nodes;
};

// A clock in the game's table of them, as far as the mod reads it.
struct Clock {
  static constexpr uint32_t size = 0x38;
  int32_t state{}; // 1 in use
  int32_t ended{};
  int32_t hack{}; // 1 for the clock of a hack
  int32_t unknown_c{}, running{};
  float elapsed{}, limit{}, warns_at{}; // s

  bool on() const { return state == 1 && hack == 1; }
  float left() const { return std::max(limit - elapsed, 0.0f); }
  // The ship waits at its start for Neuro's first order, which a human's ship does not. So a clock
  // that has only just begun gets this much more.
  static constexpr float for_first_order = 3;
  bool add_time() {
    if (!on() || ended || elapsed > 0.5f)
      return false;
    limit += for_first_order;
    warns_at += for_first_order;
    return true;
  }
};
static_assert(offsetof(Clock, running) == 0x10 && offsetof(Clock, warns_at) == 0x1c);

// Whether there is more to shoot at than blocks. With nothing else the hack is not a fight, and the
// ship is the human's: the way on may be a place to fly to, which no order can name.
inline bool has_opponents(const Board &board) {
  return std::ranges::any_of(board.enemies, [](const Enemy &enemy) {
    return can_be_attacked(enemy.kind) && enemy.kind != Kind::block;
  });
}

// The enemies of the board, the blocks after all others and the nearest of them first. Some boards
// have more blocks than one message holds, and make them before the core.
inline std::vector<size_t> blocks_last(const Board &board) {
  std::vector<size_t> out(board.enemies.size());
  std::iota(out.begin(), out.end(), size_t{});
  std::ranges::stable_sort(out, {}, [&](size_t i) {
    const Enemy &enemy = board.enemies[i];
    return enemy.kind == Kind::block ? length(enemy.at - board.ship) : -1;
  });
  return out;
}

// The board as it is on the screen: x to the right and z up. On most boards +z is up the
// screen and +x to the left. Some are seen from the other side, a few of the story at an angle.
struct View {
  Vec up{0, 1}; // up the screen, on the board
  Vec right() const { return {-up.z, up.x}; }
  Vec seen(Vec v) const { return {dot(v, right()), dot(v, up)}; }
  Vec on_board(Vec v) const { return right() * v.x + up * v.z; }
};

// Which way on the board is up the screen, by the camera's own up and by the way it looks. Seen
// from straight above only the first has a direction over the ground, from low down the second.
inline std::optional<Vec> up_screen(Vec up, Vec ahead) {
  const float u = std::hypot(up.x, up.z), a = std::hypot(ahead.x, ahead.z);
  const Vec way = u >= a ? up : ahead;
  const float length = std::max(u, a);
  if (!(length > 0.2f && length < 2))
    return std::nullopt;
  return way * (1 / length);
}

// A piece of the game's memory, copied in one read.
template <uint32_t From, uint32_t To> struct Copy {
  std::array<uint8_t, To - From> bytes;
  template <class T, uint32_t At> T get() const {
    static_assert(At >= From && At + sizeof(T) <= To);
    T value;
    memcpy(&value, bytes.data() + (At - From), sizeof(T));
    return value;
  }
};

// The objects on the board. The game keeps every object in one table; a row's handle
// changes when it is used again, so each object is looked up once.
class Objects {
public:
  struct Row {
    uint32_t handle{}, pad{};
    uint64_t entity{};
  };
  static_assert(sizeof(Row) == 16);

  // `read(address, target, size)` copies the game's memory, or returns false.
  template <class Read>
  bool frame(Read read, uint64_t table, uint32_t count, double now, Scene &scene) {
    if (!table || !count || count > 0x10000)
      return false;
    rows_.resize(count);
    known_.resize(count);
    if (!read(table, rows_.data(), count * sizeof(Row)))
      return false;
    scene.board.enemies.clear();
    scene.board.bullets.clear();
    scene.board.walls.clear();
    scene.details.clear();
    scene.nodes.clear();
    floors_.clear();
    ++frame_;
    for (size_t i = 0; i < count; ++i) {
      auto &known = known_[i];
      if ((known.handle != rows_[i].handle || known.entity != rows_[i].entity) && !meet(read, i))
        continue;
      if (known.role == Role::enemy)
        add_enemy(read, known, now, scene);
      else if (known.role == Role::bullet)
        add_bullet(read, known, scene);
      else if (known.role == Role::name)
        add_name(read, known, now, scene);
      else if (known.role == Role::wall)
        add_wall(read, known, scene);
      else if (known.role == Role::floor)
        add_floor(read, known);
      else if (known.role == Role::node)
        add_node(read, known, scene);
      else if (known.role == Role::eve)
        add_eve(read, known, now, scene);
    }
    leave_out_pairs(scene);
    return true;
  }

  // Every object of a model that the last frame saw, by its handle and address.
  template <class Do> void each(uint32_t model, Do what) const {
    for (const auto &known : known_)
      if (known.at && known.model == model)
        what(known.handle, known.at);
  }

  // Whether the ship flies round a tube or a ball. The board is seen from above as a flat one, so
  // there it is wrong: a core on the far side seems to be right below the ship.
  bool round_ground() const {
    return std::ranges::any_of(known_, [](const Known &known) {
      return known.model == model::tube || known.model == model::ball;
    });
  }

  // The arena by its floor: two opposite corners. None where the ship flies on something else, or on
  // several pieces.
  std::optional<std::pair<Vec, Vec>> arena(Vec ship) const {
    if (floors_.size() != 1)
      return std::nullopt;
    const auto &[low, high] = floors_.front();
    const bool on_it = ship.x > low.x && ship.x < high.x && ship.z > low.z && ship.z < high.z;
    return on_it ? std::optional(floors_.front()) : std::nullopt;
  }

private:
  enum class Role : uint8_t { nothing, enemy, bullet, name, wall, floor, node, eve };
  struct Known {
    uint32_t handle{}, model{};
    uint64_t entity{}, at{};
    Role role{Role::nothing};
    std::optional<Vec> last;     // where it was at `when`
    std::optional<float> met_at; // the height it had at first
    double when{};
    Wall wall;
    float top{};
    bool standing{}, moving{}; // a wall
  };

  // Finds out what is in a row. An object without its behavior is asked again.
  template <class Read> bool meet(Read read, size_t i) {
    auto &known = known_[i];
    known = {};
    if (!rows_[i].handle || !rows_[i].entity)
      return false;
    Copy<0x2c, 0x50> entity;
    uint32_t model{};
    if (!read(rows_[i].entity + 0x2c, entity.bytes.data(), entity.bytes.size()) ||
        ((entity.template get<uint32_t, 0x30>() ^ rows_[i].handle) & 0xffffff00))
      return false;
    const auto at = entity.template get<uint64_t, 0x48>();
    if (!at || !read(at + 0x5b8, &model, sizeof(model)) || !model)
      return false;
    known.handle = rows_[i].handle;
    known.entity = rows_[i].entity;
    known.model = model;
    known.at = at;
    known.role = model == model::bullet                               ? Role::bullet
                 : model == model::name                               ? Role::name
                 : model::is_wall(model)                              ? Role::wall
                 : model::is_floor(model)                             ? Role::floor
                 : model == model::node                                ? Role::node
                 : model == model::eve                                 ? Role::eve
                 : enemy_kind(model, 0)                                ? Role::enemy
                                                                       : Role::nothing;
    return true;
  }

  static constexpr bool sane(float value) { return value > -1e4f && value < 1e4f; }
  template <class T> static std::optional<Vec> place(const T &copy) {
    const Vec at{copy.template get<float, 0x50>(), copy.template get<float, 0x58>()};
    return sane(at.x) && sane(at.z) ? std::optional(at) : std::nullopt;
  }

  // How fast it moves, from where it was in the frame before.
  static Vec velocity(Known &known, Vec at, double now) {
    Vec velocity;
    if (known.last && now > known.when) {
      const auto dt = static_cast<float>(now - known.when);
      const Vec v{(at.x - known.last->x) / dt, (at.z - known.last->z) / dt};
      if (std::hypot(v.x, v.z) < 30)
        velocity = v;
    }
    known.last = at;
    known.when = now;
    return velocity;
  }

  // An arena of ab6 has two blocks at exactly the same place. The game draws neither, shots fly
  // through both, and they stay to the end.
  static void leave_out_pairs(Scene &scene) {
    auto &enemies = scene.board.enemies;
    std::vector<bool> paired(enemies.size());
    for (size_t i = 0; i < enemies.size(); ++i)
      for (size_t j = i + 1; j < enemies.size(); ++j)
        if (enemies[i].kind == Kind::block && enemies[j].kind == Kind::block &&
            length(enemies[i].at - enemies[j].at) < 0.01f)
          paired[i] = paired[j] = true;
    for (size_t i = enemies.size(); i-- > 0;)
      if (paired[i]) {
        enemies.erase(enemies.begin() + i);
        scene.details.erase(scene.details.begin() + i);
      }
  }

  template <class Read> void add_enemy(Read read, Known &known, double now, Scene &scene) {
    Copy<0x50, 0x1154> body;
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
      return;
    const auto at = place(body);
    const auto life = body.template get<int32_t, 0x858>();
    const auto state = body.template get<int32_t, 0x670>();
    // 1 it appears, 2 it plays, 3 it is taken away, 4 it dies.
    if (!at || !(body.template get<uint32_t, 0x5c0>() & 1) || (state != 1 && state != 2) ||
        life <= 0)
      return;
    // The twelve blocks of machine hack a11 rise from the board without end, half a metre a
    // frame. Nobody sees or hits them.
    const float height = body.template get<float, 0x54>();
    if (!known.met_at)
      known.met_at = height;
    if (enemy_kind(known.model, 0) == Kind::block && height != *known.met_at &&
        std::abs(height - scene.height) > 2)
      return;
    Copy<0x14c4, 0x14d0> settings;
    Copy<0x3690, 0x3770> live;
    int32_t shield{};
    if (!read(known.at + 0x14c4, settings.bytes.data(), settings.bytes.size()) ||
        !read(known.at + 0x3690, live.bytes.data(), live.bytes.size()) ||
        !read(known.at + 0x3fa0, &shield, sizeof(shield)))
      return;
    Detail detail;
    detail.model = known.model;
    detail.variant = body.template get<int32_t, 0x590>();
    detail.state = state;
    detail.move = live.template get<int32_t, 0x3690>();
    detail.gun = live.template get<int32_t, 0x36e8>();
    detail.pattern = live.template get<int32_t, 0x36ec>();
    detail.aim = live.template get<int32_t, 0x36f0>();
    detail.reload = live.template get<float, 0x3738>();
    detail.shot_speed = live.template get<float, 0x376c>();
    detail.shot = live.template get<int32_t, 0x3740>();
    detail.shield = shield != 0;
    detail.contact = settings.template get<int32_t, 0x14c4>() != 0;

    Enemy enemy;
    enemy.handle = known.handle;
    enemy.kind = enemy_kind(known.model, detail.variant).value_or(Kind::other);
    enemy.at = *at;
    enemy.yaw = body.template get<float, 0x94>();
    enemy.life = life;
    // How near it hurts to touch. A block is as large as it looks.
    enemy.radius =
        0.5f * std::max(body.template get<float, 0x70>(), body.template get<float, 0x78>());
    // The game ignores hits behind a shield, and while this flag is set without the setting.
    enemy.open = state == 2 && !shield &&
                 (!(body.template get<uint32_t, 0x1150>() & 0x10000) ||
                  settings.template get<int32_t, 0x14cc>() != 0);
    enemy.velocity = velocity(known, *at, now);
    scene.board.enemies.push_back(enemy);
    scene.details.push_back(detail);
  }

  template <class Read> void add_name(Read read, Known &known, double now, Scene &scene) {
    Copy<0x50, 0x10ac> body;
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
      return;
    constexpr int32_t flying_in = 0, fighting = 1; // 2 is dying
    constexpr float screen_edge = 7;               // it comes from above
    const auto at = place(body);
    const auto kind = credit_kind(body.template get<int32_t, 0x590>());
    const auto state = body.template get<int32_t, 0x670>();
    const auto life = body.template get<int32_t, 0x858>();
    const float width = body.template get<float, 0x10a8>();
    if (!at || !kind || (state != flying_in && state != fighting) || life <= 0 || !(width >= 0) ||
        width > 100)
      return;
    const auto moves = velocity(known, *at, now);
    if (at->z >= screen_edge)
      return;
    Detail detail;
    detail.model = known.model;
    detail.variant = body.template get<int32_t, 0x590>();
    detail.state = state;
    Enemy enemy;
    enemy.handle = known.handle;
    enemy.kind = *kind;
    enemy.at = *at;
    enemy.velocity = moves;
    enemy.open = state == fighting;
    enemy.life = life;
    // The box that takes the shots, a quarter larger for a headline (5d18c0).
    const float part = *kind == Kind::headline ? 0.625f : 0.5f;
    enemy.half = {width * part, 0.5f * part};
    scene.board.enemies.push_back(enemy);
    scene.details.push_back(detail);
  }

  // The figure of Eve in the hack inside Eve. It is an ordinary machine of the game, and each of
  // its three fights ends when its HP is down to a floor. It fights on for about two seconds then,
  // until it is seen to be beaten.
  template <class Read> static void add_eve(Read read, Known &known, double now, Scene &scene) {
    constexpr int32_t first = 12, last = 14; // later in the scene another one stands and talks
    constexpr int32_t beaten = 0x400, damage = 2; // of one shot
    Copy<0x50, 0x85c> body;
    float unhurt{}; // frames in which nothing hurts it; 2 after every hit
    int32_t guarded{}, floor{};
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()) ||
        !read(known.at + 0x5f28, &unhurt, sizeof(unhurt)) ||
        !read(known.at + 0x2c0c8, &guarded, sizeof(guarded)) ||
        !read(known.at + 0x33a34, &floor, sizeof(floor)))
      return;
    const auto at = place(body);
    const auto variant = body.template get<int32_t, 0x590>();
    const auto action = body.template get<int32_t, 0x670>();
    const auto left = body.template get<int32_t, 0x858>() - std::max(floor, 0);
    if (!at || !(body.template get<uint32_t, 0x5c0>() & 1) || variant < first || variant > last ||
        action == beaten)
      return;
    Enemy enemy;
    enemy.handle = known.handle;
    enemy.kind = Kind::eve;
    enemy.at = *at;
    enemy.yaw = body.template get<float, 0x94>();
    enemy.radius = 0.5f;
    enemy.life = std::max(1, (left + damage - 1) / damage); // hits
    enemy.open = unhurt < 10 && !guarded;
    enemy.velocity = velocity(known, *at, now);
    Detail detail;
    detail.model = known.model;
    detail.variant = variant;
    detail.state = action;
    detail.gun = 1;
    scene.board.enemies.push_back(enemy);
    scene.details.push_back(detail);
  }

  template <class Read> void add_bullet(Read read, Known &known, Scene &scene) {
    constexpr int32_t red = 0x33, black = 0x3d; // the ship's own are 100
    Copy<0x50, 0xe5c> body;
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
      return;
    const auto kind = body.template get<int32_t, 0xdc0>();
    const auto at = place(body);
    constexpr int32_t flying = 1; // 0 waits in the pool, 2 is over
    if (!at || (kind != red && kind != black) || body.template get<int32_t, 0x674>() != flying)
      return;
    const float speed = 60 * body.template get<float, 0xe58>();
    scene.board.bullets.push_back(
        {*at,
         {body.template get<float, 0xdf0>() * speed, body.template get<float, 0xdf8>() * speed},
         body.template get<float, 0xde4>(),
         kind == black});
  }

  template <class Read> void add_wall(Read read, Known &known, Scene &scene) {
    // Most walls stand still: of those, one in eight is read in a frame.
    const bool deadly = known.model == model::deadly_wall;
    if (!known.last || known.moving || deadly || (frame_ + known.handle / 256) % 8 == 0) {
      Copy<0x50, 0x674> body;
      known.standing = false;
      if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
        return;
      const auto at = place(body);
      if (!at)
        return;
      const float yaw = body.template get<float, 0x94>();
      known.moving = known.last && (length(*at - *known.last) > 0.001f ||
                                    std::abs(yaw - known.wall.yaw) > 0.001f);
      known.last = at;
      known.standing = (body.template get<uint32_t, 0x5c0>() & 1) &&
                       body.template get<int32_t, 0x670>() < 3;
      // Half its size, or of the box that hurts.
      const Vec scale{body.template get<float, 0x70>(), body.template get<float, 0x78>()};
      const Vec half = known.model == model::ground ? model::ground_half(scale)
                       : deadly ? scale * 0.42f + Vec{0.35f, 0.35f}
                                : scale * 0.5f;
      known.wall = {*at, half, yaw, deadly};
      known.top = body.template get<float, 0x54>();
    }
    // A piece of the ground as high as the ship is the floor it flies on.
    if (known.standing && (known.model != model::ground || known.top > scene.height + 0.25f))
      scene.board.walls.push_back(known.wall);
  }

  template <class Read> void add_floor(Read read, const Known &known) {
    Copy<0x50, 0x674> body;
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
      return;
    const auto at = place(body);
    if (!at || !(body.template get<uint32_t, 0x5c0>() & 1) ||
        body.template get<int32_t, 0x670>() >= 3)
      return;
    const Vec half =
        model::ground_half({body.template get<float, 0x70>(), body.template get<float, 0x78>()});
    floors_.emplace_back(*at - half, *at + half);
  }

  template <class Read> static void add_node(Read read, const Known &known, Scene &scene) {
    Copy<0x50, 0x674> body;
    if (!read(known.at + 0x50, body.bytes.data(), body.bytes.size()))
      return;
    const auto at = place(body);
    if (at)
      scene.nodes.push_back({known.handle, *at, body.template get<int32_t, 0x670>() == 0});
  }

  std::vector<Row> rows_;
  std::vector<Known> known_;
  std::vector<std::pair<Vec, Vec>> floors_; // two opposite corners of each
  uint32_t frame_{};
};

} // namespace neur::hack
