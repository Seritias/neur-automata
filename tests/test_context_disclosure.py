import asyncio
import json
import time
from collections import deque

import pytest

from niero.context import ContextFeed, ContextMessage
from niero.controller import Controller
from niero.models import Capabilities, Dialogue, Enemy, Snapshot
from niero.neuro import NeuroSession, actions


def creature(identifier: str) -> Enemy:
    return Enemy(
        id=identifier,
        name="Peaceful machine",
        distance=5,
        hp=100,
        max_hp=100,
        hostile=False,
        targetable=True,
        visible=True,
    )


def snapshot(*, identifier="old", seq=1, session="session-a", scene="scene-a"):
    return Snapshot(
        session=session,
        seq=seq,
        source="simulator",
        scene=scene,
        mode="world",
        location="room",
        player="2B",
        player_hp=100,
        player_max_hp=100,
        capabilities=Capabilities(fire=True, independent_target=True),
        enemies=[creature(identifier)],
    )


def combat_message(messages: list[ContextMessage]) -> ContextMessage:
    return next(message for message in messages if message.combat_rows is not None)


def target_enums(messages):
    return {
        identifier
        for message in messages
        if message["command"] == "actions/register"
        for action in message["data"]["actions"]
        if action["name"] in ("pod_focus", "pod_engage")
        for identifier in action["schema"]["properties"]["target"]["enum"]
    }


def action_names(message):
    return [action["name"] for action in message["data"]["actions"]]


def target_enums_in_action(message):
    return {
        identifier
        for action in message["data"]["actions"]
        if action["name"] in ("pod_focus", "pod_engage")
        for identifier in action["schema"]["properties"]["target"].get("enum", [])
    }


def test_new_ids_wait_for_six_second_context_and_stale_ids_drop_immediately():
    feed = ContextFeed()
    controller = Controller(frozenset({"provoke"}))
    old = snapshot()
    first = combat_message(feed.messages(old, controller, 0))

    assert feed.disclosed_rows(old) == ()
    feed.context_sent(first)
    assert {row.id for row in feed.disclosed_rows(old)} == {"old"}

    new = snapshot(identifier="new", seq=2)
    assert feed.messages(new, controller, 1) == []
    assert {row.id for row in feed.disclosed_rows(new)} == {"old"}
    # Current-state eligibility removes the old ID; the unseen replacement stays absent.
    assert "pod_engage" not in {
        action["name"]
        for action in actions(
            new,
            controller.extras,
            randy=True,
            disclosed_rows=feed.disclosed_rows(new),
        )
    }

    feed.last_sent = -10
    emitted = combat_message(feed.messages(new, controller, 2))
    assert {row.id for row in emitted.combat_rows or ()} == {"new"}
    feed.context_sent(emitted)
    registered = actions(
        new,
        controller.extras,
        randy=True,
        disclosed_rows=feed.disclosed_rows(new),
    )
    engage = next(action for action in registered if action["name"] == "pod_engage")
    assert engage["schema"]["properties"]["target"]["enum"] == ["new"]


def test_rows_commit_only_after_successful_context_send_and_reset_on_reconnect():
    feed = ContextFeed()
    current = snapshot(identifier="only-after-send")
    message = combat_message(feed.messages(current, Controller(), 0))

    assert feed.disclosed_rows(current) == ()
    feed.context_sent(message)
    assert {row.id for row in feed.disclosed_rows(current)} == {"only-after-send"}

    feed.reset_connection()
    assert feed.disclosed_rows(current) == ()
    resent = combat_message(feed.messages(current, Controller(), 1))
    assert resent.text == message.text
    feed.context_sent(resent)
    assert {row.id for row in feed.disclosed_rows(current)} == {"only-after-send"}


def test_identical_combat_text_is_redisclosed_on_scene_change():
    feed = ContextFeed()
    controller = Controller()
    old = snapshot(identifier="same-id", scene="scene-a")
    first = combat_message(feed.messages(old, controller, 0))
    feed.context_sent(first)

    moved = snapshot(identifier="same-id", scene="scene-b", seq=2)
    assert feed.disclosed_rows(moved) == ()
    second = combat_message(feed.messages(moved, controller, 0.1))
    assert second.text == first.text
    feed.context_sent(second)
    assert {row.id for row in feed.disclosed_rows(moved)} == {"same-id"}


class GatewayStub:
    def __init__(self, current):
        self.fresh = current
        self.connection_generation = 1
        self.events = deque()

    async def send(self, _control):
        pass


class SocketStub:
    def __init__(self, *, fail_context=False, fail_combat=False):
        self.messages = []
        self.fail_context = fail_context
        self.fail_combat = fail_combat

    async def send(self, raw):
        message = json.loads(raw)
        self.messages.append(message)
        if message["command"] == "context" and (
            self.fail_context or (self.fail_combat and "Pod order:" in message["data"]["message"])
        ):
            raise ConnectionError("simulated context send failure")


async def wait_for(predicate):
    for _ in range(100):
        if predicate():
            return
        await asyncio.sleep(0.02)
    pytest.fail("expected outgoing message did not arrive")


@pytest.mark.asyncio
async def test_tick_registers_replacement_id_only_after_context_delivery():
    gateway = GatewayStub(snapshot())
    session = NeuroSession(
        gateway,
        "unused",
        extras=frozenset({"provoke"}),
        force_interval=0,
        randy=True,
    )
    session.connected = True
    socket = SocketStub()
    ticker = asyncio.create_task(session.tick(socket))
    try:
        await wait_for(lambda: "old" in target_enums(socket.messages))
        old_context_index = next(
            i
            for i, message in enumerate(socket.messages)
            if message["command"] == "context" and "[old]:" in message["data"]["message"]
        )
        old_register_index = next(
            i
            for i, message in enumerate(socket.messages)
            if message["command"] == "actions/register" and "old" in target_enums_in_action(message)
        )
        assert old_context_index < old_register_index

        gateway.fresh = snapshot(identifier="new", seq=2)
        await asyncio.sleep(0.15)
        assert "new" not in target_enums(socket.messages)
        assert "pod_engage" not in action_names(
            next(
                message
                for message in reversed(socket.messages)
                if message["command"] == "actions/register"
            )
        )

        session.context.last_sent = time.monotonic() - 7
        await wait_for(
            lambda: any(
                message["command"] == "context" and "[new]:" in message["data"]["message"]
                for message in socket.messages
            )
        )
        await wait_for(lambda: "new" in target_enums(socket.messages))
        new_context_index = next(
            i
            for i, message in enumerate(socket.messages)
            if message["command"] == "context" and "[new]:" in message["data"]["message"]
        )
        new_register_index = next(
            i
            for i, message in enumerate(socket.messages)
            if message["command"] == "actions/register" and "new" in target_enums_in_action(message)
        )
        assert new_context_index < new_register_index
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)


@pytest.mark.asyncio
async def test_failed_context_send_does_not_commit_rows_for_randy_enum():
    current = snapshot(identifier="not-delivered")
    gateway = GatewayStub(current)
    session = NeuroSession(
        gateway,
        "unused",
        extras=frozenset({"provoke"}),
        force_interval=0,
        randy=True,
    )
    session.connected = True
    socket = SocketStub(fail_context=True)

    with pytest.raises(ConnectionError, match="simulated context send failure"):
        await session.tick(socket)

    assert session.context.disclosed_rows(current) == ()
    assert all(
        "not-delivered" not in target_enums_in_action(m)
        for m in socket.messages
        if m["command"] == "actions/register"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_dialogue", [True, False])
async def test_dialogue_retries_only_if_its_send_failed(failed_dialogue):
    line = Dialogue(id="speech", speaker="9S", text="A line observed in this scene.")
    current = snapshot().model_copy(update={"dialogue": [line]})
    session = NeuroSession(GatewayStub(current), "unused", force_interval=0)
    session.connected = True
    failing = SocketStub(fail_context=failed_dialogue, fail_combat=not failed_dialogue)
    with pytest.raises(ConnectionError, match="simulated context send failure"):
        await session.tick(failing)
    assert bool(session.context.pending) is failed_dialogue

    session.context.reset_connection()
    socket = SocketStub()
    ticker = asyncio.create_task(session.tick(socket))
    try:
        await wait_for(
            lambda: any(
                m["command"] == "context" and "Pod order:" in m["data"]["message"]
                for m in socket.messages
            )
        )
        assert not session.context.pending
        delivered = [
            m for m in socket.messages
            if m["command"] == "context" and line.text in m["data"]["message"]
        ]
        assert len(delivered) == int(failed_dialogue)
        session.context.last_dialogue = -100
        await asyncio.sleep(.15)
        assert len([
            m for m in socket.messages
            if m["command"] == "context" and line.text in m["data"]["message"]
        ]) == len(delivered)
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
