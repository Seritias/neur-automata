import time

from neur_automata.controller import Controller
from neur_automata.models import Control
from neur_automata.simulator import Simulator


def test_simulator_rejects_stale_session_and_target_and_holds_human_target_constant():
    simulator = Simulator()
    now = time.monotonic()
    stale = Control(
        session="old-session",
        based_on_seq=0,
        revision=1,
        takeover=True,
        target="machine-2",
        fire=True,
    )
    assert not simulator.apply(stale)
    valid = Control(
        session=simulator.session,
        based_on_seq=0,
        revision=1,
        takeover=True,
        target="machine-2",
        fire=True,
        lease_ms=1000,
    )
    assert simulator.apply(valid)
    simulator.step(1.0, now + 0.1)
    assert simulator.enemies[1].hp < simulator.enemies[1].max_hp
    assert simulator.enemies[0].hp == simulator.enemies[0].max_hp


def test_expired_lease_releases_actuation():
    simulator = Simulator()
    assert simulator.apply(
        Control(
            session=simulator.session,
            based_on_seq=0,
            revision=1,
            takeover=True,
            target="machine-2",
            fire=True,
            lease_ms=10,
        )
    )
    simulator.step(1.0, time.monotonic() + 1)
    assert simulator.command is None


def test_fractional_simulation_damage_accumulates_until_one_hp_is_dealt():
    simulator = Simulator()
    now = time.monotonic()
    simulator.apply(
        Control(
            session=simulator.session,
            based_on_seq=0,
            revision=1,
            takeover=True,
            target="machine-2",
            fire=True,
            lease_ms=1000,
        )
    )
    initial_hp = simulator.enemies[1].hp
    for tick in range(10):
        simulator.step(0.1, now + tick / 10)
    assert simulator.enemies[1].hp == initial_hp - 15


def test_old_revision_cannot_replace_a_newer_silent_gun():
    simulator = Simulator()
    hold = Control(session=simulator.session, based_on_seq=0, revision=2, takeover=True, fire=False)
    assert simulator.apply(hold)
    old_fire = Control(
        session=simulator.session,
        based_on_seq=0,
        revision=1,
        takeover=True,
        fire=True,
        target="machine-2",
    )
    assert not simulator.apply(old_fire)
    assert simulator.command == hold


def test_optional_flashlight_lights_the_simulation():
    simulator = Simulator()
    snapshot = simulator.snapshot()
    controller = Controller()
    controller.observe(snapshot, 0)
    assert not controller.execute("pod_light", {"on": 1}, snapshot).success
    assert controller.execute("pod_light", {"on": True}, snapshot).success
    assert simulator.apply(controller.control(snapshot, True))
    simulator.step(0.1, time.monotonic())
    assert simulator.light
    assert simulator.damage == 0


def test_deliberate_engagement_provokes_passive_training_creature():
    simulator = Simulator()
    next(e for e in simulator.enemies if e.id == "wildlife-1").hostile = False
    snapshot = simulator.snapshot()
    controller = Controller()
    controller.observe(snapshot, 0)
    assert controller.execute("pod_target", {"target": "wildlife-1"}, snapshot).success
    assert simulator.apply(controller.control(snapshot, True))
    simulator.step(0.2, time.monotonic())
    creature = next(e for e in simulator.enemies if e.id == "wildlife-1")
    assert creature.hp == 47
    assert creature.hostile is True and creature.attacking_player is True


def test_a_machine_that_neuros_pod_destroys_is_recorded_as_hers():
    simulator = Simulator()
    first, second = simulator.enemies[:2]
    simulator.hit(first, first.hp)
    simulator.hit(second, second.hp, "Laser")
    assert [(kill.id, kill.by, kill.program) for kill in simulator.snapshot().kills] == [
        ("machine-1", "neuro", ""), ("machine-2", "neuro", "Laser")]
