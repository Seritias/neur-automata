import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from neur_automata.gateway import Gateway
from neur_automata.install import PROTOCOL_MARKER
from neur_automata.models import PROTOCOL, Capabilities, Control, Enemy, Snapshot
from neur_automata.neuro import NeuroSession, parse_action_arguments


class MemoryRecorder:
    def __init__(self):
        self.events = []

    def write(self, kind, data, **correlation):
        self.events.append((kind, data, correlation))


def test_snapshot_rejects_an_older_protocol_version():
    payload = {
        "protocol": 8,
        "session": "s",
        "seq": 0,
        "source": "native",
        "mode": "world",
        "location": "",
        "player": "2B",
        "player_hp": 500,
        "player_max_hp": 1000,
    }
    assert Snapshot.model_validate(payload).protocol == 8
    for other in (6, 7, 9):
        with pytest.raises(ValidationError, match="protocol"):
            Snapshot.model_validate({**payload, "protocol": other})


def test_the_adapter_and_the_bridge_name_the_same_protocol():
    header = (Path(__file__).parents[1] / "native/protocol.hpp").read_text(encoding="utf-8")
    assert f"int protocol = {PROTOCOL};" in header
    assert int(PROTOCOL_MARKER.search(header.encode())[1]) == PROTOCOL


def test_a_native_snapshot_with_unknown_values_is_read():
    """The JSON as dinput8.cpp writes it, unknown values included."""
    base = {
        "protocol": 8, "session": "s", "seq": 0, "source": "native", "mode": "menu",
        "fishing": {"phase": "hooked", "catch": None},
        "location": "", "player": "2B", "player_hp": 500, "player_max_hp": 1000,
    }
    row = {"id": "e-1", "name": "Small Stubby", "distance": 6.0, "hp": 10, "max_hp": 10}
    read = Snapshot.model_validate(base | {
        "pods": [
            {"pod": "A", "program": "Laser", "cooldown_left": 3.3, "charge": 2},
            {"pod": "B", "program": "", "cooldown_left": 0.0},
            {"pod": "C", "program": None, "cooldown_left": None, "charge": None},
        ],
        "recovery_by_size": {"small": 98, "medium": 99, "large": 99, "full": 10},
        "player_action": "self_destruct",
        "difficulty": "very_hard",
        "lost_presses": {"program": 3, "fire": 41},
        "self_destruct_enabled": False,
        "choice": {"menu": 3, "question": "Please make your choice.", "options": ["9S", "A2"],
                   "cursor": None, "confirm_delay": 0.4, "closes_in": None, "hold": "free"},
        "dialogue": [{"id": "cho-1", "speaker": "", "text": "A2", "choice": True, "menu": 2}],
        "enemies": [
            row | {"taunt_left": 14.9, "taunt_multiplier": 1.5},
            row | {"id": "e-2"},
            row | {"id": "e-3", "taunt_left": None},
        ],
    })
    assert [pod.charge for pod in read.pods] == [2, 0, None]
    assert [enemy.taunt_left for enemy in read.enemies] == [14.9, 0.0, None]
    assert read.choice.options == ["9S", "A2"]
    assert (read.lost_presses.program, read.lost_presses.fire) == (3, 41)
    assert Snapshot.model_validate(base).lost_presses is None  # an older adapter
    unknown = Snapshot.model_validate(base | dict.fromkeys(
        ("pods", "recovery_by_size", "player_action", "difficulty", "self_destruct_enabled",
         "choice")))
    assert unknown.pods is None and unknown.choice is None
    for options in (["x" * 241], [""], ["x"] * 10):
        with pytest.raises(ValidationError):
            Snapshot.model_validate(base | {"choice": {
                "menu": 1, "options": options, "cursor": None, "confirm_delay": 0.0}})


def test_snapshot_requires_hp_pair_to_be_well_formed():
    with pytest.raises(ValidationError):
        Snapshot(
            session="invalid-hp",
            seq=0,
            source="native",
            mode="world",
            location="",
            player="2B",
            player_hp=None,
            player_max_hp=1000,
        )


async def publish_fresh_snapshot(gateway, *, program=False):
    reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
    snapshot = Snapshot(
        session="protocol-test",
        seq=1,
        source="simulator",
        mode="world",
        location="protocol test room",
        player="2B",
        player_hp=1000,
        player_max_hp=1000,
        human_target="enemy-1",
        program_name="Laser" if program else "",
        program_ready=program,
        capabilities=Capabilities(fire=True, independent_target=True, program=program),
        enemies=[
            Enemy(
                id="enemy-1",
                name="Machine",
                kind="machine",
                distance=10,
                hp=100,
                max_hp=100,
                hostile=True,
            )
        ],
    )
    writer.write((snapshot.model_dump_json() + "\n").encode())
    await writer.drain()
    end = asyncio.get_running_loop().time() + 1
    while gateway.fresh is None and asyncio.get_running_loop().time() < end:
        await asyncio.sleep(0.01)
    assert gateway.fresh is not None
    return reader, writer


@pytest.mark.parametrize("action", [{}, {"data": None}, {"data": "null"}])
def test_schema_less_program_accepts_only_gary_null_encodings(action):
    assert parse_action_arguments("pod_program", action) == {}


@pytest.mark.parametrize(
    "name", ["pod_status", "pod_stand_by", "pod_taunt", "self_destruct", "reel_in"])
def test_what_is_sent_with_an_action_that_has_no_parameters_is_ignored(name):
    assert parse_action_arguments(name, {"data": '{"say": "Standing by."}'}) == {}


@pytest.mark.parametrize("name", ["pod_target", "pod_fire", "does_not_exist"])
@pytest.mark.parametrize("raw", [None, "null"])
def test_null_action_data_is_not_generalized_beyond_program(name, raw):
    with pytest.raises(ValueError):
        parse_action_arguments(name, {"data": raw})


async def test_correlated_duplicate_unknown_and_malformed_actions():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await publish_fresh_snapshot(gateway)
    session = NeuroSession(gateway, "ws://127.0.0.1:1")
    ready = asyncio.Event()

    async def handle(ws):
        receiver = asyncio.create_task(session.receive(ws))
        ready.set()
        await receiver

    try:
        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect(f"ws://127.0.0.1:{port}") as client:
                await ready.wait()

                async def send(action_id, name="pod_target", data='{"target":"bullets"}'):
                    await client.send(
                        json.dumps(
                            {
                                "command": "action",
                                "data": {
                                    "id": action_id,
                                    "name": name,
                                    "data": data,
                                },
                            }
                        )
                    )

                await client.send('{"command":"action","data":null}')
                await send("valid-1")
                first = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert first["command"] == "action/result"
                assert first["data"]["id"] == "valid-1"
                assert first["data"]["success"]
                revision_after_success = session.controller.revision
                await send("valid-1", data='{"target":"locked"}')
                duplicate = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert duplicate["data"] == first["data"]
                assert session.controller.revision == revision_after_success
                assert session.controller.rule == "bullets"
                await send("bad-1", data="not-json")
                second = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert second["data"]["id"] == "bad-1" and not second["data"]["success"]
                await send("unknown-1", name="does_not_exist")
                third = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert third["data"]["id"] == "unknown-1" and not third["data"]["success"]
                await send("array-1", name="pod_fire", data="[]")
                fourth = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert fourth["data"]["id"] == "array-1" and not fourth["data"]["success"]
                await send("bad-1", data='{"target":"locked"}')
                bad_duplicate = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert bad_duplicate["data"] == second["data"]
    finally:
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


async def test_gary_null_program_payload_is_accepted():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await publish_fresh_snapshot(gateway, program=True)
    session = NeuroSession(gateway, "ws://127.0.0.1:1")
    ready = asyncio.Event()

    async def handle(ws):
        task = asyncio.create_task(session.receive(ws))
        ready.set()
        await task

    try:
        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect(f"ws://127.0.0.1:{port}") as client:
                await ready.wait()
                for name, data in (("pod_fire", '{"on":true}'), ("pod_program", "null")):
                    await client.send(
                        json.dumps(
                            {
                                "command": "action",
                                "data": {"id": name, "name": name, "data": data},
                            }
                        )
                    )
                    result = json.loads(await asyncio.wait_for(client.recv(), 1))
                    assert result["data"]["success"]
    finally:
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


async def test_gary_reregister_preserves_program_and_records_lifecycle_messages():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await publish_fresh_snapshot(gateway, program=True)
    recorder = MemoryRecorder()
    session = NeuroSession(gateway, "ws://127.0.0.1:1", recorder=recorder)
    snapshot = gateway.fresh
    assert snapshot is not None
    session.controller.observe(snapshot, 0)
    assert session.controller.execute("pod_fire", {"on": True}, snapshot).success
    assert session.controller.execute("pod_program", {}, snapshot).success
    expected_target = session.controller.program_target
    expected_revision = session.controller.revision
    reregistered = asyncio.Event()
    registrations = 0

    async def gary(ws):
        nonlocal registrations
        async for raw in ws:
            message = json.loads(raw)
            if message["command"] != "actions/register":
                continue
            registrations += 1
            if registrations == 1:
                await ws.send(
                    json.dumps(
                        {
                            "command": "startup",
                            "data": {
                                "session": {
                                    "sessionId": "gary-session",
                                    "characterId": "gary",
                                    "displayName": "Gary",
                                }
                            },
                        }
                    )
                )
                await ws.send(json.dumps({"command": "actions/reregister_all"}))
            else:
                reregistered.set()

    task = None
    try:
        async with serve(gary, "127.0.0.1", 0) as server:
            session.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            task = asyncio.create_task(session.run())
            await asyncio.wait_for(reregistered.wait(), 2)
            assert registrations == 2
            assert session.controller.program_target == expected_target
            assert session.controller.revision == expected_revision
            lifecycle = [
                data["command"] for kind, data, _ in recorder.events if kind == "backend_message"
            ]
            assert lifecycle == ["startup", "actions/reregister_all"]
            assert not any(kind == "action_rejected" for kind, _, _ in recorder.events)
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


async def test_reconnect_sends_startup_reregisters_and_keeps_her_setting():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await asyncio.open_connection("127.0.0.1", gateway.port)
    registered_twice = asyncio.Event()
    active_seen = asyncio.Event()
    commands_by_connection = []
    controls = []
    adapter_done = asyncio.Event()

    async def adapter():
        seq = 0

        async def read_controls():
            while line := await adapter_reader.readline():
                control = Control.model_validate_json(line)
                controls.append(control)
                if control.takeover:
                    active_seen.set()
                elif active_seen.is_set():
                    adapter_done.set()

        reader_task = asyncio.create_task(read_controls())
        try:
            while True:
                seq += 1
                snapshot = Snapshot(
                    session="same-adapter-session",
                    seq=seq,
                    source="simulator",
                    mode="world",
                    location="test room",
                    player="2B",
                    player_hp=1000,
                    player_max_hp=1000,
                    capabilities=Capabilities(fire=True, independent_target=True),
                    human_target="enemy",
                    enemies=[],
                )
                adapter_writer.write((snapshot.model_dump_json() + "\n").encode())
                await adapter_writer.drain()
                await asyncio.sleep(0.05)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            reader_task.cancel()
            await asyncio.gather(reader_task, return_exceptions=True)

    adapter_task = asyncio.create_task(adapter())
    connection_count = 0

    async def neuro_server(ws):
        nonlocal connection_count
        connection_count += 1
        index = connection_count
        messages = []
        commands_by_connection.append(messages)
        async for raw in ws:
            message = json.loads(raw)
            messages.append(message)
            if message["command"] == "actions/register":
                if index == 1:
                    await ws.send(
                        json.dumps(
                            {
                                "command": "action",
                                "data": {
                                    "id": "first-connection",
                                    "name": "pod_target",
                                    "data": '{"target":"bullets"}',
                                },
                            }
                        )
                    )
                elif index == 2:
                    registered_twice.set()
                    await ws.close()
                    break
            if (
                index == 1
                and message["command"] == "action/result"
                and message.get("data", {}).get("id") == "first-connection"
            ):
                await active_seen.wait()
                await ws.close()
                break

    session = NeuroSession(gateway, "ws://127.0.0.1:1")
    task = None
    try:
        async with serve(neuro_server, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            session.url = f"ws://127.0.0.1:{port}"
            task = asyncio.create_task(session.run())
            await asyncio.wait_for(registered_twice.wait(), 4)
            await asyncio.wait_for(adapter_done.wait(), 2)
            assert connection_count >= 2
            assert all(
                any(m["command"] == "startup" for m in batch)
                for batch in commands_by_connection[:2]
            )
            assert all(
                any(m["command"] == "actions/register" for m in batch)
                for batch in commands_by_connection[:2]
            )
            assert any(c.takeover for c in controls)
            assert any(
                not c.takeover
                for c in controls[controls.index(next(c for c in controls if c.takeover)) + 1 :]
            )
            # A reconnect may reach a restarted backend, so she hears the intro again,
            # with the rule she set on the first connection and the gun that came on with it.
            assert session.controller.rule == "bullets"
            [first, second] = [
                [m["data"]["message"] for m in batch if m["command"] == "context"][0]
                for batch in commands_by_connection[:2]
            ]
            assert first.startswith("You are now playing NieR:Automata as the Pod: ")
            before, after = (
                f"Right now the gun is {state}." for state in
                ("off and the rule is locked", "on and the rule is bullets")
            )
            assert before in first
            assert second == first.replace(before, after)
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        adapter_task.cancel()
        await asyncio.gather(adapter_task, return_exceptions=True)
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()



async def test_an_unexpected_error_reconnects_instead_of_ending_the_bridge():
    gateway = Gateway(0)
    await gateway.start()
    connections = 0
    reconnected = asyncio.Event()

    async def server(ws):
        nonlocal connections
        connections += 1
        if connections >= 2:
            reconnected.set()
        async for _ in ws:
            pass

    session = NeuroSession(gateway, "ws://127.0.0.1:1")
    original = session.tick
    calls = 0

    async def broken_tick(ws):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise KeyError("simulated bug")
        await original(ws)

    session.tick = broken_tick
    task = None
    try:
        async with serve(server, "127.0.0.1", 0) as srv:
            session.url = f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
            task = asyncio.create_task(session.run())
            await asyncio.wait_for(reconnected.wait(), 4)
            assert not task.done()
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await gateway.close()
