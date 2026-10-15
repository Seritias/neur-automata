import asyncio
import json
from collections import deque
from itertools import count

import pytest

from neur_automata.models import Capabilities, Dialogue, Enemy, Snapshot

_seq = count(1)

FULL = Capabilities(fire=True, independent_target=True, program=True, light=True, dialogue=True)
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
        program_aimed=True,
    )
    values.update(fields)
    return Snapshot(**values)


def line(identifier: str, text: str, speaker: str = "9S") -> Dialogue:
    return Dialogue(id=identifier, speaker=speaker, text=text)


class GatewayStub:
    def __init__(self, current: Snapshot | None):
        self.fresh = current
        self.connection_generation = 1
        self.events = deque()
        self.controls = []

    async def send(self, control):
        self.controls.append(control)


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


async def wait_for(predicate, timeout: float = 2.0):
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        await asyncio.sleep(0.02)
    pytest.fail("expected condition did not happen")
