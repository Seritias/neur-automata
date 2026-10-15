import asyncio
import json

import pytest
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from neur_automata.gateway import Gateway
from neur_automata.models import Capabilities, Control, Enemy, Snapshot
from neur_automata.neuro import NeuroSession, parse_action_arguments


class MemoryRecorder:
    def __init__(self):
        self.events = []

    def write(self, kind, data, **correlation):
        self.events.append((kind, data, correlation))


def test_snapshot_protocol_two_rejects_legacy_health_payload():
    with pytest.raises(ValidationError):
        Snapshot.model_validate(
            {
                "protocol": 1,
                "session": "legacy",
                "seq": 0,
                "source": "native",
                "mode": "world",
                "location": "",
                "player": "2B",
                "player_health": 0.5,
                "enemies": [
                    {
                        "id": "enemy",
                        "name": "Machine",
                        "distance": 5,
                        "health": 0.5,
                    }
                ],
            }
        )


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


@pytest.mark.parametrize("name", ["pod_order", "pod_focus", "does_not_exist"])
@pytest.mark.parametrize("raw", [None, "null"])
def test_null_action_data_is_not_generalized_beyond_program(name, raw):
    with pytest.raises(ValueError):
        parse_action_arguments(name, {"data": raw})


@pytest.mark.asyncio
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

                async def send(action_id, name="pod_order", data='{"order":"hold"}'):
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
                assert session.controller.owned
                await send("valid-1", data='{"order":"nearest"}')
                duplicate = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert duplicate["data"] == first["data"]
                assert session.controller.revision == revision_after_success
                await send("bad-1", data="not-json")
                second = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert second["data"]["id"] == "bad-1" and not second["data"]["success"]
                await send("unknown-1", name="does_not_exist")
                third = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert third["data"]["id"] == "unknown-1" and not third["data"]["success"]
                await send("array-1", name="pod_focus", data="[]")
                fourth = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert fourth["data"]["id"] == "array-1" and not fourth["data"]["success"]
                await send("bad-1", data='{"order":"nearest"}')
                bad_duplicate = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert bad_duplicate["data"] == second["data"]
    finally:
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


@pytest.mark.asyncio
async def test_spontaneous_action_with_non_object_payload_gets_failure_result():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await publish_fresh_snapshot(gateway)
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
                await client.send(
                    json.dumps(
                        {
                            "command": "action",
                            "data": {
                                "id": "spontaneous",
                                "name": "pod_focus",
                                "data": "[]",
                            },
                        }
                    )
                )
                result = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert result["command"] == "action/result"
                assert result["data"]["id"] == "spontaneous"
                assert not result["data"]["success"]
    finally:
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


@pytest.mark.asyncio
async def test_gary_null_program_payload_is_accepted_but_parameterized_action_is_rejected():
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
                for name, data in (("pod_order", '{"order":"nearest"}'), ("pod_program", "null")):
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
                await client.send(
                    json.dumps(
                        {
                            "command": "action",
                            "data": {"id": "focus-null", "name": "pod_focus", "data": "null"},
                        }
                    )
                )
                result = json.loads(await asyncio.wait_for(client.recv(), 1))
                assert not result["data"]["success"]
                assert "Invalid action data" in result["data"]["message"]
    finally:
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()


@pytest.mark.asyncio
async def test_gary_reregister_preserves_program_and_records_lifecycle_messages():
    gateway = Gateway(0)
    await gateway.start()
    adapter_reader, adapter_writer = await publish_fresh_snapshot(gateway, program=True)
    recorder = MemoryRecorder()
    session = NeuroSession(gateway, "ws://127.0.0.1:1", recorder=recorder)
    snapshot = gateway.fresh
    assert snapshot is not None
    session.controller.observe(snapshot, 0)
    assert session.controller.execute("pod_order", {"order": "nearest"}, snapshot).success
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


@pytest.mark.asyncio
async def test_reconnect_sends_startup_reregisters_and_keeps_the_pod_order():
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
                                    "name": "pod_order",
                                    "data": '{"order":"nearest"}',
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

    session = NeuroSession(gateway, "ws://127.0.0.1:1", force_interval=0)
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
            # Neuro's context survives a disconnect, so her standing order does too.
            assert session.controller.strategy == "nearest"
            assert any(
                "Your standing order is still: nearest" in m.get("data", {}).get("message", "")
                for batch in commands_by_connection[1:]
                for m in batch
            )
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        adapter_task.cancel()
        await asyncio.gather(adapter_task, return_exceptions=True)
        adapter_writer.close()
        await adapter_writer.wait_closed()
        await gateway.close()



@pytest.mark.asyncio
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

    session = NeuroSession(gateway, "ws://127.0.0.1:1", force_interval=0)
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


@pytest.mark.asyncio
async def test_a_reconnect_forgets_the_character_until_it_is_acknowledged_again():
    gateway = Gateway(0)
    await gateway.start()
    session = NeuroSession(gateway, "ws://127.0.0.1:1", force_interval=0)
    connections = 0
    names_at_startup = []
    reconnected = asyncio.Event()

    async def server(ws):
        nonlocal connections
        connections += 1
        async for raw in ws:
            if json.loads(raw)["command"] != "startup":
                continue
            names_at_startup.append(session.overlay_state()["name"])
            if connections > 1:
                reconnected.set()
                continue
            evil = {"sessionId": "s", "characterId": "evil", "displayName": "Evil Neuro"}
            await ws.send(json.dumps({"command": "startup", "data": {"session": evil}}))
            while session.character != "Evil Neuro":
                await asyncio.sleep(0.01)
            await ws.close()

    task = None
    try:
        async with serve(server, "127.0.0.1", 0) as srv:
            session.url = f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
            task = asyncio.create_task(session.run())
            await asyncio.wait_for(reconnected.wait(), 4)
            assert names_at_startup == ["Neuro", "Neuro"]
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await gateway.close()
