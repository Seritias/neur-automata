import asyncio
import json
import sys
import time
from collections import deque

import pytest

from niero.cli import main as cli_main
from niero.force_scheduler import ForceScheduler
from niero.models import Capabilities, CreatureCounts, Enemy, Snapshot
from niero.neuro import NeuroSession


def scene(*, aggressive=0, enemies=None, mode="world", session="one", override=False):
    return Snapshot(
        session=session, seq=1, source="simulator", mode=mode, location="room",
        player="2B", player_hp=100, player_max_hp=100,
        capabilities=Capabilities(fire=True, independent_target=True),
        human_override=override,
        nearby_counts=CreatureCounts(aggressive=aggressive, passive=0, unknown=0),
        enemies=enemies or [],
    )


def enemy(identifier):
    return Enemy(id=identifier, name="Machine", hp=100, max_hp=100,
                 distance=5, hostile=True)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "-1"])
def test_cli_rejects_nonfinite_or_negative_force_interval(monkeypatch, capsys, value):
    monkeypatch.setattr(sys, "argv", ["niero", "bridge", f"--force-interval={value}"])
    with pytest.raises(SystemExit):
        cli_main()
    assert "force interval must be finite and nonnegative" in capsys.readouterr().err


def test_decision_timeline_uses_counts_hysteresis_and_global_throttle():
    scheduler = ForceScheduler()
    scheduler.observe(scene(), 0)
    assert not scheduler.due(0, None)
    scheduler.observe(scene(aggressive=200), 1)
    assert scheduler.due(1, None)
    scheduler.sending(1)
    assert not scheduler.due(100, None)
    scheduler.succeeded(2)  # A successful hold consumes this encounter.
    scheduler.observe(scene(aggressive=200), 20)
    assert not scheduler.due(20, None)
    scheduler.observe(scene(), 21)
    scheduler.observe(scene(aggressive=200), 22)
    assert not scheduler.due(22, None)
    scheduler.observe(scene(), 23)
    scheduler.observe(scene(aggressive=200), 27)
    assert scheduler.due(27, None)
    scheduler.sending(27)
    scheduler.succeeded(28)
    scheduler.observe(scene(aggressive=200), 29, focus_expired=True)
    assert not scheduler.due(29, None)
    assert scheduler.due(36, None)
    scheduler.observe(None, 36)
    assert not scheduler.due(36, None)  # Deferred request dies with the encounter.
    scheduler.observe(scene(aggressive=1, session="two"), 36)
    assert scheduler.due(36, None)


def test_pending_survives_scene_change_and_failure_until_connection_reset():
    scheduler = ForceScheduler()
    scheduler.observe(scene(aggressive=1), 0)
    scheduler.sending(0)
    scheduler.observe(None, 10)
    scheduler.observe(scene(aggressive=1, session="two"), 11)
    assert not scheduler.due(11, None)
    scheduler.reset_connection()
    scheduler.observe(scene(aggressive=1, session="two"), 11)
    assert scheduler.due(11, None)
    scheduler.sending(11)
    scheduler.succeeded(11)
    scheduler.observe(scene(), 12)
    assert scheduler.due(30, 10)  # Explicit interval keeps stress behavior.
    assert not scheduler.due(30, 0)


def test_explicit_short_interval_keeps_old_timing_and_manual_action_throttles_decision():
    periodic = ForceScheduler()
    periodic.observe(scene(), 0)
    assert periodic.due(0, 5)
    periodic.sending(0)
    periodic.succeeded(1)
    assert not periodic.due(5, 5)
    assert periodic.due(6, 5)  # Positive intervals may be shorter than eight seconds.

    decision = ForceScheduler()
    decision.observe(scene(aggressive=1), 0)
    decision.succeeded(2)  # Successful unsolicited action, without a prior force.
    decision.observe(scene(aggressive=1), 3, focus_expired=True)
    assert not decision.due(9, None)
    assert decision.due(10, None)


class GatewayStub:
    def __init__(self, snapshot):
        self.fresh = snapshot
        self.connection_generation = 1
        self.events = deque()

    async def send(self, _control):
        pass


class SocketStub:
    def __init__(self):
        self.messages = []
        self.incoming = asyncio.Queue()
        self.on_force = None

    async def send(self, raw):
        message = json.loads(raw)
        self.messages.append(message)
        if message["command"] == "actions/force" and self.on_force:
            await self.on_force()

    def __aiter__(self):
        return self

    async def __anext__(self):
        value = await self.incoming.get()
        if value is None:
            raise StopAsyncIteration
        return value


def forces(socket):
    return [m for m in socket.messages if m["command"] == "actions/force"]


async def settle():
    await asyncio.sleep(0.13)


@pytest.mark.asyncio
async def test_outgoing_force_timeline_receive_focus_and_randy_enum_churn():
    gateway = GatewayStub(scene())
    session = NeuroSession(gateway, "unused", randy=True)
    session.connected = True
    socket = SocketStub()
    ticker = asyncio.create_task(session.tick(socket))
    receiver = asyncio.create_task(session.receive(socket))
    try:
        await settle()
        assert not forces(socket)
        gateway.fresh = scene(aggressive=2, enemies=[enemy("a"), enemy("b")])
        await settle()
        assert len(forces(socket)) == 1
        assert forces(socket)[0]["data"]["action_names"] == ["pod_order"]
        assert "aggro=yes 2" in forces(socket)[0]["data"]["state"]
        # Randy target-enum re-registration cannot reopen a pending request.
        gateway.fresh = scene(aggressive=2, enemies=[enemy("a"), enemy("c")])
        session.force_scheduler.last_force = time.monotonic() - 20
        await settle()
        assert len(forces(socket)) == 1
        await socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "hold", "name": "pod_order", "data": '{"order":"hold"}'
        }}))
        await settle()
        assert not session.force_scheduler.pending
        assert session.force_scheduler.decided
        await settle()
        assert len(forces(socket)) == 1

        assert session.controller.execute("pod_focus", {"target": "a"}, gateway.fresh).success
        gateway.fresh = scene(aggressive=1, enemies=[enemy("c")])
        await socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "failed", "name": "not_an_action", "data": "{}"
        }}))
        await settle()
        assert session.controller.order.strategy == "hold"
        session.force_scheduler.last_force = time.monotonic() - 20
        session.force_scheduler.last_action = time.monotonic() - 20
        await settle()
        assert len(forces(socket)) == 2  # Receive retained the one-shot focus expiry.
        assert forces(socket)[1]["data"]["action_names"] == ["pod_order"]
    finally:
        ticker.cancel()
        receiver.cancel()
        await asyncio.gather(ticker, receiver, return_exceptions=True)


@pytest.mark.asyncio
async def test_fast_action_response_during_yielding_force_send_does_not_restore_pending():
    gateway = GatewayStub(scene(aggressive=1, enemies=[enemy("a")]))
    session = NeuroSession(gateway, "unused", randy=True)
    session.connected = True
    socket = SocketStub()
    result_sent = asyncio.Event()

    async def reply_while_sending():
        await socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "fast", "name": "pod_order", "data": '{"order":"hold"}'
        }}))
        await asyncio.wait_for(result_sent.wait(), 1)

    original_send = socket.send

    async def send(raw):
        await original_send(raw)
        if json.loads(raw)["command"] == "action/result":
            result_sent.set()

    socket.send = send
    socket.on_force = reply_while_sending
    ticker = asyncio.create_task(session.tick(socket))
    receiver = asyncio.create_task(session.receive(socket))
    try:
        await settle()
        assert len(forces(socket)) == 1
        assert result_sent.is_set()
        assert not session.force_scheduler.pending
        assert session.force_scheduler.decided
    finally:
        ticker.cancel()
        receiver.cancel()
        await asyncio.gather(ticker, receiver, return_exceptions=True)


@pytest.mark.asyncio
async def test_outgoing_force_respects_pause_override_calm_gap_and_stale_pending():
    gateway = GatewayStub(scene(aggressive=1, mode="paused"))
    session = NeuroSession(gateway, "unused", randy=True)
    session.connected = True
    socket = SocketStub()
    ticker = asyncio.create_task(session.tick(socket))
    receiver = asyncio.create_task(session.receive(socket))
    try:
        await settle()
        gateway.fresh = scene(aggressive=1, override=True)
        await settle()
        gateway.fresh = None
        await settle()
        assert not forces(socket)
        gateway.fresh = scene(aggressive=1, enemies=[enemy("a")])
        await settle()
        assert len(forces(socket)) == 1
        await socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "hold-two", "name": "pod_order", "data": '{"order":"hold"}'
        }}))
        await settle()
        gateway.fresh = scene()
        await settle()
        gateway.fresh = scene(aggressive=1, enemies=[enemy("a")])
        session.force_scheduler.last_force = time.monotonic() - 20
        await settle()
        assert len(forces(socket)) == 1  # Brief calm flicker did not rearm.
        gateway.fresh = scene()
        await settle()
        session.force_scheduler.calm_since = time.monotonic() - 4
        gateway.fresh = scene(aggressive=1, enemies=[enemy("a")])
        session.force_scheduler.last_action = time.monotonic() - 20
        await settle()
        assert len(forces(socket)) == 2
        gateway.fresh = None
        session.force_scheduler.last_force = time.monotonic() - 20
        await settle()
        gateway.fresh = scene(aggressive=1, enemies=[enemy("a")], session="new")
        await settle()
        assert len(forces(socket)) == 2  # Stale adapter does not cancel SDK pending.
    finally:
        ticker.cancel()
        receiver.cancel()
        await asyncio.gather(ticker, receiver, return_exceptions=True)


@pytest.mark.asyncio
async def test_outgoing_reconnect_clears_pending_but_keeps_eight_second_spacing():
    gateway = GatewayStub(scene(aggressive=1, enemies=[enemy("a")]))
    session = NeuroSession(gateway, "unused", randy=True)
    session.connected = True
    first = SocketStub()
    ticker = asyncio.create_task(session.tick(first))
    try:
        await settle()
        assert len(forces(first)) == 1
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
    assert session.force_scheduler.pending

    session.force_scheduler.reset_connection()  # Old Neuro socket has closed.
    second = SocketStub()
    ticker = asyncio.create_task(session.tick(second))
    try:
        await settle()
        assert not forces(second)
        session.force_scheduler.last_force = time.monotonic() - 9
        await settle()
        assert len(forces(second)) == 1
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
