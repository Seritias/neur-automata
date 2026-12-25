"""The Scanner: what she hears about a scan, and the simulator's scan."""

import pytest
from helpers import Bridge, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Control, ObjectiveMarker, PodState, Scan, Snapshot
from neur_automata.scanner import SCAN_SECONDS
from neur_automata.simulator import COOLDOWN_SECONDS, Simulator


def found(count, nonce=1, **nearest):
    where = ObjectiveMarker(**{"distance": 42.0, "up": 0.0, "ahead": 30.0, "right": -30.0,
                               **nearest})
    return Scan(nonce=nonce, hidden_items=count, nearest=where if count else None)


async def heard(bridge, start, end, **fields):
    """Every message about a scan in this time, with whether it was silent."""
    before = len(bridge.sent())
    for tenth in range(int(start * 10), int(end * 10)):
        await bridge.step(tenth / 10, **fields)
    return [row for row in bridge.sent()[before:] if "Scanner found" in row[0]]


@pytest.mark.parametrize("scan, text, silent", [
    (found(3), "The Scanner found 3 hidden items. "
               "The nearest one is about 40 m ahead to the left.", False),
    (found(1, up=-20.0), "The Scanner found 1 hidden item, "
                         "about 40 m ahead to the left, below.", False),
    (found(0), "The Scanner found no hidden items.", True),
])
async def test_a_scan_is_told_once_in_one_line(scan, text, silent):
    bridge = Bridge(human="Vedal")
    assert await heard(bridge, 0, 5) == []
    assert await heard(bridge, 5, 25, scan=scan) == [(text, silent)]
    # The count changes when the human picks one up. That is not another scan.
    if scan.hidden_items > 1:
        assert await heard(bridge, 25, 27, scan=found(scan.hidden_items - 1)) == []
    assert await heard(bridge, 27, 30) == []


async def test_the_next_scan_is_told_again():
    bridge = Bridge(human="Vedal")
    await heard(bridge, 0, 5, scan=found(2))
    assert len(await heard(bridge, 5, 10, scan=found(2, nonce=2))) == 1


async def test_a_scan_in_a_fight_is_told_at_once():
    bridge = Bridge(human="Vedal")
    fight = [enemy("a", attacking_player=True)]
    await heard(bridge, 0, 10, enemies=fight)
    assert len(await heard(bridge, 10, 10.5, enemies=fight, scan=found(0))) == 1


def test_the_result_promises_what_she_will_hear():
    controller = Controller(human="Vedal")
    pods = [PodState(pod="A", program="Scanner", cooldown_left=0, ready=True)]
    snapshot = scene(pods=pods, pod="A", program_name="Scanner", program_aimed=False)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_program", {"program": "Scanner"}, snapshot)
    assert outcome.success and "what it finds" in outcome.message


def test_a_pod_that_scans_is_busy_and_joins_no_charge():
    controller = Controller(human="Vedal")
    pods = [PodState(pod="A", program="Scanner", cooldown_left=0, ready=False),
            PodState(pod="B", program="P Shield", cooldown_left=0, ready=True)]
    snapshot = scene(pods=pods, pod="A", program_name="Scanner", program_aimed=False)
    controller.observe(snapshot, 0)
    again = controller.execute("pod_program", {"program": "Scanner"}, snapshot)
    assert (again.success, again.message) == (False, "The Scanner is not ready right now.")
    shield = controller.execute("pod_program", {"program": "P Shield", "charge": 1}, snapshot)
    assert shield.success and "without a charge" in shield.message
    assert controller.control(snapshot, True).program_charge == 0


# The simulator ---------------------------------------------------------------


class Scanning:
    """A simulator whose Pod A carries the Scanner, driven by hand."""

    def __init__(self, monkeypatch, **request):
        self.now = 1000.0
        monkeypatch.setattr("neur_automata.simulator.time.monotonic", lambda: self.now)
        self.sim = Simulator(scene="walk")
        self.sim.start_scene()
        self.sim.enemies = [enemy("a", hp=100000, max_hp=100000)]
        self.sim.equip({"A": "Scanner", "B": "P Shield"})
        self.revision = 0
        self.run(0.1, program_nonce=1, program_pod="A", program="Scanner", **request)

    def run(self, seconds, **fields) -> Snapshot:
        for _ in range(round(seconds * 10)):
            self.revision += 1
            shown = self.sim.snapshot()
            self.sim.apply(Control(session=shown.session, based_on_seq=shown.seq, takeover=True,
                                   revision=self.revision, **{"lease_ms": 500, "fire": False,
                                                              **fields}))
            self.now += 0.1
            self.sim.step(0.1, self.now)
        return self.sim.snapshot()


def test_a_simulated_scan_finds_the_hidden_items_until_it_ends(monkeypatch):
    scanning = Scanning(monkeypatch)
    shown = scanning.run(1)
    assert shown.pod_feedback.program_status == "activated"
    assert shown.scan.nonce == 1 and shown.scan.hidden_items == 2
    assert shown.scan.nearest.distance == 30
    # Only the Pod that scans is busy, and its cooldown starts when the scan ends.
    assert [(pod.ready, pod.cooldown_left) for pod in shown.pods] == [(False, 0), (True, 0)]
    shown = scanning.run(SCAN_SECONDS)
    assert shown.scan is None
    assert COOLDOWN_SECONDS - 2 < shown.pods[0].cooldown_left <= COOLDOWN_SECONDS


@pytest.mark.parametrize("change", [
    dict(fire=True, target="a"),
    dict(program_nonce=2, program_pod="B", program="P Shield"),
    dict(switch_nonce=1, switch_pod="B"),
    dict(takeover=False),
])
def test_a_simulated_scan_ends_early(monkeypatch, change):
    scanning = Scanning(monkeypatch)
    assert scanning.run(1).scan is not None
    if change.pop("takeover", True):
        shown = scanning.run(0.1, **change)
    else:
        scanning.now += 1  # past the lease
        scanning.sim.step(0.1, scanning.now)
        shown = scanning.sim.snapshot()
    assert shown.scan is None and shown.pods[0].cooldown_left > 0
    if "program" in change:
        assert shown.pod_feedback.program_status == "activated"


def test_a_gun_that_was_shooting_waits_for_the_scan(monkeypatch):
    shooting = dict(fire=True, target="a")
    scanning = Scanning(monkeypatch, **shooting)
    scanning.run(5, **shooting)
    assert scanning.sim.enemies[0].hp == 100000 and scanning.sim.scan.request is not None
    scanning.run(SCAN_SECONDS, **shooting)
    assert scanning.sim.enemies[0].hp < 100000
