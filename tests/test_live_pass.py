"""scripts/live_pass.py: what its rows read out of a recording, and a run against the simulator."""

import asyncio
import json
import socket
import sys
from pathlib import Path

import pytest
from helpers import wait_for
from websockets.asyncio.client import connect

from neur_automata.gateway import Gateway
from neur_automata.neuro import NeuroSession
from neur_automata.recording import SessionRecorder
from neur_automata.simulator import Simulator

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import live_pass  # noqa: E402


@pytest.fixture(autouse=True)
def own_socket_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))


def pods(*cooldowns: float | None) -> dict:
    return {"pods": [
        {"pod": pod, "cooldown_left": left} for pod, left in zip("ABC", cooldowns, strict=False)
    ]}


def test_every_cooldown_that_starts_is_a_program_that_fired():
    rows = [(0.0, pods(0.0, 5.0)), (0.1, pods(11.0, 4.9)), (0.2, pods(None, 4.8)),
            (0.3, pods(10.8, 4.7)), (0.4, pods(10.7, 9.0))]
    assert live_pass.rises(rows) == [(0.1, "A", 11.0), (0.4, "B", 9.0)]


def test_fire_gaps_count_only_the_stops_while_the_gun_is_on():
    frames = 0
    rows = []
    for tick in range(100):
        t = tick / 10
        on = t < 7
        if on and t % 4 < 2.5:
            frames += 6
        rows.append((t, {"pod_feedback": {"firing": on, "fire_frames": frames}}))
    assert live_pass.fire_gaps(rows) == [pytest.approx(1.6, abs=0.11)]


def test_the_newest_recording_is_followed_across_segments(tmp_path):
    old = SessionRecorder(tmp_path / "one")
    old.write("snapshot", {"seq": 1})
    old.close()
    recording = live_pass.Recording([tmp_path])
    recording.poll()
    assert not recording.snapshots  # from before the script started

    new = SessionRecorder(tmp_path / "two" / "recording", segment_bytes=300)
    for seq in range(2, 7):
        new.write("snapshot", {"seq": seq})
        new.write("game_events", {"seq": seq})
    new.close()
    assert len(list((tmp_path / "two" / "recording").glob("events-*"))) > 1
    recording.looked_at = float("-inf")
    recording.poll()
    assert [s["seq"] for _, s in recording.snapshots] == [2, 3, 4, 5, 6]
    recording.close()


async def test_a_force_stays_open_until_an_answer_is_set(tmp_path):
    neuro = live_pass.Neuro(0, tmp_path / "log.jsonl", live_pass.Recording([tmp_path]))
    force = {"command": "actions/force", "data": {
        "query": "?", "priority": "high", "action_names": ["pod_program", "pod_stand_by"],
    }}
    async with live_pass.serve(neuro.connection, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with connect(f"ws://127.0.0.1:{port}", proxy=None) as game:
            await game.send(json.dumps(force))
            await wait_for(lambda: neuro.heard)
            await neuro.command("answer pod_program program='P Shield' charge=1")
            await game.send(json.dumps(force))
            action = json.loads(await asyncio.wait_for(game.recv(), 2))["data"]
            assert action["name"] == "pod_program"
            assert json.loads(action["data"]) == {"program": "P Shield", "charge": 1}
            await neuro.command("mute")
            await game.send(json.dumps(force))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(game.recv(), 0.2)
    assert neuro.sent == 1


async def test_rows_pass_fail_and_skip_against_the_simulator(tmp_path, capsys):
    """D3 fires a program on another Pod. M3's HP never comes, and a row of its own fails."""
    recorder = SessionRecorder(tmp_path / "session")
    gateway = Gateway(0, recorder=recorder)
    await gateway.start()
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    neuro = live_pass.Neuro(port, tmp_path / "log.jsonl", live_pass.Recording([tmp_path]))
    neuro.recording.first = False  # read this session from its start
    results = []

    async def silent_gun(play):
        await play.act("pod_target", target="nearest")
        await play.now()
        play.check(False, "The Pod is on the moon")

    async def work():
        await wait_for(lambda: neuro.actions, 10)
        live_pass.ROWS["X1"] = live_pass.Row("fails", silent_gun, False)
        try:
            results.append(await neuro.command("run limit=1 D3 M3 X1"))
        finally:
            del live_pass.ROWS["X1"]
        return True

    tasks = [
        asyncio.create_task(NeuroSession(gateway, f"ws://127.0.0.1:{port}").run()),
        asyncio.create_task(Simulator(gateway.port).run()),
    ]
    try:
        assert await asyncio.wait_for(neuro.serve(work), 40)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await gateway.close()
        recorder.close()
    table = dict(
        line.split(" | ", 1) for line in capsys.readouterr().out.splitlines()
        if line.startswith("| ") and "---" not in line
    )
    assert results == [False]
    assert table["| D3"].startswith("Pass | Bomb on Pod C fired at level 0")
    assert table["| M3"].startswith("Skipped | Not run: ")
    assert table["| X1"].startswith("Fail | Failed: The Pod is on the moon.")
    # The row that switched the gun on leaves it off.
    assert neuro.heard[-1][2]["message"].count("Gun off") == 1
