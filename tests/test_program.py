import re
import time
from pathlib import Path

import pytest
from helpers import FULL, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Capabilities, Control, PodFeedback
from neur_automata.simulator import Simulator
from neur_automata.world import AIMED

LASER = Capabilities(fire=True, independent_target=True, program=True)


def two(**fields):
    return scene(enemy("a", distance=5), enemy("b", distance=9, hp=200), **fields)


def queued():
    controller = Controller()
    snapshot = two()
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_program", {}, snapshot)
    assert outcome.success and "Firing the Laser" in outcome.message
    assert controller.control(snapshot, True).program_nonce == 1
    return controller, snapshot


def test_a_program_asked_for_twice_is_said_to_be_on_its_way():
    controller, snapshot = queued()
    again = controller.execute("pod_program", {}, snapshot)
    assert (again.success, again.message) == (True, "The Laser is already on its way.")
    assert controller.control(snapshot, True).program_nonce == 1


@pytest.mark.parametrize("status", ["idle", "queued", "sent"])
def test_nonterminal_feedback_does_not_acknowledge_game_activation(status):
    controller, snapshot = queued()
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status=status)
    assert controller.program_observed(snapshot) is None
    assert controller.program_requested


@pytest.mark.parametrize("status", ["activated", "rejected"])
def test_terminal_feedback_matches_request_and_is_reported_once(status):
    controller, snapshot = queued()
    snapshot.pod_feedback = PodFeedback(
        program_nonce=99, program_status=status, program_reason="not_ready"
    )
    assert controller.program_observed(snapshot) is None
    assert controller.program_requested
    snapshot.pod_feedback.program_nonce = 1
    result = controller.program_observed(snapshot)
    # The action's result announced the shot, so only a failure is news.
    assert result == (None if status == "activated" else "Laser did not fire: it was not ready.")
    assert not controller.program_requested
    assert controller.program_observed(snapshot) is None
    assert controller.control(snapshot, True).program_nonce == 0


@pytest.mark.parametrize("target", ["locked", "b"])
def test_new_target_cancels_queued_program_instead_of_moving_it_there(target):
    controller, snapshot = queued()
    snapshot.human_target = "b"
    assert controller.execute("pod_target", {"target": target}, snapshot).success
    command = controller.control(snapshot, True)
    assert command.program_nonce == 0
    assert controller.aim == "b"


def test_a_refused_target_or_the_gun_switch_does_not_cancel_the_request():
    controller, snapshot = queued()
    bound = controller.control(snapshot, True)
    assert not controller.execute("pod_target", {"target": "missing"}, snapshot).success
    assert controller.execute("pod_fire", {"on": True}, snapshot).success
    command = controller.control(snapshot, True)
    # The adapter rejects a queued or sent program whose revision or target changed.
    assert (command.program_nonce, command.revision, command.target) == (
        1, bound.revision, bound.target
    )
    assert command.fire


def test_the_light_or_the_same_target_does_not_cancel_a_laser():
    controller, snapshot = queued()
    bound = controller.control(snapshot, True)
    assert controller.execute("pod_light", {"on": True}, snapshot).success
    assert controller.execute("pod_target", {"target": "a"}, snapshot).success
    command = controller.control(snapshot, True)
    assert (command.program_nonce, command.revision, command.target) == (1, bound.revision, "a")
    assert command.light


def test_a_new_target_or_a_lost_one_does_not_cancel_a_program_without_a_target():
    controller = Controller()
    snapshot = two()
    snapshot.program_name, snapshot.program_aimed = "Repair", False
    controller.observe(snapshot, 0)
    assert controller.execute("pod_target", {"target": "b"}, snapshot).success
    assert controller.execute("pod_program", {}, snapshot).success
    bound = controller.control(snapshot, True)
    for target in ("bullets", "a"):
        assert controller.execute("pod_target", {"target": target}, snapshot).success
    dead = two()
    dead.program_name, dead.program_aimed = "Repair", False
    dead.enemies[0].hp = 0
    assert [event.reason for event in controller.observe(dead, 1)] == ["destroyed"]
    command = controller.control(dead, True)
    assert (command.program_nonce, command.revision) == (1, bound.revision)
    assert controller.program_observed(dead) is None
    # Once the game has answered for it, a new setting counts again.
    dead.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    controller.program_observed(dead)
    settled = controller.revision
    assert controller.execute("pod_target", {"target": "locked"}, dead).success
    assert controller.revision > settled


def test_a_laser_is_requested_with_the_gun_off():
    controller = Controller()
    snapshot = two()
    controller.observe(snapshot, 0)
    assert controller.execute("pod_program", {}, snapshot).success
    command = controller.control(snapshot, True)
    assert (command.target, command.fire, command.program_nonce) == ("a", False, 1)
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot, 10.0) is None
    # What her Laser was fired at counts as her target when it dies.
    assert controller.neuro_targets(11.0) == {"a"}


def test_automatic_target_change_cancels_queued_program():
    controller, snapshot = queued()
    assert controller.program_target == "a"
    snapshot.enemies[0].hp = 0
    command = controller.control(snapshot, True)
    assert controller.aim == "b" and command.program_nonce == 0


def test_a_laser_on_its_way_keeps_its_target_when_the_rule_prefers_another():
    controller, snapshot = queued()
    snapshot.enemies[1].distance = 1
    command = controller.control(snapshot, True)
    assert controller.choose_target(snapshot) == "b"
    assert command.target == controller.program_target == "a" and command.program_nonce == 1
    # The gun goes to the nearer one as soon as the Laser is out.
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot) is None
    assert controller.control(snapshot, True).target == "b"


def test_a_laser_on_its_way_keeps_a_target_that_goes_out_of_sight():
    controller, snapshot = queued()
    controller.gun_on = True
    assert controller.control(snapshot, True).fire
    snapshot.enemies[0].visible = False
    controller.observe(snapshot, 1.5)
    command = controller.control(snapshot, True)
    assert (command.target, command.program_nonce) == ("a", 1)
    assert not command.fire  # the gun does not shoot at the wall
    snapshot.enemies[0].visible = True
    command = controller.control(snapshot, True)
    assert (command.target, command.program_nonce, command.fire) == ("a", 1, True)


@pytest.mark.parametrize("change", [dict(targetable=False), dict(ally=True)])
def test_a_laser_on_its_way_leaves_a_creature_it_can_no_longer_hit(change):
    controller, snapshot = queued()
    snapshot.enemies[0] = snapshot.enemies[0].model_copy(update=change)
    command = controller.control(snapshot, True)
    assert (command.target, command.program_nonce) == ("b", 0)


def passing(controller, now, *enemies, **feedback):
    """One snapshot, as the bridge handles it."""
    snapshot = scene(*enemies, capabilities=LASER, pod_feedback=PodFeedback(**feedback))
    controller.observe(snapshot, now)
    line = controller.program_observed(snapshot, now)
    control = controller.control(snapshot, True, now)
    controller.sending(control)
    return line, control.program_nonce, control.target


@pytest.mark.parametrize("after", [
    [enemy("b", distance=20)],  # the first target is gone
    [enemy("a", hp=2), enemy("b", distance=20)],  # nothing hurts it any more
])
def test_a_laser_whose_target_is_gone_goes_at_the_next_one_of_the_rule(after):
    controller = Controller()
    a, b = enemy("a"), enemy("b", distance=20)
    passing(controller, 0, a, b)
    assert controller.execute("pod_program", {}, scene(a, b, capabilities=LASER)).success
    assert passing(controller, 0.1, a, b) == (None, 1, "a")
    # The adapter binds a request to its target, so another one follows its answer.
    assert passing(controller, 0.2, *after)[:2] == (None, 0)
    rejected = dict(program_nonce=1, program_status="rejected", program_reason="target_lost")
    assert passing(controller, 0.3, *after, **rejected)[:2] == (None, 0)
    assert passing(controller, 0.4, *after, **rejected) == (None, 2, "b")


def test_a_laser_at_the_creature_she_picked_goes_at_no_other():
    controller = Controller()
    a, b = enemy("a"), enemy("b", distance=20)
    passing(controller, 0, a, b)
    assert controller.execute("pod_target", {"target": "a"}, scene(a, b)).success
    assert controller.execute("pod_program", {}, scene(a, b, capabilities=LASER)).success
    assert passing(controller, 0.1, a, b) == (None, 1, "a")
    rejected = dict(program_nonce=1, program_status="rejected", program_reason="target_lost")
    lines = [passing(controller, now, b, **rejected) for now in (0.2, 0.3, 0.4)]
    assert [line for line, _, _ in lines if line] == ["Laser did not fire: the target was lost."]
    assert all(nonce == 0 for _, nonce, _ in lines)


def test_a_laser_that_cannot_be_aimed_is_refused():
    controller = Controller()
    unaimed = scene(
        enemy("a"), capabilities=Capabilities(fire=True, program=True, laser=False),
        program_ready=True,
    )
    controller.observe(unaimed, 0)
    result = controller.execute("pod_program", {}, unaimed)
    assert not result.success and result.message


@pytest.mark.parametrize("fields", [
    dict(capabilities=Capabilities(fire=True, program=True, laser=False)),
    dict(mode="flight", capabilities=Capabilities(fire=True, program=True),
         program_name="Missile burst", program_aimed=False),
])
def test_a_pending_laser_is_dropped_when_the_pod_can_no_longer_aim(fields):
    for look_first in (True, False):
        controller, snapshot = queued()
        shared = snapshot.model_copy(update=fields)
        if look_first:
            controller.observe(shared, 1)
        assert controller.control(shared, True).program_nonce == 0


HIDDEN = enemy("a", distance=20, visible=False)
IN_SIGHT = HIDDEN.model_copy(update={"visible": True})


@pytest.mark.parametrize("nobody", [scene(), scene(HIDDEN), scene(enemy("m", hostile=False))])
@pytest.mark.parametrize("rule", ["locked", "bullets"])
def test_a_laser_without_a_target_waits_for_the_first_one(nobody, rule):
    controller = Controller()
    controller.observe(nobody, 0)
    controller.execute("pod_target", {"target": rule}, nobody)
    result = controller.execute("pod_program", {}, nobody)
    assert (result.success, result.message) == (
        True,
        "The Pod has no hostile that it can hit right now. The Laser waits for up to 30 s and "
        "fires at the first one in the Pod's line of sight.",
    )
    controller.observe(nobody, 29)
    assert controller.control(nobody, True).program_nonce == 0
    seen = scene(IN_SIGHT)
    controller.observe(seen, 29.5)
    control = controller.control(seen, True)
    assert (control.program, control.program_nonce, control.target) == ("Laser", 1, "a")


def test_a_laser_that_no_hostile_came_for_is_told_once_and_does_not_fire_later():
    controller = Controller()
    controller.observe(scene(), 0)
    assert controller.execute("pod_program", {}, scene()).success
    controller.observe(scene(mode="paused"), 10)  # a hold takes nothing of the 30 s
    controller.observe(scene(), 100)
    assert controller.program_observed(scene()) is None
    controller.observe(scene(), 131)
    assert controller.program_observed(scene()) == (
        "Laser did not fire: no hostile came into the Pod's line of sight in time.")
    seen = scene(IN_SIGHT)
    controller.observe(seen, 132)
    assert controller.program_observed(seen) is None
    assert controller.control(seen, True).program_nonce == 0


def test_a_program_without_a_target_of_hers_does_not_wait_for_one():
    controller = Controller()
    alone = scene(program_name="Bomb", program_aimed=False)
    controller.observe(alone, 0)
    assert controller.execute("pod_program", {}, alone).success
    assert controller.control(alone, True).program == "Bomb"


AIMING = sorted(AIMED - {"Laser"})


def test_the_adapter_and_the_bridge_agree_on_the_programs_that_aim():
    source = (Path(__file__).parents[1] / "native" / "programs.hpp").read_text("utf-8")
    listed = dict(re.findall(r'\{\d+, "([^"]+)", Aiming::(\w+)\}', source))
    assert {name for name, aiming in listed.items() if aiming != "by_itself"} == AIMED
    assert [name for name, aiming in listed.items() if aiming == "needs_target"] == ["Laser"]


@pytest.mark.parametrize("program", AIMING)
def test_every_program_that_aims_goes_at_her_target(program):
    controller = Controller()
    # On a Pod whose gun fires where the human aims, with the gun off.
    snapshot = two(program_name=program, human_target="a",
                   capabilities=FULL.model_copy(update={"independent_target": False}))
    controller.observe(snapshot, 0)
    controller.focus = "b"
    outcome = controller.execute("pod_program", {}, snapshot)
    assert outcome.success and " at " in outcome.message
    control = controller.control(snapshot, True)
    assert (control.target, control.fire, control.program) == ("b", False, program)
    # It follows her target until it launches, and one that is gone does not stop it.
    controller.focus = "a"
    moved = controller.control(snapshot, True)
    assert (moved.target, moved.program_nonce, moved.revision) == ("a", 1, control.revision)
    snapshot.enemies.clear()
    controller.observe(snapshot, 1)
    alone = controller.control(snapshot, True)
    assert (alone.target, alone.program_nonce) == (None, 1)
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot, 2.0) is None
    assert controller.control(snapshot, True).target is None


def test_a_program_that_needs_no_target_takes_one_that_comes_while_it_charges():
    controller = Controller()
    alone = scene(program_name="Slow")
    controller.observe(alone, 0)
    assert controller.execute("pod_program", {}, alone).message == "Firing the Slow."
    controller.sending(controller.control(alone, True))
    seen = scene(IN_SIGHT, program_name="Slow")
    controller.observe(seen, 1)
    control = controller.control(seen, True)
    assert (control.target, control.program_nonce) == (IN_SIGHT.id, 1)


@pytest.mark.parametrize("program", ["Repair", "Blade", "Wire", "Missile", "Decoy", "Mirage"])
def test_the_other_programs_get_no_target(program):
    controller = Controller()
    snapshot = two(program_name=program,
                   capabilities=FULL.model_copy(update={"independent_target": False}))
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_program", {}, snapshot)
    assert outcome.success and " at " not in outcome.message
    assert controller.control(snapshot, True).target is None


def test_an_adapter_that_cannot_aim_a_program_gets_no_target_for_it():
    controller = Controller()
    snapshot = two(program_name="Hammer", capabilities=FULL.model_copy(
        update={"independent_target": False, "program_aim": False}))
    controller.observe(snapshot, 0)
    assert " at " not in controller.execute("pod_program", {}, snapshot).message
    control = controller.control(snapshot, True)
    assert (control.target, control.program) == (None, "Hammer")


def test_cooldown_and_suspension_are_explained():
    controller = Controller()
    cooling = scene(enemy("a", distance=5), program_ready=False)
    controller.observe(cooling, 0)
    assert "cooling down" in controller.execute("pod_program", {}, cooling).message
    paused = two()
    paused.mode = "paused"
    assert "the game is paused" in controller.execute("pod_program", {}, paused).message


@pytest.mark.parametrize("change", ["session", "pause", "capability", "disconnect"])
def test_request_cannot_resume_after_ownership_or_capability_loss(change):
    controller, snapshot = queued()
    if change == "session":
        snapshot.session = "new-native-session"
        controller.observe(snapshot, 1)
    elif change == "pause":
        snapshot.mode = "paused"
    elif change == "capability":
        snapshot.capabilities = Capabilities(fire=True, independent_target=True)
        controller.observe(snapshot, 1)
    assert controller.control(snapshot, change != "disconnect").program_nonce == 0
    snapshot.mode = "world"
    snapshot.capabilities = Capabilities(fire=True, independent_target=True, program=True)
    assert controller.control(snapshot, True).program_nonce == 0


def test_simulator_repeated_program_nonce_activates_once_and_reports_it():
    simulator = Simulator()
    snapshot = simulator.snapshot()
    command = Control(
        session=snapshot.session, based_on_seq=snapshot.seq, revision=1,
        takeover=True, target="machine-2",
        program_nonce=1, program_pod="A", program="Laser",
    )
    before = simulator.enemies[1].hp
    for _ in range(20):
        assert simulator.apply(command)
        simulator.step(.1, time.monotonic())
    assert simulator.programs == 1 and simulator.enemies[1].hp == before - 120
    feedback = simulator.snapshot().pod_feedback
    assert feedback.program_nonce == 1 and feedback.program_status == "activated"


@pytest.mark.parametrize("reason", ["not_ready", "target_lost", "unavailable"])
def test_simulator_consumes_rejected_nonce_without_late_activation(reason):
    simulator = Simulator()
    snapshot = simulator.snapshot()
    command = Control(
        session=snapshot.session, based_on_seq=snapshot.seq, revision=1,
        takeover=reason != "unavailable", target="machine-2",
        program_nonce=1, program_pod="A", program="Laser",
    )
    if reason == "not_ready":
        simulator.ready_at["A"] = time.monotonic() + 5
    elif reason == "target_lost":
        command.target = "missing"
    assert simulator.apply(command)
    simulator.step(.1, time.monotonic())
    feedback = simulator.snapshot().pod_feedback
    assert feedback.program_nonce == 1 and feedback.program_status == "rejected"
    assert feedback.program_reason == reason
    simulator.ready_at["A"] = 0
    command.takeover = True
    command.target = "machine-2"
    assert simulator.apply(command)
    simulator.step(.1, time.monotonic())
    assert simulator.programs == 0
    command.program_nonce = 2
    assert simulator.apply(command)
    simulator.step(.1, time.monotonic())
    assert simulator.programs == 1


def test_programs_the_game_aims_itself_need_no_target():
    controller = Controller()
    snapshot = scene(program_name="Repair", program_aimed=False)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_program", {}, snapshot)
    assert outcome.success and outcome.message.startswith("Firing the Repair.")
    control = controller.control(snapshot, True)
    assert control.takeover and control.program_nonce == 1 and not control.fire
    snapshot.pod_feedback = PodFeedback(program_nonce=1, program_status="activated")
    assert controller.program_observed(snapshot) is None
    assert controller.control(snapshot, True).program_nonce == 0
