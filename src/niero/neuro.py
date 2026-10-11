import asyncio
import contextlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .context import INTRO, ContextFeed, combat
from .controller import Controller, Outcome
from .encounter import target_ids_in_rows
from .force_scheduler import ForceScheduler
from .gateway import Gateway
from .models import Enemy, Snapshot
from .recording import SessionRecorder

GAME = "NieR:Automata"
LOG = logging.getLogger(__name__)
_MISSING = object()


def actions(
    snapshot: Snapshot,
    extras: frozenset[str],
    *,
    randy: bool = False,
    disclosed_rows: Sequence[Enemy] = (),
) -> list[dict]:
    cap = snapshot.capabilities
    result = []
    if cap.fire:
        orders = ["hold", "human"]
        if cap.independent_target:
            orders += ["nearest", "protect", "weakest"]
        result.append(
            {
                "name": "pod_order",
                "description": "Give a standing order. hold stops fire; human follows human aim; "
                "automatic orders target only aggro=yes: nearest attacks nearby; "
                "protect prioritizes creatures engaged with the human; "
                "weakest attacks the lowest-HP target.",
                "schema": {
                    "type": "object",
                    "properties": {"order": {"type": "string", "enum": orders}},
                    "required": ["order"],
                },
            }
        )
        if cap.independent_target:
            result.append(
                {
                    "name": "pod_focus",
                    "description": "Fire at a currently aggressive creature using its ID from "
                    "combat context. "
                    "This does not change the human's melee target. Stops when the target is gone.",
                    "schema": {
                        "type": "object",
                        "properties": {"target": {"type": "string"}},
                        "required": ["target"],
                    },
                }
            )
    if cap.program and cap.independent_target:
        result.append(
            {
                "name": "pod_program",
                "description": "Use the equipped Pod program once on your current target if ready. "
                "A Laser can hit others in its path. An activated attack cannot be undone.",
            }
        )
    if cap.fire and cap.independent_target and "provoke" in extras:
        result.append(
            {
                "name": "pod_engage",
                "description": "Deliberately attack a passive or unclassified creature. "
                "This may start a fight. Use its ID from combat context.",
                "schema": {
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
                },
            }
        )
    if cap.light and "light" in extras:
        result.append(
            {
                "name": "pod_light",
                "description": "Switch the optional Pod flashlight on or off.",
                "schema": {
                    "type": "object",
                    "properties": {"on": {"type": "boolean"}},
                    "required": ["on"],
                },
            }
        )
    if randy:
        disclosed = list(disclosed_rows)
        available = []
        for action in result:
            if action["name"] in ("pod_focus", "pod_engage"):
                ids = target_ids_in_rows(
                    snapshot,
                    disclosed,
                    provoke=action["name"] == "pod_engage",
                )
                if not ids:
                    continue
                action["schema"]["properties"]["target"]["enum"] = ids
            available.append(action)
        return available
    return result


def parse_action_arguments(name: object, action: Mapping[str, object]) -> dict:
    """Decode one action's arguments with the sole schema-less action exception."""
    if not isinstance(name, str):
        raise ValueError("Action name must be text.")
    raw = action.get("data", _MISSING)
    if name == "pod_program" and raw in (_MISSING, None):
        return {}
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("Action data must be a JSON object encoded as text.")
    parsed = json.loads(raw)
    if name == "pod_program" and parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise ValueError("Action data must be an object.")
    return parsed


class Trace:
    def __init__(self, path: Path | None):
        self.file = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.file = path.open("w", encoding="utf-8")

    def write(self, kind: str, data):
        if self.file:
            self.file.write(json.dumps({"t": time.monotonic(), "kind": kind, "data": data}) + "\n")
            self.file.flush()

    def close(self):
        if self.file:
            self.file.close()


@dataclass(frozen=True)
class ProgramNotice:
    session: str
    message: str


class NeuroSession:
    def __init__(
        self,
        gateway: Gateway,
        url: str,
        *,
        extras: frozenset[str] = frozenset(),
        force_interval: float | None = None,
        randy: bool = False,
        trace: Path | None = None,
        recorder: SessionRecorder | None = None,
    ):
        self.gateway = gateway
        self.url = url
        self.controller = Controller(extras)
        self.context = ContextFeed()
        self.force_interval = force_interval
        self.randy = randy
        self.trace = Trace(trace)
        self.recorder = recorder
        self._send_id = 0
        self.connected = False
        self.registered: list[dict] = []
        self.force_scheduler = ForceScheduler()
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.pending_program_notice: ProgramNotice | None = None

    async def send(self, ws, command: str, data: dict | None = None):
        message = {"command": command, "game": GAME}
        if data is not None:
            message["data"] = data
        self._send_id += 1
        send_id = self._send_id
        if self.recorder:
            self.recorder.write("ws_attempt", message, send_id=send_id)
        try:
            await ws.send(json.dumps(message, ensure_ascii=False))
        except Exception as error:
            if self.recorder:
                self.recorder.write(
                    "ws_failed",
                    {"reason": type(error).__name__, "error": str(error)[:250], "command": command},
                    send_id=send_id,
                )
            raise
        if self.recorder:
            self.recorder.write("out", message, send_id=send_id)
        self.trace.write("out", message)
        if command == "context" and data:
            LOG.info("Context sent: %s", data["message"].replace("\n", " | "))
        elif command == "actions/register" and data:
            LOG.info("Actions registered: %s", ", ".join(a["name"] for a in data["actions"]))
        elif command == "actions/force" and data:
            LOG.info("Requested Randy/Neuro action: %s", ", ".join(data["action_names"]))

    async def receive(self, ws):
        async for raw in ws:
            if not isinstance(raw, str):
                if self.recorder:
                    self.recorder.write(
                        "action_rejected",
                        {
                            "reason": "non_text_frame",
                            "frame_type": type(raw).__name__,
                            "raw_length": len(raw) if hasattr(raw, "__len__") else None,
                        },
                    )
                continue
            try:
                message = json.loads(raw)
            except (ValueError, TypeError):
                if self.recorder:
                    self.recorder.write(
                        "action_rejected",
                        {"reason": "invalid_json", "raw": raw[:4096], "raw_length": len(raw)},
                    )
                continue
            if not isinstance(message, dict):
                if self.recorder:
                    self.recorder.write(
                        "action_rejected",
                        {"reason": "invalid_envelope", "raw": raw[:4096], "raw_length": len(raw)},
                    )
                continue
            command = message.get("command")
            if command != "action":
                self.trace.write("backend_message", message)
                if self.recorder:
                    self.recorder.write("backend_message", message)
                if command == "actions/reregister_all":
                    # The backend lost its action view, not the game's control state.
                    self.registered = []
                continue
            self.trace.write("in", message)
            if self.recorder:
                self.recorder.write("in", message)
            data = message.get("data")
            if not isinstance(data, dict):
                if self.recorder:
                    self.recorder.write(
                        "action_rejected", {"reason": "invalid_data", "data": str(data)[:4096]}
                    )
                continue
            action_id = data.get("id")
            if not isinstance(action_id, str) or len(action_id) > 256:
                if self.recorder:
                    self.recorder.write(
                        "action_rejected", {"reason": "invalid_id", "id": str(action_id)[:256]}
                    )
                continue
            if action_id in self.cache:
                if self.recorder:
                    self.recorder.write(
                        "action_replay",
                        {"id": action_id, "result": self.cache[action_id]},
                        action_id=action_id,
                    )
                await self.send(ws, "action/result", self.cache[action_id])
                continue
            name = data.get("name")
            snapshot = self.gateway.fresh
            revision_before = self.controller.revision
            args = None
            outcome = Outcome(False, "Game state is unavailable; wait for reconnection.")
            if snapshot is not None:
                try:
                    args = parse_action_arguments(name, data)
                    focus_expired = self.controller.observe(snapshot)
                    self.force_scheduler.observe(
                        snapshot, time.monotonic(), focus_expired=focus_expired
                    )
                    outcome = self.controller.execute(name, args, snapshot)
                except (ValueError, TypeError):
                    outcome = Outcome(
                        False, "Invalid action data. Send an object matching the schema."
                    )
            result = {"id": action_id, "success": outcome.success, "message": outcome.message}
            if self.recorder:
                self.recorder.write(
                    "action_execute",
                    {
                        "id": action_id,
                        "name": name,
                        "args": args,
                        "session": snapshot.session if snapshot else None,
                        "seq": snapshot.seq if snapshot else None,
                        "revision_before": revision_before,
                        "revision_after": self.controller.revision,
                        "success": outcome.success,
                        "message": outcome.message,
                    },
                    action_id=action_id,
                    session=snapshot.session if snapshot else None,
                    seq=snapshot.seq if snapshot else None,
                )
            LOG.info(
                "Action %s: %s (%s)",
                name,
                outcome.message,
                "accepted" if outcome.success else "rejected",
            )
            self.cache[action_id] = result
            if len(self.cache) > 512:
                self.cache.popitem(last=False)
            await self.send(ws, "action/result", result)
            if outcome.success:
                self.force_scheduler.succeeded(time.monotonic())

    async def tick(self, ws):
        generation = self.gateway.connection_generation
        while True:
            now = time.monotonic()
            snapshot = self.gateway.fresh
            if self.gateway.connection_generation != generation:
                self.controller.release()
                self.force_scheduler.observe(None, now)
                generation = self.gateway.connection_generation
            usable = (
                snapshot is not None and snapshot.mode == "world" and not snapshot.human_override
            )
            if usable:
                focus_expired = self.controller.observe(snapshot)
                self.force_scheduler.observe(snapshot, now, focus_expired=focus_expired)
            else:
                self.controller.release()
                self.force_scheduler.observe(None, now)
            desired = (
                actions(
                    snapshot,
                    self.controller.extras,
                    randy=self.randy,
                    disclosed_rows=(self.context.disclosed_rows(snapshot) if self.randy else ()),
                )
                if usable
                else []
            )
            if desired != self.registered:
                if self.registered:
                    await self.send(
                        ws,
                        "actions/unregister",
                        {
                            "action_names": [a["name"] for a in self.registered],
                        },
                    )
                self.registered = desired
                if desired:
                    await self.send(ws, "actions/register", {"actions": desired})
            if snapshot:
                if (
                    self.pending_program_notice is not None
                    and self.pending_program_notice.session != snapshot.session
                ):
                    self.pending_program_notice = None
                if self.pending_program_notice is None:
                    program_result = self.controller.program_observed(snapshot)
                    if program_result is not None:
                        self.pending_program_notice = ProgramNotice(
                            snapshot.session, program_result
                        )
                control = self.controller.control(snapshot, self.connected)
                try:
                    await self.gateway.send(control)
                except (ConnectionError, TimeoutError):
                    self.controller.release()
                if self.recorder is None:
                    self.trace.write("control", control.model_dump())
                    self.trace.write("snapshot", snapshot.model_dump())
                if self.pending_program_notice is not None:
                    await self.send(
                        ws,
                        "context",
                        {"message": self.pending_program_notice.message, "silent": True},
                    )
                    self.pending_program_notice = None
                for message in self.context.messages(snapshot, self.controller, now):
                    await self.send(ws, "context", {"message": message.text, "silent": True})
                    if self.recorder:
                        self.recorder.write(
                            "context_delivery",
                            {
                                "session": snapshot.session,
                                "seq": snapshot.seq,
                                "dialogue_keys": [list(key) for key in message.dialogue_keys],
                                "creature_ids": [enemy.id for enemy in message.combat_rows or ()],
                            },
                            session=snapshot.session,
                            seq=snapshot.seq,
                        )
                    self.context.context_sent(message)
                if desired and self.force_scheduler.due(now, self.force_interval):
                    names = [a["name"] for a in desired]
                    if self.randy:
                        if self.force_interval is None:
                            names = [n for n in names if n == "pod_order"]
                        else:
                            names = [n for n in names if n != "pod_program"]
                    if names:
                        self.force_scheduler.sending(now)
                        await self.send(
                            ws,
                            "actions/force",
                            {
                                "state": combat(snapshot, self.controller),
                                "query": "Choose a Pod order. It continues while the human plays.",
                                "ephemeral_context": True,
                                "priority": "low",
                                "action_names": names,
                            },
                        )
            else:
                self.controller.release()
            while self.gateway.events:
                event = self.gateway.events.popleft()
                if self.recorder is None:
                    self.trace.write("adapter_event", event)
                if event.get("level") == "error":
                    await self.send(
                        ws,
                        "context",
                        {
                            "message": "Pod adapter: " + str(event.get("message", ""))[:250],
                            "silent": True,
                        },
                    )
            await asyncio.sleep(0.1)

    async def release(self):
        self.connected = False
        self.controller.release()
        snapshot = self.gateway.fresh
        if snapshot:
            with contextlib.suppress(ConnectionError, TimeoutError):
                control = self.controller.control(snapshot, False)
                await self.gateway.send(control)
                if self.recorder is None:
                    self.trace.write("control", control.model_dump())

    async def run(self):
        delay = 0.5
        introduced = False
        try:
            while True:
                try:
                    async with connect(
                        self.url,
                        max_size=65536,
                        max_queue=16,
                        open_timeout=5,
                        ping_interval=10,
                        ping_timeout=10,
                        close_timeout=1,
                        proxy=None,
                    ) as ws:
                        if self.recorder:
                            self.recorder.write("ws_connection", {"state": "connected"})
                        self.connected = True
                        self.registered = []
                        self.force_scheduler.reset_connection()
                        self.context.reset_connection()
                        self.cache.clear()
                        await self.send(ws, "startup")
                        if not introduced:
                            await self.send(ws, "context", {"message": INTRO, "silent": True})
                            introduced = True
                        await self.send(
                            ws,
                            "context",
                            {
                                "message": "Pod connected. Waiting for game state and new orders.",
                                "silent": True,
                            },
                        )
                        LOG.info("Connected to Neuro endpoint %s", self.url)
                        delay = 0.5
                        tasks = [
                            asyncio.create_task(self.receive(ws)),
                            asyncio.create_task(self.tick(ws)),
                        ]
                        try:
                            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                            for task in done:
                                task.result()
                        finally:
                            for task in tasks:
                                task.cancel()
                            await asyncio.gather(*tasks, return_exceptions=True)
                except (OSError, ConnectionClosed, TimeoutError) as error:
                    LOG.info("Neuro disconnected: %s", error)
                    if self.recorder:
                        self.recorder.write(
                            "ws_connection", {"state": "disconnected", "reason": str(error)[:250]}
                        )
                finally:
                    await self.release()
                await asyncio.sleep(delay)
                delay = min(delay * 2, 5)
        finally:
            await self.release()
            self.trace.close()
