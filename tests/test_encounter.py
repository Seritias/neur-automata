from niero.context import combat, render_combat
from niero.controller import Controller
from niero.models import Capabilities, CreatureCounts, Enemy, Snapshot
from niero.neuro import actions


def make_snapshot(enemies, **updates):
    data = dict(
        session="crowd",
        seq=1,
        source="simulator",
        mode="world",
        location="Arena",
        player="2B",
        player_hp=700,
        player_max_hp=1000,
        capabilities=Capabilities(fire=True, independent_target=True),
        enemies=enemies,
    )
    data.update(updates)
    return Snapshot(**data)


def creature(id, *, aggressive=True, distance=5, hp=100, targetable=True, visible=None):
    return Enemy(
        id=id,
        name="Machine",
        kind="machine",
        distance=distance,
        hp=hp,
        max_hp=200,
        hostile=aggressive,
        targetable=targetable,
        visible=visible,
    )


def row_ids(message):
    return {
        line.split("[")[1].split("]")[0]
        for line in message.splitlines()
        if "]:" in line and "aggro=" in line
    }


def test_large_encounter_uses_native_totals_and_bounds_details_and_randy_targets():
    enemies = [creature(f"a-{i:03}", aggressive=True, distance=i + 1) for i in range(50)]
    enemies.extend(creature(f"p-{i:03}", aggressive=False, distance=i + 1) for i in range(40))
    enemies.extend(creature(f"u-{i:03}", aggressive=None, distance=i + 1) for i in range(38))
    snapshot = make_snapshot(
        enemies,
        nearby_counts=CreatureCounts(aggressive=95, passive=81, unknown=47),
    )
    controller = Controller(frozenset({"provoke"}))
    message = combat(snapshot, controller)
    shown = row_ids(message)

    assert len(shown) == 7
    assert "Nearby: aggro=yes 95, aggro=no 81, aggro=? 47." in message
    assert "Not shown: 90 hostiles, 80 passive, 46 unknown." in message
    assert len(message) <= 1100

    disclosed_rows = render_combat(snapshot, controller)[1]
    registered = actions(snapshot, controller.extras, randy=True, disclosed_rows=disclosed_rows)
    target_ids = {}
    for action in registered:
        if action["name"] in ("pod_focus", "pod_engage"):
            ids = action["schema"]["properties"]["target"]["enum"]
            assert set(ids) <= shown
            target_ids[action["name"]] = set(ids)
    assert all(target_id.startswith("a-") for target_id in target_ids["pod_focus"])
    assert any(target_id.startswith("p-") for target_id in target_ids["pod_engage"])
    assert any(target_id.startswith("u-") for target_id in target_ids["pod_engage"])
    assert target_ids["pod_engage"] & shown


def test_focus_and_controller_target_are_pinned_with_deterministic_shortlist():
    enemies = [creature(f"a-{i}", aggressive=True, distance=i + 1, hp=100 + i) for i in range(20)]
    snapshot = make_snapshot(enemies)
    controller = Controller()
    controller.order = controller.order.model_copy(update={"strategy": "weakest", "focus": "a-19"})
    message, rows = render_combat(snapshot, controller)
    ids = {enemy.id for enemy in rows}

    assert "a-19" in ids
    assert controller.choose_target(snapshot) in ids
    assert len(ids) == 5
    assert row_ids(message) == ids


def test_default_shortlist_keeps_nearest_and_lowest_hp_aggressors():
    enemies = [
        creature("near", aggressive=True, distance=1, hp=180),
        creature("weak", aggressive=True, distance=40, hp=10),
        creature("middle", aggressive=True, distance=5, hp=200),
    ]
    snapshot = make_snapshot(enemies)
    controller = Controller()
    message, rows = render_combat(snapshot, controller)

    assert {enemy.id for enemy in rows} == {"near", "weak", "middle"}
    assert {"near", "weak"} <= row_ids(message)


def test_human_lock_is_visible_in_crowd_without_changing_passive_aggression():
    enemies = [creature(f"a-{i}", distance=i + 1) for i in range(50)]
    enemies.append(creature("human-passive", aggressive=False, distance=79))
    snapshot = make_snapshot(enemies, human_target="human-passive")
    controller = Controller(frozenset({"provoke"}))
    controller.observe(snapshot)
    assert controller.execute("pod_order", {"order": "nearest"}, snapshot).success
    message, rows = render_combat(snapshot, controller)

    assert len(rows) <= 7 and len(message) <= 1100
    human_row = next(line for line in message.splitlines() if "[human-passive]" in line)
    assert "aggro=no" in human_row and "human=yes" in human_row
    assert controller.choose_target(snapshot) == "a-0"
    registered = actions(snapshot, controller.extras, randy=True, disclosed_rows=rows)
    focus = next(a for a in registered if a["name"] == "pod_focus")
    engage = next(a for a in registered if a["name"] == "pod_engage")
    assert "human-passive" not in focus["schema"]["properties"]["target"]["enum"]
    assert "human-passive" in engage["schema"]["properties"]["target"]["enum"]


def test_unknown_human_lock_does_not_become_an_automatic_target():
    snapshot = make_snapshot(
        [creature("human-unknown", aggressive=None)], human_target="human-unknown"
    )
    controller = Controller()
    controller.observe(snapshot)
    for strategy in ("nearest", "weakest", "protect"):
        assert controller.execute("pod_order", {"order": strategy}, snapshot).success
        assert not controller.control(snapshot, connected=True).fire
    message, rows = render_combat(snapshot, controller, limit=360)
    assert len(message) <= 360
    assert row_ids(message) == {row.id for row in rows}
    assert "aggro=? t=yes v=? human=yes." in message


def test_missing_or_out_of_range_human_lock_does_not_invent_a_context_row():
    for enemies in ([], [creature("lost", distance=81)], [creature("lost", hp=0)]):
        message, rows = render_combat(make_snapshot(enemies, human_target="lost"), Controller())
        assert "human=yes" not in message and not rows


def test_small_context_budget_keeps_complete_rows_and_randy_ids_match_disclosure():
    enemies = [creature(f"id-{i}", aggressive=True, distance=i + 1) for i in range(12)]
    snapshot = make_snapshot(enemies, objective="Long objective " * 5)
    controller = Controller()
    message, rows = render_combat(snapshot, controller, limit=360)

    assert len(message) <= 360
    assert all(
        line.endswith(".") for line in message.splitlines() if "]:" in line and "aggro=" in line
    )
    assert row_ids(message) == {enemy.id for enemy in rows}
    registered = actions(snapshot, frozenset(), randy=True, disclosed_rows=rows)
    focus = next(action for action in registered if action["name"] == "pod_focus")
    assert set(focus["schema"]["properties"]["target"]["enum"]) <= row_ids(
        combat(snapshot, controller)
    )


def test_randy_ids_follow_rows_that_fit_at_maximum_context_field_lengths():
    enemies = [
        creature(f"target-{i:02}-{'x' * 70}", aggressive=True, distance=i + 1) for i in range(12)
    ]
    enemies = [enemy.model_copy(update={"name": "Machine " * 10}) for enemy in enemies]
    snapshot = make_snapshot(
        enemies,
        location="L" * 120,
        objective="Objective " * 24,
    )
    controller = Controller()
    message = combat(snapshot, controller)
    rows = row_ids(message)
    _, disclosed_rows = render_combat(snapshot, controller)
    registered = actions(snapshot, frozenset(), randy=True, disclosed_rows=disclosed_rows)
    focus = next(action for action in registered if action["name"] == "pod_focus")
    ids = set(focus["schema"]["properties"]["target"]["enum"])

    assert len(message) <= 1100
    assert rows
    assert ids <= rows


def test_randy_target_actions_do_not_fall_back_to_undelivered_current_rows():
    snapshot = make_snapshot([creature("new", aggressive=False, distance=2)])
    controller = Controller(frozenset({"provoke"}))

    registered = actions(snapshot, controller.extras, randy=True)

    assert "pod_focus" not in {action["name"] for action in registered}
    assert "pod_engage" not in {action["name"] for action in registered}


def test_passive_and_unknown_creatures_never_enter_automatic_orders():
    snapshot = make_snapshot(
        [
            creature("passive", aggressive=False, distance=1),
            creature("unknown", aggressive=None, distance=2),
        ]
    )
    controller = Controller(frozenset({"provoke"}))
    controller.observe(snapshot)
    assert controller.execute("pod_order", {"order": "nearest"}, snapshot).success
    command = controller.control(snapshot, connected=True)
    assert not command.fire
    assert command.target is None

    message = combat(snapshot, controller)
    assert "aggro=no" in message and "aggro=?" in message
    assert "wildlife" not in message.lower()
