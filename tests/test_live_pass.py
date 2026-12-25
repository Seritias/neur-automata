"""scripts/live_pass.py: what its rows read out of a recording, and a run against the simulator."""

import asyncio
import contextlib
import itertools
import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest
from helpers import wait_for
from websockets.asyncio.client import connect

from neur_automata import screen, simulator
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


class Hands:
    """What a test does at a `do:` line: `act` gets the instruction."""

    def __init__(self, act):
        self.act = act
        self.game = None
        self.start_bridge = None
        self.bridge = None

    async def __call__(self, instruction):
        await self.act(self, instruction)


# Below the range from which the system picks a port for a connection, so nothing takes one
# between the choice and its use. Each worker of pytest-xdist counts from its own start.
PORTS = itertools.count(20000 + os.getpid() * 37 % 10000)


def free_port():
    for port in PORTS:
        with contextlib.suppress(OSError), socket.create_server(("127.0.0.1", port)):
            return port


async def run_rows(tmp_path, words, adapter=Simulator, act=None):
    """Run rows with a bridge and a simulated adapter; whether they passed, and their table."""
    recorder = SessionRecorder(tmp_path / "session")
    gateway = Gateway(0, recorder=recorder)
    await gateway.start()
    port = free_port()
    neuro = live_pass.Neuro(port, tmp_path / "log.jsonl", live_pass.Recording([tmp_path]),
                            native_log=tmp_path / "native.log", slot_file=tmp_path / "slot.dat")
    neuro.recording.first = neuro.native.first = False  # read this session from its start
    game = adapter(gateway.port)
    game.native_log = tmp_path / "native.log"
    game.native_log.touch()
    printed, tasks = [], []

    def start_bridge():
        session = NeuroSession(gateway, f"ws://127.0.0.1:{port}", program_kit=True)
        tasks.append(asyncio.create_task(session.run()))
        return tasks[-1]

    hands = Hands(act)
    hands.game, hands.start_bridge = game, start_bridge

    def say(text):
        printed.append(text)
        if act is not None and text.startswith("## do: "):
            tasks.append(asyncio.create_task(hands(text.removeprefix("## do: "))))

    neuro.say = say

    async def work():
        await wait_for(lambda: neuro.actions, 10)
        return await neuro.command(f"run {words}")

    hands.bridge = start_bridge()
    tasks.append(asyncio.create_task(game.run()))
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
        await play.act("pod_target", target="locked")
        await play.now()
        play.check(False, "The Pod is on the moon")

    monkeypatch.setitem(live_pass.ROWS, "X1", live_pass.Row("fails", silent_gun, False))
    passed, table, neuro = await run_rows(tmp_path, "limit=1 D3 A3 X1")
    assert not passed
    assert table["D3"].startswith("Pass | Bomb on Pod C fired at level 0")
    assert table["A3"].startswith("Skipped | Not run: ")
    assert table["X1"].startswith("Fail | Failed: The Pod is on the moon.")
    # The row that switched the gun on leaves it off.
    assert neuro.heard[-1][2]["message"].count("The gun is off now.") == 1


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


class Kit(Leased):
    """Logs what the adapter does with a kit program."""

    kit_id = live_pass.PROGRAM_IDS["Slow"]

    def log(self, line):
        with self.native_log.open("a") as file:
            file.write(line + "\n")

    def program_status(self, nonce, status, reason="", charge=0):
        super().program_status(nonce, status, reason, charge)
        if status == "activated":
            self.log(f"program {self.kit_id} nonce={nonce} activated")
        elif status == "rejected":
            self.log(f"program nonce={nonce} rejected={reason}")
            self.log("program kit: latch cleared")

    def press_program(self):
        self.ready_at[self.pod] = time.monotonic() + simulator.COOLDOWN_SECONDS


class HumansProgram(Kit):
    """The game launches the human's program from her press."""

    kit_id = live_pass.PROGRAM_IDS["Laser"]


class StuckPress(Kit):
    """A press that was given up stays noted, so that no Pod gets ready."""

    stuck = False

    def program_status(self, nonce, status, reason="", charge=0):
        super().program_status(nonce, status, reason, charge)
        self.stuck |= status == "rejected"

    def ready(self, pod, now):
        return not self.stuck and super().ready(pod, now)


class DeadButton(Kit):
    def press_program(self):
        pass


async def kit_hands(hands, instruction):
    game = hands.game
    if instruction.startswith("open the system menu"):
        game.mode = "paused"
    elif instruction.startswith("take a screenshot"):
        await asyncio.sleep(0.7)
        game.equip(game.loadout | {"C": "Scanner"})
        game.mode = "world"
        if isinstance(game, HumansProgram):
            await asyncio.sleep(0.5)
            game.press_program()
    elif instruction.startswith("kill"):
        hands.bridge.cancel()
    elif "start the bridge again" in instruction:
        game.last_revision = game.last_program = 0  # the adapter counts from the start again
        hands.start_bridge()
    elif instruction.startswith("press the program button"):
        game.press_program()


class Radio(Leased):
    """A radio talk keeps the first lines off the screen; `block` is what the adapter logs."""

    block, talk = "radio window", 4.0

    def step(self, dt, now):
        before = self.last_screen
        super().step(dt, now)
        if self.last_screen > before:
            blocked = now - self.started < self.talk
            with self.native_log.open("a") as file:
                file.write(f"screen line {self.last_screen} waits: {self.block}\n" if blocked
                           else f"screen line shown: {self.screen[-1]}\n")


class EndlessRadio(Radio):
    talk = 1000.0


class OtherBlock(Radio):
    block = "a menu"


class Hard(Leased):
    """Takes the human's lock-on, and lets go of it when Neuro is gone."""

    lifts = writes = True
    pressed = False
    difficulty = "normal"

    def snapshot(self):
        locked = self.pressed and self.lifts and self.command is not None
        if self.pressed and self.lifts and self.command is None:
            with self.native_log.open("a") as file:
                file.write("lock-on on Hard put back\n")
        return super().snapshot().model_copy(update={
            "human_target": "machine-1" if locked else None, "difficulty": self.difficulty})


class NoWrite(Hard):
    writes = False


class OnHard(Hard):
    difficulty = "hard"


class NoLift(OnHard):
    lifts = False


async def hard_hands(hands, instruction):
    game = hands.game
    if instruction.startswith("open Settings"):
        game.mode = "paused"
        await asyncio.sleep(0.7)
        if game.writes:
            slot = game.native_log.with_name("slot.dat")
            slot.write_bytes(slot.read_bytes())
        game.mode, game.difficulty = "world", "hard"
    else:
        game.pressed = instruction.startswith("hold lock-on")


async def test_rows_fail_when_the_game_did_not_do_what_they_check(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "COOLDOWN_SECONDS", 1.5)
    monkeypatch.setattr(simulator, "CHARGE_SECONDS", 0.8)
    offered = live_pass.offered
    monkeypatch.setattr(live_pass, "offered", lambda play: [
        name for name in offered(play) if name in ("Slow", "Scanner")])
    monkeypatch.setattr(screen, "SETTLE_SECONDS", 0.5)
    monkeypatch.setattr(screen, "SPACING_SECONDS", 1.0)
    monkeypatch.setattr(live_pass, "LINES", 2)
    monkeypatch.setattr(live_pass, "LINE_SECONDS", 1.5)
    monkeypatch.setattr(live_pass, "RADIO_SECONDS", 6.0)

    async def one(row, adapter, act=None):
        folder = tmp_path / f"{row}-{adapter.__name__}"
        folder.mkdir()
        slot = folder / "slot.dat"
        slot.write_bytes(bytes(0x39744) + live_pass.STANCES.index("Balanced").to_bytes(4, "little"))
        os.utime(slot, (0, 0))
        _, table, _ = await run_rows(folder, f"limit=5 {row}", adapter, act)
        return table[row]

    runs = [
        ("N1", Leased), ("N1", NoEffect), ("G1", Leased), ("G1", NoEffect),
        ("H1", Kit), ("H1", HumansProgram),
        ("H4", Kit, kit_hands), ("H4", HumansProgram, kit_hands),
        ("H6", Kit, kit_hands), ("H6", StuckPress, kit_hands), ("H6", DeadButton, kit_hands),
        ("M1", Radio), ("M1", EndlessRadio), ("M1", OtherBlock),
        ("P4", Hard, hard_hands), ("P4", NoWrite, hard_hands),
        ("G10", OnHard, hard_hands), ("G10", NoLift, hard_hands), ("G10", Hard, hard_hands),
    ]
    results = await asyncio.gather(*(one(*run) for run in runs))
    found = {(row, adapter.__name__): text
             for (row, adapter, *_), text in zip(runs, results, strict=True)}
    assert found["N1", "Leased"].startswith("Pass")
    assert "Failed: The game recorded the Laser's hit" in found["N1", "NoEffect"]
    assert "One item is gone from the stock (3 to 2)" in found["G1", "Leased"]
    assert "Failed" not in found["G1", "Leased"]
    assert "Failed: It left 1 HP (lowest 720" in found["G1", "NoEffect"]
    for good in ("H1", "H4", "H6"):
        assert found[good, "Kit"].startswith("Look"), found[good, "Kit"]
    assert "Failed: The game launched Slow itself" in found["H1", "HumansProgram"]
    assert "Failed: The human's program did not go off" in found["H4", "HumansProgram"]
    assert "Failed: Every Pod got ready again" in found["H6", "StuckPress"]
    assert "Failed: The human's program button fires" in found["H6", "DeadButton"]
    assert found["M1", "Radio"].startswith("Look") and "A radio talk" in found["M1", "Radio"]
    assert "Failed: Line 1 came once" in found["M1", "EndlessRadio"]
    assert "Failed: Line 1 came once (screen line 1 waits" in found["M1", "OtherBlock"]
    assert found["P4", "Hard"].startswith("Look"), found["P4", "Hard"]
    assert "The slot file holds the human's combat style" in found["P4", "Hard"]
    assert "Not run: the combat style in the save" in found["P4", "NoWrite"]
    assert found["G10", "OnHard"].startswith("Pass"), found["G10", "OnHard"]
    assert "Failed: On Hard the lock held (it never took)" in found["G10", "NoLift"]
    assert "the difficulty is not Hard" in found["G10", "Hard"]


@pytest.mark.parametrize(("line", "fault"), [
    ("scan nonce=3 hidden_items=0", False),
    ("program nonce=4 rejected=switch_failed", False),
    ("switch nonce=2 to Pod B: rejected switch_failed", False),
    ("dialogue 12 speaker=9S text=It failed", False),
    ("program kit=1", False),
    ("program kit=0", True),
    ("recovery items=0", True),
    ("UI step hook=1 screen line=0", True),
    ("ProcessButtons hook creation failed status=8", True),
    ("program table: Pod type 2 not written", True),
])
def test_which_lines_of_the_native_log_are_faults(line, fault):
    assert bool(live_pass.FAULT.search(line)) == fault


def test_the_native_log_is_read_with_the_line_ends_of_windows_and_without_its_times(tmp_path):
    log = tmp_path / "native.log"
    log.write_bytes(b"2026-12-25 18:33:35.120 program 21 nonce=5 activated\r\nhalf a li")
    native = live_pass.NativeLog(log)
    native.poll()
    log.write_bytes(log.read_bytes() + b"ne\r\n")
    native.poll()
    assert [line for _, line in native.lines] == ["program 21 nonce=5 activated", "half a line"]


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


@pytest.mark.parametrize("error", [live_pass.Skip("no"), ValueError("no"), None])
async def test_a_row_leaves_no_hands_for_its_next_run(tmp_path, monkeypatch, error):
    async def stops(play):
        await play.tell("press")
        if error:
            raise error

    monkeypatch.setitem(live_pass.ROWS, "X1", live_pass.Row("stops", stops, True))
    neuro = live_pass.Neuro(0, tmp_path / "log.jsonl", live_pass.Recording([]))
    printed = []
    neuro.say = printed.append
    for command in ("true", "echo unused"):
        await neuro.command(f"hands X1 '{command}'")
    await neuro.command("run X1")
    assert not neuro.hands["X1"]
    assert "   X1 did not use: echo unused" in printed


def test_every_group_names_rows_that_exist():
    assert {name for names in live_pass.GROUPS.values() for name in names} <= set(live_pass.ROWS)
