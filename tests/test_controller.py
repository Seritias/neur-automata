from helpers import SHARED, Bridge, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import RULES, Capabilities, PodFeedback
from neur_automata.world import Pauses, WorldTracker, hostiles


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


def test_locked_falls_back_to_nearest_and_refuses_a_peaceful_lock():
    calm = enemy("calm", hostile=False, distance=2)
    snapshot = scene(calm, enemy("foe", distance=30), human_target="calm")
    controller = armed("Rule: nearest hostile")
    assert controller.rule == "locked"
    ready(controller, snapshot)
    assert controller.control(snapshot, True).target == "foe"
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None)
    locked = scene(moose, human_target="moose")
    assert controller.control(locked, True).target == "moose"


def test_the_gun_follows_the_lock_to_an_object_that_is_no_creature():
    frame = scene(enemy("a"), human_target="frame")
    controller = armed("locked")
    ready(controller, frame)
    control = controller.control(frame, True)
    assert control.fire and control.target == "frame"
    accepted(controller, "pod_target", {"target": "a"}, frame)
    assert controller.control(frame, True).target == "a"
    accepted(controller, "pod_target", {"target": "locked"}, frame)
    accepted(controller, "pod_fire", {"on": False}, frame)
    assert not controller.control(frame, True).fire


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


def test_one_enemy_missing_outside_play_stays_her_target():
    mode = "paused"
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


def test_one_enemy_by_id_or_by_name_and_a_name_that_fits_several_takes_the_nearest():
    tracker = WorldTracker()
    far, near = enemy("e-1", distance=30), enemy("e-2", distance=12)
    calm = enemy("e-3", distance=3, hostile=False)
    goliath = enemy("g-1", name="Goliath Biped", distance=40)
    snapshot = scene(far, near, calm, goliath)
    tracker.update(snapshot, 0)
    for row in snapshot.enemies:
        tracker.aliases.alias(row)
    controller = Controller(label=tracker.aliases.label, resolve=tracker.aliases.candidates,
                            known=tracker.aliases.known)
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
    # A creature that was there is gone. Anything else is no target at all.
    gone = controller.execute("pod_target", {"target": "goliath-biped-1"}, scene(far, near))
    assert gone.message.startswith("That target is gone or out of reach. Valid targets: ")
    unknown = controller.execute("pod_target", {"target": "Locked on"}, snapshot)
    assert (unknown.success, unknown.message) == (
        False,
        "Give target as a rule (locked or bullets) or as one creature, by the ID shown in "
        "brackets or by its name. Valid targets: Small Stubby [small-stubby-2], "
        "Small Stubby [small-stubby-1], Goliath Biped [goliath-biped-1], "
        "Small Stubby [small-stubby-3].",
    )
    assert controller.focus == "e-2"
    for wrong in ({}, {"target": 3}, {"target": "locked", "also": "bullets"}):
        refused = controller.execute("pod_target", wrong, snapshot)
        assert not refused.success
        assert refused.message.startswith("Give target as a rule (locked or bullets) ")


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


def test_locked_also_gives_up_on_a_locked_target_it_cannot_reach():

    shooting = PodFeedback(firing=True)
    below, other = enemy("below", distance=5), enemy("other", distance=12)
    controller = armed("locked")
    ready(controller, scene(below, other, human_target="below"))
    for second in range(12):
        snapshot = scene(below, other, human_target="below", pod_feedback=shooting)
        controller.observe(snapshot, second)
        target = controller.control(snapshot, True, second).target
    assert target == "other"


def test_the_guns_of_a_flight_unit_fire_without_a_hostile_in_reach():
    shared = Capabilities(fire=True)
    flying, walking = scene(mode="flight", capabilities=shared), scene(capabilities=shared)
    controller = Controller()
    ready(controller, flying)
    assert not controller.control(flying, True).fire
    accepted(controller, "pod_fire", {"on": True}, flying)
    assert controller.control(flying, True).fire
    assert not controller.control(walking, True).fire


def test_the_rule_bullets_shoots_enemy_bullets_down_and_no_other_rule_does():
    from neur_automata.models import Incoming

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

    # 9S hacks the calm machine that she had picked.
    accepted(controller, "pod_target", {"target": "calm"}, scene(enemy("calm", hostile=False)))
    controller.observe(scene(enemy("calm", hostile=False, ally=True), foe), 1)
    assert controller.focus is None


def test_the_gun_takes_what_cannot_be_hurt_only_when_nothing_else_is_there():
    scenery = enemy("scenery", distance=6, lockable=False)
    foe = enemy("foe", distance=20)
    controller = Controller()
    assert controller.choose_target(scene(scenery, foe)) == "foe"
    assert controller.choose_target(scene(scenery)) == "scenery"
    # The same for a machine so far outside the picture that the game drops the hits on it.
    outside = enemy("outside", distance=9, in_picture=False)
    assert controller.choose_target(scene(scenery, outside, foe)) == "foe"
    assert controller.choose_target(scene(scenery, outside)) == "outside"
    # Neuro may still pick it herself.
    snapshot = ready(controller, scene(scenery, foe))
    accepted(controller, "pod_target", {"target": "scenery"}, snapshot)
    assert controller.choose_target(snapshot) == "scenery"


def test_the_gun_leaves_a_machine_whose_fight_pauses_for_one_that_fights():
    pauses, controller = Pauses(), Controller()

    def aim(now, *rows):
        controller.now = now
        controller.aim = controller.choose_target(pauses.bridge(scene(*rows), now))
        return controller.aim

    near, far = enemy("near", distance=6), enemy("far", distance=30)
    quiet = near.model_copy(update={"hostile": None, "hp": 300})
    assert aim(0, near, far) == "near"
    # The game drops it out of its fight for single frames, which changes nothing.
    assert aim(0.2, quiet, far) == "near"
    assert aim(2, quiet, far) == "far"
    assert aim(3, quiet) == "near"
    assert aim(4, near, far) == "near"


def test_a_fight_does_not_follow_the_android_into_its_next_life():
    pauses, foe = Pauses(), enemy("a")
    quiet = foe.model_copy(update={"hostile": None})
    assert hostiles(pauses.bridge(scene(foe), 0))
    assert hostiles(pauses.bridge(scene(quiet), 1))
    pauses.bridge(scene(foe, mode="dead", player_hp=0), 2)
    # It goes on far away. The first snapshot there still has the machine from before.
    assert not hostiles(pauses.bridge(scene(quiet), 3))


def test_a_new_scene_ends_a_picked_enemy_out_loud():
    controller = Controller()
    snapshot = ready(controller, scene(enemy("a")))
    accepted(controller, "pod_target", {"target": "a"}, snapshot)
    [event] = controller.observe(scene(enemy("a"), scene="player-2"), 1)
    assert (event.enemy.id, event.reason) == ("a", "left")
    assert controller.focus is None
    assert controller.observe(scene(enemy("a"), scene="player-3"), 2) == []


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
