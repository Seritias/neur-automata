#pragma once

#include "hack_walk.hpp"
#include <string_view>

// Who flies the ship of a hacking minigame or of ending E, and by which orders.
namespace neur::hack {

// The bridge's word on the ship. A lease of its own, because the Pod's ends as soon as a
// hack starts.
struct ShipLease {
  uint64_t expires{};
  uint64_t board{};  // Status::number of the board she wrote the list for
  uint64_t orders{}; // counts her lists
  std::vector<Order> list;
  std::optional<WalkOrder> walk{}; // in a larger space, before the list
  bool leased(uint64_t now) const { return now < expires; }
};

// What a frame of the minigame says about who may fly.
struct Moment {
  uint64_t now{};
  int32_t stage{};
  bool dying{};     // the ship was destroyed; the board may start again
  bool steerable{}; // seen from above, with the aim free
  View view{};
  Walk::Line line{}; // empty when the walls cannot be asked
  Vec ship{};
  bool touched{}; // the human moves a stick or presses a button
};

struct Status {
  uint64_t number{}; // counts the boards, and every restart of one
  int32_t stage{};
  bool hers{}, taken{}; // `taken`: F8 gave the ship to the human
  std::optional<uint64_t> orders;
  std::optional<int> entry;
  std::optional<double> no_damage_for;
};

constexpr float hurt_radius = 0.05f; // m, of the ship; its body is larger

// An entry of her list as the bridge writes it. None for one this adapter does not know.
inline std::optional<Order> order(std::string_view what, std::string_view target,
                                  std::string_view tactic) {
  Order order;
  if (what == "attack") {
    order.attack = true;
    order.tactic = tactic == "far"     ? Tactic::far
                   : tactic == "flank" ? Tactic::flank
                                       : Tactic::close;
    for (const auto kind : {Kind::core, Kind::infantry, Kind::armoured, Kind::turret,
                            Kind::missile_turret, Kind::mine, Kind::bomb, Kind::block,
                            Kind::headline, Kind::job, Kind::staff, Kind::eve})
      if (target == kind_name(kind)) {
        order.kind = kind;
        return order;
      }
    return std::nullopt;
  }
  if (what != "move")
    return std::nullopt;
  constexpr float part = 0.6f; // of the half arena
  if (target.starts_with("north"))
    order.place.z = part;
  else if (target.starts_with("south"))
    order.place.z = -part;
  if (target.ends_with("east"))
    order.place.x = part;
  else if (target.ends_with("west"))
    order.place.x = -part;
  return order;
}

class Flight {
public:
  // Counts the board when it is a new one.
  void meet(const Moment &m) {
    const auto *map = walk_map(m.stage, m.ship);
    const bool other = !on_ || m.stage != status_.stage;
    // A stage with a map can have arenas too: from the one to the other is another board.
    if (other || map != map_ || (dying_ && !m.dying)) {
      on_ = true;
      ++status_.number;
      status_.stage = m.stage;
      pilot_ = {}; // her order was for the board before
      core_seen_ = hers_until_touched_ = false;
      gap_.reset();
      if (other)
        walk_.reset();
      else if (walk_)
        walk_->restart();
    }
    dying_ = m.dying;
    map_ = map;
  }
  // Once a frame, before the ship moves. Empty while the human flies.
  std::optional<Control> frame(const Scene &scene, const Moment &m, const ShipLease &lease) {
    meet(m);
    if (map_ && !walk_ && m.line)
      walk_.emplace(*map_);
    const bool walks = map_ && walk_;
    if (walks) {
      walk_->try_doors(scene.board.now, m.line);
      walk_->look(scene, m.view);
    }
    // In a larger space nobody can fly it while the walls cannot be asked. With nothing to order
    // the human can fly on: the map may be wrong there.
    status_.hers = lease.leased(m.now) && !status_.taken && m.steerable && (!map_ || m.line) &&
                   (!walks || !scene.board.bullets.empty() || walk_->leaves_a_choice());
    status_.entry.reset();
    status_.no_damage_for.reset();
    const bool core = std::ranges::any_of(
        scene.board.enemies, [](const Enemy &enemy) { return enemy.kind == Kind::core; });
    core_seen_ |= core;
    if (core)
      gap_.reset();
    else if (core_seen_)
      look_for_gap(scene.board);
    if (!status_.hers) {
      // The bridge gives the ship back when the last core of an arena is gone. The bullets in the
      // air still hit, and the human cannot know that second in advance: until they fly, the pilot
      // goes on without an order. With no enemy left it only gets out of the way of bullets, and
      // flies on where walls have gone: the hack is not over then.
      hers_until_touched_ = hers_until_touched_ && core_seen_ && !core && !status_.taken &&
                            m.steerable && !m.touched;
      if (hers_until_touched_) {
        status_.hers = true;
        status_.orders.reset(); // a list for a later core is given anew
        // Given anew in every frame, so it has no time limit.
        const auto on = way_on(scene.board);
        pilot_.give(on ? std::vector{*on} : std::vector<Order>{});
        return pilot_.step(scene.board);
      }
      if (walk_)
        walk_->pause();
      return std::nullopt;
    }
    hers_until_touched_ = !map_;
    const bool given = status_.orders != lease.orders;
    status_.orders = lease.orders;
    if (given) {
      const bool current = lease.board == status_.number;
      auto list = current ? lease.list : std::vector<Order>{};
      for (auto &order : list)
        order.place = m.view.on_board(order.place);
      pilot_.give(std::move(list));
      if (walk_)
        walk_->give(current ? lease.walk : std::nullopt);
    }
    if (walks)
      return walk(scene.board, m.line);
    const auto control = pilot_.step(scene.board);
    status_.entry = pilot_.entry();
    status_.no_damage_for = pilot_.no_damage_for();
    return control;
  }
  // Whether F8 is down, at any time while a hack runs. The ship does not move before a board
  // begins or in the pause menu, and the key counts there too. The human has the ship over all
  // boards of the hack, until a second press.
  void key(bool down) {
    status_.taken = status_.taken != (down && !key_down_);
    key_down_ = down;
  }
  // The hack is over: the next one is Neuro's to fly again.
  void end() {
    on_ = false;
    status_.taken = status_.hers = false;
  }
  // Another bridge counts its lists anew.
  void forget_orders() {
    pilot_.give({});
    if (walk_)
      walk_->give({});
    status_.orders.reset();
    status_.entry.reset();
    status_.no_damage_for.reset();
  }
  const Status &status() const { return status_; }
  // What she knows of a larger space; none in an arena.
  std::optional<WalkView> walk() const {
    return map_ && walk_ ? std::optional(walk_->view()) : std::nullopt;
  }

private:
  // Where walls have gone since the last core was destroyed.
  struct Gap {
    std::vector<Wall> walls; // as they stood then
    std::optional<Vec> from; // where the ship was when the first of them went
    Vec middle;              // of those that went
  };
  void look_for_gap(const Board &board) {
    if (!gap_) {
      gap_ = Gap{board.walls, {}, {}};
      return;
    }
    if (board.walls.size() >= gap_->walls.size()) // some only move
      return;
    Vec sum;
    float gone = 0;
    for (const auto &old : gap_->walls)
      if (std::ranges::none_of(board.walls, [&](const Wall &wall) {
            return length(wall.at - old.at) < 0.5f;
          }))
        sum = sum + old.at, ++gone;
    if (!gone)
      return;
    if (!gap_->from)
      gap_->from = board.ship;
    gap_->middle = sum * (1 / gone);
  }
  // A move through the gap and on.
  std::optional<Order> way_on(const Board &board) const {
    if (!gap_ || !gap_->from || board.low.x >= board.high.x)
      return std::nullopt;
    constexpr float past = 8; // m
    const Vec goal = gap_->middle + unit(gap_->middle - *gap_->from) * past;
    const Vec off = goal - (board.low + board.high) * 0.5f, half = (board.high - board.low) * 0.5f;
    return Order{.place = {off.x / half.x, off.z / half.z}};
  }

  static constexpr float red_near = 12; // m
  // In a larger space the pilot fights whatever the picture shows, and while her order is a way
  // or a node it flies there under fire. Red blocks take the pilot too. With neither the ship
  // flies the way alone, and shoots away the blocks that stand in it.
  Control walk(const Board &all, const Walk::Line &line) {
    Board board = all;
    std::erase_if(board.enemies, [&](const Enemy &enemy) { return !walk_->knows(enemy); });
    for (auto &enemy : board.enemies)
      enemy.at = *walk_->knows(enemy);
    if (const Room *room = walk_->arena()) {
      board.low = room->at - Vec{room->half, room->half};
      board.high = room->at + Vec{room->half, room->half};
    } else if (board.low.x < board.high.x) { // the pilot's cells grow with the board
      constexpr float around = 19.5f; // m
      board.low = {std::max(board.low.x, board.ship.x - around),
                   std::max(board.low.z, board.ship.z - around)};
      board.high = {std::min(board.high.x, board.ship.x + around),
                    std::min(board.high.z, board.ship.z + around)};
    }
    // Shut in with an enemy that is out of the picture, she looks for it with orders to move.
    const bool fight = walk_->arena() || !board.bullets.empty() ||
                       std::ranges::any_of(board.enemies, [&](const Enemy &enemy) {
                         return enemy.kind != Kind::block;
                       }) ||
                       std::ranges::any_of(board.walls, [&](const Wall &wall) {
                         return wall.deadly && length(wall.at - board.ship) < red_near;
                       });
    const float seconds = static_cast<float>(board.now - walked_);
    walked_ = board.now;
    auto control = walk_->step(std::clamp(seconds, 0.f, 0.1f), line, fight);
    const bool walks = walk_->busy();
    const auto next = walk_->next();
    if (fight) {
      const bool hold = control.hold;
      control = pilot_.step(board, next);
      control.hold = hold;
      status_.entry = pilot_.entry();
      status_.no_damage_for = pilot_.no_damage_for();
    } else if (const Enemy *block = next ? Pilot::block_before(board, board.ship, *next)
                                       : nullptr) {
      const Vec to = block->at - board.ship;
      control.yaw = std::atan2(to.x, to.z);
      control.aim = block->handle;
      control.fire = true;
      walk_->wait();
    }
    if (walks)
      status_.entry = 0;
    return control;
  }

  Pilot pilot_;
  std::optional<Walk> walk_;
  double walked_{}; // when it last flew
  Status status_;
  const WalkMap *map_{}; // of where the ship is; null in an arena
  bool on_{}, dying_{}, key_down_{};
  bool core_seen_{};       // on this board
  std::optional<Gap> gap_; // once its last core is gone
  bool hers_until_touched_{};
};

// The arena as rays from the ship found it: the rectangle on whose edges all of them end.
// None when it has another shape.
inline std::optional<std::pair<Vec, Vec>> arena(const std::vector<Vec> &edge) {
  if (edge.size() < 4)
    return std::nullopt;
  Vec low = edge[0], high = edge[0];
  for (const auto &p : edge) {
    low = {std::min(low.x, p.x), std::min(low.z, p.z)};
    high = {std::max(high.x, p.x), std::max(high.z, p.z)};
  }
  constexpr float close_by = 0.1f;
  for (const auto &p : edge)
    if (std::min({p.x - low.x, high.x - p.x, p.z - low.z, high.z - p.z}) > close_by)
      return std::nullopt;
  return std::pair{low, high};
}

// What an enemy does, in the bridge's words.
inline std::vector<const char *> traits(Kind kind, const Detail &d) {
  std::vector<const char *> out;
  if (kind == Kind::block)
    return out;
  if (kind == Kind::headline)
    return {"shoots-all-around"};
  if (kind == Kind::job || kind == Kind::staff)
    return {"shoots"};
  constexpr int32_t chase = 6, hectic_chase = 7, stalk = 8, angle_chase = 12, missile = 6;
  if (d.move == chase || d.move == hectic_chase || d.move == stalk || d.move == angle_chase)
    out.push_back("follows");
  else if (d.move)
    out.push_back("moves");
  constexpr std::array patterns{"shoots", "shoots-three", "shoots-four-ways", "shoots-wide",
                                "shoots-all-around"};
  if (d.gun && d.shot == missile)
    out.push_back("shoots-missiles");
  else if (d.gun)
    out.push_back(patterns[d.pattern >= 0 && d.pattern < 5 ? static_cast<size_t>(d.pattern) : 0]);
  if (kind == Kind::mine || kind == Kind::bomb)
    out.push_back("explodes");
  return out;
}

} // namespace neur::hack
