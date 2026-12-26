"""The program kit, `--no-program-kit` and `--movement-programs`."""

import re
from pathlib import Path

import pytest
from helpers import FULL, Bridge, enemy, scene
from test_pods import THREE, Game, carrying, pod

from neur_automata import cli
from neur_automata.controller import Controller
from neur_automata.models import Capabilities, PodFeedback, Scan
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


# What she is offered ---------------------------------------------------------


async def test_she_is_offered_every_program_of_the_kit():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, **THREE, capabilities=FULL)
    names, description = offered(bridge)
    assert set(names) == set(KIT) and len(names) == len(KIT)
    # A row for each, and none names a Pod.
    rows = [row for row in description.splitlines() if row.startswith("- ")]
    assert len(rows) == len(KIT) and not any("(Pod " in row for row in rows)
    await bridge.reconnect()
    assert "programs that no Pod has equipped" in bridge.sent()[0][0]


async def test_with_the_kit_off_it_is_not_there():
    bridge = Bridge(human="Vedal", program_kit=False)
    await bridge.reconnect()
    await bridge.step(0, **THREE, capabilities=FULL)
    names, description = offered(bridge)
    assert names == ["Laser", "P Shield", "Bomb"]
    assert "Repair" not in description and "no Pod has equipped" not in bridge.sent()[0][0]
    result = await bridge.act("pod_program", {"program": "Repair"})
    assert not result["success"]
    await bridge.step(0.1, **THREE, capabilities=FULL)
    control = bridge.gateway.controls[-1]
    assert control.program_nonce == 0 and not control.program_kit


async def test_the_programs_that_move_the_android_are_an_option():
    bridge = Bridge(human="Vedal", movement_programs=True)
    await bridge.reconnect()
    assert "Mirage, Wave, Wire and Missile move the android." in bridge.sent()[0][0]
    await bridge.step(0, **THREE, capabilities=FULL)
    names, description = offered(bridge)
    assert set(names) == set(KIT + MOVEMENT)
    assert (await bridge.act("pod_program", {"program": "Missile"}))["success"]
    await bridge.step(0.1, **THREE, capabilities=FULL)
    control = bridge.gateway.controls[-1]
    assert (control.program, control.program_kit) == ("Missile", True)


async def test_without_the_option_only_an_equipped_one_of_them_is_there():
    bridge = Bridge(human="Vedal")
    await bridge.reconnect()
    await bridge.step(0, capabilities=FULL, **carrying(pod("A", "Laser"), pod("B", "Wave")))
    names, description = offered(bridge)
    assert set(names) & set(MOVEMENT) == {"Wave"} and "- Wave: " in description
    assert not any(name in bridge.sent()[0][0] for name in MOVEMENT)
    # The selected Pod fires that one too.
    assert (await bridge.act("pod_program", {"program": "Wave"}))["success"]
    await bridge.step(0.1, capabilities=FULL, **carrying(pod("A", "Laser"), pod("B", "Wave")))
    control = bridge.gateway.controls[-1]
    assert (control.program_pod, control.program, control.program_kit) == ("A", "Wave", True)


@pytest.mark.parametrize("flags, human, kit", [
    ([], "Vedal", KIT),
    (["--no-program-kit", "--human", "Anny"], "Anny", ()),
    (["--movement-programs"], "Vedal", KIT + MOVEMENT),
])
def test_the_options_reach_the_bridge(monkeypatch, flags, human, kit):
    made = []

    class Session(cli.NeuroSession):
        async def run(self):
            made.append((self.human, self.controller.kit))

    monkeypatch.delenv("NEUR_AUTOMATA_HUMAN", raising=False)
    monkeypatch.setattr(cli, "NeuroSession", Session)
    monkeypatch.setattr("sys.argv", ["neur-automata", "bridge", "--port", "0", *flags])
    cli.main()
    assert made == [(human, kit)]


def test_there_are_no_movement_programs_without_the_kit(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", [
        "neur-automata", "bridge", "--no-program-kit", "--movement-programs"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "not allowed with argument --no-program-kit" in capsys.readouterr().err


async def test_another_loadout_changes_nothing_she_is_offered():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, **THREE, capabilities=FULL)
    before = len(bridge.socket.commands("actions/register"))
    await bridge.act("pod_program", {"program": "Repair"})
    for tenth in range(1, 30):
        await bridge.step(tenth / 10, **THREE, capabilities=FULL)
    assert len(bridge.socket.commands("actions/register")) == before
    await bridge.step(3, capabilities=FULL, **carrying(
        pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Repair")))
    assert len(bridge.socket.commands("actions/register")) == before


@pytest.mark.parametrize("fields", [
    carrying(pod("A", ""), pod("B", ""), pod("C", "")),
    dict(mode="flight"),
    dict(capabilities=FULL.model_copy(update={"program": False})),
])
def test_nothing_is_offered_where_no_pod_could_fire_it(fields):
    controller, snapshot = started(**fields)
    assert not set(controller.ready_programs(snapshot)) & set(KIT) - {"Laser", "P Shield", "Bomb"}
    outcome, control = fired(controller, snapshot, program="Repair")
    assert not outcome.success and control.program_nonce == 0


def test_a_laser_that_cannot_be_aimed_is_not_in_the_kit():
    carried = carrying(pod("A", "Repair"))
    controller, snapshot = started(enemy("a"), **carried)
    assert "Laser" in controller.ready_programs(snapshot)
    without = FULL.model_copy(update={"laser": False})
    controller, snapshot = started(enemy("a"), **carried, capabilities=without)
    assert "Laser" not in controller.ready_programs(snapshot)


# Which Pod fires -------------------------------------------------------------


@pytest.mark.parametrize("selected, pods, expected", [
    ("B", (0, 0, 0), "B"),
    ("B", (0, 9, 0), "A"),
    ("A", (9, 9, 0), "C"),
])
def test_the_selected_pod_fires_it_if_it_is_off_cooldown(selected, pods, expected):
    controller, snapshot = started(**carrying(*(
        pod(name, program, left)
        for name, program, left in zip("ABC", ("Laser", "P Shield", "Bomb"), pods, strict=True)
    ), selected=selected))
    outcome, control = fired(controller, snapshot, program="Repair", charge=1)
    assert outcome.success
    assert (control.program_pod, control.program, control.program_kit) == (expected, "Repair", True)
    assert control.program_charge == min(1, pods.count(0) - 1)


def test_a_pod_without_a_program_does_not_fire_one_of_the_kit():
    controller, snapshot = started(**carrying(
        pod("A", "Laser"), pod("B", "", ready=True), selected="B"))
    _, control = fired(controller, snapshot, program="Repair")
    assert control.program_pod == "A"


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


def test_an_equipped_program_waits_for_the_first_pod_that_is_ready():
    controller, snapshot = started(**carrying(
        pod("A", "Laser", 11.1), pod("B", "P Shield", 19), pod("C", "Bomb", 15)))
    outcome, control = fired(controller, snapshot, program="P Shield")
    assert not outcome.success and "12 s left" in outcome.message
    assert control.program_nonce == 0


def test_a_program_waits_for_its_cooldown_while_the_selected_pod_is_busy():
    controller, snapshot = started(**carrying(
        pod("A", "Laser", ready=False), pod("B", "P Shield", 2)))
    outcome, _ = fired(controller, snapshot, program="P Shield")
    assert outcome.success and "2 s" in outcome.message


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


def test_a_program_of_the_kit_can_wait_for_the_end_of_a_hold():
    controller, snapshot = started(enemy("a"))
    held = scene(mode="paused", capabilities=Capabilities(), **THREE)
    assert fired(controller, held, program="Repair")[0].success
    controller.observe(snapshot, 1)
    assert controller.control(snapshot, True).program == "Repair"


def test_the_kit_waits_for_the_first_pod_that_is_ready():
    controller, snapshot = started(**carrying(
        pod("A", "Laser", 15.2), pod("B", "P Shield", 20), pod("C", "Bomb", 11.1)))
    outcome, control = fired(controller, snapshot, program="Repair")
    assert not outcome.success and "12 s left" in outcome.message
    assert control.program_nonce == 0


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


# The simulator ---------------------------------------------------------------


def test_the_simulator_fires_the_kit_and_keeps_the_loadout(monkeypatch):
    game = Game(monkeypatch, {"A": "Laser", "B": "", "C": "Bomb"})
    game.simulator.player["player_hp"] = 100
    request = dict(program_nonce=1, program_pod="A", program="Repair")
    refused = game.send(**request)
    assert refused.pod_feedback.program_reason == "program_changed"
    done = game.send(**request | dict(program_nonce=2, program_kit=True))
    assert done.pod_feedback.program_status == "activated" and done.player_hp > 100
    assert [row.program for row in done.pods] == ["Laser", "", "Bomb"]
    assert done.pods[0].cooldown_left > 0
    empty = game.send(program_nonce=3, program_pod="B", program="Repair", program_kit=True)
    assert empty.pod_feedback.program_status == "rejected"
