"""The program kit, `--no-program-kit` and `--movement-programs`."""

import re
from pathlib import Path

import pytest
from helpers import FULL, Bridge, enemy, scene
from test_pods import THREE, carrying, pod

from neur_automata.controller import Controller
from neur_automata.models import PodFeedback, Scan
from neur_automata.program_kit import KIT, MOVEMENT

NATIVE = Path(__file__).parents[1] / "native"


def started(*enemies, kit=True, **fields):
    controller = Controller(human="Vedal", program_kit=kit)
    snapshot = scene(*enemies, **{**THREE, **fields})
    controller.observe(snapshot, 0)
    return controller, snapshot


def fired(controller, snapshot, **args):
    outcome = controller.execute("pod_program", args, snapshot)
    return outcome, controller.control(snapshot, True)


def test_the_adapter_knows_every_program_of_the_kit():
    known = re.findall(r'\{\d+, "([^"]+)"', (NATIVE / "programs.hpp").read_text("utf-8"))
    assert sorted(KIT + MOVEMENT) == sorted(known)


# Which Pod fires -------------------------------------------------------------


@pytest.mark.parametrize("pods, expected", [((0, 0, 0), "B"), ((0, 9, 0), "A")])
def test_the_selected_pod_fires_it_if_it_is_off_cooldown(pods, expected):
    controller, snapshot = started(**carrying(*(
        pod(name, program, left)
        for name, program, left in zip("ABC", ("Laser", "P Shield", "Bomb"), pods, strict=True)
    ), selected="B"))
    outcome, control = fired(controller, snapshot, program="Repair", charge=1)
    assert outcome.success
    assert (control.program_pod, control.program, control.program_kit) == (expected, "Repair", True)
    assert control.program_charge == min(1, pods.count(0) - 1)


@pytest.mark.parametrize("cooldowns, expected", [
    ((0, 0, 0), "A"),
    ((0, 0, 19), "A"),
    ((9, 0, 0), "C"),  # the one that carries it, before any other
    ((9, 0, 19), "B"),
])
def test_a_program_of_another_pod_fires_from_the_selected_one(cooldowns, expected):
    controller, snapshot = started(**carrying(*(
        pod(name, program, left)
        for name, program, left in zip(
            "ABC", ("Laser", "P Shield", "Bomb"), cooldowns, strict=True)
    )))
    outcome, control = fired(controller, snapshot, program="Bomb")
    assert outcome.success and (control.program_pod, control.program) == (expected, "Bomb")
    assert ("becomes the selected Pod" in outcome.message) is (expected != "A")


def test_a_program_fires_from_the_pod_she_has_just_switched_to():
    controller, snapshot = started(**THREE)
    assert controller.execute("pod_switch", {"pod": "C"}, snapshot).success
    outcome, control = fired(controller, snapshot, program="Repair")
    assert control.program_pod == "C" and "becomes the selected Pod" not in outcome.message


@pytest.mark.parametrize("other", ["P Shield", "Scanner"])
def test_no_other_pod_takes_over_a_scan_that_runs(other):
    controller, snapshot = started(**carrying(
        pod("A", "Laser", ready=False), pod("B", other)), scan=Scan(nonce=1, hidden_items=0))
    outcome, control = fired(controller, snapshot, program="Scanner")
    assert not outcome.success and control.program_nonce == 0
    # Another program ends the scan, as before.
    assert fired(controller, snapshot, program="Repair")[1].program_pod == "B"


@pytest.mark.parametrize("left", [0, 5])
@pytest.mark.parametrize("lock", ["riding", "fishing", "person", "other"])
def test_where_the_game_takes_no_program_each_is_refused_at_once(lock, left):
    pods = carrying(*(pod(name, "Laser", left) for name in "ABC"))
    controller, snapshot = started(**pods, program_lock=lock)
    for program in ("Laser", "Repair"):
        outcome, control = fired(controller, snapshot, program=program)
        assert not outcome.success and control.program_nonce == 0 and not controller.due
        assert outcome.message.startswith("Can't use this now: ") is (lock != "other")
    # The rest of the Pod works, but the lure cannot be changed.
    assert controller.execute("pod_switch", {"pod": "B"}, snapshot).success is (lock != "fishing")


def test_a_kit_laser_goes_at_her_target():
    controller, snapshot = started(enemy("a"), **carrying(pod("A", "Repair")))
    outcome, control = fired(controller, snapshot, program="Laser")
    assert outcome.success and (control.target, control.program_kit) == ("a", True)
    controller, snapshot = started(**carrying(pod("A", "Repair")))
    outcome, control = fired(controller, snapshot, program="Laser")
    assert outcome.success and control.program_nonce == 0  # it waits for one


async def test_a_charge_that_a_pause_ended_starts_again_after_it():
    bridge = Bridge(human="Vedal")
    play = dict(**THREE, capabilities=FULL)
    await bridge.step(0, **play)
    assert (await bridge.act("pod_program", {"program": "Repair", "charge": 2}))["success"]
    await bridge.step(0.1, **play)
    nonce = bridge.gateway.controls[-1].program_nonce
    charging = PodFeedback(program_nonce=nonce, program_status="charging")
    await bridge.step(0.5, **play, pod_feedback=charging)
    for tenth in range(10, 50):
        await bridge.step(tenth / 10, **play | dict(mode="paused"), pod_feedback=charging)
    before = len(bridge.sent())
    dropped = PodFeedback(program_nonce=nonce, program_status="rejected",
                          program_reason="ownership_lost")
    for tenth in range(50, 80):
        await bridge.step(tenth / 10, **play, pod_feedback=dropped)
    assert bridge.sent(before) == []
    again = bridge.gateway.controls[-1]
    assert (again.program, again.program_charge, again.program_kit) == ("Repair", 2, True)
    assert again.program_nonce == nonce + 1


async def test_a_critical_moment_offers_what_the_kit_protects_with():
    for kit in (False, True):
        bridge = Bridge(human="Vedal", program_kit=kit)
        bridge.session.controller.gun_used = True
        fields = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
        for tenth in range(20):
            await bridge.step(tenth / 10, **fields, **carrying(pod("A", "Laser")))
        assert bool(bridge.forces()) is kit
    assert "Repair" in bridge.forces()[0]["query"]
