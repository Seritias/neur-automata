// Moves the player, for tests. Only `build_native.py --move` compiles this:
// the DLL that players get has no such code (scripts/check_wheel.py looks for
// `marker`). probe_hooks.hpp includes it inside probe_live, so it also needs
// `install --probe`. move.hpp holds what can be tested without the game.

namespace mover {
namespace nm = neur::move;

static constexpr char marker[] = "neur-automata can move the player";

// Pl0000's placement 4eaa70 (player, position, euler angles, reset the camera,
// seconds), behind the script function Pl0000.setPosRotResetHap. The game's
// fast travel, its recovery from a fall and its debug camera call it too. It
// resets what depends on the old position, such as the collision sweeps.
using Place = void(WINAPI *)(uintptr_t, const neur::ray::Vec4 *, const neur::ray::Vec4 *, int32_t,
                             float);
// 7bce20 (position): whether the streaming cell there is loaded; 1 indoors.
using GroundLoaded = uint32_t(WINAPI *)(const neur::ray::Vec4 *);
// What the game's own search for the ground after a fall collides with (4e6a20).
static constexpr neur::ray::Filter solid{0, 0xf, 1, 0, 1};

static std::mutex mutex; // guards all below
static nm::Move move;
static uint64_t id{};
static uintptr_t mover_player{};
static uint64_t started{};
static std::string reason;

static std::optional<nm::Point> cast(nm::Point a, nm::Point b) {
  const auto ray = game_ray.load();
  const int pieces = neur::ray::pieces(nm::apart(a, b));
  neur::ray::Vec4 from{a.x, a.y, a.z, 1};
  for (int i = 1; i <= pieces; ++i) {
    const float t = static_cast<float>(i) / static_cast<float>(pieces);
    const neur::ray::Vec4 to{a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t, 1};
    neur::ray::Hit hit{};
    if (ray(&hit, &from, &to, &solid))
      return nm::Point{hit.point.x, hit.point.y, hit.point.z};
    from = to;
  }
  return std::nullopt;
}
static json point_json(nm::Point p) { return json::array({p.x, p.y, p.z}); }

// Why the android cannot be moved now, or null.
static const char *refusal(uintptr_t owner) {
  const auto flags = read_game_flags();
  if (!neur::gameplay_flags(flags))
    return "the game is in a menu, a cutscene, a load or hacking";
  if (neur::flying(flags))
    return "the player is in the flight unit";
  if (peek<uint32_t>(owner + 0x12a68))
    return "9S controls a machine";
  if (peek<uint32_t>(owner + 0x12aec))
    return "the android is riding an animal";
  if (peek<uint32_t>(owner + 0x670) == 0xd3)
    return "the android is in action 0xd3, in which the game places nobody";
  return nullptr;
}

// The player's own input frame, on the game's thread.
static void frame(uintptr_t owner) {
  std::lock_guard<std::mutex> lock(mutex);
  if (move.phase != nm::Phase::loading)
    return;
  const auto *why = owner != mover_player ? "the player was replaced during the move"
                    // teleport.py has given up by then.
                    : now_ms() - started > 90000 ? "the world stood still for too long"
                                                 : refusal(owner);
  if (why) {
    move.phase = nm::Phase::failed;
    reason = why;
    note("move", {{"id", id}, {"phase", "failed"}, {"reason", reason}});
    return;
  }
  std::array<float, 3> at{};
  if (!collision_world_ready() || !read_at(owner + 0x50, at))
    return;
  const neur::ray::Vec4 target{move.order.target.x, move.order.target.y, move.order.target.z, 1};
  const bool loaded = game<GroundLoaded>(build->ground_loaded)(&target) != 0;
  const auto spot = move.step(cast, {at[0], at[1], at[2]}, loaded);
  if (move.phase == nm::Phase::failed)
    reason = move.travelled ? "no place to stand was found there, so the android was taken back"
                            : "no place to stand was found there";
  if (spot) {
    note("move", {{"id", id}, {"phase", nm::phase_name(move.phase)}, {"loaded", loaded},
                  {"from", at}, {"to", point_json(spot->at)}, {"yaw", spot->yaw},
                  {"clear_way", spot->clear_way}});
    const neur::ray::Vec4 position{spot->at.x, spot->at.y, spot->at.z, 1};
    const neur::ray::Vec4 angles{0, spot->yaw, 0, 1};
    game<Place>(build->place_player)(owner, &position, &angles, 1, 0);
  }
}

static json refuse(std::string why) { return {{"ok", false}, {"error", std::move(why)}}; }
static json start(const json &request) {
  const auto to = request.value("to", json());
  const auto stop = request.value("stop", json(0));
  if (!to.is_array() || to.size() != 3 || !to[0].is_number() || !to[1].is_number() ||
      !to[2].is_number() || !stop.is_number())
    return refuse("expected \"to\": [x, y, z] and \"stop\": metres");
  const nm::Order order{{to[0], to[1], to[2]}, stop};
  if (!nm::sane(order.target) || !(order.stop >= 0 && order.stop <= 1000))
    return refuse("the target or the distance is out of range");
  for (const auto &function : neur::code::player_placement)
    if (!code_matches(build->*function.site, function.bytes))
      return refuse("the game's placement code is not the expected one");
  if (!game_ray.load())
    return refuse("the collision ray is not available; see neur-automata-native.log");
  const auto owner = player.load();
  std::array<float, 3> at{};
  if (!owner || !read_at(owner + 0x50, at))
    return refuse("no player in the game");
  if (const auto *why = refusal(owner))
    return refuse(why);
  std::lock_guard<std::mutex> lock(mutex);
  move.start(order, {at[0], at[1], at[2]});
  mover_player = owner;
  started = now_ms();
  reason.clear();
  ++id;
  note("move", {{"id", id}, {"phase", "start"}, {"from", at}, {"target", to}, {"stop", stop}});
  return {{"ok", true}, {"id", id}};
}
static json state() {
  std::lock_guard<std::mutex> lock(mutex);
  json out{{"ok", true}, {"id", id}, {"phase", nm::phase_name(move.phase)},
           {"frames", move.frames}, {"places", move.places}, {"travelled", move.travelled}};
  if (move.spot) {
    out["spot"] = point_json(move.spot->at);
    out["clear_way"] = move.spot->clear_way;
  }
  if (!reason.empty())
    out["reason"] = reason;
  return out;
}

} // namespace mover
