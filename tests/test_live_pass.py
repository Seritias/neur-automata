"""scripts/live_pass.py: what its rows read out of a recording, and a run against the simulator."""

import asyncio
import contextlib
import itertools
import os
import socket
import sys
import time
from pathlib import Path

import pytest
from helpers import wait_for

from neur_automata import simulator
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


async def run_rows(tmp_path, words, adapter=Simulator, act=None, charge_seconds=None):
    """Run rows with a bridge and a simulated adapter; whether they passed, and their table."""
    recorder = SessionRecorder(tmp_path / "session")
    gateway = Gateway(0, recorder=recorder)
    await gateway.start()
    port = free_port()
    neuro = live_pass.Neuro(port, tmp_path / "log.jsonl", live_pass.Recording([tmp_path]),
                            native_log=tmp_path / "native.log", slot_file=tmp_path / "slot.dat")
    neuro.recording.first = neuro.native.first = False  # read this session from its start
    game = adapter(gateway.port)
    if charge_seconds is not None:
        game.charge_seconds = charge_seconds
    game.native_log = tmp_path / "native.log"
    game.native_log.touch()
    printed, tasks = [], []

    def start_bridge():
        session = NeuroSession(gateway, f"ws://127.0.0.1:{port}")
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
    offered = live_pass.offered
    monkeypatch.setattr(live_pass, "offered", lambda play: [
        name for name in offered(play) if name in ("Slow", "Scanner")])

    async def one(row, adapter, act=None):
        folder = tmp_path / f"{row}-{adapter.__name__}"
        folder.mkdir()
        slot = folder / "slot.dat"
        slot.write_bytes(bytes(0x39744) + live_pass.STANCES.index("Balanced").to_bytes(4, "little"))
        os.utime(slot, (0, 0))
        # H4 waits 3 s for a charge to end. H6 has to stop the bridge before one does, which
        # a busy machine does not manage in a short charge.
        charge = None if row == "H6" else 0.8
        _, table, _ = await run_rows(folder, f"limit=5 {row}", adapter, act, charge)
        return table[row]

    runs = [
        ("N1", Leased), ("N1", NoEffect), ("G1", Leased), ("G1", NoEffect),
        ("H1", Kit), ("H1", HumansProgram),
        ("H4", Kit, kit_hands), ("H4", HumansProgram, kit_hands),
        ("H6", Kit, kit_hands), ("H6", StuckPress, kit_hands), ("H6", DeadButton, kit_hands),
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
    assert found["P4", "Hard"].startswith("Look"), found["P4", "Hard"]
    assert "The slot file holds the human's combat style" in found["P4", "Hard"]
    assert "Not run: the combat style in the save" in found["P4", "NoWrite"]
    assert found["G10", "OnHard"].startswith("Pass"), found["G10", "OnHard"]
    assert "Failed: On Hard the lock held (it never took)" in found["G10", "NoLift"]
    assert "the difficulty is not Hard" in found["G10", "Hard"]
