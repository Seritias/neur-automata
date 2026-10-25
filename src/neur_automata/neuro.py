import asyncio
import contextlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from .context import ContextMessage, Narrator, intro
from .controller import Controller, Outcome
from .force_scheduler import ForceScheduler
from .gateway import Gateway
from .models import STRATEGIES, Capabilities, Snapshot
from .overlay import EventLog, decision_headline, headline
from .recording import SessionRecorder
from .world import (
    Destroyed,
    ProgramResult,
    WorldTracker,
    display_name,
    scope_of,
    shootable,
)

GAME = "NieR:Automata"
LOG = logging.getLogger(__name__)
_MISSING = object()
# Actions without parameters; some backends send absent, null or "null" data.
PARAMETERLESS = frozenset({"pod_program", "pod_scan"})
# Actions that answer a decision request; a scan or the light does not.
DECISIONS = frozenset({"pod_order", "pod_focus", "pod_program", "pod_engage"})
# Shown to viewers until the server's startup acknowledgement names the character.
CHARACTER = "Neuro"


def character_name(data: object) -> str | None:
    """The viewer-facing name from a startup acknowledgement, or None if it has none.

    "Neuro-sama" is shortened to "Neuro", which is how chat and headlines say it.
    """
    session = data.get("session") if isinstance(data, dict) else None
    name = session.get("displayName") if isinstance(session, dict) else None
    if not isinstance(name, str):
        return None
    return " ".join(name.split())[:32].removesuffix("-sama") or None


def actions(
    caps: Capabilities,
    extras: frozenset[str],
    *,
    randy: bool = False,
    focus_ids: Sequence[str] = (),
    engage_ids: Sequence[str] = (),
) -> list[dict]:
    """The stable action set for what this adapter has shown it can do.

    Randy fills free-form parameters with random strings, so for Randy only the
    target parameters are narrowed to IDs that Neuro has actually been shown.
    """
    result = []
    if caps.fire:
        result.append(
            {
                "name": "pod_order",
                "description": "Set the Pod's standing order. It lasts until you change it: "
                "hold, assist, nearest, protect or weakest.",
                "schema": {
                    "type": "object",
                    "properties": {"order": {"type": "string", "enum": list(STRATEGIES)}},
                    "required": ["order"],
                    "additionalProperties": False,
                },
            }
        )
    if caps.fire and caps.independent_target:
        result.append(
            {
                "name": "pod_focus",
                "description": "Shoot one specific hostile until it is gone, then return to "
                "the standing order. Use the ID shown in brackets, such as small-stubby-2.",
                "schema": {
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
                    "additionalProperties": False,
                },
            }
        )
    if caps.program:
        result.append(
            {
                "name": "pod_program",
                "description": "Use the Pod's equipped program. The Laser fires at your "
                "current target and can hit others in its path; other programs aim themselves. "
                "It costs nothing and is ready again after a short recharge, so use it often "
                "in fights.",
            }
        )
    if caps.fire:
        result.append(
            {
                "name": "pod_scan",
                "description": "Scan the surroundings: the android's health, the objective, "
                "nearby hostiles and calm creatures with their IDs, and your Pod's state.",
            }
        )
    if caps.fire and caps.independent_target and "provoke" in extras:
        result.append(
            {
                "name": "pod_engage",
                "description": "Deliberately shoot a peaceful machine or calm animal, using "
                "its ID in brackets. This may start a fight.",
                "schema": {
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
                    "additionalProperties": False,
                },
            }
        )
    if caps.light and "light" in extras:
        result.append(
            {
                "name": "pod_light",
                "description": "Switch the Pod's light on or off.",
                "schema": {
                    "type": "object",
                    "properties": {"on": {"type": "boolean"}},
                    "required": ["on"],
                    "additionalProperties": False,
                },
            }
        )
    if not randy:
        return result
    narrowed = []
    for action in result:
        ids = {"pod_focus": focus_ids, "pod_engage": engage_ids}.get(action["name"])
        if ids is not None:
            if not ids:
                continue
            action["schema"]["properties"]["target"]["enum"] = sorted(ids)
        narrowed.append(action)
    return narrowed


def expected_data(action: dict) -> str:
    """How an action's data should look, read from its registered schema."""
    properties = action.get("schema", {}).get("properties", {})
    if not properties:
        return f"{action['name']} takes no parameters"
    fields = []
    for key, spec in properties.items():
        if "enum" in spec:
            value = " | ".join(json.dumps(option) for option in spec["enum"])
        elif spec.get("type") == "boolean":
            value = "true | false"
        else:
            value = f'"<{key}>"'
        fields.append(f'"{key}": {value}')
    return f"{action['name']} needs {{{', '.join(fields)}}}"


def parse_action_arguments(name: object, action: Mapping[str, object]) -> dict:
    """Decode one action's arguments with the sole schema-less action exception."""
    if not isinstance(name, str):
        raise ValueError("Action name must be text.")
    raw = action.get("data", _MISSING)
    if name in PARAMETERLESS and raw in (_MISSING, None):
        return {}
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("Action data must be a JSON object encoded as text.")
    parsed = json.loads(raw)
    if name in PARAMETERLESS and parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise ValueError("Action data must be an object.")
    return parsed


QUERIES = {
    "start": "The game is running. Choose the Pod's standing order now: it lasts until you "
    "change it, so the Pod is ready when the first fight starts.",
    "first": "Combat started and the Pod has no orders yet. Choose a standing order, "
    "or focus a specific hostile.",
    "notable": "A big fight is starting. Keep or change the Pod's orders.",
    "periodic": "Choose a Pod order. It continues while the human plays.",
}
# Programs that protect or heal the android rather than attack.
SUPPORT_PROGRAMS = frozenset({"Repair", "P Shield", "M Shield"})
# Without fresh game state for this long, the game is treated as closed.
ADAPTER_GONE_SECONDS = 10.0
STABLE_CONNECTION_SECONDS = 30.0


class NeuroSession:
    def __init__(
        self,
        gateway: Gateway,
        url: str,
        *,
        extras: frozenset[str] = frozenset(),
        force_interval: float | None = None,
        randy: bool = False,
        recorder: SessionRecorder | None = None,
        human: str = "the human",
        loud: bool = True,
    ):
        self.gateway = gateway
        self.url = url
        self.extras = extras
        self.human = human
        self.tracker = WorldTracker()
        self.controller = Controller(extras, human=human, label=self.tracker.aliases.label)
        self.narrator = Narrator(self.tracker, human=human, extras=extras, loud=loud)
        self.force_interval = force_interval
        self.randy = randy
        self.recorder = recorder
        self._send_id = 0
        self.connected = False
        self.registered: list[dict] = []
        self.capabilities = Capabilities()
        self.last_seen = float("-inf")
        self.last_snapshot: tuple[str, int] | None = None
        self.force_scheduler = ForceScheduler()
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.event_log = EventLog()
        self.character = CHARACTER
        self.adapter_warned: str | None = None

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
        if command == "context" and data:
            LOG.info("Context sent: %s", data["message"].replace("\n", " | "))
        elif command == "actions/register" and data:
            LOG.info("Actions registered: %s", ", ".join(a["name"] for a in data["actions"]))
        elif command == "actions/force" and data:
            LOG.info("Requested Neuro action: %s", ", ".join(data["action_names"]))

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
                if self.recorder:
                    self.recorder.write("backend_message", message)
                if command == "actions/reregister_all":
                    # The backend lost its action view, not the game's control state.
                    self.registered = []
                elif command == "startup" and (name := character_name(message.get("data"))):
                    self.character = name
                    LOG.info("Neuro endpoint connected to %s", name)
                continue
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
            outcome = Outcome(False, "The game is not running right now.")
            if snapshot is not None:
                try:
                    args = parse_action_arguments(name, data)
                    target = args.get("target")
                    if name in ("pod_focus", "pod_engage") and isinstance(target, str):
                        present = [e.id for e in snapshot.enemies if shootable(e)]
                        args["target"] = self.tracker.aliases.resolve(target, present) or target
                    if name == "pod_scan":
                        outcome = self.scan(snapshot, args)
                    else:
                        outcome = self.controller.execute(name, args, snapshot)
                except (ValueError, TypeError, RecursionError):
                    action = next((a for a in self.registered if a["name"] == name), None)
                    hint = expected_data(action) if action else "Send an object matching the schema"
                    outcome = Outcome(False, f"Invalid action data. {hint}.")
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
                if name in DECISIONS:
                    self.force_scheduler.succeeded(time.monotonic())
                self.event_log.add(
                    decision_headline(name, args or {}, self.tracker.aliases, self.character)
                )

    def observe(self, snapshot: Snapshot, now: float) -> None:
        """Run game-following logic once per new snapshot."""
        key = (snapshot.session, snapshot.seq)
        if key == self.last_snapshot:
            return
        self.last_snapshot = key
        if snapshot.mode in ("world", "flight"):
            cap = snapshot.capabilities
            seen = self.capabilities
            # Registration follows what the adapter has shown it can do, not every pause.
            self.capabilities = Capabilities(
                fire=seen.fire or cap.fire,
                independent_target=seen.independent_target or cap.independent_target,
                program=seen.program or cap.program,
                light=seen.light or cap.light,
            )
        events = self.tracker.update(snapshot, now, self.controller.neuro_targets(now))
        destroyed = [event for event in events if isinstance(event, Destroyed)]
        events += self.controller.observe(snapshot, now, destroyed)
        note = self.controller.program_observed(snapshot)
        if note is not None:
            events.append(ProgramResult(note))
        self.narrator.add(events, snapshot, now)
        for event in events:
            self.event_log.add(headline(event, snapshot, self.human, self.character))
        self.force_scheduler.observe(
            events,
            now,
            has_order=self.controller.ordered,
            support_ready=snapshot.capabilities.program
            and snapshot.program_ready
            and snapshot.program_name in SUPPORT_PROGRAMS,
        )
        if self.recorder and events:
            self.recorder.write(
                "game_events",
                {"session": snapshot.session, "seq": snapshot.seq,
                 "events": [type(event).__name__ for event in events]},
                session=snapshot.session,
                seq=snapshot.seq,
            )

    def scan(self, snapshot: Snapshot, args: dict) -> Outcome:
        if args:
            return Outcome(False, "pod_scan takes no parameters.")
        text, shown = self.narrator.status(snapshot, self.controller, full=True)
        # IDs in a scan result are as visible to Neuro as those in context.
        self.narrator.context_sent(
            ContextMessage("", scope=scope_of(snapshot), disclosed=tuple(shown))
        )
        return Outcome(True, text)

    def check_adapter(self, event: dict) -> None:
        """Tell the operator (not Neuro) once when the adapter could not hook the game."""
        if event.get("kind") != "native_state" or self.adapter_warned == event.get("session"):
            return
        data = event.get("data") or {}
        hooks, settings = data.get("hooks") or {}, data.get("settings") or {}
        if settings.get("pod_control") and not hooks.get("input"):
            self.adapter_warned = event.get("session")
            LOG.warning(
                "The game adapter could not hook this game build, so Pod control is "
                "unavailable. Check neur-automata-native.log in the game folder and "
                "`neur-automata doctor`."
            )

    def desired_actions(self, snapshot: Snapshot | None) -> list[dict]:
        focus_ids: list[str] = []
        engage_ids: list[str] = []
        if self.randy and snapshot is not None:
            disclosed = self.narrator.disclosed_ids(snapshot)
            for enemy in snapshot.enemies:
                if enemy.id not in disclosed or not shootable(enemy):
                    continue
                alias = self.tracker.aliases.alias(enemy)
                engage_ids.append(alias)
                if enemy.hostile is not False:
                    focus_ids.append(alias)
        return actions(
            self.capabilities,
            self.extras,
            randy=self.randy,
            focus_ids=focus_ids,
            engage_ids=engage_ids,
        )

    async def sync_actions(self, ws, desired: list[dict]):
        if desired == self.registered:
            return
        current = {action["name"]: action for action in self.registered}
        wanted = {action["name"]: action for action in desired}
        stale = [name for name, action in current.items() if wanted.get(name) != action]
        fresh = [action for name, action in wanted.items() if current.get(name) != action]
        if stale:
            await self.send(ws, "actions/unregister", {"action_names": stale})
        self.registered = desired
        if fresh:
            await self.send(ws, "actions/register", {"actions": fresh})

    async def tick(self, ws):
        while True:
            now = time.monotonic()
            snapshot = self.gateway.fresh
            if snapshot is not None:
                self.last_seen = now
                self.observe(snapshot, now)
                control = self.controller.control(snapshot, self.connected, now)
                try:
                    await self.gateway.send(control)
                except OSError:
                    pass
            elif now - self.last_seen >= ADAPTER_GONE_SECONDS and self.registered:
                # The game closed: Neuro should not keep actions she cannot use.
                await self.send(
                    ws, "actions/unregister", {"action_names": [a["name"] for a in self.registered]}
                )
                self.registered = []
                self.capabilities = Capabilities()
                # No decision can answer a pending force now.
                self.force_scheduler.reset_connection()
                await self.send(
                    ws, "context", {"message": "The game has closed.", "silent": True}
                )
            if snapshot is not None or now - self.last_seen < ADAPTER_GONE_SECONDS:
                await self.sync_actions(ws, self.desired_actions(snapshot))
            if snapshot is not None:
                for message in self.narrator.messages(snapshot, self.controller, now):
                    await self.send(ws, "context", {"message": message.text,
                                                    "silent": message.silent})
                    if self.recorder:
                        self.recorder.write(
                            "context_delivery",
                            {
                                "session": snapshot.session,
                                "seq": snapshot.seq,
                                "kind": message.kind,
                                "dialogue_keys": [list(key) for key in message.dialogue_keys],
                                "creature_ids": list(message.disclosed),
                            },
                            session=snapshot.session,
                            seq=snapshot.seq,
                        )
                    self.narrator.context_sent(message)
                reason = self.force_scheduler.due(
                    now, self.force_interval, in_combat=self.tracker.in_combat
                )
                if reason and self.registered and snapshot.mode in ("world", "flight"):
                    await self.force(ws, snapshot, now, reason)
            while self.gateway.events:
                event = self.gateway.events.popleft()
                self.check_adapter(event)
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

    async def force(self, ws, snapshot: Snapshot, now: float, reason: str):
        if reason in ("start", "first") and self.controller.ordered:
            self.force_scheduler.trigger = None
            return
        names = [a["name"] for a in self.registered]
        if self.randy and reason == "periodic":
            # Randy picks randomly; keep its stress test to Pod orders and targets.
            names = [n for n in names if n in ("pod_order", "pod_focus", "pod_engage")]
        elif self.randy:
            names = [n for n in names if n == "pod_order"]
        elif reason == "rescue":
            names = [n for n in names if n in ("pod_program", "pod_order")]
        else:
            names = [n for n in names if n in ("pod_order", "pod_focus", "pod_program")]
        if snapshot.mode == "flight" or not self.controller.focus_targets(snapshot):
            # The flight unit fires where the human steers it, so it takes no focus.
            names = [n for n in names if n != "pod_focus"]
        if not snapshot.program_ready or (
            snapshot.program_aimed
            and (
                not snapshot.capabilities.independent_target
                or self.controller.choose_target(snapshot) is None
            )
        ):
            # An aimed program (the Laser) needs a Pod that aims independently, and a target.
            names = [n for n in names if n != "pod_program"]
        if reason == "rescue" and (
            "pod_program" not in names
            or snapshot.human_override
            or snapshot.program_name not in SUPPORT_PROGRAMS
        ):
            # The support program was used, swapped or is out of Neuro's hands.
            self.force_scheduler.trigger = None
            return
        if not names:
            return
        query = QUERIES.get(reason, QUERIES["periodic"])
        if reason == "rescue":
            query = (
                f"{snapshot.player or 'The android'} is in danger "
                f"({snapshot.player_hp}/{snapshot.player_max_hp} HP) and the Pod's "
                f"{snapshot.program_name} is ready. Use it now with pod_program, "
                "or keep your current order."
            )
        elif "pod_program" in names:
            owner = "flight unit's" if snapshot.mode == "flight" else "Pod's"
            query += f" The {owner} {snapshot.program_name or 'program'} is ready to use too."
        state, shown = self.narrator.status(snapshot, self.controller, full=True)
        self.force_scheduler.sending(now, reason)
        await self.send(
            ws,
            "actions/force",
            {
                "state": state,
                "query": query,
                "ephemeral_context": True,
                "priority": "medium" if reason == "rescue" else "low",
                "action_names": names,
            },
        )
        self.narrator.context_sent(
            ContextMessage("", scope=scope_of(snapshot), disclosed=tuple(shown))
        )

    def overlay_state(self) -> dict:
        """What the stream overlay shows."""
        snapshot = self.gateway.fresh
        controller = self.controller
        target = None
        note = ""
        if snapshot is None:
            order = "game not running"
        elif not controller.ordered:
            order = "awaiting orders"
        else:
            order = controller.strategy
            if controller.focus_enemy is not None:
                order += " \u00b7 focus"
            caps = snapshot.capabilities
            if caps.fire and not caps.independent_target:
                order += f" \u00b7 {self.human}'s aim"  # e.g. Pod B's beam
            row = next((e for e in snapshot.enemies if e.id == controller.current_target), None)
            if row is not None:
                target = {
                    "name": display_name(row.name),
                    "id": self.tracker.aliases.alias(row),
                    "hp": row.hp,
                    "max_hp": row.max_hp,
                }
        if snapshot is not None:
            if not self.connected:
                note = f"{self.character} is offline"
            elif snapshot.human_override:
                note = f"{self.human} has the Pod"
            elif snapshot.mode != "world":
                note = snapshot.mode
            elif snapshot.capabilities.program:
                state = "ready" if snapshot.program_ready else "cooling down"
                note = f"{snapshot.program_name or 'Program'} {state}"
        return {
            "name": self.character,
            "online": self.connected and snapshot is not None,
            "order": order,
            "target": target,
            "note": note,
            "events": list(self.event_log.lines),
        }

    async def release(self):
        """Hand the Pod back to the human while Neuro is away; her order is kept."""
        self.connected = False
        snapshot = self.gateway.fresh
        if snapshot:
            with contextlib.suppress(OSError):
                control = self.controller.control(snapshot, False)
                await self.gateway.send(control)

    async def run(self):
        delay = 0.5
        try:
            while True:
                connected_at = None
                failed = False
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
                        # A reconnect may reach the other twin; wait for its acknowledgement.
                        self.character = CHARACTER
                        self.registered = []
                        self.force_scheduler.reset_connection()
                        self.narrator.reset_connection()
                        self.cache.clear()
                        await self.send(ws, "startup")
                        # A restarted backend has a fresh model that never heard the intro.
                        message = intro(self.human, self.extras)
                        if self.controller.ordered:
                            message += (
                                "\nThe Pod reconnected. Your standing order is still: "
                                f"{self.controller.describe()}."
                            )
                        await self.send(ws, "context", {"message": message, "silent": True})
                        LOG.info("Connected to Neuro endpoint %s", self.url)
                        connected_at = time.monotonic()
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
                except Exception as error:
                    # A bug must not end the stream: log it, release the Pod, reconnect.
                    LOG.exception("Bridge error; reconnecting")
                    failed = True
                    if self.recorder:
                        self.recorder.write(
                            "ws_connection", {"state": "error", "reason": repr(error)[:250]}
                        )
                finally:
                    await self.release()
                # Python 3.11's wait_for and websocket close paths can swallow a
                # cancellation; never let that turn shutdown into a reconnect loop.
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise asyncio.CancelledError
                # Back off until a connection holds, so a bug that fails at once
                # cannot flood Neuro with reconnects.
                if connected_at is not None and (
                    time.monotonic() - connected_at >= STABLE_CONNECTION_SECONDS
                ):
                    delay = 0.5
                if not failed:
                    delay = min(delay, 5)  # an earlier bug's long backoff ends here
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60 if failed else 5)
        finally:
            await self.release()
