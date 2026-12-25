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


async def run_rows(tmp_path, words, adapter=Simulator):
    """Run rows with a bridge and a simulated adapter; whether they passed, and their table."""
    recorder = SessionRecorder(tmp_path / "session")
    gateway = Gateway(0, recorder=recorder)
    await gateway.start()
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    neuro = live_pass.Neuro(port, tmp_path / "log.jsonl", live_pass.Recording([tmp_path]))
    neuro.recording.first = False  # read this session from its start
    printed = []
    neuro.say = printed.append

    async def work():
        await wait_for(lambda: neuro.actions, 10)
        return await neuro.command(f"run {words}")

    tasks = [
        asyncio.create_task(NeuroSession(gateway, f"ws://127.0.0.1:{port}").run()),
        asyncio.create_task(adapter(gateway.port).run()),
    ]
    try:
        passed = await asyncio.wait_for(neuro.serve(work), 40)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await gateway.close()
        recorder.close()
    lines = next(text for text in printed if text.startswith("\n| #")).splitlines()[3:]
    table = dict(line.removeprefix("| ").split(" | ", 1) for line in lines)
    return passed, table, neuro


async def test_rows_pass_fail_and_skip_against_the_simulator(tmp_path, monkeypatch):
    """D3 fires a program on another Pod. A3's HP never comes, and a row of its own fails."""
    async def silent_gun(play):
        await play.act("pod_target", target="nearest")
        await play.now()
        play.check(False, "The Pod is on the moon")

    monkeypatch.setitem(live_pass.ROWS, "X1", live_pass.Row("fails", silent_gun, False))
    passed, table, neuro = await run_rows(tmp_path, "limit=1 D3 A3 X1")
    assert not passed
    assert table["D3"].startswith("Pass | Bomb on Pod C fired at level 0")
    assert table["A3"].startswith("Skipped | Not run: ")
    assert table["X1"].startswith("Fail | Failed: The Pod is on the moon.")
    # The row that switched the gun on leaves it off.
    assert neuro.heard[-1][2]["message"].count("Gun off") == 1


class Leased(Simulator):
    """Says, as the game's adapter does, that the Pod is Neuro's."""

    def snapshot(self):
        self.feedback = self.feedback.model_copy(update={"controlled": self.command is not None})
        return super().snapshot()


class NoEffect(Leased):
    """An adapter that answers her requests, while nothing happens in the game."""

    def launch(self, *args):
        super().launch(*args)
        for enemy in self.enemies:
            enemy.program_hit = ""

    def self_destruct_status(self, status, reason=""):
        super().self_destruct_status(status, reason)
        if status == "activated":
            self.player["player_hp"] = 720


async def test_rows_fail_when_only_the_answer_of_the_adapter_is_right(tmp_path):
    async def one(row, adapter):
        folder = tmp_path / f"{row}-{adapter.__name__}"
        folder.mkdir()
        passed, table, _ = await run_rows(folder, f"limit=5 {row}", adapter)
        return passed, table[row]

    laser, no_laser, destruct, no_destruct = await asyncio.gather(
        one("N1", Leased), one("N1", NoEffect), one("G1", Leased), one("G1", NoEffect)
    )
    assert laser[0] and laser[1].startswith("Pass")
    assert not no_laser[0] and "Failed: The game recorded the Laser's hit" in no_laser[1]
    assert destruct[0] and "One item is gone from the stock (3 to 2)" in destruct[1]
    assert not no_destruct[0] and "Failed: It left 1 HP (lowest 720" in no_destruct[1]


@pytest.mark.parametrize(("written", "result"), [
    ((3, 15), "Pass"),
    ((3, 15, 3), "Fail"),  # still lent
    ((3, 1), "Fail"),  # another program than the human's
])
def test_the_human_has_to_get_the_program_of_a_pod_back(tmp_path, written, result):
    log = tmp_path / "native.log"
    log.write_text("program table: Pod C set to 4\n")  # before the script started
    neuro = live_pass.Neuro(0, tmp_path / "log.jsonl", live_pass.Recording([]), native_log=log)
    neuro.native.poll()
    with log.open("a") as file:
        file.writelines(f"program table: Pod C set to {number}\n" for number in written)
    play = live_pass.Play(neuro)
    live_pass.given_back(play, 0, {"A": "Laser", "C": "Bomb"})
    assert play.result == result


async def test_the_hands_of_a_row_are_shell_commands_in_their_order(tmp_path):
    neuro = live_pass.Neuro(0, tmp_path / "log.jsonl", live_pass.Recording([]))
    out = tmp_path / "out"
    for word in ("first", "second"):
        assert await neuro.command(f"hands h4 'echo {word} >> {out}'")
    assert not await neuro.command("hands H99 'echo no'")
    play = live_pass.Play(neuro, name="H4")
    for _ in range(2):
        await (await play.tell("press")).wait()
    assert await play.tell("press") is None
    assert out.read_text().split() == ["first", "second"]


def test_every_group_names_rows_that_exist():
    assert {name for names in live_pass.GROUPS.values() for name in names} <= set(live_pass.ROWS)
