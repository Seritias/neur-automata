import asyncio
import contextlib
import json
import logging
import os
import pty
import re
import selectors
import shlex
import sys
import time
from types import SimpleNamespace

import pytest

from neur_automata import gateway, neuro, simulator, standin, voice
from neur_automata.gateway import Gateway
from neur_automata.neuro import NeuroSession
from neur_automata.scenes import SCENES
from neur_automata.simulator import Simulator
from neur_automata.standin import Memory, StandIn, read_reply, schema_error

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


@pytest.mark.parametrize("scene, seconds, heard", [
    ("mob", (22, 40), "Small Flyer"),
    ("walk", (119, 125), "Desert Zone"),
])
def test_the_other_scenes_play_out_through_the_bridge(virtual, tmp_path, scene, seconds, heard):
    server = virtual(run_scene(scene, Script(reply("pod_target", {"target": "locked"})),
                               unprompted_per_minute=6, out=tmp_path))
    assert seconds[0] <= server.connected_seconds <= seconds[1]
    assert any(heard in text for text in contexts(tmp_path))
    report = server.report()
    # Nothing forces a decision in any of them, and a fight without a boss prompts nothing.
    assert report["forces"]["received"] == 0
    assert report["calls"]["sent"] == report["calls"]["accepted"] >= 1
    # The spoken lines of the walk and the conversation count as speech, not context.
    rates = report["context_received"]["by_type_per_minute"]
    assert ("speech" in rates) == (scene != "mob")
    rows = [json.loads(row) for row in (tmp_path / "log.jsonl").read_text("utf-8").splitlines()]
    lines = [(row["data"]["command"], row["data"]["data"]["id"]) for row in rows
             if row["kind"] == "in" and row["data"]["command"].startswith("speech/")]
    started = [line for command, line in lines if command == "speech/started"]
    assert sorted(started) == sorted(line for command, line in lines if command == "speech/ended")
    assert len(started) == {"mob": 0, "walk": 5}[scene]


def test_the_choice_scene_waits_for_her_answers(virtual, tmp_path):
    model = Script(reply("choose", {"option": "I don't have time.", "choice_number": 1}),
                   reply("choose", {"option": "Yes", "choice_number": 2}))
    server = virtual(run_scene("choice", model, unprompted_per_minute=0, out=tmp_path))
    report = server.report()
    assert report["forces"]["received"] == 2 and report["actions_used"] == {"choose": 2}
    assert not any("chose:" in text for text in contexts(tmp_path))
    log = (tmp_path / "log.jsonl").read_text("utf-8")
    assert "Then we will have to manage on our own." in log


def test_the_pods_scene_offers_what_is_ready_and_registers_the_new_program(virtual, tmp_path):
    model = Script(reply("pod_program", {"program": "Bomb", "charge": 2}),
                   reply("pod_heal", {"item": "small"}),
                   reply("pod_program", {"program": "Repair"}))
    server = virtual(run_scene("pods", model, unprompted_per_minute=6, out=tmp_path))
    report = server.report()
    assert report["forces"]["received"] == 1
    assert report["calls"]["accepted"] >= 2 and report["invalid_calls"]["schema_failure"] == 0
    rows = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text("utf-8").splitlines()]
    sent = [row["data"] for row in rows if row["kind"] == "in"]
    force = next(m["data"] for m in sent if m["command"] == "actions/force")
    # The charged Bomb left all three Pods cooling down, so Repair is not ready.
    assert "Ready to use: recovery items (small, medium, large)." in force["query"]
    results = [m["data"]["message"] for m in sent if m["command"] == "action/result"]
    assert any(text.startswith("Small Recovery used on 2B: from 380 to 795/1663 HP. "
                               "Left in stock: 2 small, 1 medium, 1 large.") for text in results)
    offered = [
        action["schema"]["properties"]["program"]["enum"]
        for m in sent if m["command"] == "actions/register"
        for action in m["data"]["actions"] if action["name"] == "pod_program"
    ]
    # The equipped ones come first, then the rest of the kit.
    assert [names[:3] for names in offered] == [
        ["Laser", "Repair", "Bomb"], ["Laser", "Repair", "Slow"]]


@pytest.mark.parametrize("name, low, high", [("mob", 20, 25), ("boss", 150, 170)])
def test_fights_finish_without_the_pod_and_repeat_exactly(name, low, high):
    def play():
        scene, states = SCENES[name](), []
        while not scene.done:
            scene.advance()
            fighting = [e.hp for e in scene.enemies if e.hostile]
            states.append((scene.fields["player_hp"], fighting))
        return scene, states, sum(bool(fighting) for _, fighting in states) / 10

    scene, states, seconds = play()
    assert low <= seconds <= high
    assert {kill.by for kill in scene.kills} == {"human"}
    assert states == play()[1]


def test_the_scenes_send_the_fields_of_todays_adapter():
    def snapshots(name):
        simulator = Simulator(scene=name)
        simulator.start_scene()
        while not simulator.scene.done:
            simulator.advance_scene()
            yield simulator.snapshot().model_copy(deep=True)

    choices = [s.choice for s in snapshots("choice") if s.choice]
    # No bridge holds the choice, so the human answers both questions.
    assert [len(c.options) for c in choices] == [3] * 100 + [2] * 30
    assert [choices[i].cursor for i in (0, 45, 99, 100, -1)] == [None, 0, 1, None, 0]
    assert choices[0].confirm_delay == 0.5 and choices[-1].confirm_delay == 0
    assert {c.hold for c in choices} == {"free"}

    taunt = list(snapshots("taunt"))
    taunted = [s for s in taunt if any(e.taunt_left for e in s.enemies)]
    assert taunted[0].enemies[0].taunt_left == 15 and len(taunted) == 150
    assert {e.taunt_multiplier for s in taunted for e in s.enemies} == {1.5}
    actions = [s.player_action for s in taunt]
    assert actions.count("self_destruct") == actions.count("self_destruct_final") == 20
    assert taunt[-1].player_hp == 1 and not taunt[-1].enemies
    assert [pod.pod for pod in taunt[0].pods] == ["A", "B", "C"]
    assert "pat" in {s.player_action for s in snapshots("walk")}
    healed = list(snapshots("boss"))[-1]
    assert healed.recovery_items == 4 and healed.recovery_by_size.medium == 0


def test_the_boss_scene_drops_the_android_under_a_quarter_once():
    scene, low, was_low = SCENES["boss"](), 0, False
    while not scene.done:
        scene.advance()
        now_low = scene.fields["player_hp"] < scene.fields["player_max_hp"] / 4
        low += now_low and not was_low
        was_low = now_low
    assert low == 1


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


def test_only_messages_that_are_not_silent_prompt_a_turn(virtual):
    async def main():
        model = Script(reply("pod_status"))
        server = quiet_standin(model)
        async with playing(server, STATUS) as game:
            await game.send("context", message="It is raining.", silent=True)
            await asyncio.sleep(10)
            assert model.requests == []
            await game.send("context", message="A boss appeared.", silent=False)
            assert await game.action() == ("pod_status", None)
        assert "It is raining." in model.requests[0] and "A boss appeared." in model.requests[0]
        return server.report()

    assert virtual(main())["calls"]["reaction"] == 1


def test_with_nothing_new_she_does_not_say_her_last_line_again(virtual):
    async def main():
        model = Script(reply(say="All clear."))
        server = quiet_standin(model, unprompted_per_minute=6)
        async with playing(server, STATUS) as game:
            await asyncio.sleep(120)
            said = [entry.text for entry in server.memory.entries if entry.source == "you"]
            assert len(model.requests) > 2 and said == ["[you] All clear."]
            # Asked, she may well say the same again.
            await game.send("context", message="A boss appeared.", silent=False)
            await asyncio.sleep(5)
        return [entry.text for entry in server.memory.entries if entry.source == "you"]

    assert len(virtual(main())) == 2


def test_she_listens_to_spoken_lines_but_still_answers_forces(virtual):
    async def main():
        model = Script(reply("pod_status"))
        server = quiet_standin(model)
        async with playing(server, STATUS) as game:
            await game.send("speech/started", id="a", speaker="9S", text="Look at that.",
                            reply="always")
            await game.send("context", message="A boss appeared.", silent=False)
            await asyncio.sleep(10)
            assert model.requests == []
            await game.send("actions/force", query="Report.", action_names=["pod_status"],
                            silent=True)
            await game.action()
            assert len(model.requests) == 1
            await game.send("speech/ended", id="a")
            await game.action()
            # A line that never ends expires, and "never" asks for no answer.
            await game.send("speech/started", id="b", speaker="2B", reply="never",
                            expected_duration_ms=1000)
            await asyncio.sleep(10)
        assert "9S: Look at that." in model.requests[0]
        assert len(model.requests) == 2
        return server.report()

    assert virtual(main())["ignored_messages"] == 0


def test_an_urgent_force_cuts_an_unforced_turn_short(virtual):
    async def main():
        server = quiet_standin(Script(reply("pod_status")), delay=30)
        async with playing(server, STATUS) as game:
            await game.send("context", message="Hello.", silent=False)
            await asyncio.sleep(5)
            await game.send("actions/force", query="Now.", action_names=["pod_status"],
                            priority="critical")
            await game.action()
        return server.report()

    report = virtual(main())
    assert report["calls"]["sent"] == report["calls"]["forced"] == 1
    assert 30 <= report["decision_delay_seconds"]["max"] < 31


def finished(game_log):
    """What she reported about her speech: when, and with which data."""
    rows = [json.loads(row) for row in game_log.read_text("utf-8").splitlines()]
    return [row["data"]["data"] for row in rows
            if row["kind"] == "out" and row["data"]["command"] == "speech_finished"]


SPOKEN = "This is the first sentence. This is the second one! Is this the third?"


def test_she_reports_each_sentence_and_the_end_of_what_she_says(virtual, tmp_path):
    async def main():
        server = quiet_standin(Script(reply(say=SPOKEN), reply()), out=tmp_path)
        async with playing(server, STATUS) as game:
            await game.send("context", message="Hello.", silent=False)
            await asyncio.sleep(10)

    virtual(main())
    assert finished(tmp_path / "log.jsonl") == [
        {"isFinal": False}, {"isFinal": False}, {"isFinal": True}]


@pytest.mark.parametrize("priority, seconds, reports", [
    ("low", 4.5, [{"isFinal": False}, {"isFinal": False}, {"isFinal": True}]),
    ("medium", 1.7, [{"isFinal": True}]),
    ("high", 0, [{"isFinal": True, "cancelled": True, "reason": "interrupted"}]),
])
def test_a_force_ends_what_she_says_by_its_priority(virtual, tmp_path, priority, seconds, reports):
    async def main():
        server = quiet_standin(Script(reply(say=SPOKEN), reply("pod_status")), out=tmp_path)
        async with playing(server, STATUS) as game:
            await game.send("context", message="Hello.", silent=False)
            await until(lambda: server.voice is not None)
            await game.send("actions/force", query="Now.", action_names=["pod_status"],
                            priority=priority)
            await game.action()
        return server.report()["decision_delay_seconds"]["max"]

    # The model takes two seconds for its answer.
    assert virtual(main()) == pytest.approx(2 + seconds, abs=0.3)
    assert finished(tmp_path / "log.jsonl") == reports


def test_a_force_that_still_waits_goes_with_its_actions(virtual):
    async def main():
        model = Script(reply(say=SPOKEN), reply("pod_status"))
        server = quiet_standin(model)
        async with playing(server, STATUS) as game:
            await game.send("context", message="Hello.", silent=False)
            await until(lambda: server.voice is not None)
            await game.send("actions/force", query="Early.", action_names=["pod_status"],
                            priority="medium")
            await game.send("actions/unregister", action_names=["pod_status"])
            await game.send("actions/register", actions=[STATUS])
            await game.send("actions/force", query="Urgent.", action_names=["pod_status"],
                            priority="high")
            await game.action()
        assert "Urgent." in model.requests[1]
        return server.report()["forces"]

    forces = virtual(main())
    assert forces["dropped"] == forces["answered"] == 1 and forces["overlapping"] == 0


def test_a_line_of_the_game_cuts_her_off(virtual, tmp_path):
    async def main():
        server = quiet_standin(Script(reply(say=SPOKEN), reply()), out=tmp_path)
        async with playing(server, STATUS) as game:
            await game.send("context", message="Hello.", silent=False)
            await until(lambda: server.voice is not None)
            await game.send("speech/started", id="a", speaker="9S", reply="never")
            await asyncio.sleep(5)

    virtual(main())
    assert finished(tmp_path / "log.jsonl") == [
        {"isFinal": True, "cancelled": True, "reason": "interrupted"}]


def test_malformed_messages_are_ignored(virtual):
    async def main():
        server = quiet_standin(Script(reply("pod_status")))
        async with playing(server, STATUS) as game:
            await game.ws.send("{")
            await game.ws.send(b"{}")
            await game.ws.send("[]")
            await game.send("context", text="no message")
            await game.send("actions/dance")
            await game.send("actions/force", query="Report.", action_names=["pod_status"])
            await game.action()
        return server.report()

    assert virtual(main())["ignored_messages"] == 5


def test_the_rolling_context_keeps_the_newest_messages_within_its_budget():
    def seen(reserved):
        """What a request that came back would have shown the model."""
        entries = memory.show(reserved)
        for entry in entries:
            entry.shown = True
        return [entry.text for entry in entries]

    memory = Memory(40)
    memory.add("game", "first message")  # 20 characters with its label
    assert seen(0) == ["[game] first message"]
    memory.add("chat", "a line of chat")  # 21
    assert seen(0) == ["[chat] a line of chat"]
    memory.add("game", "x" * 100)
    assert memory.size == 40
    assert memory.dropped_messages == {"game": 1, "chat": 1}
    assert memory.dropped_chars == {"game": 20 + 67, "chat": 21}
    assert memory.unseen_chars == {"game": 67}
    assert seen(1) == []


def test_a_message_counts_as_unseen_when_the_request_that_held_it_failed(virtual):
    async def main():
        server = quiet_standin(Script(OSError("no model")), context_chars=60)
        async with playing(server, STATUS) as game:
            await game.send("context", message="A boss appeared.", silent=False)
            await asyncio.sleep(5)
            await game.send("context", message="x" * 80, silent=True)
        return server.report()

    report = virtual(main())
    assert report["model"]["errors"] == 1
    unseen = report["rolling_context"]["dropped_before_the_model_saw_them_chars"]
    assert unseen["game"] >= len("[game] A boss appeared.")


@pytest.mark.parametrize("text, action, data", [
    (reply("pod_target", {"target": "locked"}), "pod_target", {"target": "locked"}),
    ('Sure! {broken} ```json\n{"action": "pod_status"}\n```', "pod_status", {}),
    ('{"say": "hi", "action": "None", "data": null}', "", {}),
])
def test_replies_are_found_in_the_models_text(text, action, data):
    found = read_reply(text)
    assert (found.action, found.data) == (action, data)


@pytest.mark.parametrize("data, valid", [
    ({"target": "locked"}, True),
    ({"target": "dance"}, False),
    ({}, False),
    ({"target": "locked", "extra": 1}, False),
    ("locked", False),
])
def test_calls_are_checked_against_the_registered_schema(data, valid):
    assert (schema_error(data, TARGET["schema"]) is None) == valid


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


def test_an_error_of_the_model_endpoint_is_a_failed_turn():
    async def main():
        async def endpoint(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 8\r\n\r\nno model")
            await writer.drain()
            writer.close()

        async with await asyncio.start_server(endpoint, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            await standin.ChatModel(f"http://127.0.0.1:{port}/v1", "any")([])

    with pytest.raises(ValueError, match="HTTP 404: no model"):
        asyncio.run(main())


def program(tmp_path, name, code):
    """A shell command that runs the Python code."""
    path = tmp_path / name
    path.write_text(code, "utf-8")
    return shlex.join([sys.executable, str(path)])


async def until(condition):
    async with asyncio.timeout(20):
        while not condition():
            await asyncio.sleep(0.01)


def test_the_players_line_gets_an_answer_and_never_reaches_the_game(virtual, tmp_path):
    async def main():
        model = Script(reply("pod_target", {"target": "locked"}, "On it."), reply())
        server = quiet_standin(model, human="Vedal", out=tmp_path)
        async with playing(server, TARGET) as game:
            await asyncio.sleep(5)
            assert model.requests == []
            server.player_says("shoot the big one")
            assert (await game.action())[0] == "pod_target"
            await asyncio.sleep(5)
            server.player_says("thanks")  # the model stays quiet
            await asyncio.sleep(5)
        assert "[player] Vedal: shoot the big one" in model.requests[0]
        assert model.requests[0].endswith(
            "Vedal just said to you: shoot the big one\nAnswer Vedal.")
        assert "[player] Vedal: shoot the big one" in model.requests[-1]
        return server.report()["player"]

    player = virtual(main())
    assert player["lines"] == 2 and player["answered"] == 1
    assert 2 <= player["answer_seconds"]["median"] < 3
    rows = [json.loads(row) for row in (tmp_path / "log.jsonl").read_text("utf-8").splitlines()]
    assert [row["data"] for row in rows if row["kind"] == "player"] == [
        "shoot the big one", "thanks"]
    assert not any("big one" in json.dumps(row) for row in rows if row["kind"] == "out")


def test_a_players_line_survives_a_turn_that_is_cut_short(virtual):
    async def main():
        server = quiet_standin(Script(
            reply("pod_status"), reply("pod_status"), reply(say="A desert.")), delay=10)
        async with playing(server, STATUS) as game:
            server.player_says("what do you see?")
            await asyncio.sleep(5)
            await game.send("actions/force", query="Now.", action_names=["pod_status"],
                            priority="critical")
            await game.action()
            await asyncio.sleep(15)
        return server.report()["player"]

    player = virtual(main())
    # The forced action is no answer to the player; the line spoken after it is.
    assert player["answered"] == 1 and 20 <= player["answer_seconds"]["max"] < 30


def test_the_prompt_mentions_the_player_only_once_they_spoke(virtual):
    async def main():
        prompts = []

        async def model(messages):
            prompts.append(messages[0]["content"])
            return reply()

        server = quiet_standin(model, human="Vedal")
        async with playing(server, STATUS) as game:
            await game.send("context", message="A boss appeared.", silent=False)
            await asyncio.sleep(5)
            server.player_says("hello")
            await asyncio.sleep(5)
        return prompts

    before, after = virtual(main())
    assert "[player]" not in before and '{"' not in before and "or {} if" in before
    assert "What Vedal says" in after


def test_a_listening_command_may_print_garbage_and_die(tmp_path, caplog):
    command = program(tmp_path, "ears.py", """
import sys
out = sys.stdout.buffer
out.write(b"\\xff\\xfe\\x00\\n...\\n\\n" + b"x" * 200_000 + b"\\n")
out.write(b"\\x1b\\x07what do\\tyou see?\\r\\nlast words")
""")
    heard = []

    async def main():
        await asyncio.wait_for(voice.listen(command, heard.append), 20)

    asyncio.run(main())
    assert heard[-2:] == ["what do you see?", "last words"]
    # What is left of the line that was too long may be heard, cut to a sane length.
    assert all(set(line) == {"x"} and len(line) <= 500 for line in heard[:-2])
    assert sum("too long" in record.message for record in caplog.records) == 1
    assert sum("ended" in record.message for record in caplog.records) == 1


def test_a_flood_from_the_listening_command_leaves_time_for_the_rest():
    async def main():
        heard = []
        task = asyncio.create_task(voice.listen("yes", heard.append))
        await until(lambda: heard)
        await asyncio.sleep(0.5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return heard

    assert len(asyncio.run(main())) < 30


def test_commands_are_heard_and_spoken_to_through_the_stand_in(tmp_path):
    ears = program(tmp_path, "ears.py", """
import time
print("what do you see?", flush=True)
time.sleep(600)
""")
    said = tmp_path / "said.txt"

    async def main():
        server = quiet_standin(
            Script(reply("pod_status", say="A desert.")), delay=0,
            listen_command=f"sleep 0.5; {ears}",
            speak_command=f"cat >> {shlex.quote(str(said))}",
        )
        async with playing(server, STATUS) as game:
            assert (await game.action())[0] == "pod_status"
            await until(lambda: said.exists() and said.read_text("utf-8") == "A desert.\n")
        return server.report()["player"]

    assert asyncio.run(main())["answered"] == 1


def test_a_new_line_replaces_only_one_that_is_still_waiting(tmp_path):
    said, gate = tmp_path / "said.txt", tmp_path / "gate"
    command = program(tmp_path, "mouth.py", f"""
import pathlib, sys, time
with open({str(said)!r}, "a") as out:
    out.write("start " + sys.stdin.read())
while not pathlib.Path({str(gate)!r}).exists():
    time.sleep(0.01)
with open({str(said)!r}, "a") as out:
    out.write("end\\n")
""")

    async def main():
        speaker = voice.Speaker(command)
        task = asyncio.create_task(speaker.run())
        speaker.say("one")
        await until(lambda: said.exists() and "one" in said.read_text("utf-8"))
        speaker.say("two")
        speaker.say("three")
        gate.touch()
        await until(lambda: said.read_text("utf-8").count("end") == 2)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(main())
    assert said.read_text("utf-8").split() == ["start", "one", "end", "start", "three", "end"]


@pytest.mark.parametrize("command", ["sleep 600", "exit 3", "no-such-program 2>/dev/null"])
def test_a_broken_voice_is_reported_once_and_the_next_line_still_tried(
    monkeypatch, caplog, command
):
    monkeypatch.setattr(voice, "SPEAK_SECONDS", 0.2)
    spoken = []

    async def main():
        speaker = voice.Speaker(command)
        speak = speaker.speak

        async def recorded(text):
            problem = await speak(text)
            spoken.append(text)
            return problem

        speaker.speak = recorded
        task = asyncio.create_task(speaker.run())
        for count, line in enumerate(("one", "two"), 1):
            speaker.say(line)
            await until(lambda count=count: len(spoken) == count)
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(main())
    assert spoken == ["one", "two"]
    assert sum("--speak" in record.message for record in caplog.records) == 1


def test_typed_lines_are_heard_until_the_terminal_closes(caplog):
    caplog.set_level(logging.INFO)

    async def main():
        heard = []
        keyboard, terminal = pty.openpty()
        try:
            with voice.typed_lines(terminal, heard.append):
                os.write(keyboard, "héllo there\n\n".encode())
                await until(lambda: heard)
                os.write(keyboard, b"\x04")  # Ctrl+D
                await until(lambda: "No longer reading" in caplog.text)
        finally:
            os.close(keyboard)
            os.close(terminal)
        with voice.typed_lines(None, heard.append):
            pass
        return heard

    assert asyncio.run(main()) == ["héllo there"]


def test_a_turn_that_is_cut_short_while_it_connects_sends_no_request(monkeypatch):
    connect = standin.HTTPConnection.connect

    def slow(self):
        time.sleep(0.4)
        connect(self)

    monkeypatch.setattr(standin.HTTPConnection, "connect", slow)

    async def main():
        received = asyncio.get_running_loop().create_future()

        async def endpoint(reader, writer):
            received.set_result(await reader.read())
            writer.close()

        async with await asyncio.start_server(endpoint, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            turn = asyncio.create_task(standin.ChatModel(f"http://127.0.0.1:{port}/v1", "any")([]))
            await asyncio.sleep(0.1)
            turn.cancel()
            async with asyncio.timeout(5):
                return await received

    assert asyncio.run(main()) == b""
