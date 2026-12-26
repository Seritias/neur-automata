import pytest
from helpers import SHARED, Bridge, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import RULES, Capabilities, PodFeedback, PodState
from neur_automata.world import Destroyed, WorldTracker


def accepted(controller, name, args, snapshot):
    outcome = controller.execute(name, args, snapshot)
    assert outcome.success, outcome.message
    return outcome


def ready(controller, snapshot):
    """Let the controller observe a world snapshot before acting."""
    controller.observe(snapshot, 0)
    return snapshot


def armed(rule="locked", **options):
    """A controller with the gun on and this rule."""
    controller = Controller(**options)
    accepted(controller, "pod_target", {"target": rule}, scene())
    return controller


def test_the_gun_is_hers_and_silent_from_the_moment_she_connects():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    control = controller.control(snapshot, True)
    # The takeover is what makes the human's Pod buttons do nothing.
    assert (control.takeover, control.fire) == (True, False)
    # The rule already aims, for the Laser.
    assert (controller.rule, controller.aim, control.target) == ("locked", "a", "a")
    assert not controller.control(snapshot, False).takeover


def test_only_an_accepted_target_switches_the_gun_on():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    for refused in ("ghost", 3):
        assert not controller.execute("pod_target", {"target": refused}, snapshot).success
        assert not controller.gun_on
    for target in ("a", "locked"):
        accepted(controller, "pod_target", {"target": target}, snapshot)
        assert controller.gun_on
        accepted(controller, "pod_fire", {"on": False}, snapshot)
        assert not controller.control(snapshot, True).fire


@pytest.mark.parametrize("lock, expected", [("weak", "weak"), (None, "near")])
def test_locked_is_the_lock_on_target_and_the_nearest_hostile_without_one(lock, expected):
    near = enemy("near", distance=5, hp=400)
    weak = enemy("weak", distance=20, hp=30)
    biter = enemy("biter", distance=15, attacking_player=True)
    snapshot = scene(near, weak, biter, human_target=lock)
    controller = Controller(human="Vedal")
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "bullets"}, snapshot)
    outcome = accepted(controller, "pod_target", {"target": "locked"}, snapshot)
    assert outcome.message == (
        "The gun and the programs that aim go at what Vedal is locked onto, otherwise at the "
        "nearest hostile."
    )
    control = controller.control(snapshot, True)
    assert controller.aim == expected
    assert (control.target, control.fire, control.takeover) == (expected, True, True)
    accepted(controller, "pod_target", {"target": "LOCKED "}, snapshot)


def test_pod_fire_switches_the_gun_and_nothing_else():
    snapshot = scene(enemy("a"))
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "locked"}, snapshot)
    accepted(controller, "pod_fire", {"on": True}, snapshot)
    assert controller.control(snapshot, True).fire
    accepted(controller, "pod_fire", {"on": False}, snapshot)
    control = controller.control(snapshot, True)
    # She keeps the gun and her target while it is off.
    assert (control.fire, controller.aim) == (False, "a")
    assert controller.rule == "locked"
    for wrong in ({}, {"on": "yes"}, {"on": 1}, {"on": True, "now": True}):
        refused = controller.execute("pod_fire", wrong, snapshot)
        assert (refused.success, refused.message) == (False, "Give on as true or false.")


def test_locked_falls_back_to_nearest_and_refuses_a_peaceful_lock():
    calm = enemy("calm", hostile=False, distance=2)
    snapshot = scene(calm, enemy("foe", distance=30), human_target="calm")
    controller = armed("locked")
    ready(controller, snapshot)
    assert controller.control(snapshot, True).target == "foe"
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None)
    locked = scene(moose, human_target="moose")
    assert controller.control(locked, True).target == "moose"


def test_the_setting_survives_pause_menus_reload_and_disconnect():
    snapshot = scene(enemy("a"))
    controller = armed("locked")
    ready(controller, snapshot)
    for suspended in (
        scene(enemy("a"), mode="paused"),
        scene(enemy("a"), mode="menu"),
    ):
        controller.observe(suspended, 1)
        control = controller.control(suspended, True)
        assert not control.takeover and not control.fire
    assert not controller.control(snapshot, False).takeover
    reloaded = scene(enemy("a2"), scene="player-2")
    controller.observe(reloaded, 2)
    control = controller.control(reloaded, True)
    assert control.takeover and control.fire and control.target == "a2"
    assert controller.rule == "locked" and controller.gun_on


def test_changes_are_accepted_while_suspended():
    controller = Controller(human="Vedal")
    paused = scene(enemy("a"), mode="paused")
    outcome = accepted(controller, "pod_target", {"target": "bullets"}, paused)
    assert outcome.message.startswith("The gun shoots at enemy bullets close to ")
    accepted(controller, "pod_fire", {"on": True}, paused)
    assert controller.gun_on and controller.rule == "bullets"


@pytest.mark.parametrize("mode", ["paused", "menu", "cutscene", "loading", "hacking"])
def test_one_enemy_missing_outside_play_stays_her_target(mode):
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    controller = armed()
    snapshot = ready(controller, scene(a, b))
    accepted(controller, "pod_target", {"target": "b"}, snapshot)
    for now in range(1, 20):
        assert controller.observe(scene(mode=mode), now) == []
    # Back in play its row gets the usual two seconds to come back.
    assert controller.observe(scene(a), 20) == []
    assert controller.observe(scene(a), 21.9) == []
    assert controller.focus == "b"
    assert [event.reason for event in controller.observe(scene(a), 22)] == ["lost"]


def test_an_enemy_missing_from_time_zero_is_given_up_after_the_grace_period():
    controller = armed()
    snapshot = ready(controller, scene(enemy("a")))
    accepted(controller, "pod_target", {"target": "a"}, snapshot)
    assert controller.observe(scene(), 0.0) == []
    assert [event.reason for event in controller.observe(scene(), 2.0)] == ["lost"]


def test_a_refusal_shows_no_id_of_a_creature_that_pod_target_does_not_take():
    friend = enemy("friend", name="9S", hostile=False, ally=True)
    calm = enemy("moose", name="Moose", kind="wildlife", hostile=False)
    snapshot = scene(friend, calm)
    for provoke in (False, True):
        controller = Controller(provoke=provoke, label=lambda e: f"{e.name} [{e.id}]")
        ready(controller, snapshot)
        ally = controller.execute("pod_target", {"target": "friend"}, snapshot)
        assert not ally.success and "[friend]" not in ally.message
        assert ("Valid targets: Moose [moose]" in ally.message) == provoke
        peaceful = controller.execute("pod_target", {"target": "moose"}, snapshot)
        assert peaceful.success == provoke
        assert ("[moose]" in peaceful.message) == provoke


def test_one_enemy_lasts_until_it_is_gone_and_then_the_last_rule_applies_again():
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    snapshot = scene(a, b)
    controller = armed("locked")
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "b"}, snapshot)
    assert controller.control(snapshot, True).target == "b"
    assert controller.describe(snapshot) == (
        "Small Stubby, and after that what Vedal locks onto, otherwise the nearest hostile")
    gone = scene(a)
    ended = controller.observe(gone, 1, [Destroyed(b)])
    assert [(event.enemy.id, event.reason) for event in ended] == [("b", "destroyed")]
    assert controller.focus is None and controller.rule == "locked"
    control = controller.control(gone, True)
    assert (control.target, control.fire) == ("a", True)


def test_a_rule_replaces_the_one_enemy():
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    snapshot = scene(a, b)
    controller = armed()
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "b"}, snapshot)
    accepted(controller, "pod_target", {"target": "locked"}, snapshot)
    assert controller.focus is None
    assert controller.control(snapshot, True).target == "a"


def test_one_enemy_by_id_or_by_name_and_a_name_that_fits_several_takes_the_nearest():
    tracker = WorldTracker()
    far, near = enemy("e-1", distance=30), enemy("e-2", distance=12)
    calm = enemy("e-3", distance=3, hostile=False)
    goliath = enemy("g-1", name="Goliath Biped", distance=40)
    snapshot = scene(far, near, calm, goliath)
    tracker.update(snapshot, 0)
    for row in snapshot.enemies:
        tracker.aliases.alias(row)
    controller = Controller(label=tracker.aliases.label, resolve=tracker.aliases.candidates)
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "small-stubby-1"}, snapshot)
    assert controller.focus == "e-1"
    accepted(controller, "pod_target", {"target": "Small Stubby [small-stubby-2]"}, snapshot)
    assert controller.focus == "e-2"
    accepted(controller, "pod_target", {"target": "the Goliath Biped"}, snapshot)
    assert controller.focus == "g-1"
    # Three fit the name. Hostiles come first, though the peaceful one is nearer.
    several = accepted(controller, "pod_target", {"target": "small stubby"}, snapshot)
    assert several.message == (
        "Small Stubby [small-stubby-2] is the nearest of 2 with that name. It is the target now."
    )
    assert controller.focus == "e-2"
    unknown = controller.execute("pod_target", {"target": "big dragon"}, snapshot)
    assert (unknown.success, unknown.message) == (
        False,
        "That target is gone or out of reach. Valid targets: Small Stubby [small-stubby-2], "
        "Small Stubby [small-stubby-1], Goliath Biped [goliath-biped-1], "
        "Small Stubby [small-stubby-3].",
    )
    assert controller.focus == "e-2"
    for wrong in ({}, {"target": 3}, {"target": "locked", "also": "bullets"}):
        refused = controller.execute("pod_target", wrong, snapshot)
        assert not refused.success
        assert refused.message.startswith("Give target as a rule (locked or bullets) ")


def test_one_enemy_waits_briefly_when_it_is_missing_from_one_snapshot():
    a, b = enemy("a", distance=5), enemy("b", distance=30)
    controller = armed()
    ready(controller, scene(a, b))
    accepted(controller, "pod_target", {"target": "b"}, scene(a, b))
    assert controller.observe(scene(a), 1) == []
    # While that enemy cannot be hit, the rule applies.
    assert controller.control(scene(a), True).target == "a"
    assert controller.observe(scene(a, b), 1.5) == []
    assert controller.observe(scene(a), 2) == []
    lost = controller.observe(scene(a), 4.1)
    assert [(event.enemy.id, event.reason) for event in lost] == [("b", "lost")]


def test_one_enemy_that_becomes_peaceful_is_dropped():
    controller = Controller()
    snapshot = scene(enemy("a"))
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "a"}, snapshot)
    # Also with peaceful targets allowed: it was hostile when she picked it.
    ended = controller.observe(scene(enemy("a", hostile=False)), 1)
    assert [event.reason for event in ended] == ["peaceful"]


def test_without_provoke_one_enemy_must_be_hostile_or_what_the_human_locked():
    calm = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=5)
    hurt = enemy("hurt", name="Moose", kind="wildlife", hostile=None, hp=300, distance=20)
    foe = enemy("foe", distance=30)
    snapshot = scene(calm, hurt, foe)
    controller = Controller(provoke=False, label=lambda e: e.id)
    ready(controller, snapshot)
    refused = controller.execute("pod_target", {"target": "moose"}, snapshot)
    assert not refused.success
    assert refused.message == (
        "Moose is not hostile. pod_target only takes hostiles. Valid targets: hurt, foe."
    )
    gone = controller.execute("pod_target", {"target": "ghost"}, snapshot)
    assert gone.message.endswith("Valid targets: hurt, foe.")
    accepted(controller, "pod_target", {"target": "hurt"}, snapshot)
    locked = scene(calm, hurt, foe, human_target="moose")
    accepted(controller, "pod_target", {"target": "moose"}, locked)
    controller.control(locked, True)
    assert controller.aim == "moose"


def test_shared_aim_fires_only_while_hostiles_are_near():
    controller = Controller(human="Vedal")
    peaceful = ready(controller, scene(enemy("calm", hostile=False), capabilities=SHARED))
    accepted(controller, "pod_fire", {"on": True}, peaceful)
    control = controller.control(peaceful, True)
    assert control.takeover and not control.fire
    fight = scene(enemy("a"), capabilities=SHARED)
    controller.observe(fight, 1)
    control = controller.control(fight, True)
    assert control.fire and control.target is None
    refused = controller.execute("pod_target", {"target": "a"}, fight)
    assert (refused.success, refused.message) == (
        False, "The selected Pod can only fire where Vedal aims, so it cannot aim at one hostile."
    )
    accepted(controller, "pod_fire", {"on": False}, fight)
    assert not controller.control(fight, True).fire


def test_stale_or_unknown_targets_list_valid_choices():
    controller = Controller(label=lambda e: f"{e.name} [{e.id}]")
    snapshot = ready(controller, scene(enemy("a")))
    outcome = controller.execute("pod_target", {"target": "zzz"}, snapshot)
    assert not outcome.success
    assert "Small Stubby (variant unknown) [a]" in outcome.message
    for removed in ("pod_order", "pod_focus", "dance"):
        assert controller.execute(removed, {}, snapshot).message == f"Unknown action {removed}."


def test_recently_targeted_creatures_are_remembered_for_kill_credit():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    controller.control(snapshot, True, now=5)
    assert controller.neuro_targets(6) == frozenset()  # aimed at, but the gun was off
    accepted(controller, "pod_fire", {"on": True}, snapshot)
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


def test_the_laser_aims_by_her_target_while_the_gun_is_off():
    near, far = enemy("near", distance=5), enemy("far", distance=30)
    snapshot = scene(near, far)
    controller = Controller()
    ready(controller, snapshot)
    accepted(controller, "pod_target", {"target": "far"}, snapshot)
    accepted(controller, "pod_fire", {"on": False}, snapshot)
    assert accepted(controller, "pod_program", {}, snapshot).message == (
        "Firing the Laser at Small Stubby."
    )
    control = controller.control(snapshot, True)
    assert (control.fire, control.target, control.program_nonce) == (False, "far", 1)


def test_a_target_that_never_takes_damage_is_skipped_for_a_while():
    from neur_automata.models import PodFeedback
    from neur_automata.world import ShotsMissing

    firing = PodFeedback(firing=True)
    below = enemy("below", distance=5)  # live: a Stubby 13 m under a bridge soaked a minute
    reachable = enemy("open", distance=9)
    controller = armed()
    ready(controller, scene(below))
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


def skipping(*others, lock="boss"):
    """A controller that skips a boss close by, which its shots have not hurt."""
    boss = enemy("boss", distance=5)
    around = dict(human_target=lock, capabilities=Capabilities(
        fire=True, program=True, independent_target=True, laser=True))
    controller = armed()
    ready(controller, scene(boss, *others, **around))
    for second in range(12):
        snapshot = scene(boss, *others, **around, pod_feedback=PodFeedback(firing=True))
        controller.observe(snapshot, second)
        controller.control(snapshot, True, second)
    assert "boss" in controller.blocked
    return controller, boss, around


def test_a_skipped_target_is_shot_again_once_it_loses_hp():
    # Adam, Eve and A2 take no damage while they talk at the start of their fights.
    other = enemy("other", distance=9)
    controller, boss, around = skipping(other)
    before = scene(boss, other, **around)
    assert controller.control(before, True, 12).target == "other"
    hurt = scene(boss.model_copy(update={"hp": boss.hp - 10}), other, **around)
    controller.observe(hurt, 13)
    assert controller.control(hurt, True, 13).target == "boss"


@pytest.mark.parametrize("lock", [None, "boss"])
def test_a_skipped_target_is_still_shot_when_it_is_the_only_one(lock):
    controller, boss, around = skipping(lock=lock)
    alone = scene(boss, **around)
    control = controller.control(alone, True, 12)
    assert (control.fire, control.target) == (True, "boss")
    outcome = controller.execute("pod_program", {"program": "Laser"}, alone)
    assert outcome.success, outcome.message
    assert controller.control(alone, True, 12).target == "boss"
    # Another hostile takes its place for the rest of the time.
    joined = scene(boss, enemy("other", distance=9), **around)
    controller.cancel_program("target_lost")
    assert controller.control(joined, True, 13).target == "other"


def test_locked_also_gives_up_on_a_locked_target_it_cannot_reach():
    from neur_automata.models import PodFeedback

    shooting = PodFeedback(firing=True)
    below, other = enemy("below", distance=5), enemy("other", distance=12)
    controller = armed("locked")
    ready(controller, scene(below, other, human_target="below"))
    for second in range(12):
        snapshot = scene(below, other, human_target="below", pod_feedback=shooting)
        controller.observe(snapshot, second)
        target = controller.control(snapshot, True, second).target
    assert target == "other"


def test_the_rule_bullets_shoots_enemy_bullets_down_and_no_other_rule_does():
    from neur_automata.models import Capabilities, Incoming

    caps = Capabilities(fire=True, independent_target=True, intercept=True)
    # Shots in flight from a machine beyond the creature range: no target to shoot.
    volley = scene(capabilities=caps, incoming=Incoming(interceptable=2, unstoppable=1))
    controller = Controller()
    ready(controller, volley)
    accepted(controller, "pod_target", {"target": "bullets"}, volley)
    control = controller.control(volley, True)
    assert (control.fire, control.intercept, control.target) == (True, True, None)
    accepted(controller, "pod_fire", {"on": False}, volley)
    control = controller.control(volley, True)
    assert (control.fire, control.intercept) == (False, False)
    accepted(controller, "pod_fire", {"on": True}, volley)
    # Purple shots alone cannot be shot down, so the Pod stays quiet.
    purple = scene(capabilities=caps, incoming=Incoming(unstoppable=3))
    control = controller.control(purple, True)
    assert (control.fire, control.intercept) == (False, True)
    for rule in set(RULES) - {"bullets"}:
        accepted(controller, "pod_target", {"target": rule}, volley)
        assert controller.control(volley, True).intercept is False
    accepted(controller, "pod_target", {"target": "bullets"}, volley)
    # Without a bullet the gun leaves the hostiles alone, and the Laser does not.
    quiet = scene(enemy("far", distance=20), enemy("near", distance=5),
                  capabilities=caps.model_copy(update={"program": True}),
                  program_name="Laser", program_ready=True, program_aimed=True)
    control = controller.control(quiet, True)
    assert (control.fire, control.intercept, control.target) == (False, True, None)
    assert controller.execute("pod_program", {}, quiet).success
    control = controller.control(quiet, True)
    assert (control.fire, control.program_nonce, control.target) == (False, 1, "near")
    # Another Pod is selected, whose gun cannot do it.
    plain = scene(incoming=Incoming(interceptable=2))
    control = controller.control(plain, True)
    assert (control.fire, control.intercept) == (False, False)


def test_one_creature_takes_the_gun_off_the_bullets_and_bullets_are_no_missed_shots():
    from neur_automata.models import Capabilities, Incoming, PodFeedback

    caps = Capabilities(fire=True, independent_target=True, intercept=True)
    machine = enemy("far", distance=30)
    controller = armed("bullets")
    volley = ready(controller, scene(machine, capabilities=caps,
                                     incoming=Incoming(interceptable=1)))
    assert controller.control(volley, True).intercept
    # Shots sent at enemy fire leave the target's HP alone for a long time.
    for second in range(12):
        snapshot = scene(machine, capabilities=caps, incoming=Incoming(interceptable=1),
                         pod_feedback=PodFeedback(firing=True, intercept_shots=second * 5))
        controller.control(snapshot, True, now=second)
        assert controller.observe(snapshot, second) == []
    accepted(controller, "pod_target", {"target": "far"}, volley)
    assert controller.control(volley, True).intercept is False


def test_the_rules_prefer_targets_that_can_take_damage():
    from neur_automata.models import PodFeedback

    shielded = enemy("shielded", distance=4, shielded=True)
    open_target = enemy("open", distance=9)
    snapshot = scene(shielded, open_target)
    controller = armed()
    ready(controller, snapshot)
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
    controller = Controller()
    ready(controller, snapshot)
    for rule in ("locked", "bullets"):
        accepted(controller, "pod_target", {"target": rule}, snapshot)
        assert controller.choose_target(snapshot) == "foe"
    refused = controller.execute("pod_target", {"target": "ally"}, snapshot)
    assert not refused.success
    assert refused.message == "Small Stubby is fighting on your side. Valid targets: Small Stubby."


def test_targets_out_of_line_of_sight_are_skipped_until_seen_again():
    below = enemy("below", distance=5, visible=False)
    level = enemy("level", distance=15, visible=True)
    controller = armed()
    ready(controller, scene(below, level))
    assert controller.control(scene(below, level), True).target == "level"
    seen = below.model_copy(update={"visible": True})
    assert controller.control(scene(seen, level), True).target == "below"


def aimed(controller, now, *enemies, **fields):
    """The target at this time, None while the gun is silent."""
    snapshot = scene(*enemies, **fields)
    controller.observe(snapshot, now)
    control = controller.control(snapshot, True, now)
    return control.target if control.fire else None


def test_locked_keeps_its_target_until_another_is_clearly_nearer():
    controller = armed()
    a, b = enemy("a", distance=10), enemy("b", distance=11)
    assert aimed(controller, 0, a, b) == "a"
    at = [("a", 9.5), ("a", 8.5), ("b", 7.9), ("b", 9.5)]
    for now, (expected, distance) in enumerate(at, 1):
        closer = b.model_copy(update={"distance": distance})
        assert aimed(controller, now, a, closer) == expected
    # What the human locks onto comes first at once.
    assert aimed(controller, 5, a, b, human_target="a") == "a"
    assert aimed(controller, 5.1, a, b, human_target="b") == "b"


def test_the_target_stays_for_a_moment_out_of_sight():
    controller = armed()
    a, b = enemy("a", distance=5, visible=True), enemy("b", distance=15, visible=True)
    gone = a.model_copy(update={"visible": False})
    assert aimed(controller, 0, a, b) == "a"
    assert aimed(controller, 0.5, gone, b) == "a"
    assert aimed(controller, 0.9, a, b) == "a"
    assert aimed(controller, 1.8, gone, b) == "a"
    assert aimed(controller, 2, gone, b) == "b"
    assert aimed(controller, 2.1, gone, b) == "b"  # and it does not come back unseen
    alone = armed()
    assert aimed(alone, 0, a) == "a"
    assert aimed(alone, 0.9, gone) == "a"
    assert aimed(alone, 1.1, gone) is None


def test_a_machine_that_is_about_to_fall_is_the_last_target():
    controller = armed()
    a, b = enemy("a", distance=5), enemy("b", distance=30, shielded=True)
    falling = a.model_copy(update={"hp": 2})
    assert aimed(controller, 0, a, b) == "a"
    assert aimed(controller, 1, falling, b) == "b"
    assert aimed(controller, 2, falling) == "a"


FLIGHT = Capabilities(fire=True, program=True)


def flying(*enemies, **fields):
    """A shooting section as the adapter reports it: shared aim and the missile burst."""
    values = dict(mode="flight", capabilities=FLIGHT, program_name="Missile burst",
                  program_aimed=False)
    values.update(fields)
    return scene(*enemies, **values)


def test_flight_unit_fires_with_the_gun_on_while_hostiles_are_present():
    goliath = enemy("goliath", name="Goliath Flyer", distance=150)
    controller = Controller(human="Vedal")
    snapshot = ready(controller, flying(goliath))
    control = controller.control(snapshot, True)
    assert (control.takeover, control.fire) == (True, False)
    accepted(controller, "pod_fire", {"on": True}, snapshot)
    control = controller.control(snapshot, True)
    assert (control.takeover, control.fire, control.target) == (True, True, None)
    calm = flying()
    controller.observe(calm, 1)
    control = controller.control(calm, True)
    assert (control.takeover, control.fire) == (True, False)
    accepted(controller, "pod_target", {"target": "locked"}, snapshot)


def test_pod_program_queues_the_missile_burst_in_flight():
    controller = Controller()
    # In a flight unit the adapter reports the Pods without a program.
    pods = [PodState(pod=pod, program="", ready=False, cooldown_left=0) for pod in "AB"]
    snapshot = ready(controller, flying(enemy("a"), pod="A", pods=pods))
    outcome = controller.execute("pod_program", {}, snapshot)
    assert (outcome.success, outcome.message) == (True, "Firing the Missile burst.")
    control = controller.control(snapshot, True)
    assert (control.takeover, control.program_nonce, control.target) == (True, 1, None)
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot) is None
    assert not controller.program_requested
    cooling = flying(enemy("a"), program_ready=False)
    assert controller.execute("pod_program", {}, cooling).message == (
        "The Missile burst is not ready right now, so this request is dropped."
    )


def test_one_enemy_is_refused_in_flight():
    controller = Controller(human="Vedal")
    snapshot = ready(controller, flying(enemy("a")))
    outcome = controller.execute("pod_target", {"target": "a"}, snapshot)
    assert (outcome.success, outcome.message) == (
        False, "The flight unit fires where Vedal steers it, so it cannot aim at one hostile."
    )


def test_a_hostile_behind_a_wall_can_be_picked_and_the_rule_applies_meanwhile():
    wall = enemy("wall", distance=5, visible=False)
    open_ = enemy("open", distance=15)
    controller = armed(label=lambda e: e.id)
    snapshot = ready(controller, scene(wall, open_))
    outcome = accepted(controller, "pod_target", {"target": "wall"}, snapshot)
    assert outcome.message == (
        "wall is the target now. The Pod can't hit it right now. Until it can, the rule applies."
    )
    assert controller.control(snapshot, True).target == "open"
    seen = scene(wall.model_copy(update={"visible": True}), open_)
    assert controller.observe(seen, 1) == []
    assert controller.control(seen, True).target == "wall"


def test_a_picked_boss_stays_when_the_game_marks_it_passive():
    boss = enemy("boss", boss=True, hostile=False)
    controller = Controller()
    snapshot = ready(controller, scene(boss))
    accepted(controller, "pod_target", {"target": "boss"}, snapshot)
    assert controller.observe(scene(boss), 1) == []
    assert controller.focus == "boss"


def test_a_new_scene_ends_a_picked_enemy_out_loud():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    accepted(controller, "pod_target", {"target": "a"}, snapshot)
    [event] = controller.observe(scene(enemy("a"), scene="player-2"), 1)
    assert (event.enemy.id, event.reason) == ("a", "left")
    assert controller.focus is None
    assert controller.observe(scene(enemy("a"), scene="player-3"), 2) == []


def test_a_pick_while_no_enemies_are_shown_is_refused_for_the_pause_not_as_gone():
    controller = Controller()
    ready(controller, scene(enemy("a")))
    cutscene = scene(mode="cutscene")
    refused = controller.execute("pod_target", {"target": "a"}, cutscene)
    assert (refused.success, refused.message) == (
        False, "Not now: a cutscene is playing, so this request is dropped.")
    # A rule needs no enemy and is kept for later.
    assert controller.execute("pod_target", {"target": "locked"}, cutscene).success


@pytest.mark.parametrize("fields", [
    {"mode": "flight", "capabilities": Capabilities(fire=True, program=True)},
    {"capabilities": SHARED},
])
def test_no_enemy_is_offered_where_one_cannot_be_picked(fields):
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a"), **fields))
    assert controller.focus_targets(snapshot) == controller.named_targets(snapshot) == []
    assert not controller.execute("pod_target", {"target": "a"}, snapshot).success


async def test_her_target_stays_picked_when_the_game_replaces_the_boss():
    def simone(identifier):
        return enemy(identifier, name="Simone", hp=20000, max_hp=30000, boss=True)

    bridge = Bridge()
    for now in (0, 1):
        await bridge.step(now, enemies=[simone("e-1")])
    assert (await bridge.act("pod_target", {"target": "Simone"}))["success"]
    for now in (2, 3, 6):
        await bridge.step(now, enemies=[simone("e-2"), enemy("near", distance=2)])
    assert bridge.gateway.controls[-1].target == "e-2"
