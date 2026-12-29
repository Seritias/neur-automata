import asyncio
import json
import time
from collections import deque
from itertools import count

import pytest

from neur_automata.gateway import Gateway
from neur_automata.models import Capabilities, Dialogue, Enemy, Snapshot
from neur_automata.world import AIMED, Bodies

_seq = count(1)

FULL = Capabilities(fire=True, independent_target=True, program=True, light=True, dialogue=True,
                    program_aim=True)
SHARED = Capabilities(fire=True, independent_target=False)


def enemy(identifier: str, **fields) -> Enemy:
    values = dict(
        id=identifier,
        name="Small Stubby (variant unknown)",
        kind="machine",
        distance=10.0,
        hp=400,
        max_hp=400,
        hostile=True,
        attacking_player=False,
    )
    values.update(fields)
    return Enemy(**values)


def scene(*enemies: Enemy, **fields) -> Snapshot:
    """A world snapshot; each call gets a fresh sequence number."""
    values = dict(
        session="game-1",
        seq=next(_seq),
        source="native",
        scene="player-1",
        mode="world",
        location="",
        player="2B",
        player_hp=1000,
        player_max_hp=1000,
        human_target=None,
        capabilities=FULL,
        enemies=list(enemies),
        program_name="Laser",
        program_ready=True,
    )
    values.update(fields)
    values.setdefault("program_aimed", values["program_name"] in AIMED)
    return Snapshot(**values)


def line(identifier: str, text: str, speaker: str = "9S") -> Dialogue:
    return Dialogue(id=identifier, speaker=speaker, text=text)


class GatewayStub:
    def __init__(self, current: Snapshot | None):
        self.fresh = current
        self.connection_generation = 1
        self.connected_at = time.monotonic()
        self.events = deque()
        self.unseen = deque()
        self.controls = []
        self.bodies = Bodies()

    async def send(self, control):
        self.controls.append(Gateway.addressed(self, control))


class SocketStub:
    """Collects outgoing SDK messages; can fail matching context sends once."""

    def __init__(self, fail_when=None):
        self.messages = []
        self.fail_when = fail_when
        self.incoming: asyncio.Queue[str] = asyncio.Queue()

    async def send(self, raw):
        message = json.loads(raw)
        self.messages.append(message)
        if (
            self.fail_when is not None
            and message["command"] == "context"
            and self.fail_when(message["data"]["message"])
        ):
            self.fail_when = None
            raise ConnectionError("simulated context send failure")

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.incoming.get()

    def commands(self, command: str) -> list[dict]:
        return [m for m in self.messages if m["command"] == command]

    def contexts(self) -> list[str]:
        return [m["data"]["message"] for m in self.commands("context")]

    async def act(self, identifier: str, name: str, data: dict | None = None):
        payload = {"id": identifier, "name": name}
        if data is not None:
            payload["data"] = json.dumps(data)
        await self.incoming.put(json.dumps({"command": "action", "data": payload}))

    def result(self, identifier: str) -> dict | None:
        return next(
            (
                m["data"]
                for m in self.commands("action/result")
                if m["data"]["id"] == identifier
            ),
            None,
        )


class Bridge:
    """A NeuroSession stepped by hand on a clock the test sets."""

    def __init__(self, **options):
        from neur_automata.neuro import NeuroSession

        self.now = 0.0
        self.gateway = GatewayStub(None)
        self.gateway.connected_at = 0.0
        self.session = NeuroSession(
            self.gateway, "unused", clock=lambda: self.now, **options
        )
        self.session.connected = True
        self.socket = SocketStub()

    async def step(self, at: float, *dialogue: Dialogue, gone: bool = False, **fields):
        """Show the game with these lines in its snapshot, or no game at all."""
        self.now = at
        self.gateway.fresh = None if gone else self.gateway.bodies.follow(
            scene(dialogue=list(dialogue), **fields), at)
        await self.session.step(self.socket)

    async def reconnect(self):
        await self.session.release()
        self.socket = SocketStub()
        await self.session.greet(self.socket)

    def speech(self) -> list[tuple[str, str]]:
        return [
            (m["command"].removeprefix("speech/"), m["data"]["id"])
            for m in self.socket.messages
            if m["command"].startswith("speech/")
        ]

    def sent(self, start: int = 0) -> list[tuple[str, bool]]:
        """Context messages from the `start`-th on, and whether each is silent."""
        return [
            (m["data"]["message"], m["data"]["silent"])
            for m in self.socket.commands("context")[start:]
        ]

    def forces(self) -> list[dict]:
        return [m["data"] for m in self.socket.commands("actions/force")]

    async def act(self, name: str, data: dict | None = None) -> dict | None:
        """Neuro uses an action; returns the result she gets, None when it waits for the
        game (`result` has it later)."""
        self.acts = getattr(self, "acts", 0) + 1
        payload = {"id": f"act-{self.acts}", "name": name}
        if data is not None:
            payload["data"] = json.dumps(data)
        await self.socket.incoming.put(json.dumps({"command": "action", "data": payload}))
        receiving = asyncio.create_task(self.session.receive(self.socket))
        def waits() -> bool:
            held = self.session.heal_result
            return held is not None and held.action_id == payload["id"]

        while self.result() is None and not waits():
            await asyncio.sleep(0)
        receiving.cancel()
        await asyncio.gather(receiving, return_exceptions=True)
        return self.result()

    def result(self, back: int = 0) -> dict | None:
        """The result of her last action, or of the one `back` actions before it."""
        return self.socket.result(f"act-{self.acts - back}")


async def wait_for(predicate, timeout: float = 2.0):
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        await asyncio.sleep(0.02)
    pytest.fail("expected condition did not happen")
