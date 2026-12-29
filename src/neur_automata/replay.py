"""Feed a recorded session through the current bridge on a virtual clock.

The bridge under test is the live one: NeuroSession, driven by the recorded
snapshots, native events, connections and (unless dropped) Neuro's actions, at
their recorded times. The recording's own outgoing messages are only measured,
with the same code as the replayed ones.
"""

import asyncio
import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from statistics import median

from pydantic import ValidationError

from .force_scheduler import CRITICAL_HP, SUPPORT_PROGRAMS
from .gateway import Gateway
from .models import PROTOCOL, RULES, Enemy, Incoming, Snapshot
from .neuro import NeuroSession
from .neuro_text import phrase
from .review import recording_path
from .world import PLAY_MODES, hostiles, slots

TICK_SECONDS = 0.1
# The last lines of a fight are batched for up to 1.5 s after it ends.
FIGHT_TAIL_SECONDS = 2.0
# A longer silence between ticks closes an availability window.
WINDOW_GAP_SECONDS = 1.0
SHORT_FIGHT_SECONDS = 30.0

STORY = "story dialogue"
# A delivery names the text entry its message opens with, such as "context.fight_end.line".
# The part after "context." is the type, with two names kept from before.
KEY_TYPES = {"intro": "introduction", "dialogue": STORY}
# Older recordings: a delivery has one of these kinds, or "event" for a batch, which its
# first line names.
KIND_TYPES = {
    "dialogue": STORY,
    "status": "combat status",
    "pickups": "pickups",
    "surroundings": "surroundings",
}
LEAD_TYPES = (
    ("introduction", r"You are now playing|The Pod reconnected"),
    ("combat start", r"Combat!"),
    ("combat end", r"Combat over"),
    ("destroyed", r"Destroyed"),
    ("reinforcements", r"More hostiles"),
    ("program ready", r"The (?:Pod|flight unit)'s .+ is ready again"),
    ("barrage", r"Enemy fire is heading at|.+ is firing a barrage at"),
    ("objective", r"Objective:"),
)

# The introduction's line about the program kit until 29 December 2026.
OLD_KIT = "pod_program also fires programs that no Pod has equipped."

# Recordings with actions that are gone ----------------------------------------
#
# Until 25 December 2026 pod_target had three more rules, which gave way to `locked`.
# Older recordings have pod_order, pod_focus and pod_engage for the gun, the status
# report was pod_scan, and four more forces existed. A recorded action is replayed as
# the new action that does the same.
OLD_RULES = {"attackers", "nearest", "weakest"}
OLD_ORDERS = {
    "hold": ("pod_fire", {"on": False}),
    "assist": ("pod_target", {"target": "locked"}),
    "nearest": ("pod_target", {"target": "locked"}),
    "protect": ("pod_target", {"target": "locked"}),
    "weakest": ("pod_target", {"target": "locked"}),
}
# How the queries of the removed forces began, to name them in a recording.
OLD_FORCES = {
    "start": "The game is running. Choose the Pod's standing order now",
    "first": "Combat started and the Pod has no orders yet",
    "notable": "A big fight is starting",
    "barrage": "A barrage of enemy shots is heading at the android",
}


def translated(name: object, data: object) -> tuple[str, dict | None] | None:
    """What an action that is gone becomes, or None for any other."""
    if name == "pod_scan":
        return "pod_status", None
    if name not in ("pod_order", "pod_focus", "pod_engage", "pod_target"):
        return None
    try:
        args = json.loads(data)
    except (TypeError, ValueError):
        return None  # the old bridge refused it, and so does this one
    if not isinstance(args, dict):
        return None
    if name == "pod_order":
        order = args.get("order")
        return OLD_ORDERS.get(order) if isinstance(order, str) else None
    target = args.get("target")
    rule = target.strip().lower() if isinstance(target, str) else ""
    if name == "pod_target":
        return (name, {"target": "locked"}) if rule in OLD_RULES and len(args) == 1 else None
    if rule in RULES:
        return None  # neither of the two took a rule; pod_target would set it
    return "pod_target", {"target": target}


def _rows(files: list[Path]) -> Iterator[dict]:
    for file in files:
        with file.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # a crash can cut the last line short
                if isinstance(row, dict) and "t" in row and isinstance(row.get("data"), dict):
                    yield row


def recorded_options(files: list[Path]) -> tuple[str, bool, bool, bool]:
    """The human's name, whether the kit was on, whether the programs that move the android
    were in it, and whether she flew the hacks, as the recorded bridge told Neuro."""
    # What a recording was made with if its introduction does not say otherwise.
    human, program_kit, movement_programs, hack_pilot = "the human", False, False, False
    for row in _rows(files):
        if row["kind"] != "out":
            continue
        message = row["data"]
        data = message.get("data") or {}
        if message["command"] == "context":
            named = re.search(r"follows the android (.+?) is playing \(", data["message"])
            if named:
                human = named[1]
            program_kit |= any(
                line in data["message"] for line in (phrase("intro.program_kit"), OLD_KIT))
            movement_programs |= phrase("intro.movement_programs") in data["message"]
            hack_pilot |= phrase("intro.hack_pilot") in data["message"]
    return human, program_kit, movement_programs, hack_pilot


class _Log:
    """Takes the place of SessionRecorder and keeps what the metrics need."""

    KINDS = frozenset({"out", "context_delivery", "force_delivery", "game_events",
                       "action_execute"})

    def __init__(self):
        self.now = 0.0
        self.rows: list[dict] = []

    def write(self, kind: str, data: dict, **_correlation) -> None:
        if kind in self.KINDS:
            self.rows.append({"t": self.now, "kind": kind, "data": data})


class _Gateway(Gateway):
    """The gateway's state without a socket; the controls it would send go nowhere."""

    def connect(self) -> None:
        self.writer = object()
        self.forget()
        self.connected_at = self.clock()

    def disconnect(self) -> None:
        self.writer = None
        self.forget()

    async def send(self, control) -> None:
        pass


class _Socket:
    """Accepts every message, and hands over the waiting incoming frames."""

    def __init__(self):
        self.frames: list[str] = []

    async def send(self, raw: str) -> None:
        pass

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        if not self.frames:
            raise StopAsyncIteration
        return self.frames.pop(0)


class _Windows:
    """Stretches of time during which a named condition held."""

    def __init__(self):
        self.closed: dict[str, list[list[float]]] = {}
        self.open: dict[str, list[float]] = {}

    def sample(self, now: float, holding: set[str]) -> None:
        for name, window in list(self.open.items()):
            # A condition holds until the first sample without it.
            if now - window[1] <= WINDOW_GAP_SECONDS:
                window[1] = now
                if name in holding:
                    continue
            self.closed.setdefault(name, []).append(self.open.pop(name))
        for name in sorted(holding):
            self.open.setdefault(name, [now, now])

    def finish(self) -> dict[str, list[list[float]]]:
        for name, window in self.open.items():
            self.closed.setdefault(name, []).append(window)
        self.open = {}
        return dict(sorted(self.closed.items()))


def _holding(session: NeuroSession, snapshot: Snapshot | None) -> set[str]:
    """What Neuro could do at this moment, and the moments worth acting in."""
    holding = {f"{action['name']}: registered" for action in session.registered}
    if snapshot is None or snapshot.mode not in PLAY_MODES:
        return holding
    names = {action["name"] for action in session.registered}
    controller = session.controller
    fighting = bool(hostiles(snapshot))
    if snapshot.capabilities.fire:
        if "pod_fire" in names:
            holding.add("pod_fire: takes effect at once")
        if (
            "pod_target" in names
            and snapshot.mode == "world"
            and snapshot.capabilities.independent_target
            and controller.focus_targets(snapshot)
        ):
            holding.add("pod_target: has an enemy to pick")
    if "pod_program" in names and controller.program_refusal(snapshot) is None:
        holding.add("pod_program: would be accepted")
    if "pod_heal" in names and controller.heal_refusal(snapshot) is None:
        holding.add("pod_heal: would be accepted")
    if fighting:
        holding.add("moment: hostile present")
        if any(slot.ready for slot in slots(snapshot)):
            holding.add("moment: program ready, hostile present")
    if snapshot.player_hp and snapshot.player_max_hp:
        if snapshot.player_hp < CRITICAL_HP * snapshot.player_max_hp:
            holding.add("moment: android under 25% HP")
            if SUPPORT_PROGRAMS.intersection(controller.ready_programs(snapshot)):
                holding.add("moment: android under 25% HP, defensive program ready")
            if snapshot.recovery_items:
                holding.add("moment: android under 25% HP, recovery item in stock")
    return holding


class Replay:
    def __init__(self, path: Path, *, human: str | None, provoke: bool, drop_actions: bool):
        directory = recording_path(path)
        self.files = sorted(directory.glob("events-*.jsonl"))
        if not self.files:
            raise ValueError(f"No recording segments found in {path}")
        try:
            status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        self.dropped: dict[str, int] = status.get("dropped_by_kind") or {}
        told_human, self.program_kit, self.movement_programs, hack_pilot = recorded_options(
            self.files)
        self.human = human or told_human
        self.provoke = provoke
        self.drop_actions = drop_actions
        self.replayed, self.recorded = _Log(), _Log()
        self.gateway = _Gateway(clock=self.clock)
        self.session = NeuroSession(
            self.gateway, "", provoke=self.provoke,
            program_kit=self.program_kit, movement_programs=self.movement_programs,
            human=self.human, hack_pilot=hack_pilot,
            recorder=self.replayed, clock=self.clock,
        )
        self.socket = _Socket()
        self.windows = _Windows()
        self.last_tick = 0.0
        self.start: float | None = None
        self.snapshots: list[float] = []  # receive times
        self.unrecorded: set[str] = set()  # snapshot fields newer than the recording
        self.taken = 0  # snapshots in which the human had taken the Pod with F8
        self.low_hp_unknown_items = 0
        self.incoming = 0  # actions in the recording
        self.reeled = 0  # requests to reel in the fishing line, which are gone
        self.injected = 0  # actions sent to the bridge, after translation
        self.translated: Counter = Counter()  # recorded actions that were translated, by name

    def clock(self) -> float:
        return self.replayed.now

    async def _tick(self) -> None:
        self.last_tick = self.clock()
        await self.session.step(self.socket)
        self.windows.sample(self.clock(), _holding(self.session, self.gateway.fresh))

    async def _idle(self, until: float) -> None:
        """Tick through stretches without game state, where the bridge records no control."""
        while self.session.connected and self.last_tick + TICK_SECONDS < until:
            self.last_tick += TICK_SECONDS
            self.replayed.now = self.last_tick
            if self.gateway.fresh is None:
                await self._tick()

    async def _receive(self, message: dict) -> None:
        self.socket.frames.append(json.dumps(message))
        await self.session.receive(self.socket)

    async def _feed(self, kind: str, data: dict) -> None:
        if kind == "snapshot":
            # Protocol 5 only added fields, so a protocol 4 snapshot reads as one without
            # them. Protocol 6 has no human_override: the human could take the Pod with F8.
            # Protocol 7 added whether each Pod is ready, and the feedback for a switch.
            # Protocol 8 added the taunt, the use of a recovery item, the partner's style,
            # what a scan finds, fishing, the self-destruct and berserk mode, which hits and
            # kills were those of a program, and what the bridge needs to answer a dialogue
            # choice.
            # Protocol 9 has no feedback for reel_in, which Neuro had for fishing. Protocols 10
            # and 11 only added fields.
            if data.get("protocol") in (4, 5, 6, 7, 8, 9, 10):
                data = {**data, "protocol": PROTOCOL}
                self.taken += data.pop("human_override", False)
                data["pod_feedback"] = {
                    key: value for key, value in (data.get("pod_feedback") or {}).items()
                    if not key.startswith("reel_")
                }
            try:
                snapshot = Snapshot.model_validate(data)
            except ValidationError as error:
                raise ValueError(
                    f"The current bridge cannot read snapshot {data.get('seq')} of this "
                    f"recording (protocol {data.get('protocol')}): {error}"
                ) from error
            self.gateway.take(snapshot)
            self.snapshots.append(self.clock())
            self.unrecorded |= Snapshot.model_fields.keys() - snapshot.model_fields_set
            self.unrecorded |= {
                f"incoming.{name}"
                for name in Incoming.model_fields.keys() - snapshot.incoming.model_fields_set
            }
            self.unrecorded |= {
                f"enemies.{name}"
                for enemy in snapshot.enemies
                for name in Enemy.model_fields.keys() - enemy.model_fields_set - {"paused"}
            }
            hp, maximum = snapshot.player_hp, snapshot.player_max_hp
            if (snapshot.mode in PLAY_MODES and hp and maximum and hp < CRITICAL_HP * maximum
                    and snapshot.recovery_items is None):
                self.low_hp_unknown_items += 1
        elif kind == "control_attempt":
            # The bridge writes one per pass over fresh game state, so this is its own pace.
            # Releasing the Pod after a disconnect writes one too.
            if self.session.connected:
                await self._tick()
        elif kind == "adapter_event":
            self.gateway.events.append(data)
        elif kind == "adapter_connection":
            if data["state"] == "connected":
                self.gateway.connect()
            elif data["state"] == "disconnected":
                self.gateway.disconnect()
        elif kind == "ws_connection":
            if data["state"] == "connected":
                self.last_tick = self.clock()
                await self.session.greet(self.socket)
            elif self.session.connected:
                await self.session.release()
        elif kind == "backend_message":
            await self._receive(data)
        elif kind == "in":
            self.incoming += 1
            if not self.drop_actions:
                await self._act(data)

    async def _act(self, message: dict) -> None:
        """Send one recorded action, as the action it is today."""
        action = message.get("data")
        if isinstance(action, dict) and action.get("name") == "reel_in":
            self.reeled += 1
            return
        self.injected += 1
        new = None
        if isinstance(action, dict) and isinstance(action.get("id"), str):
            new = translated(action.get("name"), action.get("data"))
        if new is not None:
            self.translated[action["name"]] += 1
            name, args = new
            data = {"id": action["id"], "name": name}
            if args is not None:
                data["data"] = json.dumps(args)
            message = {**message, "data": data}
        await self._receive(message)

    async def run(self) -> None:
        for row in _rows(self.files):
            now = row["t"]
            if self.start is None:
                self.start = now
            await self._idle(now)
            self.replayed.now = self.recorded.now = now
            self.recorded.write(row["kind"], row["data"])
            await self._feed(row["kind"], row["data"])

    # Results ---------------------------------------------------------------

    def notes(self) -> list[str]:
        notes = []
        if not self.snapshots:
            return ["No game state was recorded, so rates, fights and windows are empty."]
        if self.dropped:
            notes.append(f"The recorder dropped events, so this replay has gaps: {self.dropped}.")
        if self.unrecorded:
            notes.append(
                "The recording predates these snapshot fields, so the bridge saw their "
                f"defaults: {', '.join(sorted(self.unrecorded))}."
            )
        if self.taken:
            notes.append(
                f"The human had taken the Pod with F8 in {self.taken} of {len(self.snapshots)} "
                "snapshots. The replay leaves it with Neuro then."
            )
        if self.drop_actions:
            notes.append(
                "Neuro's recorded actions were dropped: the gun stays off, and the first "
                "force stays unanswered, which holds back every later one on that connection. "
                "The recorded game state still shows what the Pod did on her actions."
            )
        if self.translated and not self.drop_actions:
            notes.append(
                "The recording has actions or target rules that no longer exist. Its "
                + ", ".join(f"{count} {name}" for name, count in sorted(self.translated.items()))
                + " actions were replayed as pod_target, pod_fire and pod_status, with the "
                "rule locked for attackers, nearest and weakest, so their results are worded "
                "differently and the replayed gun can aim at another hostile than the recorded "
                "one. Two things the old actions did are not replayed: after a pod_focus under "
                "the order hold the gun stays on when its enemy is gone, and the order hold "
                "does not drop a picked enemy."
            )
        if self.reeled and not self.drop_actions:
            notes.append(
                f"{self.reeled} reel_in actions are left out, because fishing is the human's now. "
                "What Neuro reeled in is told as the human's catch."
            )
        if self.low_hp_unknown_items:
            notes.append(
                f"{self.low_hp_unknown_items} snapshots under 25% HP do not say how many "
                "recovery items were left; they are missing from the 'in stock' window."
            )
        flipped = sum(
            change["recorded"]["success"] != change["replayed"]["success"]
            for change in self._actions()["answered_differently"]
        )
        if flipped:
            notes.append(
                f"{flipped} recorded actions succeeded on one bridge and failed on the other. "
                "After each of them the replayed bridge holds a different Pod setting than the "
                "recorded game state shows."
            )
        if "recovery_by_size" in self.unrecorded:
            notes.append(
                "Protocol 4 snapshots carry one combined count of recovery items. Stock per item "
                "size and of any other item is not recorded, so windows for it cannot be measured."
            )
        return notes

    def _actions(self) -> dict:
        """Whether the current bridge answered the recorded actions as the recorded one did."""
        def outcomes(log: _Log) -> dict[str, dict]:
            return {
                row["data"]["id"]: row["data"]
                for row in log.rows
                if row["kind"] == "action_execute"
            }

        before, after = outcomes(self.recorded), outcomes(self.replayed)
        changed = [
            {
                "name": old["name"],
                "args": old["args"],
                "recorded": {key: old[key] for key in ("success", "message")},
                "replayed": {key: after[action_id][key] for key in ("success", "message")},
            }
            for action_id, old in before.items()
            if action_id in after
            and any(old[key] != after[action_id][key] for key in ("success", "message"))
        ]
        return {
            "recorded": self.incoming,
            "injected": self.injected,
            "translated": dict(sorted(self.translated.items())),
            "answered_differently": changed,
        }

    def report(self) -> dict:
        seconds = self.snapshots[-1] - self.snapshots[0] if self.snapshots else 0.0
        start = self.start or 0.0
        windows = {
            name: [[round(at - start, 2) for at in window] for window in windows]
            for name, windows in self.windows.finish().items()
        }
        return {
            "schema": 1,
            "options": {
                "human": self.human,
                "provoke": self.provoke,
                "program_kit": self.program_kit,
                "movement_programs": self.movement_programs,
                "actions": "dropped" if self.drop_actions else "injected",
            },
            "minutes": round(seconds / 60, 2),
            "snapshots": len(self.snapshots),
            "replay": summarize(self.replayed.rows, seconds, start),
            "recording": summarize(self.recorded.rows, seconds, start),
            "actions": self._actions(),
            "windows": windows,
            "notes": self.notes(),
        }

    def messages(self) -> list[dict]:
        """Everything Neuro would have received, in order."""
        return _messages(self.replayed.rows, self.start or 0.0)


def _context_type(message: str, kind: str | None) -> str:
    if kind and "." in kind:
        name = kind.removeprefix("context.").split(".")[0]
        return KEY_TYPES.get(name, name.replace("_", " "))
    if kind in KIND_TYPES:
        return KIND_TYPES[kind]
    return next((name for name, lead in LEAD_TYPES if re.match(lead, message)), "other events")


def _force_kind(query: str) -> str:
    old = next((kind for kind, text in OLD_FORCES.items() if query.startswith(text)), None)
    return old or ("rescue" if " is in danger " in query else "other")


def _messages(rows: list[dict], start: float) -> list[dict]:
    result = []
    context = force = None
    for row in rows:
        # A delivery is written right after the message it describes.
        if row["kind"] == "context_delivery" and context is not None:
            context["type"] = _context_type(context["data"]["message"], row["data"]["kind"])
            context = None
        elif row["kind"] == "force_delivery" and force is not None:
            force["type"] = row["data"]["kind"]
            force = None
        if row["kind"] != "out":
            continue
        command, data = row["data"]["command"], row["data"].get("data") or {}
        message = {"t": round(row["t"] - start, 2), "command": command}
        if command == "context":
            message["type"] = _context_type(data["message"], None)
            context = message
        elif command == "actions/force":
            message["type"] = _force_kind(data["query"])
            force = message
        elif command == "speech/started":
            message["type"] = STORY
        message["data"] = data
        result.append(message)
    return result


def _fights(rows: list[dict], messages: list[dict], start: float) -> tuple[list[dict], int]:
    """Finished fights with what Neuro heard during each, and the number left unfinished."""
    spans, begun, unfinished = [], None, 0
    for row in rows:
        if row["kind"] != "game_events":
            continue
        at = round(row["t"] - start, 2)
        for event in row["data"]["events"]:
            if event == "EncounterStarted":
                unfinished += begun is not None
                begun = at
            elif event == "EncounterEnded" and begun is not None:
                spans.append((begun, at))
                begun = None
    unfinished += begun is not None
    fights = []
    for index, (begin, end) in enumerate(spans):
        until = end + FIGHT_TAIL_SECONDS
        if index + 1 < len(spans):
            until = min(until, spans[index + 1][0])
        during = [m for m in messages if begin <= m["t"] < until]
        heard = [m for m in during if m["command"] == "context"]
        story = [m for m in heard if m["type"] == STORY]
        # One message holds several lines, under a header.
        lines = sum(m["data"]["message"].count("\n") for m in story)
        fights.append(
            {
                "start": begin,
                "seconds": round(end - begin, 2),
                "messages": len(heard) - len(story),
                "story_dialogue": lines + sum(m["command"] == "speech/started" for m in during),
            }
        )
    return fights, unfinished


def summarize(rows: list[dict], seconds: float, start: float) -> dict:
    """Metrics over one stream of bridge records, whether recorded or replayed."""
    messages = _messages(rows, start)
    contexts = [m for m in messages if m["command"] == "context"]
    minutes = seconds / 60

    def rate(value: float) -> float | None:
        return round(value / minutes, 2) if minutes else None

    counts: Counter = Counter()
    chars: Counter = Counter()
    for message in contexts:
        counts[message["type"]] += 1
        chars[message["type"]] += len(message["data"]["message"])
    total = sum(chars.values())
    lines = [m for m in messages if m["command"] == "speech/started"]
    ended = {m["data"]["id"] for m in messages if m["command"] == "speech/ended"}
    # What Neuro is given of a line: who speaks and what they say.
    spoken = sum(len(m["data"]["speaker"]) + len(m["data"].get("text") or "") for m in lines)
    loud = sum(not message["data"].get("silent", True) for message in contexts)
    fights, unfinished = _fights(rows, messages, start)
    forces = Counter(m["type"] for m in messages if m["command"] == "actions/force")
    other = {
        "force": sum(
            len(m["data"].get("state") or "") + len(m["data"]["query"])
            for m in messages
            if m["command"] == "actions/force"
        ),
        "action result": sum(
            len(m["data"].get("message") or "")
            for m in messages
            if m["command"] == "action/result"
        ),
        "action description": sum(
            len(action.get("description") or "")
            for m in messages
            if m["command"] == "actions/register"
            for action in m["data"]["actions"]
        ),
    }
    return {
        "context": {
            "messages": len(contexts),
            "chars": total,
            "chars_per_minute": rate(total),
            "loud": loud,
            "loud_per_minute": rate(loud),
            "by_type": {
                name: {
                    "messages": counts[name],
                    "chars": size,
                    "chars_per_minute": rate(size),
                    "share": round(size / total, 4) if total else 0.0,
                }
                for name, size in sorted(chars.items(), key=lambda item: (-item[1], item[0]))
            },
        },
        "speech": {
            "lines": len(lines),
            # A line stays open on Neuro's side only until its connection closes.
            "never_ended": sum(m["data"]["id"] not in ended for m in lines),
            "chars": spoken,
            "chars_per_minute": rate(spoken),
        },
        "total": {"chars": total + spoken, "chars_per_minute": rate(total + spoken)},
        "other_text": {
            name: {"chars": size, "chars_per_minute": rate(size)} for name, size in other.items()
        },
        "forces": dict(sorted(forces.items())),
        "commands": dict(sorted(Counter(m["command"] for m in messages).items())),
        "fights": {
            "count": len(fights),
            "unfinished": unfinished,
            "median_seconds": median(f["seconds"] for f in fights) if fights else None,
            "median_messages": median(f["messages"] for f in fights) if fights else None,
            "max_messages": max((f["messages"] for f in fights), default=None),
            "max_messages_short": max(
                (f["messages"] for f in fights if f["seconds"] < SHORT_FIGHT_SECONDS), default=None
            ),
            "list": fights,
        },
    }


def _cell(value) -> str:
    if value is None:
        return "-"
    return f"{value:,.1f}" if isinstance(value, float) else f"{value:,}"


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|---" * len(header) + "|"]
    lines += [
        "| " + " | ".join(v if isinstance(v, str) else _cell(v) for v in row) + " |" for row in rows
    ]
    return lines + [""]


def _types(side: dict, minutes: float) -> dict[str, dict]:
    """Text by type over context and speech: a spoken line is story dialogue."""
    types = {name: dict(row) for name, row in side["context"]["by_type"].items()}
    speech = side["speech"]
    if speech["lines"]:
        story = types.setdefault(STORY, {"messages": 0, "chars": 0})
        story["messages"] += speech["lines"]
        story["chars"] += speech["chars"]
        story["chars_per_minute"] = round(story["chars"] / minutes, 2) if minutes else None
    return types


def markdown(report: dict) -> str:
    new, old = report["replay"], report["recording"]
    lines = [f"# Replay of {report['minutes']} minutes of game state", ""]
    lines += _table(
        ["Measure", "Replay", "Recording"],
        [
            ["Context messages", new["context"]["messages"], old["context"]["messages"]],
            ["Context characters a minute", new["context"]["chars_per_minute"],
             old["context"]["chars_per_minute"]],
            ["Spoken lines", new["speech"]["lines"], old["speech"]["lines"]],
            ["Spoken lines never ended", new["speech"]["never_ended"],
             old["speech"]["never_ended"]],
            ["Speech characters a minute", new["speech"]["chars_per_minute"],
             old["speech"]["chars_per_minute"]],
            ["Context and speech characters a minute", new["total"]["chars_per_minute"],
             old["total"]["chars_per_minute"]],
        ]
        + [
            [f"{name.capitalize()} characters a minute",
             new["other_text"][name]["chars_per_minute"],
             old["other_text"][name]["chars_per_minute"]]
            for name in new["other_text"]
        ]
        + [
            ["Loud messages", new["context"]["loud"], old["context"]["loud"]],
            ["Loud messages a minute", new["context"]["loud_per_minute"],
             old["context"]["loud_per_minute"]],
            ["Finished fights", new["fights"]["count"], old["fights"]["count"]],
            ["Unfinished fights", new["fights"]["unfinished"], old["fights"]["unfinished"]],
            ["Median fight, seconds", new["fights"]["median_seconds"],
             old["fights"]["median_seconds"]],
            ["Messages per fight without story dialogue, median",
             new["fights"]["median_messages"], old["fights"]["median_messages"]],
            ["Messages per fight without story dialogue, most",
             new["fights"]["max_messages"], old["fights"]["max_messages"]],
            ["The same, in a fight under 30 s",
             new["fights"]["max_messages_short"], old["fights"]["max_messages_short"]],
        ]
        + [
            [f"Forces: {kind}", new["forces"].get(kind, 0), old["forces"].get(kind, 0)]
            for kind in sorted(new["forces"].keys() | old["forces"].keys())
        ],
    )
    now_types, then_types = _types(new, report["minutes"]), _types(old, report["minutes"])
    types = {**then_types, **now_types}
    empty = {"messages": 0, "chars": 0, "chars_per_minute": 0.0}
    body = []
    for name in sorted(types, key=lambda name: (-types[name]["chars"], name)):
        now = now_types.get(name, empty)
        then = then_types.get(name, empty)
        change = f"{now['chars'] / then['chars'] - 1:+.1%}" if then["chars"] else "new"
        body.append([name, now["messages"], now["chars_per_minute"], now["chars"],
                     then["chars"], change])
    lines += _table(
        ["Message type", "Messages", "Chars a minute", "Chars", "Recorded chars", "Change"], body
    )
    body = []
    for name, windows in report["windows"].items():
        lengths = [end - begin for begin, end in windows]
        body.append([name, len(windows), sum(lengths), float(median(lengths)), max(lengths)])
    lines += _table(["Window", "Times", "Total s", "Median s", "Longest s"], body)
    actions = report["actions"]
    flipped = sum(
        change["recorded"]["success"] != change["replayed"]["success"]
        for change in actions["answered_differently"]
    )
    lines.append(
        f"Recorded actions: {actions['recorded']}, of them translated from the old names: "
        f"{sum(actions['translated'].values())}. Injected: {actions['injected']}. "
        f"Answered differently: {len(actions['answered_differently'])}, "
        f"of them with another outcome: {flipped}."
    )
    lines += [f"\n{note}" for note in report["notes"]]
    return "\n".join(lines) + "\n"


def write_replay(
    path: Path,
    out: Path | None = None,
    *,
    human: str | None = None,
    provoke: bool = True,
    drop_actions: bool = False,
) -> str:
    """Replay a recording, write its results, and return the readable table."""
    replay = Replay(path, human=human, provoke=provoke, drop_actions=drop_actions)
    asyncio.run(replay.run())
    report = replay.report()
    text = markdown(report)
    out = out or path / "replay"
    out.mkdir(parents=True, exist_ok=True)
    lines = (json.dumps(m, ensure_ascii=False) + "\n" for m in replay.messages())
    (out / "messages.jsonl").write_text("".join(lines), encoding="utf-8")
    (out / "metrics.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (out / "metrics.md").write_text(text, encoding="utf-8")
    return text
