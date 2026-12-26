import asyncio
import json
import logging

import pytest
import websockets
from helpers import SocketStub, enemy, scene

from neur_automata.gateway import Gateway
from neur_automata.models import Capabilities, Control, PodFeedback, Snapshot
from neur_automata.neuro import NeuroSession


def snapshot(session="one", seq=1):
    return Snapshot(
        session=session,
        seq=seq,
        source="simulator",
        mode="world",
        location="room",
        player="2B",
        player_hp=1000,
        player_max_hp=1000,
        capabilities=Capabilities(fire=True),
    )


async def wait_until(predicate, timeout=1):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition did not become true")


async def test_fresh_snapshot_expires_and_bad_sequence_disconnects_adapter():
    gateway = Gateway(0)
    await gateway.start()
    reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
    try:
        writer.write((snapshot().model_dump_json() + "\n").encode())
        await writer.drain()
        await wait_until(lambda: gateway.fresh is not None)
        gateway.received_at -= 2
        assert gateway.fresh is None
        writer.write((snapshot(seq=1).model_dump_json() + "\n").encode())
        await writer.drain()
        await wait_until(lambda: gateway.writer is None)
        assert gateway.fresh is None
    finally:
        writer.close()
        await writer.wait_closed()
        await gateway.close()


async def test_new_adapter_session_retires_old_session_and_control_is_json_line():
    gateway = Gateway(0)
    await gateway.start()
    reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
    try:
        writer.write((snapshot().model_dump_json() + "\n").encode())
        await writer.drain()
        await wait_until(lambda: gateway.fresh is not None)
        control = Control(session="one", based_on_seq=1, revision=4, takeover=True)
        await gateway.send(control)
        got = json.loads((await reader.readline()).decode())
        assert got["type"] == "control" and got["revision"] == 4
        writer.write((snapshot("two", 0).model_dump_json() + "\n").encode())
        await writer.drain()
        await wait_until(lambda: gateway.fresh is not None and gateway.fresh.session == "two")
        writer.write((snapshot("one", 100).model_dump_json() + "\n").encode())
        await writer.drain()
        await wait_until(lambda: gateway.writer is None)
    finally:
        writer.close()
        await writer.wait_closed()
        await gateway.close()


async def test_an_adapter_of_another_protocol_is_reported_once_and_held(caplog):
    class Recorder:
        rows = []

        def write(self, kind, data, **_):
            self.rows.append((kind, data))

    gateway = Gateway(0, recorder=Recorder())
    await gateway.start()
    old = json.loads(snapshot().model_dump_json()) | {"protocol": 7}
    line = (json.dumps(old) + "\n").encode()
    try:
        with caplog.at_level(logging.INFO):
            for _ in range(2):  # the second connection is the game started again
                reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
                for _ in range(5):
                    writer.write(line)
                    await writer.drain()
                    await asyncio.sleep(0.02)
                assert gateway.writer is not None and gateway.fresh is None
                writer.close()
                await writer.wait_closed()
                await wait_until(lambda: gateway.writer is None)
        assert len(caplog.messages) == 1
        assert "speaks snapshot protocol 7 and this bridge speaks 10" in caplog.messages[0]
        assert "run `neur-automata install`" in caplog.messages[0]
        assert [kind for kind, _ in Recorder.rows].count("adapter_rejected") == 1

        # An adapter of this protocol connects as always afterwards.
        reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
        writer.write((snapshot().model_dump_json() + "\n").encode())
        await wait_until(lambda: gateway.fresh is not None)
        writer.close()
        await writer.wait_closed()
    finally:
        await gateway.close()


class Adapter:
    """The connection of an adapter that takes everything at once."""

    def write(self, data):
        pass

    async def drain(self):
        pass


@pytest.mark.parametrize("passes", range(8))
async def test_the_bridge_lets_go_of_the_pod_whenever_neuro_disconnects(passes):
    """The session cancels its loop then. asyncio.wait_for can lose that on Python 3.11."""
    gateway = Gateway(0)
    gateway.writer, gateway.snapshot = Adapter(), scene()
    gateway.received_at = gateway.clock()
    session = NeuroSession(gateway, "unused")
    tick = asyncio.create_task(session.tick(SocketStub()))
    for _ in range(passes):
        await asyncio.sleep(0)
    tick.cancel()
    await asyncio.wait({tick}, timeout=0.3)
    assert tick.done()


async def test_a_hit_that_only_a_snapshot_between_two_passes_shows_is_told():
    """A bridge that is slower than the game sees several new snapshots in one pass."""
    now = 0.0
    gateway = Gateway(0, clock=lambda: now)
    gateway.writer = Adapter()
    session, socket = NeuroSession(gateway, "unused", clock=lambda: now), SocketStub()
    session.connected = True

    def show(hp, hit="", status="idle"):
        gateway.take(scene(enemy("a", hp=hp, program_hit=hit), human_target="a",
                           pod_feedback=PodFeedback(program_nonce=1, program_status=status)))

    show(400)
    await session.step(socket)
    assert session.act("laser", {"name": "pod_program"})["success"]
    await session.step(socket)
    for hp, hit, status in ((400, "", "activated"), (280, "Laser", "activated"),
                            (270, "", "activated")):
        now += 0.05
        show(hp, hit, status)
    for _ in range(40):
        await session.step(socket)
        now += 0.1
        show(270, "", "activated")
    told = [text for text in socket.contexts() if "Laser hit" in text]
    assert len(told) == 1 and "400" in told[0] and "280" in told[0], socket.contexts()


async def test_the_log_says_when_the_game_comes_and_goes(caplog):
    caplog.set_level(logging.INFO, logger="neur_automata.gateway")
    gateway = Gateway(0)
    await gateway.start()
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
        for seq in (1, 2):
            writer.write((snapshot(seq=seq).model_dump_json() + "\n").encode())
        await wait_until(lambda: gateway.snapshot and gateway.snapshot.seq == 2)
        assert caplog.messages == ["The game is connected."]
        writer.close()
        await wait_until(lambda: gateway.writer is None)
        assert "The game is disconnected" in caplog.messages[-1]
    finally:
        await gateway.close()


async def test_the_log_gives_the_reason_for_a_silent_game_and_none_for_a_stop(caplog, monkeypatch):
    monkeypatch.setattr("neur_automata.gateway.SILENT_SECONDS", 0.1)
    caplog.set_level(logging.INFO, logger="neur_automata.gateway")
    gateway = Gateway(0)
    await gateway.start()
    line = (snapshot().model_dump_json() + "\n").encode()
    _, first = await asyncio.open_connection("127.0.0.1", gateway.port)
    first.write(line)
    await wait_until(lambda: gateway.snapshot is not None)
    await wait_until(lambda: gateway.writer is None)
    assert "Adapter disconnected: it sent nothing for" in caplog.text
    monkeypatch.setattr("neur_automata.gateway.SILENT_SECONDS", 3)
    _, second = await asyncio.open_connection("127.0.0.1", gateway.port)
    second.write(line)
    await wait_until(lambda: gateway.snapshot is not None)
    caplog.clear()
    await gateway.close()
    assert not caplog.messages
    first.close()
    second.close()


async def test_the_log_says_when_neuro_closes_the_connection(caplog):
    async with websockets.serve(lambda ws: ws.wait_closed(), "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        caplog.set_level(logging.INFO, logger="neur_automata.neuro")
        session = asyncio.create_task(NeuroSession(Gateway(0), url).run())
        await wait_until(lambda: "Connected to Neuro" in caplog.text)
        await next(iter(server.connections)).close()
        await wait_until(lambda: "Neuro disconnected: her side closed" in caplog.text)
        await wait_until(lambda: caplog.text.count("Connected to Neuro") == 2)
        caplog.clear()
        session.cancel()
        await asyncio.wait({session}, timeout=2)
        assert "disconnected" not in caplog.text


@pytest.mark.parametrize("answers", [False, True])
async def test_an_unreachable_neuro_is_reported_once_with_her_address(caplog, answers):
    """Nobody listens, or a web server answers that is not hers."""
    def refuse(connection, request):
        return connection.respond(404, "not here")

    async with websockets.serve(lambda ws: None, "127.0.0.1", 0, process_request=refuse) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        if not answers:
            server.close()
            await server.wait_closed()
        caplog.set_level(logging.INFO, logger="neur_automata.neuro")
        session = asyncio.create_task(NeuroSession(Gateway(0), url).run())
        await asyncio.sleep(0.8)  # two tries
        session.cancel()
        await asyncio.gather(session, return_exceptions=True)
    assert len(caplog.messages) == 1
    assert f"Cannot connect to Neuro at {url}" in caplog.messages[0]
