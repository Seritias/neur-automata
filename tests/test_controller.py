from helpers import SHARED, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Capabilities, PodFeedback
from neur_automata.world import Destroyed


def accepted(controller, name, args, snapshot):
    outcome = controller.execute(name, args, snapshot)
    assert outcome.success, outcome.message
    return outcome


def ready(controller, snapshot):
    """Let the controller observe a world snapshot before acting."""
    controller.observe(snapshot, 0)
    return snapshot


def test_no_takeover_until_neuro_gives_an_order():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    control = controller.control(snapshot, True)
    assert not control.takeover and not control.fire


def test_standing_orders_choose_targets_without_touching_the_human_lock():
    near = enemy("near", distance=5, hp=400)
    weak = enemy("weak", distance=20, hp=30)
    biter = enemy("biter", distance=15, attacking_player=True)
    snapshot = scene(near, weak, biter, human_target="weak")
    controller = Controller()
    ready(controller, snapshot)
    for order, expected in (
        ("nearest", "near"),
        ("weakest", "weak"),
        ("protect", "biter"),
        ("assist", "weak"),
    ):
        accepted(controller, "pod_order", {"order": order}, snapshot)
        control = controller.control(snapshot, True)
        assert (control.target, control.fire, control.takeover) == (expected, True, True)
    accepted(controller, "pod_order", {"order": "hold"}, snapshot)
    control = controller.control(snapshot, True)
    assert control.takeover and not control.fire and control.target is None


def test_assist_falls_back_to_nearest_and_refuses_a_peaceful_lock():
    calm = enemy("calm", hostile=False, distance=2)
    snapshot = scene(calm, enemy("foe", distance=30), human_target="calm")
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_order", {"order": "assist"}, snapshot)
    assert controller.control(snapshot, True).target == "foe"
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None)
    locked = scene(moose, human_target="moose")
    assert controller.control(locked, True).target == "moose"


def test_orders_survive_pause_menus_override_reload_and_disconnect():
    snapshot = scene(enemy("a"))
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    for suspended in (
        scene(enemy("a"), mode="paused"),
        scene(enemy("a"), mode="menu"),
        scene(enemy("a"), human_override=True),
    ):
        controller.observe(suspended, 1)
        control = controller.control(suspended, True)
        assert not control.takeover and not control.fire
    assert not controller.control(snapshot, False).takeover
    reloaded = scene(enemy("a2"), scene="player-2")
    controller.observe(reloaded, 2)
    control = controller.control(reloaded, True)
    assert control.takeover and control.target == "a2"
    assert controller.strategy == "nearest"


def test_order_changes_are_accepted_while_suspended():
    controller = Controller(human="Vedal")
    paused = scene(enemy("a"), mode="paused")
    outcome = accepted(controller, "pod_order", {"order": "protect"}, paused)
    assert "starts when play resumes" in outcome.message
    overridden = scene(enemy("a"), human_override=True)
    assert "Vedal has manual control" in controller.execute(
        "pod_focus", {"target": "a"}, overridden
    ).message


def test_focus_is_a_temporary_override_that_returns_to_the_standing_order():
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    snapshot = scene(a, b)
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    outcome = accepted(controller, "pod_focus", {"target": "b"}, snapshot)
    assert "returns to your standing order (nearest)" in outcome.message
    assert controller.control(snapshot, True).target == "b"
    gone = scene(a)
    ended = controller.observe(gone, 1, [Destroyed(b, True)])
    assert [(event.enemy.id, event.reason) for event in ended] == [("b", "destroyed")]
    assert controller.focus is None and controller.strategy == "nearest"
    assert controller.control(gone, True).target == "a"


def test_focus_waits_briefly_for_a_target_missing_from_one_snapshot():
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    controller = Controller()
    ready(controller, scene(a, b))
    accepted(controller, "pod_focus", {"target": "b"}, scene(a, b))
    assert controller.observe(scene(a), 1) == []
    # While the focus target cannot be hit, the standing order (hold) applies.
    assert not controller.control(scene(a), True).fire
    assert controller.observe(scene(a, b), 1.5) == []
    assert controller.observe(scene(a), 2) == []
    lost = controller.observe(scene(a), 4.1)
    assert [(event.enemy.id, event.reason) for event in lost] == [("b", "lost")]


def test_focus_on_a_creature_that_becomes_peaceful_ends():
    controller = Controller()
    snapshot = scene(enemy("a"))
    ready(controller, snapshot)
    accepted(controller, "pod_focus", {"target": "a"}, snapshot)
    ended = controller.observe(scene(enemy("a", hostile=False)), 1)
    assert [event.reason for event in ended] == ["peaceful"]


def test_peaceful_and_unknown_creatures_need_deliberate_engagement():
    calm = enemy("calm", hostile=False)
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None)
    snapshot = scene(calm, moose)
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    assert not controller.control(snapshot, True).fire
    refused = controller.execute("pod_focus", {"target": "calm"}, snapshot)
    assert not refused.success and "peaceful" in refused.message
    assert not controller.execute("pod_engage", {"target": "calm"}, snapshot).success
    provoking = Controller(provoke=True)
    ready(provoking, snapshot)
    outcome = accepted(provoking, "pod_engage", {"target": "moose"}, snapshot)
    assert "may start a fight" in outcome.message
    assert provoking.control(snapshot, True).target == "moose"


def test_focus_takes_only_what_a_standing_order_would_shoot_or_the_human_locked():
    calm = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=5)
    hurt = enemy("hurt", name="Moose", kind="wildlife", hostile=None, hp=300, distance=20)
    foe = enemy("foe", distance=30)
    snapshot = scene(calm, hurt, foe)
    controller = Controller(label=lambda e: e.id)
    ready(controller, snapshot)
    refused = controller.execute("pod_focus", {"target": "moose"}, snapshot)
    assert not refused.success
    assert refused.message == (
        "moose is not hostile. The Pod only attacks hostiles. Valid targets: hurt, foe."
    )
    gone = controller.execute("pod_focus", {"target": "ghost"}, snapshot)
    assert gone.message.endswith("Valid targets: hurt, foe.")
    accepted(controller, "pod_focus", {"target": "hurt"}, snapshot)
    locked = scene(calm, hurt, foe, human_target="moose")
    accepted(controller, "pod_focus", {"target": "moose"}, locked)
    assert controller.control(locked, True).target == "moose"
    provoking = Controller(provoke=True)
    ready(provoking, snapshot)
    hint = provoking.execute("pod_focus", {"target": "moose"}, snapshot).message
    assert "Use pod_engage to attack it deliberately." in hint


def test_shared_aim_fires_only_while_hostiles_are_near():
    controller = Controller(human="Vedal")
    peaceful = ready(controller, scene(enemy("calm", hostile=False), capabilities=SHARED))
    outcome = accepted(controller, "pod_order", {"order": "protect"}, peaceful)
    assert "only fire where Vedal aims" in outcome.message
    control = controller.control(peaceful, True)
    assert control.takeover and not control.fire
    fight = scene(enemy("a"), capabilities=SHARED)
    controller.observe(fight, 1)
    control = controller.control(fight, True)
    assert control.fire and control.target is None
    refused = controller.execute("pod_focus", {"target": "a"}, fight)
    assert not refused.success and "only fire where Vedal aims" in refused.message


def test_stale_or_unknown_targets_list_valid_choices():
    controller = Controller(label=lambda e: f"{e.name} [{e.id}]")
    snapshot = ready(controller, scene(enemy("a")))
    outcome = controller.execute("pod_focus", {"target": "zzz"}, snapshot)
    assert not outcome.success
    assert "Small Stubby (variant unknown) [a]" in outcome.message
    assert not controller.execute("pod_order", {"order": "attack"}, snapshot).success
    assert not controller.execute("pod_order", {}, snapshot).success
    assert not controller.execute("dance", {}, snapshot).success


def test_recently_targeted_creatures_are_remembered_for_kill_credit():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    controller.control(snapshot, True, now=10)
    assert controller.neuro_targets(12) == frozenset({"a"})
    assert controller.neuro_targets(14) == frozenset()


def test_light_follows_the_game_capability():
    dark = scene(capabilities=SHARED)
    assert Controller().execute("pod_light", {"on": True}, dark).message == (
        "The Pod light is unavailable."
    )
    snapshot = scene()
    controller = Controller()
    accepted(controller, "pod_light", {"on": True}, snapshot)
    assert controller.control(snapshot, True).light is True


def test_light_or_program_alone_leaves_pod_fire_with_the_human():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a"), program_name="Repair", program_aimed=False))
    accepted(controller, "pod_light", {"on": False}, snapshot)
    control = controller.control(snapshot, True)
    assert control.takeover and control.light is False
    assert not control.claim_fire and not control.fire
    accepted(controller, "pod_program", {}, snapshot)
    assert not controller.control(snapshot, True).claim_fire
    assert not controller.ordered
    accepted(controller, "pod_order", {"order": "hold"}, snapshot)
    control = controller.control(snapshot, True)
    assert control.claim_fire and not control.fire


def test_a_target_that_never_takes_damage_is_skipped_for_a_while():
    from neur_automata.models import PodFeedback
    from neur_automata.world import ShotsMissing

    firing = PodFeedback(firing=True)
    below = enemy("below", distance=5)  # live: a Stubby 13 m under a bridge soaked a minute
    reachable = enemy("open", distance=9)
    controller = Controller()
    accepted(controller, "pod_order", {"order": "nearest"}, ready(controller, scene(below)))
    events = []
    for second in range(12):
        snapshot = scene(below, reachable, pod_feedback=firing)
        events += controller.observe(snapshot, second)
        assert controller.control(snapshot, True, second).target == (
            "below" if second < 9 else "open"  # firing is first seen at second 1
        )
    assert events == [ShotsMissing(below, focus=False)]
    # Any hit resets the clock, and the skip expires.
    hurt = below.model_copy(update={"hp": below.hp - 10})
    controller.observe(scene(hurt, reachable, pod_feedback=firing), 30)
    assert controller.control(scene(hurt, reachable), True, 30).target == "below"
    # Missing it again is skipped quietly: Neuro was already told.
    again = []
    for second in range(31, 45):
        again += controller.observe(scene(hurt, reachable, pod_feedback=firing), second)
    assert again == [] and "below" in controller.blocked


def test_assist_also_gives_up_on_a_locked_target_it_cannot_reach():
    from neur_automata.models import PodFeedback

    firing = PodFeedback(firing=True)
    below, other = enemy("below", distance=5), enemy("other", distance=12)
    controller = Controller()
    accepted(controller, "pod_order", {"order": "assist"},
             ready(controller, scene(below, other, human_target="below")))
    for second in range(12):
        snapshot = scene(below, other, human_target="below", pod_feedback=firing)
        controller.observe(snapshot, second)
        target = controller.control(snapshot, True, second).target
    assert target == "other"


def test_protect_shoots_down_incoming_shots_when_the_adapter_can():
    from neur_automata.models import Capabilities, Incoming

    caps = Capabilities(fire=True, independent_target=True, intercept=True)
    # Shots in flight from a machine beyond the creature range: no target to shoot.
    volley = scene(capabilities=caps, incoming=Incoming(interceptable=2, unstoppable=1))
    controller = Controller()
    ready(controller, volley)
    outcome = accepted(controller, "pod_order", {"order": "protect"}, volley)
    assert outcome.message == (
        "Standing order: protect. The Pod shoots hostiles attacking 2B first. "
        "It also shoots down enemy shots heading at 2B."
    )
    control = controller.control(volley, True)
    assert (control.fire, control.intercept, control.target) == (True, True, None)
    # Purple shots alone cannot be shot down, so the Pod stays quiet.
    purple = scene(capabilities=caps, incoming=Incoming(unstoppable=3))
    control = controller.control(purple, True)
    assert (control.fire, control.intercept) == (False, True)
    # Other orders never intercept, and neither does an adapter without the feature.
    accepted(controller, "pod_order", {"order": "nearest"}, volley)
    assert controller.control(volley, True).intercept is False
    accepted(controller, "pod_order", {"order": "protect"}, volley)
    plain = scene(incoming=Incoming(interceptable=2))
    control = controller.control(plain, True)
    assert (control.fire, control.intercept) == (False, False)


def test_intercept_stops_for_a_focus_and_never_counts_as_missed_shots():
    from neur_automata.models import Capabilities, Incoming, PodFeedback

    caps = Capabilities(fire=True, independent_target=True, intercept=True)
    machine = enemy("far", distance=30)
    controller = Controller()
    volley = ready(controller, scene(machine, capabilities=caps,
                                     incoming=Incoming(interceptable=1)))
    accepted(controller, "pod_order", {"order": "protect"}, volley)
    assert controller.control(volley, True).intercept
    # Shots sent at enemy fire leave the target's HP alone for a long time.
    for second in range(12):
        snapshot = scene(machine, capabilities=caps, incoming=Incoming(interceptable=1),
                         pod_feedback=PodFeedback(firing=True, intercept_shots=second * 5))
        controller.control(snapshot, True, now=second)
        assert controller.observe(snapshot, second) == []
    accepted(controller, "pod_focus", {"target": "far"}, volley)
    assert controller.control(volley, True).intercept is False

def test_standing_orders_prefer_targets_that_can_take_damage():
    from neur_automata.models import PodFeedback

    shielded = enemy("shielded", distance=4, shielded=True)
    open_target = enemy("open", distance=9)
    snapshot = scene(shielded, open_target)
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    assert controller.control(snapshot, True).target == "open"
    # With nothing else to shoot, the shielded enemy is still a target.
    alone = scene(shielded)
    assert controller.control(alone, True).target == "shielded"
    # Fire that bounces off a shield is not a line-of-sight problem.
    for second in range(12):
        firing = scene(shielded, pod_feedback=PodFeedback(firing=True))
        controller.control(firing, True, now=second)
        assert controller.observe(firing, second) == []


def test_allies_are_never_shot():
    # A machine 9S hacked fights with AI mode 2, so it can look hostile.
    ally = enemy("ally", distance=3, hostile=False, ally=True)
    foe = enemy("foe", distance=20)
    snapshot = scene(ally, foe, human_target="ally")
    controller = Controller(provoke=True)
    ready(controller, snapshot)
    for order in ("nearest", "assist", "protect", "weakest"):
        accepted(controller, "pod_order", {"order": order}, snapshot)
        assert controller.control(snapshot, True).target == "foe"
    for action in ("pod_focus", "pod_engage"):
        refused = controller.execute(action, {"target": "ally"}, snapshot)
        assert not refused.success
        assert refused.message == (
            "Small Stubby is fighting on your side. Valid targets: Small Stubby."
        )


def test_targets_out_of_line_of_sight_are_skipped_until_seen_again():
    below = enemy("below", distance=5, visible=False)
    level = enemy("level", distance=15, visible=True)
    controller = Controller()
    ready(controller, scene(below, level))
    accepted(controller, "pod_order", {"order": "nearest"}, scene(below, level))
    assert controller.control(scene(below, level), True).target == "level"
    seen = below.model_copy(update={"visible": True})
    assert controller.control(scene(seen, level), True).target == "below"


FLIGHT = Capabilities(fire=True, program=True)


def flying(*enemies, **fields):
    """A shooting section as the adapter reports it: shared aim and the missile burst."""
    values = dict(mode="flight", capabilities=FLIGHT, program_name="Missile burst",
                  program_aimed=False)
    values.update(fields)
    return scene(*enemies, **values)


def test_flight_unit_fires_on_a_standing_order_while_hostiles_are_present():
    goliath = enemy("goliath", name="Goliath Flyer", distance=150)
    controller = Controller(human="Vedal")
    snapshot = ready(controller, flying(goliath))
    outcome = accepted(controller, "pod_order", {"order": "nearest"}, snapshot)
    assert outcome.message == (
        "Standing order: nearest. The Pod shoots the nearest hostile. "
        "The flight unit fires where Vedal steers it."
    )
    control = controller.control(snapshot, True)
    assert (control.takeover, control.fire, control.target) == (True, True, None)
    calm = flying()
    controller.observe(calm, 1)
    control = controller.control(calm, True)
    assert (control.takeover, control.fire) == (True, False)


def test_flight_unit_holds_fire_without_an_order():
    controller = Controller()
    snapshot = ready(controller, flying(enemy("a")))
    control = controller.control(snapshot, True)
    assert (control.takeover, control.fire) == (False, False)
    accepted(controller, "pod_order", {"order": "hold"}, snapshot)
    control = controller.control(snapshot, True)
    assert (control.takeover, control.fire, control.claim_fire) == (True, False, True)


def test_pod_program_queues_the_missile_burst_in_flight():
    controller = Controller()
    snapshot = ready(controller, flying(enemy("a")))
    outcome = controller.execute("pod_program", {}, snapshot)
    assert (outcome.success, outcome.message) == (True, "Missile burst queued.")
    control = controller.control(snapshot, True)
    assert (control.takeover, control.program_nonce, control.target) == (True, 1, None)
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot) == "Missile burst activated."
    cooling = flying(enemy("a"), program_ready=False)
    assert controller.execute("pod_program", {}, cooling).message == (
        "The Missile burst is cooling down."
    )


def test_pod_focus_is_refused_in_flight():
    controller = Controller(human="Vedal")
    snapshot = ready(controller, flying(enemy("a")))
    outcome = controller.execute("pod_focus", {"target": "a"}, snapshot)
    assert (outcome.success, outcome.message) == (
        False,
        "The flight unit fires where Vedal steers it, so you cannot pick a target. "
        "Your standing order still decides when it fires.",
    )
