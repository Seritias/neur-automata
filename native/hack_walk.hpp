#pragma once

#include "hack_board.hpp"
#include "hack_walk_maps.hpp"
#include <functional>
#include <map>
#include <set>

// The ship in a hack of the story that is larger than one arena. Neuro says which way it takes
// or which node it opens; this flies there and stops where there is something to decide again.
// It tells only what the picture has shown.
namespace neur::hack {

struct WalkOrder {
  bool open{};   // a node, else a way
  uint32_t id{}; // the node's handle, or Exit::id
  bool operator==(const WalkOrder &) const = default;
};

struct WalkView {
  enum class State { fresh, flown, dead_end, blocked };
  // A blocked way opens when what stands across it is gone: walls, a gate, a door.
  struct Exit {
    uint32_t id{};
    int side{}; // of eight, clockwise from up the screen
    State state{State::fresh};
    bool leads_on{}; // flown, and it leads back to a place with a fresh one
    bool can_open{}; // blocked by nothing but blocks that the ship can shoot away
    // Once the picture has shown all of it: how far the ship flies to its end, and what is there
    // when the state does not say it. The end is where the ship stops.
    std::optional<float> metres{};
    bool fork{};
    uint32_t node{}; // the handle of one that waits where no other way leads off
  };
  struct Sighting {
    uint32_t handle{};
    Vec at;
    bool in_sight{}, in_reach{}; // no blocks shut the ship in elsewhere
    std::optional<float> metres{}; // to fly, when the picture has shown a whole way there
  };
  std::vector<Exit> ways;       // from the fork, else from where the ship is
  std::optional<Vec> fork;      // the place ahead that the ways lead from, once it is in sight
  std::optional<float> to_fork; // as for a node
  std::vector<Sighting> nodes;  // that the picture has shown and that still wait
  bool node_here{};             // one of them is in the place that the ship is at
  uint32_t opened{};            // counts them
  std::set<uint32_t> enemies;   // handles of those that the picture shows, or
  std::map<uint32_t, Vec> remembered; // has shown at this place since the ship is shut in with them
  std::vector<Vec> red;         // the red blocks that it shows; touching one costs a life
  bool shut{};                  // blocks stand across every way out of the place the ship is at
  bool arena{};                 // and enemies are in there with it
  bool cores{};                 // the hack is won when every core is destroyed
  bool arriving{};              // the ship has just got to a room where a fight may start
  bool cut_short{};             // her last order ended because blocks shut its way
};

class Walk {
public:
  // Whether the ship's body can go straight from one point to another.
  using Line = std::function<bool(Vec, Vec)>;

  explicit Walk(const WalkMap &map) : map_(&map), next_(map.points.size()) {
    for (const auto &[a, b] : map.edges)
      next_[a].push_back(b), next_[b].push_back(a),
          stretches_.emplace(std::minmax<int>(a, b), Stretch{});
    for (int place = 1; middle(place) >= 0; ++place)
      find_ways(place);
  }

  void give(std::optional<WalkOrder> order) {
    cut_short_ = false;
    turn_to(order);
  }
  // Someone else flies the ship meanwhile. The order stands, and the way is looked for anew.
  void pause() {
    route_.clear();
    careful_ = false;
    held_ = 0;
  }
  bool busy() const { return order_.has_value(); }
  // What holds the ship is about to go.
  void wait() { pushed_ = 0; }
  // The ship was destroyed and is put back somewhere. What it has seen stays known.
  void restart() {
    give({});
    last_place_ = 0;
    way_ = -1;
    shut_ = false;
  }

  // Looks from time to time which doors are shut.
  void try_doors(double now, const Line &line) {
    if (!line || (now >= tried_ && now < tried_ + 0.25))
      return;
    tried_ = now;
    doors_.clear();
    for (const auto &[a, b] : map_->doors)
      if (const Vec along = point(b) - point(a); !line(point(a), point(b)))
        doors_.push_back({(point(a) + point(b)) * 0.5f, {1, 0.1f}, std::atan2(along.x, along.z)});
  }

  // Once a frame, whoever flies: what the picture shows and which ways were flown.
  void look(const Scene &scene, const View &view) {
    const Vec ship = scene.board.ship;
    view_ = view;
    ship_ = ship;
    now_ = scene.board.now;
    if (trail_.empty() || length(ship - trail_.back()) > 0.5f) {
      if (!trail_.empty() && length(ship - trail_.back()) > 3) // put somewhere else
        trail_.clear();
      if (trail_.size() == 60)
        trail_.erase(trail_.begin());
      trail_.push_back(ship);
    }
    here_ = where(ship);
    if (here_.place) {
      if (here_.place != last_place_ && way_ >= 0 && joins(way_, last_place_, here_.place))
        flown_.insert(way_);
      last_place_ = here_.place;
      if (fight_waits(here_.place))
        entered_ = scene.board.now, centred_ = {};
      if (!centred_ && length(at(here_.place) - ship_) < 1)
        centred_ = scene.board.now;
      been_.insert(here_.place);
      way_ = -1;
    } else {
      way_ = here_.way;
    }
    for (auto &[ends, stretch] : stretches_)
      show(stretch, point(ends.first), point(ends.second));
    // One that starts a fight counts as open at once, and may wait again when the fight is lost.
    const auto waits = [&](const Known &old) {
      return std::ranges::any_of(scene.nodes, [&](const Node &node) {
        return node.handle == old.handle && node.waiting && length(node.at - old.at) < 1;
      });
    };
    std::erase_if(open_, [&](const Known &old) {
      if (waits(old))
        nodes_.push_back(old);
      return waits(old);
    });
    // Shut in, the ship has only the nodes of this place left. One of them can be a little out of
    // the picture, and there would be nothing to order.
    for (const auto &node : scene.nodes)
      if (node.waiting && !known(node.handle))
        if (const int place = where(node.at).place;
            in_sight(node.at) || (shut_ && place && place == last_place_))
          nodes_.push_back({node.handle, node.at, place});
    std::erase_if(nodes_, [&](const Known &old) {
      if (!waits(old))
        open_.push_back(old);
      return !waits(old);
    });
    std::set<uint32_t> enemies;
    std::map<uint32_t, Vec> remembered;
    for (const auto &enemy : scene.board.enemies) {
      const bool seen = enemies_.contains(enemy.handle);
      const auto old = remembered_.find(enemy.handle);
      if (in_sight(enemy.at, seen ? lost_sight : 0))
        enemies.insert(enemy.handle);
      else if (arena_ && enemy.kind != Kind::block && inside(*arena_, enemy.at) &&
               (seen || (old != remembered_.end() && !in_sight(old->second))))
        remembered.emplace(enemy.handle, seen ? enemy.at : old->second);
    }
    enemies_ = std::move(enemies);
    remembered_ = std::move(remembered);
    red_.clear();
    for (const auto &wall : scene.board.walls)
      if (wall.deadly && in_sight(wall.at))
        red_.push_back(wall.at);
    find_blocks(scene.board);
    arena_ = nullptr;
    for (const auto &room : map_->rooms)
      if (shut_ && inside(room, ship) &&
          std::ranges::any_of(scene.board.enemies, [&](const Enemy &enemy) {
            return can_be_attacked(enemy.kind) && enemy.kind != Kind::block && inside(room, enemy.at);
          }))
        arena_ = &room;
  }
  // The room in which blocks have shut the ship in with enemies, or null.
  const Room *arena() const { return arena_; }
  // Where she knows an enemy to be: where the picture shows it, or last did in this room.
  std::optional<Vec> knows(const Enemy &enemy) const {
    if (enemies_.contains(enemy.handle))
      return enemy.at;
    const auto old = remembered_.find(enemy.handle);
    return old == remembered_.end() ? std::nullopt : std::optional(old->second);
  }
  // Whether there is something here that she can order, or the ship is still busy with an order. In
  // a room with enemies she can always move it.
  bool leaves_a_choice() const {
    const auto seen = view();
    return busy() || seen.arena || seen.arriving || !seen.enemies.empty() ||
           std::ranges::any_of(seen.nodes, &WalkView::Sighting::in_reach) ||
           std::ranges::any_of(seen.ways, [](const WalkView::Exit &way) {
             return way.state != WalkView::State::blocked || way.can_open;
           });
  }

  // How to fly this frame. Without an order the ship stands. In a fight, and past red blocks,
  // the pilot flies it, and this only leads the way.
  Control step(float seconds, const Line &line, bool fight = false) {
    Control control;
    short_of_a_block();
    if (order_ && arrived(fight))
      order_.reset();
    const auto goal = order_ ? this->goal() : std::nullopt;
    if (!goal) {
      cut_short_ = cut_short_ || (order_ && shut_off());
      order_.reset();
      return control;
    }
    if (arriving() && !arena_ && !order_->open && here_.place &&
        end_of(order_->id) != here_.place) { // her order has to wait for the fight
      const Vec way = at(here_.place) - ship_;
      control.stick = way * (1 / std::max({length(way), ship_speed * seconds, 1e-6f}));
      pause();
      pushed_ = 0;
      return control;
    }
    feel(seconds, line, fight);
    if (route_.empty())
      plan(*goal, line);
    if (at_ + 1 < route_.size() &&
        (length(route_[at_] - ship_) < 0.2f || (!careful_ && line(ship_, route_[at_ + 1]))))
      ++at_;
    const Vec way = route_[at_] - ship_;
    control.stick = way * (1 / std::max({length(way), ship_speed * seconds, 1e-6f}));
    if (length(way) > 0.1f)
      control.yaw = std::atan2(way.x, way.z);
    control.hold = order_->open && std::max(std::abs(goal->x - ship_.x),
                                            std::abs(goal->z - ship_.z)) < node_reach;
    pushed_ = control.hold ? 0 : length(control.stick) * ship_speed * seconds;
    before_ = ship_;
    return control;
  }

  // Where the ship flies next on its way, while it is on one. At most as far as the board reaches.
  std::optional<Vec> next() const {
    if (!order_ || at_ >= route_.size())
      return std::nullopt;
    const Vec way = route_[at_] - ship_;
    return ship_ + way * std::min(1.f, 15 / std::max(length(way), 1e-6f));
  }

  WalkView view() const {
    WalkView out;
    int place = here_.place;
    if (const int ahead = this->ahead();
        !place && ahead && shown(ahead) && !fight_waits(ahead)) {
      place = ahead;
      out.fork = at(ahead);
    }
    if (place)
      out.ways = exits(place);
    else if (here_.way >= 0)
      out.ways = both_ends(here_.way);
    out.opened = static_cast<uint32_t>(open_.size());
    const auto far = flights();
    if (out.fork)
      out.to_fork = known_flight(far[static_cast<size_t>(middle(place))]);
    for (const auto &node : nodes_)
      out.nodes.push_back({node.handle, node.at, in_sight(node.at), within_reach(node),
                           flight_to(node, far)});
    out.node_here = here_.place && node_at(here_.place);
    out.enemies = enemies_;
    out.remembered = remembered_;
    out.red = red_;
    out.shut = shut_;
    out.arena = arena_ != nullptr;
    out.cores = map_->cores;
    out.arriving = arriving();
    out.cut_short = cut_short_ && !order_;
    return out;
  }

private:
  static constexpr float node_reach = 0.4f; // m; the game takes the button within 0.5 m
  static constexpr double fight_starts = 1.5; // s after the ship has got to the middle of a room
  static constexpr double longest_wait = 4;   // s for that, and to get to the middle
  static constexpr float same_block = 0.4f; // m that one moves at most from frame to frame
  static constexpr float lost_sight = 3; // m out of the picture until an enemy is not told any more
  struct Known {
    uint32_t handle{};
    Vec at;
    int place{};
  };
  struct Way {
    std::array<int, 2> ends{};
    std::vector<int> points; // from the first end's middle to the second's
  };
  struct Where {
    int place{};
    int way{-1};
  };
  // Something that stands across a line: where it enters it and leaves it, 0 to 1.
  struct Block {
    float in{}, out{};
    bool soft{}; // the ship can shoot it away
    bool shown{};
    float middle() const { return (in + out) / 2; }
  };
  // What the picture has shown of the line between two points, a piece at a time.
  struct Stretch {
    std::vector<bool> seen{};
    bool whole{};
    std::vector<Block> blocks{}; // that stand there now, also those that it has not shown yet
  };

  // --- The map

  Vec point(int i) const { return map_->points[static_cast<size_t>(i)].at; }
  int place_of(int i) const { return map_->points[static_cast<size_t>(i)].place; }
  int middle(int place) const {
    const auto found = std::ranges::find(map_->points, place, &MapPoint::place);
    return found == map_->points.end() ? -1 : static_cast<int>(found - map_->points.begin());
  }
  Vec at(int place) const { return point(middle(place)); }
  bool joins(int way, int a, int b) const {
    const auto &ends = ways_[static_cast<size_t>(way)].ends;
    return ends == std::array{a, b} || ends == std::array{b, a};
  }

  // How far each point is from the nearest of `starts`, and by which it is reached. `open`
  // says whether the way may go on from one point to the next.
  struct Reach {
    std::vector<float> far;
    std::vector<int> by;
  };
  template <class Open>
  Reach reach(const std::vector<std::pair<int, float>> &starts, Open open) const {
    Reach out{std::vector<float>(next_.size(), 1e9f), std::vector<int>(next_.size(), -1)};
    std::set<std::pair<float, int>> edge;
    for (const auto &[i, far] : starts) {
      out.far[static_cast<size_t>(i)] = far;
      edge.insert({far, i});
    }
    while (!edge.empty()) {
      const auto [far, i] = *edge.begin();
      edge.erase(edge.begin());
      for (const int to : next_[static_cast<size_t>(i)]) {
        const float then = far + length(point(to) - point(i));
        auto &best = out.far[static_cast<size_t>(to)];
        if (then >= best || !open(i, to))
          continue;
        edge.erase({best, to});
        best = then;
        out.by[static_cast<size_t>(to)] = i;
        edge.insert({then, to});
      }
    }
    return out;
  }

  // The ways from this place to those with a higher number, past no third one.
  // Two ways between the same two places share no part.
  void find_ways(int from) {
    for (int to = from + 1; middle(to) >= 0; ++to)
      for (std::set<std::pair<int, int>> used;;) {
        const auto found = reach({{middle(from), 0.f}}, [&](int a, int b) {
          return (place_of(a) == 0 || place_of(a) == from || place_of(a) == place_of(b)) &&
                 !used.contains({a, b});
        });
        if (found.by[static_cast<size_t>(middle(to))] < 0)
          break;
        Way way{{from, to}, {}};
        for (int i = middle(to); i >= 0; i = found.by[static_cast<size_t>(i)]) {
          if (!way.points.empty())
            used.insert({i, way.points.front()});
          way.points.insert(way.points.begin(), i);
        }
        ways_.push_back(std::move(way));
      }
  }

  static float off(Vec p, Vec a, Vec b) {
    const Vec along = b - a;
    const float part = dot(p - a, along) / std::max(dot(along, along), 1e-6f);
    return length(p - a - along * std::clamp(part, 0.f, 1.f));
  }
  // The place that something is at, or the way it is on.
  Where where(Vec at) const {
    Where out;
    float place = 1e9f, way = 1e9f;
    for (size_t i = 0; i < map_->points.size(); ++i)
      if (const float far = length(at - map_->points[i].at);
          map_->points[i].place && far < place)
        place = far, out.place = map_->points[i].place;
    for (const auto &[a, b] : map_->edges)
      if (place_of(a) && place_of(a) == place_of(b))
        if (const float far = off(at, point(a), point(b)); far < place)
          place = far, out.place = place_of(a);
    for (size_t w = 0; w < ways_.size(); ++w)
      for (size_t i = 0; i + 1 < ways_[w].points.size(); ++i) {
        const int a = ways_[w].points[i], b = ways_[w].points[i + 1];
        if (place_of(a) && place_of(a) == place_of(b))
          continue;
        if (const float far = off(at, point(a), point(b)); far < way)
          way = far, out.way = static_cast<int>(w);
      }
    if (place <= way + 0.5f)
      out.way = -1;
    else
      out.place = 0;
    return out;
  }

  static bool inside(const Room &room, Vec at) { return length(at - room.at) < room.half * 1.1f; }

  // --- Blocks across a way

  // Finds what stands across the lines: walls, whatever they are in the picture, and blocks that
  // the ship can shoot away. Each counts once the picture has shown it, or when nothing leads out
  // of the place any more.
  void find_blocks(const Board &board) {
    Board solid, soft;
    for (const auto &wall : board.walls)
      if (!wall.deadly)
        solid.walls.push_back(wall);
    for (const auto &enemy : board.enemies) // in a room the ship flies round them
      if (enemy.kind == Kind::block &&
          std::ranges::none_of(map_->rooms, [&](const Room &room) { return inside(room, enemy.at); }))
        soft.enemies.push_back(enemy);
    solid.walls.insert(solid.walls.end(), doors_.begin(), doors_.end());
    solid_.read(solid, 0);
    Walls shootable;
    shootable.read(soft, 0);
    for (auto &[ends, stretch] : stretches_) {
      const Vec a = point(ends.first), way = point(ends.second) - a;
      const auto before = std::exchange(stretch.blocks, {});
      const auto add = [&](const Walls &walls, bool shoot) {
        walls.through(a, a + way, [&](float in, float out) {
          Block block{in, out, shoot, in_sight(a + way * in) || in_sight(a + way * out)};
          block.shown = block.shown || std::ranges::any_of(before, [&](const Block &old) {
            return old.shown && old.soft == shoot &&
                   std::abs(old.middle() - block.middle()) * length(way) < same_block;
          });
          stretch.blocks.push_back(block);
        });
      };
      add(solid_, false);
      add(shootable, true);
    }
    const auto leads = leading_from(last_place_);
    std::vector<Block *> nearest;
    for (const uint32_t id : leads)
      if (Block *block = first_solid(id))
        nearest.push_back(block);
    shut_ = !leads.empty() && nearest.size() == leads.size();
    if (shut_)
      for (Block *block : nearest)
        block->shown = true;
  }
  // The first one on a way that the ship cannot shoot away, shown or not. Null for none.
  Block *first_solid(uint32_t id) {
    const auto points = towards(id);
    for (size_t i = 0; i + 1 < points.size(); ++i) {
      const bool up = points[i] < points[i + 1];
      Block *first = nullptr;
      for (auto &block : stretches_.at(std::minmax(points[i], points[i + 1])).blocks)
        if (!block.soft && (!first || (block.middle() < first->middle()) == up))
          first = &block;
      if (first)
        return first;
    }
    return nullptr;
  }
  // Whether the picture has shown something across the line from one point to the next, from the
  // ship on or anywhere.
  bool barred(int a, int b, bool soft, bool from_ship) const {
    const float ship = from_ship ? part_flown(a, b) : 0;
    return std::ranges::any_of(stretches_.at(std::minmax(a, b)).blocks, [&](const Block &block) {
      return block.shown && block.soft == soft &&
             (a < b ? block.middle() : 1 - block.middle()) >= ship;
    });
  }
  // The same for all of a way, from the ship on when it is on it.
  bool barred(uint32_t id, bool soft) const {
    const auto points = towards(id);
    const int way = static_cast<int>(id / 2);
    bool from_ship = here_.way == way;
    size_t i = 0;
    if (from_ship)
      i = id % 2 ? static_cast<size_t>(near_on(way))
                 : points.size() - 2 - static_cast<size_t>(near_on(way));
    for (; i + 1 < points.size(); ++i, from_ship = false)
      if (barred(points[i], points[i + 1], soft, from_ship))
        return true;
    return false;
  }
  bool cut_off(uint32_t id) const { return barred(id, false); }
  // Whether blocks that the ship can shoot away stand between it and that end of a way that it has
  // not flown yet.
  bool behind_blocks(uint32_t id) const {
    return !flown_.contains(static_cast<int>(id / 2)) && barred(id, true);
  }
  bool within_reach(const Known &node) const { return !shut_ || node.place == last_place_; }

  // --- What the picture shows

  bool in_sight(Vec at, float more = 0) const {
    Sight sight = map_->sight;
    for (const auto &zone : map_->zones)
      if (ship_.z >= zone.from_z)
        sight = zone.sight;
    const Vec off = view_.seen(at - ship_);
    return std::abs(off.x) <= sight.side + more && off.z <= sight.up + more &&
           off.z >= -sight.down - more;
  }
  void show(Stretch &stretch, Vec a, Vec b) const {
    if (stretch.whole)
      return;
    if (stretch.seen.empty())
      stretch.seen.resize(static_cast<size_t>(length(b - a)) + 2);
    const auto last = static_cast<float>(stretch.seen.size() - 1);
    for (size_t i = 0; i < stretch.seen.size(); ++i)
      if (!stretch.seen[i])
        stretch.seen[i] = in_sight(a + (b - a) * (static_cast<float>(i) / last));
    stretch.whole = std::ranges::count(stretch.seen, false) == 0;
  }
  // Where the ship is on the line from one point to the next, 0 to 1.
  float part_flown(int a, int b) const {
    const Vec way = point(b) - point(a);
    return std::clamp(dot(ship_ - point(a), way) / std::max(dot(way, way), 1e-6f), 0.f, 1.f);
  }
  // Whether the picture has shown the line from one point to the next, from the ship on or all.
  bool seen(int a, int b, bool from_ship = false) const {
    const auto &stretch = stretches_.at(std::minmax(a, b));
    if (stretch.whole || !from_ship)
      return stretch.whole;
    const float part = part_flown(a, b);
    const size_t last = stretch.seen.size() - 1;
    for (size_t i = 0; i <= last; ++i)
      if (static_cast<float>(i) >= part * static_cast<float>(last) &&
          !stretch.seen[a < b ? i : last - i])
        return false;
    return true;
  }
  // Whether she can know everything that leads off from a place.
  bool known_place(int place) const {
    return been_.contains(place) || std::ranges::all_of(stretches_, [&](const auto &entry) {
             const auto &[ends, stretch] = entry;
             return stretch.whole || place_of(ends.first) != place ||
                    place_of(ends.second) != place;
           });
  }
  // How far the ship flies to each point by ways that the picture has shown.
  std::vector<float> flights() const {
    std::vector<std::pair<int, float>> starts;
    const auto start = [&](int i) { starts.push_back({i, length(point(i) - ship_)}); };
    if (here_.place) {
      for (size_t i = 0; i < map_->points.size(); ++i)
        if (map_->points[i].place == here_.place)
          start(static_cast<int>(i));
    } else if (here_.way >= 0) {
      const auto &points = ways_[static_cast<size_t>(here_.way)].points;
      const auto near = static_cast<size_t>(near_on(here_.way));
      const int a = points[near], b = points[near + 1];
      if (seen(b, a, true) && !barred(b, a, false, true))
        start(a);
      if (seen(a, b, true) && !barred(a, b, false, true))
        start(b);
    }
    return reach(starts, [&](int a, int b) { return seen(a, b) && !barred(a, b, false, false); })
        .far;
  }
  static std::optional<float> known_flight(float far) {
    return far < 1e9f ? std::optional(far) : std::nullopt;
  }
  std::optional<float> flight_to(const Known &node, const std::vector<float> &far) const {
    if (node.place && node.place == here_.place)
      return length(node.at - ship_);
    float best = 1e9f;
    for (size_t i = 0; i < far.size(); ++i)
      if (map_->points[i].place == node.place)
        best = std::min(best, far[i] + length(node.at - map_->points[i].at));
    return known_flight(best);
  }
  const Known *known(uint32_t handle) const {
    const auto found = std::ranges::find(nodes_, handle, &Known::handle);
    return found == nodes_.end() ? nullptr : &*found;
  }
  bool node_at(int place) const {
    return std::ranges::any_of(nodes_, [&](const Known &node) { return node.place == place; });
  }
  bool shown(int place) const {
    return in_sight(at(place)) || std::ranges::any_of(nodes_, [&](const Known &node) {
             return node.place == place && in_sight(node.at);
           });
  }
  std::vector<uint32_t> leading_from(int place) const {
    std::vector<uint32_t> out;
    for (uint32_t w = 0; w < ways_.size(); ++w)
      for (uint32_t end = 0; end < 2; ++end)
        if (ways_[w].ends[1 - end] == place)
          out.push_back(w * 2 + end);
    return out;
  }
  // The place that the ship flies to, if there is something to decide. 0 for none.
  int ahead() const {
    if (!order_)
      return 0;
    const Known *node = known(order_->id);
    const int place = !order_->open ? end_of(order_->id) : node ? node->place : 0;
    return node_at(place) || leading_from(place).size() > 2 ? place : 0;
  }
  // In a room that the ship has not been in yet a fight starts a moment after it gets there. It
  // stops there first: with an order for the way beyond it would be gone before the enemy comes.
  bool fight_waits(int place) const {
    return !been_.contains(place) && std::ranges::any_of(map_->rooms, [&](const Room &room) {
      return inside(room, at(place));
    });
  }
  // Whether the ship has just got to such a room and the fight may still start.
  bool arriving() const {
    const double since = now_ - entered_;
    return since < fight_starts || (!arena_ && since < longest_wait &&
                                    (!centred_ || now_ - *centred_ < fight_starts));
  }
  bool stops(int place) const { return leading_from(place).size() != 2 || node_at(place); }
  int end_of(uint32_t id) const { return ways_[id / 2].ends[id % 2]; }

  // Whether the ship takes the next way by itself at a place with nothing to decide. Not back to
  // where it came from, in a ring.
  bool flies_on(uint32_t id, uint32_t next) const {
    return end_of(next) != end_of(id ^ 1) && !cut_off(next) && !behind_blocks(next);
  }
  // The points of a way in the order in which the ship flies it.
  std::vector<int> towards(uint32_t id) const {
    auto points = ways_[id / 2].points;
    if (id % 2 == 0)
      std::ranges::reverse(points);
    return points;
  }

  // Where the ship stops on a way, through places with nothing to decide, and how far that is.
  // None while the picture has not shown all of it.
  struct End {
    int place{};
    float metres{};
  };
  std::optional<End> follow(uint32_t id, bool from_ship) const {
    End out;
    std::set<int> passed; // no place twice
    for (uint32_t on = id;; from_ship = false) {
      const auto points = towards(on);
      out.place = end_of(on);
      size_t first = 0;
      if (from_ship && here_.place) { // from anywhere in the room straight to its door
        const auto far = [&](size_t i) { return length(point(points[i]) - ship_); };
        while (place_of(points[first + 1]) == here_.place)
          ++first;
        out.metres = far(first);
      } else if (from_ship) {
        const auto near = static_cast<size_t>(near_on(static_cast<int>(on / 2)));
        first = on % 2 ? near + 1 : points.size() - 1 - near;
        if (!seen(points[first - 1], points[first], true))
          return std::nullopt;
        out.metres = length(point(points[first]) - ship_);
      }
      for (size_t i = first; i + 1 < points.size(); ++i) {
        if (!seen(points[i], points[i + 1]))
          return std::nullopt;
        out.metres += length(point(points[i + 1]) - point(points[i]));
      }
      if (!known_place(out.place))
        return std::nullopt;
      if (stops(out.place) || !passed.insert(out.place).second)
        return out;
      const auto leads = leading_from(out.place);
      const uint32_t next = leads[0] / 2 == on / 2 ? leads[1] : leads[0];
      if (!flies_on(on, next))
        return out;
      on = next;
    }
  }
  // Whether nothing new is at the end of a way, though the ship may not have flown it.
  bool known_end(const std::optional<End> &end) const {
    return end && (been_.contains(end->place) || leading_from(end->place).size() == 1);
  }

  WalkView::Exit exit(uint32_t id, bool from_ship) const {
    using State = WalkView::State;
    const int end = end_of(id);
    if (cut_off(id))
      return {id, 0, State::blocked};
    // The way that the ship is on counts as flown before it has got to the end. The blocks that
    // may be left behind it do not matter: she has to know which end she comes from.
    const int way = static_cast<int>(id / 2);
    const bool back = way == way_ && end == last_place_;
    if (!back && behind_blocks(id))
      return {id, 0, State::blocked, false, true};
    const auto stop = follow(id, from_ship);
    WalkView::Exit out{id, 0, State::fresh};
    if (stop)
      out.metres = stop->metres;
    if (leading_from(stop ? stop->place : end).size() == 1 && (stop || been_.contains(end))) {
      out.state = State::dead_end;
    } else if (back || flown_.contains(way) || known_end(stop)) {
      out.state = State::flown;
      out.leads_on = leads_on(id);
    } else if (stop) {
      const auto node = std::ranges::find(nodes_, stop->place, &Known::place);
      out.fork = leading_from(stop->place).size() > 2;
      out.node = out.fork || node == nodes_.end() ? 0 : node->handle;
    }
    return out;
  }
  // Whether the ship has been at a place on that side from which a way leads that is new to her.
  bool leads_on(uint32_t id) const {
    const int from = ways_[id / 2].ends[1 - id % 2];
    std::set<int> seen{from};
    std::vector<int> next{end_of(id)};
    while (!next.empty()) {
      const int place = next.back();
      next.pop_back();
      if (!been_.contains(place) || !seen.insert(place).second)
        continue;
      for (const uint32_t on : leading_from(place)) {
        if (end_of(on) == from || cut_off(on))
          continue;
        if (behind_blocks(on) ||
            (!flown_.contains(static_cast<int>(on / 2)) && !known_end(follow(on, false))))
          return true;
        next.push_back(end_of(on));
      }
    }
    return false;
  }
  // The ways that lead from a place, each by the side on which it leaves.
  std::vector<WalkView::Exit> exits(int place) const {
    std::vector<WalkView::Exit> out;
    std::vector<Vec> leaves;
    for (const uint32_t id : leading_from(place)) {
      const auto points = towards(id);
      const auto outside =
          std::ranges::find_if(points, [&](int i) { return place_of(i) != place; });
      out.push_back(exit(id, place == here_.place));
      leaves.push_back(point(*outside) - at(place));
    }
    name_sides(out, leaves);
    return out;
  }
  // Between which two points of a way the ship is: this one and the next.
  int near_on(int way) const {
    const auto &points = ways_[static_cast<size_t>(way)].points;
    size_t near = 0;
    for (size_t i = 0; i + 1 < points.size(); ++i)
      if (off(ship_, point(points[i]), point(points[i + 1])) <
          off(ship_, point(points[near]), point(points[near + 1])))
        near = i;
    return static_cast<int>(near);
  }
  std::vector<WalkView::Exit> both_ends(int way) const {
    const auto &points = ways_[static_cast<size_t>(way)].points;
    const auto near = static_cast<size_t>(near_on(way));
    const auto id = static_cast<uint32_t>(way) * 2;
    std::vector<WalkView::Exit> out{exit(id, true), exit(id + 1, true)};
    const Vec along = point(points[near + 1]) - point(points[near]);
    name_sides(out, {along * -1, along});
    return out;
  }
  // No two get the same side. The one that points straightest at its side is named first, and
  // each takes the nearest that is left.
  void name_sides(std::vector<WalkView::Exit> &ways, const std::vector<Vec> &leaves) const {
    std::vector<float> turns;
    std::multimap<float, size_t> order;
    for (size_t i = 0; i < ways.size(); ++i) {
      const Vec seen = view_.seen(leaves[i]);
      turns.push_back(std::atan2(seen.x, seen.z) / 0.7853982f);
      order.emplace(std::abs(turns[i] - std::round(turns[i])), i);
    }
    std::set<int> left{0, 1, 2, 3, 4, 5, 6, 7};
    for (const auto &[_, i] : order) {
      ways[i].side = *std::ranges::min_element(left, {}, [&](int side) {
        return std::abs(std::remainder(turns[i] - static_cast<float>(side), 8.f));
      });
      left.erase(ways[i].side);
    }
  }

  // --- Flying

  // Where the order leads. None for a node that no longer waits, a way that does not exist, and
  // what the ship cannot get to.
  std::optional<Vec> goal() const {
    if (order_->open) {
      const Known *node = known(order_->id);
      return node && within_reach(*node) ? std::optional(node->at) : std::nullopt;
    }
    return order_->id < ways_.size() * 2 && !cut_off(order_->id)
               ? std::optional(at(end_of(order_->id)))
               : std::nullopt;
  }
  // Whether blocks are what keeps the ship from its goal. Else the node there is open, or the ship
  // is in the place already and the blocks are behind it.
  bool shut_off() const {
    return order_->open ? known(order_->id) != nullptr
                        : order_->id < ways_.size() * 2 && end_of(order_->id) != here_.place;
  }
  void turn_to(std::optional<WalkOrder> order) {
    order_ = order;
    pause();
  }
  // The way beyond the next place turned out to be blocked: the ship still flies to that place,
  // where she can choose another.
  void short_of_a_block() {
    if (!order_ || order_->open || order_->id >= ways_.size() * 2 || here_.place || here_.way < 0 ||
        here_.way == static_cast<int>(order_->id / 2) || !cut_off(order_->id))
      return;
    const int before = end_of(order_->id ^ 1);
    for (const uint32_t end : {0u, 1u})
      if (const uint32_t on = static_cast<uint32_t>(here_.way) * 2 + end;
          end_of(on) == before && !cut_off(on))
        return cut_short_ = true, turn_to(WalkOrder{false, on});
  }
  // Whether a way is flown. At a place with nothing to decide the ship takes the next one. In a
  // fight an enemy may stand in the middle of the place, so anywhere in it will do.
  bool arrived(bool fight) {
    if (order_->open || order_->id >= ways_.size() * 2)
      return false;
    const int end = end_of(order_->id);
    if (fight ? here_.place != end : length(at(end) - ship_) > 0.3f)
      return false;
    if (stops(end))
      return true;
    for (const uint32_t id : leading_from(end))
      if (id / 2 != order_->id / 2) {
        if (!flies_on(order_->id, id))
          return true;
        turn_to(WalkOrder{false, id});
        break;
      }
    return false;
  }

  // A ship that is held although the way looked free flies from point to point. In a fight it is
  // the pilot that flies, and a dodge may have taken it behind a corner.
  void feel(float seconds, const Line &line, bool fight) {
    const bool off = fight ? at_ < route_.size() && !line(ship_, route_[at_])
                           : pushed_ > 0.02f && length(ship_ - before_) < 0.2f * pushed_;
    held_ = off ? held_ + seconds : 0;
    if (held_ > 0.4f) {
      route_.clear();
      careful_ = !fight;
      held_ = 0;
    }
  }

  void plan(Vec goal, const Line &line) {
    at_ = 0;
    route_.clear();
    const Vec from = line(ship_, goal) ? ship_ : back_to_the_map(line);
    if (order_->open) {
      if (careful_ || !line(from, goal)) {
        std::vector<std::pair<int, float>> ends;
        for (size_t i = 0; i < next_.size(); ++i)
          if (const float far = length(goal - map_->points[i].at);
              far < 15 && line(goal, map_->points[i].at))
            ends.push_back({static_cast<int>(i), far});
        lead_to(from, ends, line);
      }
      route_.push_back(goal);
      return;
    }
    const auto points = towards(order_->id);
    // It joins the way at the farthest point in sight, or when careful at the nearest.
    std::multimap<float, size_t> order;
    for (size_t i = 0; i < points.size(); ++i)
      order.emplace(careful_ ? length(point(points[i]) - from) : -static_cast<float>(i), i);
    for (const auto &[_, first] : order)
      if (line(from, point(points[first]))) {
        for (size_t i = first; i < points.size(); ++i)
          route_.push_back(point(points[i]));
        return;
      }
    // Nothing of the way is in sight, so the ship is elsewhere and first flies to its start.
    const bool on_it = here_.way == static_cast<int>(order_->id / 2);
    lead_to(from, {{on_it ? points.back() : points.front(), 0.f}}, line);
    for (size_t i = 1; !on_it && i < points.size(); ++i)
      route_.push_back(point(points[i]));
    if (route_.empty())
      route_.push_back(goal);
  }
  // A fight can leave the ship in a corner from which it sees nothing of the map. It flies back the
  // way it came then, to where it does. Returns the place to plan from.
  Vec back_to_the_map(const Line &line) {
    const auto sees = [&](Vec at, float most) {
      return std::ranges::any_of(map_->points, [&](const MapPoint &p) {
        return length(p.at - at) < most && line(at, p.at);
      });
    };
    if (!sees(ship_, 1e9f))
      for (size_t i = trail_.size(); i-- > 0;)
        if (sees(trail_[i], 12)) {
          route_.assign(trail_.rbegin(), trail_.rend() - static_cast<std::ptrdiff_t>(i));
          return trail_[i];
        }
    return ship_;
  }
  // Puts the shortest way to one of `ends` on the route.
  void lead_to(Vec from, const std::vector<std::pair<int, float>> &ends, const Line &line) {
    const auto found = reach(
        ends, [&](int a, int b) { return solid_.clear(point(a), point(b), 0); });
    std::multimap<float, int> order;
    for (size_t i = 0; i < next_.size(); ++i)
      if (found.far[i] < 1e9f) {
        const float far = length(map_->points[i].at - from);
        order.emplace(careful_ ? far : far + found.far[i], static_cast<int>(i));
      }
    for (const auto &[far, i] : order)
      if (line(from, point(i))) {
        for (int k = i; k >= 0; k = found.by[static_cast<size_t>(k)])
          route_.push_back(point(k));
        return;
      }
  }

  const WalkMap *map_;
  std::vector<std::vector<int>> next_; // the points each point is joined to
  std::vector<Way> ways_;
  std::map<std::pair<int, int>, Stretch> stretches_; // by its points, the lower first
  std::set<int> flown_, been_; // ways and places
  std::vector<Vec> trail_; // where the ship has been, the last 30 m
  double now_{}, entered_{-1e9};  // s; when the ship last got to a room that was new
  std::optional<double> centred_; // and to its middle
  std::vector<Known> nodes_, open_;
  std::set<uint32_t> enemies_;
  std::map<uint32_t, Vec> remembered_;
  std::vector<Vec> red_;
  Walls solid_; // what stands now and cannot be shot away
  std::vector<Wall> doors_; // that are shut
  double tried_{-1};       // when they were looked at
  bool shut_{}, cut_short_{};
  const Room *arena_{};
  View view_;
  Vec ship_;
  Where here_;
  int last_place_{}, way_{-1}; // the place it was at last, and the way it has taken since
  std::optional<WalkOrder> order_;
  std::vector<Vec> route_;
  size_t at_{}; // where on it the ship flies to
  bool careful_{};
  float held_{}, pushed_{}; // s without moving, m it should have moved
  Vec before_;
};

} // namespace neur::hack
