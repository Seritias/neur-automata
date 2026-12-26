import asyncio
import contextlib
import json
import re
import selectors
import shlex
import sys
import time
from types import SimpleNamespace

import pytest

from neur_automata import gateway, neuro, simulator, standin
from neur_automata.gateway import Gateway
from neur_automata.neuro import NeuroSession
from neur_automata.simulator import Simulator
from neur_automata.standin import StandIn

TARGET = {
    "name": "pod_target",
    "description": "Set the target.",
    "schema": {
        "type": "object",
        "properties": {"target": {"type": "string", "enum": ["locked", "bullets"]}},
        "required": ["target"],
        "additionalProperties": False,
    },
}
STATUS = {"name": "pod_status", "description": "Look around."}


class VirtualLoop(asyncio.SelectorEventLoop):
    """Skips the wait for the next timer once loopback sockets have gone quiet."""

    def __init__(self):
        super().__init__(selectors.DefaultSelector())
        self.now = 1000.0
        select = self._selector.select

        def skip(timeout=None):
            events = select(0)
            if not events and timeout != 0:
                time.sleep(0.0005)  # select() itself waits at least 15 ms on Windows
                events = select(0)
            if not events and timeout:
                self.now += timeout
            return events

        self._selector.select = skip

    def time(self):
        return self.now


@pytest.fixture
def virtual(monkeypatch):
    """Run a coroutine with the loop, bridge, simulator and stand-in on virtual time."""

    def run(work):
        with asyncio.Runner(loop_factory=VirtualLoop) as runner:
            clock = SimpleNamespace(monotonic=runner.get_loop().time)
            for module in (gateway, neuro, simulator, standin):
                monkeypatch.setattr(module, "time", clock)
            return runner.run(work)

    return run


def reply(action="", data=None, say=""):
    return json.dumps({"say": say, "action": action, "data": data or {}})


class Script:
    """A fake model: answers from a list, then with its last entry."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    async def __call__(self, messages):
        self.requests.append(messages[1]["content"])
        answer = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class Game:
    """A bare game client of the stand-in."""

    def __init__(self, ws):
        self.ws = ws

    async def send(self, command, **data):
        await self.ws.send(json.dumps({"command": command, "game": "Test", "data": data}))

    async def action(self, success=True, message="Done."):
        """Wait for her next action and give it a result."""
        while True:
            received = json.loads(await asyncio.wait_for(self.ws.recv(), 60))
            if received["command"] == "action":
                break
        call = received["data"]
        await self.send("action/result", id=call["id"], success=success, message=message)
        return call["name"], json.loads(call["data"]) if "data" in call else None


@contextlib.asynccontextmanager
async def playing(server, *registered):
    ready = asyncio.Event()
    task = asyncio.create_task(server.serve(0, ready))
    await ready.wait()
    async with neuro.connect(f"ws://127.0.0.1:{server.port}", proxy=None) as ws:
        game = Game(ws)
        await game.send("startup")
        await game.send("actions/register", actions=list(registered))
        yield game
        await asyncio.sleep(1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def quiet_standin(model, **options):
    return StandIn(model, **{"chat_per_minute": 0, "unprompted_per_minute": 0, **options})


async def run_scene(name, model, **options):
    server = StandIn(model, **options)
    adapter = Gateway(0)
    await adapter.start()
    ready = asyncio.Event()
    serving = asyncio.create_task(server.serve(0, ready))
    await ready.wait()
    session = NeuroSession(adapter, f"ws://127.0.0.1:{server.port}", human="Vedal")
    bridge = asyncio.create_task(session.run())
    await Simulator(adapter.port, scene=name).run()
    for task in (bridge, serving):
        task.cancel()
    await asyncio.gather(bridge, serving, return_exceptions=True)
    await adapter.close()
    return server


def contexts(out):
    rows = [json.loads(line) for line in (out / "log.jsonl").read_text("utf-8").splitlines()]
    return [row["data"]["data"]["message"] for row in rows
            if row["kind"] == "in" and row["data"]["command"] == "context"]


def test_the_boss_scene_end_to_end_reports_how_the_actions_were_used(virtual, tmp_path):
    model = Script(
        reply("pod_fire", {"on": True}, "I'll help."),
        reply("pod_target", {"target": "locked"}),
        reply("pod_dance"),
        reply("pod_fire", {"on": "maybe"}),
        reply("pod_program", {"program": "Laser"}),
        reply("pod_target", {"target": "nobody"}),
        reply("pod_status"),
    )
    virtual(run_scene("boss", model, unprompted_per_minute=6, context_chars=2500, out=tmp_path))
    report = json.loads((tmp_path / "report.json").read_text("utf-8"))

    assert 120 < report["connected_seconds"] < 190
    used = report["actions_used"]
    assert used["pod_fire"] >= 1 and used["pod_target"] >= 2 and used["pod_status"] >= 1
    assert used["pod_program"] == 1
    assert "pod_dance" not in report["actions_used"]
    # pod_dance, and three times pod_status when the force offers only pod_program and pod_heal.
    assert report["invalid_calls"]["unknown_action"] == 4
    assert report["invalid_calls"]["schema_failure"] == 1
    assert report["invalid_calls"]["refused"] >= 1
    assert report["repeats"]["by_action"]["pod_status"] >= 1
    # The P Shield is ready on Pod B in the scene's one critical moment.
    assert report["forces"]["received"] == 1
    assert report["calls"]["reaction"] >= 1 and report["calls"]["unprompted"] >= 1
    assert report["context_received"]["chars_per_minute"] > 0
    assert set(report["context_received"]["by_type_per_minute"]) == {
        "context", "result", "force"}
    assert report["rolling_context"]["dropped_chars"]["game"] > 0
    assert report["rolling_context"]["dropped_chars"]["chat"] > 0
    assert report["ignored_messages"] == 0
    # The scene's one critical moment reached her.
    assert sum("in danger: 390/1663" in text for text in contexts(tmp_path)) == 1


def test_a_force_is_retried_and_finally_answered_without_the_model(virtual):
    async def main():
        model = Script(reply(), OSError("no model"), "I would rather not.")
        server = quiet_standin(model)
        async with playing(server, TARGET, STATUS) as game:
            await game.send("actions/force", query="Pick a target.", state="Quiet.",
                            ephemeral_context=True, action_names=["pod_target"])
            assert (await game.action(success=False, message="Not now."))[0] == "pod_target"
            name, data = await game.action()
            assert name == "pod_target" and data["target"] in ("locked", "bullets")
        assert "Quiet.\nPick a target." in model.requests[0]
        assert not any("Pick a target." in entry.text for entry in server.memory.entries)
        return server.report()

    report = virtual(main())
    assert report["forces"]["answered"] == 1 and report["forces"]["no_call"] == 3
    assert report["forces"]["fallback_calls"] == 2
    assert report["model"] == {"requests": 3, "errors": 1, "unreadable_replies": 1}
    # The two calls were the stand-in's own, so nothing that describes the model counts them.
    assert report["calls"]["sent"] == report["calls"]["fallback"] == 2
    assert report["calls"]["forced"] == 0 and report["calls"]["refused"] == 1
    assert report["actions_used"] == {} and report["repeats"]["total"] == 0
    assert report["invalid_calls"]["refused"] == 0
    assert report["decision_delay_seconds"]["count"] == 0


def test_a_turn_that_is_cut_short_ends_its_request_to_the_model():
    async def main():
        hung_up = asyncio.Event()

        async def endpoint(reader, writer):
            head = await reader.readuntil(b"\r\n\r\n")
            size = int(re.search(rb"(?i)content-length: (\d+)", head)[1])
            await reader.readexactly(size)
            if hung_up.is_set():
                body = json.dumps({"choices": [{"message": {"content": "hello"}}]}).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
                await writer.drain()
            elif await reader.read() == b"":
                hung_up.set()
            writer.close()

        async with await asyncio.start_server(endpoint, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            model = standin.ChatModel(f"http://127.0.0.1:{port}/v1", "any")
            turn = asyncio.create_task(model([]))
            await asyncio.sleep(0.3)
            turn.cancel()
            async with asyncio.timeout(5):
                await hung_up.wait()
                return await model([])

    assert asyncio.run(main()) == "hello"


def program(tmp_path, name, code):
    """A shell command that runs the Python code."""
    path = tmp_path / name
    path.write_text(code, "utf-8")
    return shlex.join([sys.executable, str(path)])
