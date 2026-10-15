import asyncio
import json

import pytest

from neur_automata.gateway import Gateway
from neur_automata.models import Capabilities, Control, Snapshot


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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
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
