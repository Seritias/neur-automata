#pragma once

#include "hack_board.hpp"
#include <numbers>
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
  bool leased(uint64_t now) const { return now < expires; }
};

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

// What a frame of the minigame says about who may fly.
struct Moment {
  uint64_t now{};
  int32_t stage{};
  bool dying{};     // the ship was destroyed; the board may start again
  bool steerable{}; // seen from above, with the aim free
  View view{};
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
                                  std::string_view distance) {
  Order order;
  if (what == "attack") {
    order.attack = true;
    order.far = distance == "far";
    for (const auto kind : {Kind::core, Kind::infantry, Kind::armoured, Kind::turret,
                            Kind::missile_turret, Kind::mine, Kind::bomb, Kind::block,
                            Kind::headline, Kind::job, Kind::staff})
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
    if (!on_ || m.stage != status_.stage || (dying_ && !m.dying)) {
      on_ = true;
      ++status_.number;
      status_.stage = m.stage;
      pilot_ = {}; // her order was for the board before
    }
    dying_ = m.dying;
  }
  // Once a frame, before the ship moves. Empty while the human flies.
  std::optional<Control> frame(const Scene &scene, const Moment &m, const ShipLease &lease) {
    meet(m);
    status_.hers = lease.leased(m.now) && !status_.taken && m.steerable;
    status_.entry.reset();
    status_.no_damage_for.reset();
    if (!status_.hers)
      return std::nullopt;
    if (status_.orders != lease.orders) {
      status_.orders = lease.orders;
      auto list = lease.board == status_.number ? lease.list : std::vector<Order>{};
      for (auto &order : list)
        order.place = m.view.on_board(order.place);
      pilot_.give(std::move(list));
    }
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
    status_.orders.reset();
    status_.entry.reset();
    status_.no_damage_for.reset();
  }
  const Status &status() const { return status_; }

private:
  Pilot pilot_;
  Status status_;
  bool on_{}, dying_{}, key_down_{};
};

// The ship turns half the way to where it should point in a frame of the game, and at most
// 15 degrees, as it does by the human's stick.
inline float turned(float from, float to, float frames) {
  constexpr float pi = std::numbers::pi_v<float>;
  const float way = std::remainder(to - from, 2 * pi) * std::min(0.5f * frames, 1.0f);
  const float most = frames * pi / 12;
  return std::remainder(from + std::clamp(way, -most, most), 2 * pi);
}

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
