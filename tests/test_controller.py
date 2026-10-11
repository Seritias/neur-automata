from niero.context import render_combat
from niero.controller import Controller
from niero.models import Capabilities, Enemy, PodFeedback, Snapshot
from niero.neuro import actions


def scene(**updates):
    fields = dict(
        session="room1",
        seq=1,
        source="simulator",
        mode="world",
        location="Test room",
        player="2B",
        player_hp=700,
        player_max_hp=1000,
        human_target="a",
        program_name="Laser",
        program_ready=True,
        capabilities=Capabilities(fire=True, independent_target=True, program=True, light=True),
        enemies=[
            Enemy(
                id="a",
                name="Small machine",
                kind="machine",
                hp=1000,
                max_hp=1000,
                distance=5.0,
                hostile=True,
                visible=True,
                attacking_player=False,
            ),
            Enemy(
                id="b",
                name="Ranged machine",
                kind="machine",
                hp=200,
                max_hp=1000,
                distance=9.0,
                attacking_player=True,
                hostile=True,
                visible=True,
            ),
        ],
    )
    fields.update(updates)
    return Snapshot(**fields)


def test_pod_focus_does_not_change_human_lock():
    controller = Controller()
    snapshot = scene()
    controller.observe(snapshot)
    assert controller.execute("pod_focus", {"target": "b"}, snapshot).success
    for _ in range(20):
        command = controller.control(snapshot, True)
        assert command.fire and command.target == "b"
        assert snapshot.human_target == "a"


def test_target_despawn_holds_without_silent_retarget():
    controller = Controller()
    snapshot = scene()
    controller.observe(snapshot)
    controller.execute("pod_focus", {"target": "b"}, snapshot)
    snapshot.enemies.pop()
    assert not controller.control(snapshot, True).fire
    assert controller.order.strategy == "hold"
    assert not controller.execute("pod_focus", {"target": "b"}, snapshot).success


def test_disconnect_pause_and_scene_change_release():
    for update in ({"mode": "paused"}, {"session": "room2"}, {"human_override": True}):
        controller = Controller()
        snapshot = scene()
        controller.observe(snapshot)
        controller.execute("pod_order", {"order": "nearest"}, snapshot)
        command = controller.control(scene(**update), True)
        assert not command.takeover and not command.fire
    controller = Controller()
    snapshot = scene()
    controller.observe(snapshot)
    controller.execute("pod_order", {"order": "nearest"}, snapshot)
    assert not controller.control(snapshot, False).takeover


def test_capability_gates_and_friendly_exclusion():
    controller = Controller()
    snapshot = scene(capabilities=Capabilities(fire=True))
    controller.observe(snapshot)
    assert not controller.execute("pod_focus", {"target": "b"}, snapshot).success
    assert not controller.execute("pod_order", {"order": "nearest"}, snapshot).success
    assert controller.execute("pod_order", {"order": "human"}, snapshot).success
    assert controller.control(snapshot, True).fire
    assert not controller.execute("pod_light", {"on": True}, snapshot).success
    snapshot = scene()
    snapshot.enemies[1].hostile = False
    assert not controller.execute("pod_focus", {"target": "b"}, snapshot).success


def test_program_is_one_request_until_matching_activation_observed():
    controller = Controller()
    snapshot = scene()
    controller.observe(snapshot)
    controller.execute("pod_order", {"order": "nearest"}, snapshot)
    assert controller.execute("pod_program", {}, snapshot).success
    assert not controller.execute("pod_program", {}, snapshot).success
    assert controller.control(snapshot, True).program_nonce == 1
    snapshot.program_ready = False
    assert controller.program_observed(snapshot) is None
    assert controller.control(snapshot, True).program_nonce == 1
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot) == "Laser activated."
    assert controller.control(snapshot, True).program_nonce == 0


def test_repeated_pause_is_idempotent_and_scene_change_releases():
    controller = Controller()
    snapshot = scene(scene="arena-a")
    controller.observe(snapshot)
    controller.execute("pod_order", {"order": "nearest"}, snapshot)
    command = controller.control(scene(scene="arena-b"), True)
    assert not command.takeover and not command.fire
    controller.control(scene(mode="paused"), True)
    revision = controller.revision
    for _ in range(30):
        assert not controller.control(scene(mode="paused"), True).takeover
    assert controller.revision == revision


def test_passive_and_unknown_creatures_require_explicit_provocation():
    snapshot = scene()
    snapshot.enemies[0].hostile = None
    snapshot.enemies[0].visible = None
    snapshot.enemies[1].hostile = False
    controller = Controller(frozenset({"provoke"}))
    controller.observe(snapshot)
    assert controller.execute("pod_order", {"order": "nearest"}, snapshot).success
    assert not controller.control(snapshot, True).fire
    assert not controller.execute("pod_focus", {"target": "a"}, snapshot).success
    assert controller.execute("pod_engage", {"target": "b"}, snapshot).success
    assert controller.control(snapshot, True).target == "b"
    assert controller.execute("pod_engage", {"target": "a"}, snapshot).success
    assert controller.control(snapshot, True).target == "a"
    assert controller.control(snapshot, True).fire
    snapshot.enemies[0].visible = False
    assert not controller.control(snapshot, True).fire
    assert not controller.execute("pod_engage", {"target": "a"}, snapshot).success
    snapshot.enemies[0].visible = None
    assert controller.execute("pod_engage", {"target": "a"}, snapshot).success
    snapshot.enemies[0].hp = 0
    assert not controller.control(snapshot, True).fire


def test_aggressive_target_becoming_passive_stops_focus_and_automatic_fire():
    snapshot = scene()
    controller = Controller()
    controller.observe(snapshot)
    assert controller.execute("pod_focus", {"target": "a"}, snapshot).success
    assert controller.control(snapshot, True).fire
    snapshot.enemies[0].hostile = False
    assert not controller.control(snapshot, True).fire
    assert controller.order.strategy == "hold"


def test_follow_human_uses_native_aim_and_loss_of_independent_aim_releases_focus():
    snapshot = scene(human_target=None)
    controller = Controller()
    controller.observe(snapshot)
    assert controller.execute("pod_order", {"order": "human"}, snapshot).success
    command = controller.control(snapshot, True)
    assert command.fire and command.target is None
    controller.execute("pod_focus", {"target": "a"}, snapshot)
    snapshot.capabilities.independent_target = False
    assert not controller.control(snapshot, True).fire


def test_randy_uses_real_target_ids_and_provocation_is_opt_in():
    snapshot = scene()
    snapshot.enemies[0].hostile = None
    disclosed_rows = render_combat(snapshot, Controller())[1]
    normal = actions(snapshot, frozenset(), randy=True, disclosed_rows=disclosed_rows)
    focus = next(a for a in normal if a["name"] == "pod_focus")
    assert focus["schema"]["properties"]["target"]["enum"] == ["b"]
    assert all(a["name"] != "pod_engage" for a in normal)
    optional = actions(snapshot, frozenset({"provoke"}), randy=True, disclosed_rows=disclosed_rows)
    engage = next(a for a in optional if a["name"] == "pod_engage")
    assert engage["schema"]["properties"]["target"]["enum"] == ["a", "b"]
    real = actions(snapshot, frozenset({"provoke"}))
    assert (
        "enum"
        not in next(a for a in real if a["name"] == "pod_engage")["schema"]["properties"]["target"]
    )


def test_weakest_uses_absolute_remaining_hp_instead_of_percentage():
    snapshot = scene(
        enemies=[
            Enemy(
                id="nearly-dead",
                name="Machine",
                hp=10,
                max_hp=50,
                distance=12,
                hostile=True,
                visible=True,
            ),
            Enemy(
                id="large-hurt",
                name="Machine",
                hp=200,
                max_hp=210,
                distance=4,
                hostile=True,
                visible=True,
            ),
            Enemy(
                id="low-ratio",
                name="Machine",
                hp=200,
                max_hp=1000,
                distance=2,
                hostile=True,
                visible=True,
            ),
            Enemy(
                id="high-ratio",
                name="Machine",
                hp=40,
                max_hp=50,
                distance=20,
                hostile=True,
                visible=True,
            ),
        ]
    )
    controller = Controller()
    controller.observe(snapshot)
    assert controller.execute("pod_order", {"order": "weakest"}, snapshot).success
    assert controller.choose_target(snapshot) == "nearly-dead"
    snapshot.enemies.pop(0)
    assert controller.choose_target(snapshot) == "high-ratio"
