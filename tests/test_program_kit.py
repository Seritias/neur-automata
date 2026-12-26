"""Programs that no Pod carries, `--no-program-kit` and `--movement-programs`."""

import re
from pathlib import Path

import pytest
from helpers import FULL, Bridge, enemy, scene
from test_pods import THREE, carrying, pod

from neur_automata.controller import Controller
from neur_automata.models import PodFeedback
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


def offered(bridge):
    action = next(a for a in bridge.session.registered if a["name"] == "pod_program")
    return action["schema"]["properties"]["program"]["enum"], action["description"]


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
        fields = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
        for tenth in range(20):
            await bridge.step(tenth / 10, **fields, **carrying(pod("A", "Laser")))
        assert bool(bridge.forces()) is kit
    assert "Repair" in bridge.forces()[0]["query"]
