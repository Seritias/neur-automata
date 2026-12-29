import asyncio
import contextlib
import json
import logging
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from .choices import NAME as CHOOSE
from .choices import ChoiceDesk
from .context import WHERE_IT_FIRES, ContextMessage, Narrator, Pause, intro
from .controller import DEFAULT_HUMAN, Controller, Outcome
from .force_scheduler import Force, ForceScheduler
from .gateway import Gateway
from .hacks import NAMES as HACK_ORDERS
from .hacks import HackDesk
from .healing import heal_action
from .models import RULES, Capabilities, Snapshot
from .neuro_text import joined, phrase, phrases
from .program_kit import kit_programs
from .recording import SessionRecorder
from .scanner import ScanReport
from .self_destruct import SelfDestruct
from .shown import host_of, only_hosts
from .speech import Line, Speech
from .waiting import Lock
from .world import (
    AWAY_SECONDS,
    FIGHT_MODES,
    PLAY_MODES,
    Destroyed,
    FirstProgram,
    HealEnded,
    Loadout,
    PeacefulDestroyed,
    ProgramFailed,
    WorldTracker,
    loadout,
    scope_of,
)

GAME = "NieR:Automata"
LOG = logging.getLogger(__name__)
_MISSING = object()
# Actions that can go without parameters; some backends send absent, null or "null" data.
PARAMETERLESS = frozenset({
    "pod_program", "pod_heal", "pod_status", "pod_stand_by", "pod_taunt", "self_destruct",
    "berserk",
})
# Actions without parameters. Anything sent along is ignored, because what she asked for is
# clear without it.
NO_PARAMETERS = PARAMETERLESS - {"pod_program", "pod_heal"}
# What can still work while the game keeps the Pod locked. A stance applies afterwards, and an
# item and the self-destruct have their own conditions.
WITHOUT_POD = frozenset({"pod_status", "partner_stance", "pod_stand_by", "pod_heal",
                         "self_destruct"})


def program_action(carried: Loadout, human: str) -> dict:
    """pod_program with the programs she can fire, as text and as the values it takes. With the
    kit any Pod fires any of them, so no Pod is named."""
    if carried.flight:
        return {"name": "pod_program", "description": phrase("actions.pod_program.flight")}
    pods: dict[str, list[str]] = {program: [] for program in carried.kit}
    if not carried.kit:
        for pod, program in carried.programs:
            pods.setdefault(program, []).append(pod)
    texts = phrases("actions.program", human=human)
    lines = [phrase(
        "actions.pod_program.opening",
        any_pod=(phrase("actions.pod_program.any_pod")
                 if carried.kit and len(carried.pods) > 1 else ""),
        equipped="" if carried.kit else phrase("actions.pod_program.equipped"),
    )]
    for program, on in pods.items():
        listed = phrase("actions.pod_program.separator").join(filter(None, on))
        lines.append(phrase(
            "actions.pod_program.row",
            program=program,
            pods=phrase("actions.pod_program.pods", pods=listed) if listed else "",
            effect=texts.get(program, ""),
        ))
    names = list(pods)
    properties: dict[str, dict] = {"program": {"type": "string", "enum": names}}
    if len(carried.pods) > 1:
        lines.append(phrase("actions.pod_program.charge"))
        properties["charge"] = {"type": "integer", "enum": list(range(len(carried.pods)))}
    return {
        "name": "pod_program",
        "description": joined("\n", lines),
        "schema": {
            "type": "object",
            "properties": properties,
            # The only program needs no name.
            "required": ["program"] if len(names) > 1 else [],
        },
    }


def switch_action(carried: Loadout) -> dict:
    kinds = phrases("status.pod_kind")
    listed = phrase("actions.pod_switch.separator").join(
        phrase("actions.pod_switch.pod", pod=pod, kind=kinds[pod]) for pod in carried.pods
    )
    return {
        "name": "pod_switch",
        "description": phrase("actions.pod_switch.line", pods=listed),
        "schema": {
            "type": "object",
            "properties": {"pod": {"type": "string", "enum": list(carried.pods)}},
            "required": ["pod"],
        },
    }


def self_destruct_action(state: SelfDestruct) -> dict:
    return {
        "name": "berserk" if state.berserk else "self_destruct",
        "description": phrase("actions.berserk" if state.berserk else "actions.self_destruct",
                              player=state.player),
    }


def actions(
    caps: Capabilities,
    carried: Loadout,
    *,
    human: str = DEFAULT_HUMAN,
    provoke: bool = True,
    randy: bool = False,
    healing: tuple[str, ...] = (),
    target_ids: Sequence[str] = (),
    partner: dict | None = None,
    self_destruct: SelfDestruct | None = None,
    stand_by: bool = False,
) -> list[dict]:
    """The action set for what this adapter has shown it can do and what the android carries.

    Without `provoke`, pod_target takes hostiles only and says so. pod_heal is
    left out without a recovery item in stock (`healing` holds the sizes). pod_target is left
    out in a flight unit, and self_destruct there and while the game's setting switches it off.
    A2 has berserk in its place.
    `partner` is partner_stance, while there is a partner. pod_stand_by comes with a request
    that offers it.
    Randy fills free-form parameters with random strings, so for Randy only the
    target is narrowed: to the rules and the IDs of the hostiles that Neuro has
    actually been shown and that the action accepts right now. Randy also
    gets every one of these schemas closed.
    """
    def one(name: str, description: str, field: str | None = None, kind: str = "string") -> dict:
        action = {"name": name, "description": description}
        if field is not None:
            action["schema"] = {
                "type": "object",
                "properties": {field: {"type": kind}},
                "required": [field],
            }
        return action

    result = []
    if caps.fire and caps.independent_target and not carried.flight:
        peaceful = phrase("actions.pod_target_peaceful") if provoke else ""
        text = phrase("actions.pod_target", human=human, peaceful=peaceful)
        result.append(one("pod_target", text, "target"))
    if caps.fire:
        result.append(one("pod_fire", phrase("actions.pod_fire"), "on", "boolean"))
    if caps.program and (carried.programs or carried.flight):
        result.append(program_action(carried, human))
    if caps.fire and len(carried.pods) > 1:
        result.append(switch_action(carried))
    if caps.fire and caps.heal and healing and not carried.flight:
        result.append(heal_action(healing, human))
    if caps.fire:
        result.append(one("pod_status", phrase("actions.pod_status")))
    if caps.light and not carried.flight:
        result.append(one("pod_taunt", phrase(
            "actions.pod_taunt",
            calm=phrase(
                "actions.pod_taunt_provokes" if provoke else "actions.pod_taunt_refused"
            ),
        )))
        result.append(one("pod_light", phrase("actions.pod_light"), "on", "boolean"))
    if (caps.fire and caps.self_destruct and self_destruct is not None and self_destruct.allowed
            and not carried.flight):
        result.append(self_destruct_action(self_destruct))
    if caps.fire and partner:
        result.append(partner)
    if stand_by:  # so that a force can be answered with "no"
        result.append(one("pod_stand_by", phrase("actions.pod_stand_by")))
    if randy:
        for action in result:
            if "schema" in action:
                # Randy makes up fields when none is required. Neuro does not get the
                # keyword: the specification lists it as one that is not supported well.
                action["schema"]["additionalProperties"] = False
            if action["name"] == "pod_target":
                action["schema"]["properties"]["target"]["enum"] = [*RULES, *sorted(target_ids)]
    return result


def expected_data(action: dict) -> str:
    """How an action's data should look, read from its registered schema."""
    properties = action.get("schema", {}).get("properties", {})
    if not properties:
        return phrase("results.invalid_data.no_parameters", action=action["name"])
    fields = []
    for key, spec in properties.items():
        if "enum" in spec:
            value = phrase("results.invalid_data.choice_separator").join(
                json.dumps(option) for option in spec["enum"]
            )
        elif spec.get("type") == "boolean":
            value = phrase("results.invalid_data.boolean")
        else:
            value = phrase("results.invalid_data.text", name=key)
        fields.append(phrase("results.invalid_data.field", name=key, value=value))
    return phrase(
        "results.invalid_data.parameters",
        action=action["name"],
        fields=phrase("results.invalid_data.field_separator").join(fields),
    )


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
    return {} if name in NO_PARAMETERS else parsed


# Without fresh game state for this long, the game is treated as closed.
ADAPTER_GONE_SECONDS = 10.0
PODLESS_SECONDS = 2.0
STABLE_CONNECTION_SECONDS = 30.0
# Messages she may react to; over this budget they are sent silent, except a death.
# Only one of them may be about a pat, a scan or fishing.
LOUD_MESSAGES = 2
LOUD_SECONDS = 60.0
# How long the result of pod_heal waits for what the item did. The game answers within
# 0.2 s; Neuro waits for a result, so after this long she gets one without it.
HEAL_RESULT_SECONDS = 1.0
# How long news can wait for the end of what she is saying, should the message about it be lost.
SPEAKING_SECONDS = 20.0


@dataclass
class _HealResult:
    """The result of an accepted pod_heal that has not gone out yet."""

    action_id: str
    queued: dict  # the one that says only that the item is on its way
    forced: bool  # it answers a request, which a failure would repeat
    until: float


class NeuroSession:
    def __init__(
        self,
        gateway: Gateway,
        url: str,
        *,
        provoke: bool = True,
        program_kit: bool = True,
        movement_programs: bool = False,
        randy: bool = False,
        recorder: SessionRecorder | None = None,
        human: str = DEFAULT_HUMAN,
        idle_check: bool = True,
        keep_save_data: bool = False,
        hack_pilot: bool = True,
        clock: Callable[[], float] | None = None,
    ):
        self.clock = clock or time.monotonic
        self.gateway = gateway
        self.url = url
        self.provoke = provoke
        self.program_kit = program_kit
        self.movement_programs = movement_programs
        self.human = human
        self.tracker = WorldTracker()
        self.controller = Controller(
            provoke=provoke,
            program_kit=program_kit,
            movement_programs=movement_programs,
            human=human,
            label=self.tracker.aliases.label,
            resolve=self.tracker.aliases.candidates,
            known=self.tracker.aliases.known,
        )
        self.narrator = Narrator(self.tracker, human=human, provoke=provoke)
        self.speech = Speech()
        self.choices = ChoiceDesk(human, keep_save_data=keep_save_data)
        self.hacks = HackDesk(human, pilot=hack_pilot)
        self.scans = ScanReport()
        self.randy = randy
        self.recorder = recorder
        self._send_id = 0
        self.connected = False
        # Held for one pass over a snapshot and for one action. A pass sends messages
        # while it runs, and an action in between would move the state to a newer snapshot.
        self.turn = asyncio.Lock()
        self.registered: list[dict] = []
        self.capabilities = Capabilities()
        self.loadout = Loadout()
        self.last_seen = float("-inf")
        self.last_snapshot: tuple[str, int] | None = None
        self.game_closed = False  # since the last snapshot
        self.podless_since: float | None = None  # the android on foot owns no Pod
        # The story can keep the Pod, or only its programs, locked for minutes. She is not
        # offered what does nothing then.
        self.pod_lock, self.program_lock = Lock(*PLAY_MODES), Lock(*PLAY_MODES)
        self.force_scheduler = ForceScheduler(idle_check=idle_check)
        self.loud_sent: deque[float] = deque(maxlen=LOUD_MESSAGES)
        self.minor_sent = float("-inf")
        # She is taken to be speaking until then. A backend that never says so never is.
        self.speaking_until = float("-inf")
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.adapter_warned: str | None = None
        self.heal_result: _HealResult | None = None

    async def send(self, ws, command: str, data: dict | None = None):
        message = {"command": command, "game": GAME}
        if data is not None:
            message["data"] = data
        self._send_id += 1
        send_id = self._send_id
        if self.recorder:
            self.recorder.write("ws_attempt", message, send_id=send_id)
        try:
            text = json.dumps(message, ensure_ascii=False)
            # Half an emoji, repeated from what she sent, cannot go out and would end the
            # connection.
            await ws.send(text.encode("utf-8", "replace").decode("utf-8"))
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
        if command in ("context", "speech/started", "actions/force", "action/result"):
            self.narrator.heard_at = self.tracker.play_time
        if command == "context" and data:
            LOG.info("Context sent: %s", data["message"].replace("\n", " | "))
        elif command == "speech/started" and data:
            LOG.info("Line started: %s: %s", data["speaker"], data["text"])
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
                elif command == "speech_finished":
                    self.hear_speech(message.get("data"))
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
            if self.heal_result is not None and action_id == self.heal_result.action_id:
                continue  # its result is on the way
            async with self.turn:
                result = self.act(action_id, data)
                if self.heal_result is not None and action_id == self.heal_result.action_id:
                    continue
                if data.get("name") == CHOOSE:
                    await self.withdraw_choice(ws)
            await self.send_result(ws, result)

    def hear_speech(self, data: object) -> None:
        """Note whether she is still speaking: part of what she says is over, or all of it."""
        final = data.get("isFinal") if isinstance(data, dict) else None
        now = self.clock()
        if final is True:
            self.speaking_until = float("-inf")
        elif final is False and now >= self.speaking_until:
            # Further parts do not extend it, so that nothing waits longer.
            self.speaking_until = now + SPEAKING_SECONDS

    def may_invite(self, now: float) -> bool:
        """Whether the budget has room for a message that she may react to."""
        return len(self.loud_sent) < LOUD_MESSAGES or now - self.loud_sent[0] >= LOUD_SECONDS

    async def send_result(self, ws, result: dict) -> None:
        self.cache[result["id"]] = result
        if len(self.cache) > 512:
            self.cache.popitem(last=False)
        await self.send(ws, "action/result", result)

    async def report_heal(self, ws, snapshot: Snapshot | None, now: float) -> None:
        """Tell her what became of her recovery item: in the result of pod_heal, or in a
        message when the result has gone out before.

        Her next turn can begin the moment she has the result. If the result said only
        that the item is on its way, that turn could not know that it has been used.
        """
        healing, waiting = self.controller.healing, self.heal_result
        if snapshot is not None and healing.told is not None:
            if not healing.used:
                self.force_scheduler.failed("pod_heal")
            if waiting is None:
                self.narrator.add([HealEnded(healing.observed())], snapshot, now)
                return
            result = {"id": waiting.action_id, "success": healing.used or waiting.forced,
                      "message": healing.told}
            await self.send_result(ws, result)
            healing.observed()  # only now, so that a lost connection does not lose the line
            self.heal_result = None
        elif waiting is not None and now >= waiting.until:
            await self.send_result(ws, waiting.queued)
            self.heal_result = None

    def act(self, action_id: str, data: dict) -> dict:
        """Carry out one action of hers and return its result."""
        name = data.get("name")
        snapshot = self.gateway.fresh
        if snapshot is not None:
            # It can be newer than the last step, and an action needs what it changed.
            self.catch_up(snapshot, self.clock())
        revision_before = self.controller.revision
        args = None
        outcome = Outcome(False, phrase("results.game_not_running"))
        # Standing by needs no game.
        if snapshot is not None or name == "pod_stand_by":
            try:
                args = parse_action_arguments(name, data)
                if name == "pod_stand_by":
                    outcome = self.stand_by()
                elif name == "pod_status":
                    outcome = self.status(snapshot)
                elif name == CHOOSE:
                    outcome = self.choices.answer(args)
                elif name in HACK_ORDERS:
                    outcome = self.hacks.answer(name, args, self.clock())
                    if snapshot.mode == "paused":
                        outcome.message += " " + phrase("context.paused")
                else:
                    outcome = self.controller.execute(name, args, snapshot)
                    if name in ("pod_target", "pod_fire") and outcome.success:
                        limit = self.narrator.gun_limit(snapshot, self.controller)
                        # Where the gun fires says nothing about one that is off.
                        if limit and (self.controller.gun_on or limit.key not in WHERE_IT_FIRES):
                            outcome.message += limit
            except (ValueError, TypeError, RecursionError):
                if name in HACK_ORDERS:
                    self.hacks.unreadable(self.clock())
                action = next((a for a in self.registered if a["name"] == name), None)
                expected = (
                    expected_data(action)
                    if action
                    else phrase("results.invalid_data.unregistered")
                )
                outcome = Outcome(
                    False, phrase("results.invalid_data.line", expected=expected)
                )
        elif name in HACK_ORDERS:
            self.hacks.unreadable(self.clock())
        # The choice is still on screen and hers: here a retry is what is wanted.
        again = name == CHOOSE and snapshot is not None and self.choices.asked
        forced = not again and self.force_scheduler.acted(
            name, self.tracker.played, self.clock()
        )
        if forced and not outcome.success:
            self.force_scheduler.failed(name)
        # A failed result makes Neuro retry the whole force, over and over when the
        # option no longer works. The message says what happened instead. The same goes
        # for an answer to a choice that closed or was taken while she decided. A hacking board
        # has moved on by then, so she is asked about it afresh.
        settled = forced or name in HACK_ORDERS or (name == CHOOSE and not again)
        if again:
            self.choices.refused(self.clock())
        elif name == CHOOSE:
            self.choices.ask_again()
        result = {
            "id": action_id, "success": outcome.success or settled, "message": outcome.message
        }
        if name == "pod_heal" and outcome.success and self.controller.healing.request is not None:
            self.heal_result = _HealResult(
                action_id, result, forced, self.clock() + HEAL_RESULT_SECONDS)
        if outcome.success and name not in ("pod_status", "pod_stand_by"):
            self.tracker.fight.hers = True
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
        return result

    def catch_up(self, newest: Snapshot, now: float) -> None:
        """Observe every snapshot since the last look. One that is passed over can be the only
        one with something in it: another hit soon replaces the record of a program's."""
        unseen = self.gateway.unseen
        while unseen:
            at, snapshot = unseen.popleft()
            if snapshot is not newest:
                self.observe(snapshot, at, newest=False)
        self.observe(newest, now)

    def observe(self, snapshot: Snapshot, now: float, newest: bool = True) -> None:
        """Run game-following logic once per new snapshot."""
        key = (snapshot.session, snapshot.seq)
        if key == self.last_snapshot:
            return
        self.last_snapshot = key
        if snapshot.session != self.narrator.dialogue_session:
            # The adapter connected again and brings along what is still recent.
            self.narrator.pending.clear()
        # The adapter keeps the last 32 lines, but drops the old ones when it connects.
        if now - max(self.tracker.last_update, self.gateway.connected_at) >= AWAY_SECONDS:
            self.narrator.skip(snapshot)
            self.speech.skip(snapshot)
        if snapshot.mode in PLAY_MODES:
            carried = loadout(snapshot)
            flew = self.loadout.flight
            if carried:
                carried = replace(carried, kit=kit_programs(snapshot, self.controller.kit))
            self.loadout = carried or self.loadout
            self._podless(snapshot, now)
            cap = snapshot.capabilities
            seen = self.capabilities
            # Registration follows what the adapter has shown it can do, not every pause.
            # A flight unit's burst and the Pod's programs do not speak for each other.
            # The story can keep the burst locked for a whole flight while the guns are open.
            shown = (seen.program and self.loadout.flight == flew
                     and not (self.loadout.flight and cap.fire))
            self.capabilities = Capabilities(
                fire=seen.fire or cap.fire,
                independent_target=seen.independent_target or cap.independent_target,
                program=shown or cap.program,
                light=seen.light or cap.light,
                self_destruct=seen.self_destruct or cap.self_destruct,
                heal=seen.heal or cap.heal,
            )
        self.pod_lock.observe(snapshot, now, snapshot.capabilities.fire)
        # The other reasons are things that the human does, and a refusal names them.
        self.program_lock.observe(snapshot, now, snapshot.capabilities.program
                                  and snapshot.program_lock != "other")
        events = self.tracker.update(
            snapshot, now, self.controller.neuro_targets(now),
            at_bullets=self.controller.gun_on and self.controller.aims_at_bullets(snapshot),
        )
        if self.controller.kit:  # she can use every program without one on a Pod
            events = [event for event in events if not isinstance(event, FirstProgram)]
        tracked = list(events)
        destroyed = [event for event in events if isinstance(event, Destroyed)]
        destroyed += [event.kill for event in events if isinstance(event, PeacefulDestroyed)]
        events += self.controller.observe(snapshot, now, destroyed, newest)
        if self.controller.pod_by_neuro:
            # The result of her action has told her about this Pod.
            self.tracker.pod = self.controller.pod
        events += self.controller.fishing.observe(snapshot, now)
        failed = list(iter(lambda: self.controller.program_observed(snapshot, now), None))
        if failed:
            self.force_scheduler.failed("pod_program")
        events += failed
        if (note := self.controller.switch_observed()) is not None:
            events.append(ProgramFailed(note))
        events += self.controller.outcomes.observe(
            snapshot, now, self.tracker.played, destroyed
        )
        events += self.scans.observe(snapshot)
        if self.game_closed:
            # Her requests ended with the game that closed. This is another one.
            events, self.game_closed = tracked, False
        self.narrator.add(events, snapshot, now)
        self.narrator.seen.extend(self.choices.observe(snapshot, now))
        self.hacks.observe(snapshot, now)
        if self.recorder and events:
            self.recorder.write(
                "game_events",
                {"session": snapshot.session, "seq": snapshot.seq,
                 "events": [type(event).__name__ for event in events]},
                session=snapshot.session,
                seq=snapshot.seq,
            )

    def _podless(self, snapshot: Snapshot, now: float) -> None:
        """Forget the actions of a Pod that the android does not have. The game can
        take a moment after a load to give it one."""
        if snapshot.mode != "world" or snapshot.pods != []:
            self.podless_since = None
        elif self.podless_since is None:
            self.podless_since = now
        elif now - self.podless_since >= PODLESS_SECONDS:
            self.loadout, self.capabilities = Loadout(), Capabilities()

    @staticmethod
    def stand_by() -> Outcome:
        return Outcome(True, phrase("results.pod_stand_by.done"))

    def status(self, snapshot: Snapshot) -> Outcome:
        recent = self.narrator.recent()
        text, shown = self.narrator.status(snapshot, self.controller, recent)
        self.narrator.status_read(text, snapshot, self.controller)
        # IDs in a status result are as visible to Neuro as those in context.
        self.narrator.disclose(scope_of(snapshot), shown)
        return Outcome(True, text)

    async def send_context(self, ws, message: ContextMessage, snapshot: Snapshot | None = None):
        """Send a message, silent unless it is loud and within the budget or must be loud."""
        now = self.clock()
        loud = message.loud and (message.always_loud or self.may_invite(now)) and not (
            message.minor and now - self.minor_sent < LOUD_SECONDS
        )
        if loud:
            self.loud_sent.append(now)
            if message.minor:
                self.minor_sent = now
        await self.send(ws, "context", {"message": message.text, "silent": not loud})
        if self.recorder:
            session = snapshot.session if snapshot else None
            seq = snapshot.seq if snapshot else None
            self.recorder.write(
                "context_delivery",
                {
                    "session": session,
                    "seq": seq,
                    "kind": message.kind,
                    "dialogue_keys": [list(key) for key in message.dialogue_keys],
                },
                session=session,
                seq=seq,
            )

    async def report_speech(self, ws, snapshot: Snapshot | None, now: float, *, closed=False):
        """Tell Neuro which spoken lines started and which are over."""

        async def send(command: str, line: Line):
            started = command == "speech/started"
            while started and self.narrator.pending:  # said before this line
                earlier = self.narrator.conversation(now)
                await self.send_context(ws, earlier, snapshot)
                self.narrator.context_sent(earlier, now)
            await self.send(ws, command, line.started() if started else line.ended())
            if started and self.recorder:
                self.recorder.write(
                    "speech_delivery", {"dialogue_keys": [list(line.key)]}, session=line.key[0]
                )

        if closed:
            await self.speech.end_all(send)
        else:
            if snapshot is not None and snapshot.mode in FIGHT_MODES and self.tracker.fighting:
                # As speech, their talk would keep her silent for most of some fights.
                self.narrator.ingest(snapshot, started=self.speech.carries(snapshot, now))
            await self.speech.report(snapshot, now, send, told=self.narrator.seen,
                                     fighting=self.tracker.fighting)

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
        target_ids: list[str] = []
        # Randy picks at random, so it is offered hostiles only, by the IDs that are accepted.
        if self.randy and snapshot is not None:
            disclosed = self.narrator.disclosed_ids(snapshot)
            alias = self.tracker.aliases.alias
            target_ids = [
                alias(e) for e in self.controller.focus_targets(snapshot) if e.id in disclosed
            ]
        healing = self.controller.healing
        offered = actions(
            self.capabilities,
            self.loadout,
            human=self.human,
            provoke=self.provoke,
            randy=self.randy,
            healing=() if healing.locked else healing.stock,
            target_ids=target_ids,
            partner=self.controller.partner.action(),
            self_destruct=self.controller.self_destruct,
            stand_by=self.force_scheduler.answers("pod_stand_by", self.clock()),
        )
        if self.pod_lock.closed:
            offered = [action for action in offered if action["name"] in WITHOUT_POD]
        elif self.program_lock.closed:
            offered = [action for action in offered if action["name"] != "pod_program"]
        return self.choices.actions() + self.hacks.actions() + offered

    async def withdraw_choice(self, ws) -> None:
        """End a request that is settled or void by taking `choose` back, before its
        result goes out. A choice that is still open is then asked afresh."""
        if not self.choices.asked:
            self.force_scheduler.withdraw(CHOOSE)
            await self.sync_actions(ws, [a for a in self.registered if a["name"] != CHOOSE])

    async def sync_actions(self, ws, desired: list[dict], *, hold: bool = True):
        current = {action["name"]: action for action in self.registered}
        # A changed action is taken back and registered again, which would void an open
        # request that offers it. It changes when the request is answered, or when
        # another request takes its place.
        held = self.force_scheduler.held(self.clock()) - {CHOOSE} if hold else frozenset()
        desired = [current.get(a["name"], a) if a["name"] in held else a for a in desired]
        if desired == self.registered:
            return
        wanted = {action["name"]: action for action in desired}
        self.force_scheduler.unregistered(current.keys() - wanted.keys() - {CHOOSE})
        stale = [name for name, action in current.items() if wanted.get(name) != action]
        fresh = [action for name, action in wanted.items() if current.get(name) != action]
        if stale:
            await self.send(ws, "actions/unregister", {"action_names": stale})
        self.registered = desired
        if fresh:
            await self.send(ws, "actions/register", {"actions": fresh})

    async def tick(self, ws):
        while True:
            async with self.turn:
                await self.step(ws)
            await asyncio.sleep(0.1)

    async def step(self, ws):
        """One pass over the newest snapshot: control the Pod and send what is due."""
        now = self.clock()
        snapshot = self.gateway.fresh
        if snapshot is not None:
            self.last_seen = now
            self.catch_up(snapshot, now)
            control = self.controller.control(snapshot, self.connected, now)
            self.controller.sending(control)
            control = self.choices.control(control, self.connected)
            control = self.hacks.control(control, self.connected)
            try:
                await self.gateway.send(control)
            except OSError:
                self.controller.program_sent = False
        elif now - self.last_seen >= ADAPTER_GONE_SECONDS and self.registered:
            # The game closed: Neuro should not keep actions she cannot use.
            await self.send(
                ws, "actions/unregister", {"action_names": [a["name"] for a in self.registered]}
            )
            self.force_scheduler.unregistered({a["name"] for a in self.registered})
            self.registered = []
            self.capabilities = Capabilities()
            self.loadout = Loadout()
            closed = phrase("context.game_closed")
            await self.send_context(ws, ContextMessage(closed, kind=closed.key))
        # The game closing ends its lines; an open line would keep Neuro silent.
        gone = snapshot is None and now - self.last_seen >= ADAPTER_GONE_SECONDS
        if gone:
            self._closed()
        if not self.choices.waiting:
            self.force_scheduler.withdraw(CHOOSE)
        if not self.hacks.asked:
            self.force_scheduler.withdraw(*HACK_ORDERS)
        if snapshot is not None:
            # Before the news and the dialogue that waited for the end of the pause.
            asked = self.choices.waiting or self.force_scheduler.open(now)
            if message := self.narrator.pause.line(snapshot, now, asked=asked):
                await self.send_context(ws, message, snapshot)
                self.narrator.pause.sent()
        await self.report_speech(ws, snapshot, now, closed=gone)
        # Before the change of stock registers pod_heal again.
        await self.report_heal(ws, snapshot, now)
        if not gone:
            await self.sync_actions(ws, self.desired_actions(snapshot))
        if snapshot is not None:
            names = [action["name"] for action in self.registered]
            speaking = now < self.speaking_until
            # Without room for an invitation the news goes out silently, and need not wait.
            hold = speaking and self.may_invite(now)
            # What became of a choice comes before the request for the next one.
            while self.choices.messages and not (
                    hold and self.choices.messages[0].loud and not self.choices.waiting):
                await self.send_context(ws, self.choices.messages.popleft(), snapshot)
            scene = snapshot, self.tracker, self.controller, set(names), now
            # What waits goes out with the request of a critical moment, not after it.
            critical = not self.choices.waiting and bool(self.force_scheduler.critical(*scene))
            asks = self.force_scheduler.asks_to_shoot(snapshot, self.controller, now)
            for message in self.narrator.messages(
                    snapshot, self.controller, now, speaking=hold and not critical,
                    asks=asks, start_waits=speaking and asks, critical=critical):
                force = None
                if not self.choices.waiting:
                    if message.shoot:
                        force = self.force_scheduler.shoot(*scene, message.text, message.hurt)
                    if force is None and message.hurt:
                        force = self.force_scheduler.critical(*scene, message.text)
                if force is None:
                    await self.send_context(ws, message, snapshot)
                else:
                    await self.request(ws, force, snapshot, now)
                self.narrator.context_sent(message, now)
                if force is not None:
                    break  # the others may repeat its state, and are put into words again
            while self.hacks.messages:  # after the news that a hack has started
                await self.send_context(ws, self.hacks.messages.popleft(), snapshot)
            force = (
                self.choices.due(snapshot, now)
                or (not self.choices.waiting
                    and self.hacks.due(snapshot, now, speaking=speaking))
                or self.force_scheduler.due(*scene, speaking=speaking)
            )
            if force is not None:
                await self.request(ws, force, snapshot, now)
        while self.gateway.events:
            self.check_adapter(self.gateway.events.popleft())

    def _closed(self) -> None:
        """The game has closed. The next one starts with the gun off, and the card says so."""
        self.game_closed = True
        self.choices.reset()
        self.hacks.reset()
        self.controller.new_game()
        self.force_scheduler.new_game()
        self.narrator.pause = Pause()  # the line about the closed game ended it
        self.narrator.card = ""

    async def request(self, ws, force: Force, snapshot: Snapshot, now: float) -> None:
        self.force_scheduler.sending(force, now)
        # What this one offers must be as it is now, and pod_stand_by comes with it.
        await self.sync_actions(ws, self.desired_actions(snapshot), hold=False)
        await self.force(ws, force, snapshot, now)

    async def force(self, ws, force: Force, snapshot: Snapshot, now: float):
        shown = ()
        state = force.state
        if state is None:
            known = self.narrator.fresh_card(now) if force.kind == "fight start" else ()
            state, shown = self.narrator.status(
                snapshot, self.controller, brief=True, health=not force.tells_hp, known=known)
            if not force.ephemeral:
                self.narrator.status_read(state, snapshot, self.controller)
                # It names the hostiles, so "A fight is running" would repeat them.
                self.tracker.fight.known |= self.tracker.fighting
        await self.send(
            ws,
            "actions/force",
            {
                "state": state,
                "query": force.query,
                "ephemeral_context": force.ephemeral,
                "priority": force.priority,
                # Left out where it is the default: Gary up to 1.0.6 drops a force with it.
                **({"silent": True} if force.silent else {}),
                "action_names": list(force.options),
            },
        )
        if self.recorder:
            self.recorder.write(
                "force_delivery", {"kind": force.kind}, session=snapshot.session, seq=snapshot.seq
            )
        self.narrator.disclose(scope_of(snapshot), shown)

    async def release(self):
        """Hand the Pod to the human while Neuro is away; her setting is kept."""
        self.connected = False
        self.heal_result = None  # what the item did is a message on the next connection
        self.controller.self_destruct.withdraw()
        self.controller.cancel_program("ownership_lost")
        self.controller.forget_due()
        snapshot = self.gateway.fresh
        if snapshot:
            with contextlib.suppress(OSError):
                control = self.controller.control(snapshot, False)
                await self.gateway.send(control)

    async def greet(self, ws):
        """Introduce the game on a new connection."""
        self.connected = True
        snapshot = self.gateway.fresh
        if (self.clock() - self.last_seen >= ADAPTER_GONE_SECONDS if snapshot is None
                else self.last_snapshot and snapshot.session != self.last_snapshot[0]):
            self._closed()  # while she was away
        self.gateway.unseen.clear()  # from the time without her
        self.registered = []
        self.force_scheduler.reset_connection(self.tracker.played)
        self.narrator.reset_connection()
        self.choices.reset()
        self.hacks.reset()
        self.speech.reset_connection()
        self.speaking_until = float("-inf")
        self.cache.clear()
        await self.send(ws, "startup")
        # A restarted backend has a fresh model that never heard the intro.
        # What she can do right now follows in the capability card, once the game is in play.
        message = intro(
            self.human,
            provoke=self.provoke,
            program_kit=self.program_kit,
            movement_programs=self.movement_programs,
            hack_pilot=self.hacks.pilot,
        )
        await self.send_context(ws, ContextMessage(message, kind=message.key))

    async def run(self):
        delay = 0.5
        unreachable = None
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
                        await self.greet(ws)
                        LOG.info("Connected to Neuro endpoint %s", host_of(self.url))
                        connected_at = time.monotonic()
                        unreachable = None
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
                            # The bridge is stopping or Neuro has gone. If she is still
                            # there, close the lines that would keep her silent.
                            with contextlib.suppress(Exception):
                                await self.report_speech(ws, None, self.clock(), closed=True)
                # InvalidURI: her server sent the bridge on to an address that is no WebSocket.
                except (OSError, ConnectionClosed, InvalidHandshake, InvalidURI) as error:
                    reason = only_hosts(str(error))
                    if connected_at is not None:
                        LOG.warning("Neuro disconnected: %s", reason)
                    elif reason != unreachable:  # once, not at every try
                        unreachable = reason
                        LOG.warning(
                            "Cannot connect to Neuro at %s: %s. Check the address given with "
                            "--url and that her server is running. Trying again every few seconds.",
                            host_of(self.url),
                            reason,
                        )
                    if self.recorder:
                        self.recorder.write(
                            "ws_connection", {"state": "disconnected", "reason": reason[:250]}
                        )
                except Exception as error:
                    # A bug must not end the stream: log it, release the Pod, reconnect.
                    LOG.exception("Bridge error; reconnecting")
                    failed = True
                    if self.recorder:
                        self.recorder.write(
                            "ws_connection", {"state": "error", "reason": repr(error)[:250]}
                        )
                else:
                    # `receive` ends without an error when her side closes the connection.
                    if (task := asyncio.current_task()) is None or not task.cancelling():
                        LOG.warning("Neuro disconnected: her side closed the connection.")
                        if self.recorder:
                            self.recorder.write(
                                "ws_connection", {"state": "disconnected", "reason": "closed"}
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
