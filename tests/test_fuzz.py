"""Randomized robustness: valid but chaotic game states must never crash the bridge logic."""

import random

import pytest
from helpers import SHARED, enemy, line, scene

from neur_automata.context import MESSAGE_LIMIT, Narrator
from neur_automata.controller import Controller
from neur_automata.force_scheduler import ForceScheduler
from neur_automata.models import RULES, Capabilities, PodFeedback, PodState
from neur_automata.world import WorldTracker

NAMES = ["Small Stubby (variant unknown)", "Moose", "Machine (em0002)", "Medium Flyer/Small Flyer",
         "Adam/Eve", "Goliath Biped", "Machine (em9999)", "Engels"]
MODES = ["world"] * 6 + ["menu", "paused", "cutscene", "loading", "flight", "hacking", "dead"]


def random_enemy(rng: random.Random, index: int):
    max_hp = rng.choice([None, 50, 405, 1707, 20000, 30000])
    hp = rng.randint(0, max_hp if max_hp else 5000)
    return enemy(
        f"e-{index}",
        name=rng.choice(NAMES),
        kind=rng.choice(["machine", "wildlife", "unknown"]),
        distance=rng.uniform(0, 120),
        hp=hp,
        max_hp=max_hp,
        hostile=rng.choice([True, False, None]),
        attacking_player=rng.choice([True, False, None]),
        targetable=rng.random() > 0.1,
        visible=rng.choice([True, False, None]),
    )


def random_pod(rng: random.Random, pod: str) -> PodState:
    left = rng.choice([None, 0.0, 0.0, 7.5])
    return PodState(
        pod=pod,
        program=rng.choice([None, "", "Laser", "Repair", "Bomb"]),
        cooldown_left=left,
        charge=rng.choice([None, 0, 2]),
        ready=rng.choice([None, left == 0, False]),
    )


def random_snapshot(rng: random.Random, session: str, scene_id: str):
    mode = rng.choice(MODES)
    hp_known = mode != "loading"
    player_max = rng.choice([None, 1000, 1663])
    player_hp = rng.randint(0, player_max or 2000) if hp_known else None
    if player_hp is None:
        player_max = None
    ids = rng.sample(range(40), rng.randint(0, 12))
    enemies = [random_enemy(rng, i) for i in ids]
    pods = rng.choice([None, [], [random_pod(rng, pod) for pod in "ABC"[:rng.randint(1, 3)]]])
    pod = rng.choice(["", "A", "B", "C"])
    program = next((row.program or "" for row in pods or () if row.pod == pod),
                   rng.choice(["", "Laser", "Repair", "Hammer"]))
    programs = bool(program) or any(row.program for row in pods or ())
    return scene(
        *enemies,
        session=session,
        scene=scene_id,
        mode=mode,
        player=rng.choice(["2B", "9S", "A2", ""]),
        player_hp=player_hp,
        player_max_hp=player_max,
        human_target=rng.choice([None, *[e.id for e in enemies[:3]]]),
        objective=rng.choice(["", "Board the flight units", "Search for the Resistance"]),
        area=rng.choice([None, -1, 0, 160, 999]),
        pod=pod,
        pods=pods,
        capabilities=rng.choice([Capabilities(), SHARED, Capabilities(
            fire=True, independent_target=True, program=programs, light=True)]),
        program_name=program,
        program_ready=rng.random() < 0.5,
        program_aimed=program == "Laser",
        dialogue=[line(f"d{rng.randint(0, 30)}", "x" * rng.randint(1, 600),
                       rng.choice(["op60", "9S", "", "a1d", "telo"]))
                  for _ in range(rng.randint(0, 3))],
        pod_feedback=PodFeedback(
            program_nonce=rng.randint(0, 3),
            program_status=rng.choice(
                ["idle", "queued", "sent", "charging", "activated", "rejected"]),
            switch_nonce=rng.randint(0, 3),
            switch_status=rng.choice(["idle", "activated", "rejected"]),
            switch_reason=rng.choice(["", "switch_failed"]),
            taunt_nonce=rng.randint(0, 3),
            taunt_status=rng.choice(["idle", "queued", "activated", "rejected"]),
            taunt_reason=rng.choice(["", "light_blocked", "weird reason"]),
            program_reason=rng.choice(["", "not_ready", "target_lost", "weird reason"]),
        ),
    )


@pytest.mark.parametrize("seed", range(12))
def test_random_sessions_never_crash_and_stay_bounded(seed):
    rng = random.Random(seed)
    tracker = WorldTracker()
    controller = Controller(provoke=True, human="Vedal", label=tracker.aliases.label,
                            resolve=tracker.aliases.candidates)
    narrator = Narrator(tracker, human="Vedal", provoke=True)
    scheduler = ForceScheduler()
    registered = {"pod_target", "pod_fire", "pod_program", "pod_stand_by"}
    session, scene_id, now = "game-1", "player-1", 0.0
    for _ in range(400):
        now += rng.choice([0.1, 0.1, 0.5, 2.0, 7.0])
        if rng.random() < 0.02:
            session = f"game-{rng.randint(1, 4)}"
        if rng.random() < 0.05:
            scene_id = f"player-{rng.randint(1, 4)}"
        snapshot = random_snapshot(rng, session, scene_id)
        events = tracker.update(snapshot, now, controller.neuro_targets(now))
        events += controller.observe(snapshot, now)
        note = controller.program_observed(snapshot)
        assert note is None or isinstance(note, str)
        narrator.add(events, snapshot, now)
        if rng.random() < 0.3:
            name = rng.choice(["pod_target", "pod_fire", "pod_engage", "pod_program", "pod_switch",
                               "pod_light", "pod_taunt", "nonsense"])
            args = {
                "pod_target": {"target": rng.choice(
                    [*RULES, "attack", "e-1", "e-5", "small-stubby-1", "small stubby", "x"])},
                "pod_fire": {"on": rng.choice([True, False, "on"])},
                "pod_engage": {"target": rng.choice(["e-2", "moose-1", ""])},
                "pod_program": rng.choice([
                    {}, {"program": "Laser"}, {"program": 3},
                    {"program": rng.choice(["Repair", "Bomb"]), "charge": rng.randint(0, 3)}]),
                "pod_switch": {"pod": rng.choice(["A", "b", "C", "D", None])},
                "pod_light": {"on": rng.random() < 0.5},
            }.get(name, {})
            outcome = controller.execute(name, args, snapshot)
            assert outcome.success or outcome.message
            scheduler.acted(name, tracker.played, now)
        control = controller.control(snapshot, rng.random() < 0.9, now)
        assert controller.gun_on or not control.fire
        if control.target is not None:
            assert any(e.id == control.target for e in snapshot.enemies)
        for message in narrator.messages(snapshot, controller, now, sorted(registered)):
            assert 0 < len(message.text) <= max(MESSAGE_LIMIT, 1100)
            narrator.context_sent(message, now)
        text, _ = narrator.status(snapshot, controller)
        assert len(text) <= MESSAGE_LIMIT
        force = scheduler.due(snapshot, tracker, controller, registered, now)
        if force is not None:
            assert force.options[-1] == "pod_stand_by" and len(force.options) > 1
            scheduler.sending(force, now)


@pytest.mark.parametrize("seed", range(3))
async def test_random_session_traffic_never_kills_the_loops(seed):
    import asyncio
    import json

    from helpers import GatewayStub, SocketStub

    from neur_automata.neuro import NeuroSession

    rng = random.Random(seed)
    gateway = GatewayStub(random_snapshot(rng, "game-1", "player-1"))
    session = NeuroSession(gateway, "unused", provoke=True, randy=seed == 1)
    session.connected = True
    socket = SocketStub()
    tasks = [asyncio.create_task(session.tick(socket)),
             asyncio.create_task(session.receive(socket))]
    try:
        for step in range(60):
            gateway.fresh = (random_snapshot(rng, f"game-{rng.randint(1, 2)}", "player-1")
                             if rng.random() > 0.05 else None)
            if rng.random() < 0.5:
                name = rng.choice(["pod_target", "pod_fire", "pod_status", "pod_program",
                                   "pod_engage", "pod_light", "pod_stand_by", "bogus", None, 7])
                data = rng.choice(['{"target":"nearest"}', '{"target":"moose-1"}', "{}", "null",
                                   "[", '{"on":true}', None, "[" * 3000, '{"target":5}'])
                payload = {"id": f"a{step}", "name": name}
                if data is not None:
                    payload["data"] = data
                await socket.incoming.put(json.dumps({"command": "action", "data": payload}))
            if rng.random() < 0.05:
                await socket.incoming.put("not json")
            await asyncio.sleep(0.03)
        assert not any(task.done() for task in tasks), [t.exception() for t in tasks if t.done()]
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
