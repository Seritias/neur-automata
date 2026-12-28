import re
from pathlib import Path

import pytest
from helpers import FULL, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Capabilities, PodFeedback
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


def test_terminal_feedback_matches_request_and_is_reported_once():
    controller, snapshot = queued()
    snapshot.pod_feedback = PodFeedback(
        program_nonce=99, program_status="rejected", program_reason="not_ready"
    )
    assert controller.program_observed(snapshot) is None
    assert controller.program_requested
    snapshot.pod_feedback.program_nonce = 1
    result = controller.program_observed(snapshot)
    assert result.message == "Laser did not fire: it was not ready."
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


def test_automatic_target_change_cancels_queued_program():
    controller, snapshot = queued()
    assert controller.program_target == "a"
    snapshot.enemies[0].hp = 0
    command = controller.control(snapshot, True)
    assert controller.aim == "b" and command.program_nonce == 0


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
    failed = controller.program_observed(snapshot, now)
    control = controller.control(snapshot, True, now)
    controller.sending(control)
    return failed and failed.message, control.program_nonce, control.target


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


def test_a_laser_at_the_creature_she_picked_is_asked_for_again_while_that_one_is_there():
    # The adapter loses a machine that changes to its other body.
    controller = Controller()
    a, b = enemy("a", distance=20), enemy("b")
    passing(controller, 0, a, b)
    assert controller.execute("pod_target", {"target": "a"}, scene(a, b)).success
    assert controller.execute("pod_program", {}, scene(a, b, capabilities=LASER)).success
    assert passing(controller, 0.1, a, b) == (None, 1, "a")
    rejected = dict(program_nonce=1, program_status="rejected", program_reason="target_lost")
    steps = [passing(controller, now, a, b, **rejected) for now in (0.2, 0.3)]
    assert [line for line, _, _ in steps] == [None, None] and steps[-1][1:] == (2, "a")


def test_the_adapter_and_the_bridge_agree_on_the_programs_that_aim():
    source = (Path(__file__).parents[1] / "native" / "programs.hpp").read_text("utf-8")
    listed = dict(re.findall(r'\{\d+, "([^"]+)", Aiming::(\w+)\}', source))
    assert {name for name, aiming in listed.items() if aiming != "by_itself"} == AIMED
    assert [name for name, aiming in listed.items() if aiming == "needs_target"] == ["Laser"]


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


def test_a_program_that_aims_goes_at_her_target():
    program = "Wave"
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
