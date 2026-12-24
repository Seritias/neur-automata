"""What Neuro reads: an introduction, game events, combat status and unspoken text."""

import math
import re
from collections import deque
from dataclasses import dataclass, field
from itertools import count

from .controller import DEFAULT_HUMAN, Controller
from .models import Dialogue, Enemy, ObjectiveMarker, Snapshot
from .neuro_text import phrase, phrases, plural
from .world import (
    AimChanged,
    AreaChanged,
    Barrage,
    BossHealth,
    Destroyed,
    EncounterEnded,
    EncounterStarted,
    Event,
    FastTravelled,
    FocusEnded,
    GameStarted,
    LevelUp,
    ModeChanged,
    ObjectiveChanged,
    OverrideChanged,
    PerfectDodge,
    PlayerDied,
    PlayerHurt,
    PodSwitched,
    ProgramReady,
    ProgramResult,
    QuestNotice,
    Reinforcements,
    Revived,
    ShotsMissing,
    WorldTracker,
    hostile,
    hostiles,
    nearby,
    notable,
    scope_of,
    shootable,
)

EVENT_BATCH_SECONDS = 1.5
MINOR_BATCH_SECONDS = 5.0
STATUS_SECONDS = 20.0
SURROUNDINGS_SECONDS = 45.0
DIALOGUE_SECONDS = 5.0
# Loot is background colour: one quiet line now and then, never a stream.
PICKUP_SECONDS = 20.0
MESSAGE_LIMIT = 1200


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def intro(human: str, *, provoke: bool = False) -> str:
    lines = [phrase("intro.opening", human=human, Human=sentence(human))]
    if provoke:
        lines.append(phrase("intro.pod_engage"))
    lines.append(phrase("intro.closing", Human=sentence(human)))
    return "\n".join(lines)


@dataclass(frozen=True)
class PendingDialogue:
    key: tuple[str, str]
    text: str


@dataclass(frozen=True)
class ContextMessage:
    text: str
    silent: bool = True
    scope: tuple[str, str] | None = None
    # Native IDs of creatures this message showed to Neuro.
    disclosed: tuple[str, ...] = ()
    dialogue_keys: tuple[tuple[str, str], ...] = ()
    event_keys: tuple[int, ...] = ()
    kind: str = "event"


@dataclass
class _Pending:
    key: int
    session: str
    event: Event
    at: float


@dataclass
class _Lines:
    lines: list[str] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)


# Voice and subtitle IDs end in a speaker code; the adapter passes it through.
SPEAKERS = {
    "a2b": "2B", "a9s": "9S", "a2": "A2", "pod": "Pod", "pod042": "Pod 042",
    "pod153": "Pod 153", "op60": "Operator 6O", "op210": "Operator 21O",
    "cmd": "Commander", "adam": "Adam", "eve": "Eve", "pascal": "Pascal",
    "ane": "Anemone", "eml": "Emil", "jackas": "Jackass", "dbl": "Devola",
    "ppl": "Popola", "girlA": "Red Girl", "girlB": "Red Girl", "girls": "Red Girls",
    "prst": "Machine priest", "prsts": "Machine priests", "robo": "Machine",
    "smachine": "Machine", "core": "Machine", "plato": "Machine",
    # Generic voice sets: n02 is the stock machine voice (forest and village
    # machines alike), not the character No. 2.
    "n02": "Machine", "villager": "Villager", "resi": "Resistance member",
    "resiman": "Resistance member",
    "n4": "No. 4", "sku": "Resource Recovery Unit", "man": "Narrator",
    "yall": "Everyone", "bys": "Androids", "announce": "Announcement",
    # On-screen captions and titles have no speaker.
    "telo": "", "ttl": "", "vw": "",
}


def speaker_name(raw: str) -> str:
    raw = clean(raw, 50)
    if raw in SPEAKERS:
        return SPEAKERS[raw]
    unit = re.fullmatch(r"a(\d{1,2}[a-z])", raw)
    if unit:
        return unit.group(1).upper()  # YoRHa units such as a1d -> 1D
    # Unknown short lowercase codes are IDs, not names.
    return "" if raw.isascii() and raw.islower() and len(raw) <= 10 else raw


def spoken(line: Dialogue) -> bool:
    """Whether a line goes to Neuro as a speech message instead of as context.

    The snapshot does not say whether a line has a voice. A line with a speaker
    counts as spoken; captions, titles and the player's dialogue choice do not.
    """
    return not line.choice and bool(speaker_name(line.speaker))


def marker_text(marker: ObjectiveMarker | None, player: str) -> str:
    """Where the objective marker is, in words the human can act on."""
    if marker is None:
        return ""
    if marker.radius and marker.distance <= marker.radius:
        return phrase("status.marker.inside", player=player)
    if marker.distance < 10:
        text = phrase("status.marker.close")
    else:
        step = 10 if marker.distance < 200 else 50
        metres = round(marker.distance / step) * step
        if marker.ahead is not None and marker.right is not None:
            angle = math.degrees(math.atan2(marker.right, marker.ahead)) % 360
            direction = phrases("status.marker.direction")[str(round(angle / 45) % 8 * 45)]
            text = phrase("status.marker.far_direction", metres=metres, direction=direction)
        else:
            text = phrase("status.marker.far", metres=metres)
    if marker.up > 8:
        text += phrase("status.marker.above")
    elif marker.up < -8:
        text += phrase("status.marker.below")
    return text


def clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def hp_text(hp: int | None, max_hp: int | None) -> str:
    if hp is None:
        return phrase("status.health.unknown")
    if max_hp is not None:
        return phrase("status.health.known", hp=hp, max_hp=max_hp)
    return phrase("status.health.no_maximum", hp=hp)


class Narrator:
    """Bound both the outgoing text and the memory retained by this process."""

    def __init__(
        self,
        tracker: WorldTracker,
        *,
        human: str = DEFAULT_HUMAN,
        provoke: bool = False,
    ):
        self.tracker = tracker
        self.aliases = tracker.aliases
        self.human = human
        self.provoke = provoke
        self._keys = count(1)
        self.events: deque[_Pending] = deque(maxlen=48)
        self.last_status = -1e9
        self.status_signature: tuple | None = None
        self.last_surroundings = -1e9
        self.surroundings_seen: set[str] = set()
        self.surroundings_scope: tuple[str, str] | None = None
        self.disclosed_scope: tuple[str, str] | None = None
        self.disclosed: set[str] = set()
        # Dialogue nobody speaks, and pickups. Spoken lines are speech.py's.
        self.seen: deque[tuple[str, str]] = deque(maxlen=512)
        self.pending: deque[PendingDialogue] = deque(maxlen=32)
        self.pickups: deque[PendingDialogue] = deque(maxlen=32)
        self.last_pickups = -100.0
        self.last_dialogue = -100.0
        self.dialogue_session: str | None = None

    # Rendering ---------------------------------------------------------------

    def label(self, enemy: Enemy) -> str:
        return self.aliases.label(enemy)

    def row(self, enemy: Enemy, snapshot: Snapshot, controller: Controller) -> str:
        parts = [
            phrase(
                "status.row.health",
                health=hp_text(enemy.hp, enemy.max_hp),
                distance=round(enemy.distance),
            )
        ]
        if enemy.level is not None:
            parts.append(phrase("status.row.level", level=enemy.level))
        if enemy.boss:
            parts.append(phrase("status.row.boss"))
        player = snapshot.player or phrase("names.player")
        if enemy.attacking_player:
            parts.append(phrase("status.row.attacking", player=player))
        if enemy.ally:
            parts.append(phrase("status.row.ally", player=player))
        elif enemy.hostile is False:
            parts.append(
                phrase("status.row.animal" if self._animal(enemy) else "status.row.peaceful")
            )
        elif not hostile(enemy):
            parts.append(
                phrase("status.row.animal" if self._animal(enemy) else "status.row.not_fighting")
            )
        if enemy.id == snapshot.human_target:
            parts.append(phrase("status.row.lock_on", human=self.human))
        if enemy.id == controller.current_target:
            parts.append(phrase("status.row.pod_target"))
        if not enemy.targetable:
            parts.append(phrase("status.row.untargetable"))
        elif enemy.visible is False:
            parts.append(phrase("status.row.out_of_sight"))
        if enemy.shielded:
            parts.append(phrase("status.row.shielded"))
        return phrase(
            "status.row.row",
            target=self.label(enemy),
            parts=phrase("status.row.separator").join(parts),
        )

    def _credit(self, event: Destroyed) -> str:
        if event.finisher == "neuro":
            return phrase("context.destroyed.finished_by_pod")
        if event.neuro_target and event.finisher == "human":
            return phrase("context.destroyed.target_finished_by_human", human=self.human)
        return phrase("context.destroyed.target") if event.neuro_target else ""

    @staticmethod
    def _animal(enemy: Enemy) -> bool:
        return enemy.kind == "wildlife"

    def _ranked(self, snapshot: Snapshot, controller: Controller) -> list[Enemy]:
        def key(enemy: Enemy):
            return (
                enemy.id != controller.current_target,
                enemy.id != controller.focus,
                not enemy.attacking_player,
                enemy.id != snapshot.human_target,
                enemy.distance,
            )

        return sorted(hostiles(snapshot), key=key)

    def order_line(self, snapshot: Snapshot, controller: Controller) -> str:
        if not controller.ordered:
            return phrase("status.order.none")
        order = controller.describe()
        shooting = limit = ""
        target = next((e for e in snapshot.enemies if e.id == controller.current_target), None)
        if target is not None and target.id != controller.focus:
            shooting = phrase("status.order.shooting", target=self.label(target))
        if snapshot.mode == "flight" and snapshot.capabilities.fire:
            limit = phrase("status.order.flight", human=self.human)
        elif snapshot.capabilities.fire and not snapshot.capabilities.independent_target:
            limit = phrase("status.order.shared_aim", human=self.human)
        return phrase("status.order.given", order=order, shooting=shooting, limit=limit)

    def table(
        self, snapshot: Snapshot, controller: Controller, rows: int = 6
    ) -> tuple[list[str], list[str]]:
        ranked = self._ranked(snapshot, controller)
        shown = ranked[:rows]
        lines = [self.row(enemy, snapshot, controller) for enemy in shown]
        if len(ranked) > rows:
            lines.append(phrase("status.more_hostiles", count=len(ranked) - rows))
        return lines, [enemy.id for enemy in shown]

    def status(
        self, snapshot: Snapshot, controller: Controller, *, full: bool = False
    ) -> tuple[str, list[str]]:
        """A complete picture for forced decisions and periodic combat updates."""
        level = items = ""
        if full and snapshot.player_level is not None:
            level = phrase("status.player_level", level=snapshot.player_level)
        if full and snapshot.recovery_items is not None:
            count_ = snapshot.recovery_items
            items = plural("status.player_items", count_, count=count_)
        lines = [
            phrase(
                "status.player",
                player=snapshot.player or phrase("names.player_first"),
                health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                level=level,
                items=items,
            )
        ]
        if full and snapshot.partner is not None:
            mate = snapshot.partner
            lines.append(
                phrase("status.partner", name=mate.name, health=hp_text(mate.hp, mate.max_hp))
            )
        # Objective changes are announced as they happen; only decisions repeat it.
        if full and snapshot.objective:
            objective = clean(snapshot.objective, 160)
            where = marker_text(
                snapshot.objective_marker, snapshot.player or phrase("names.player")
            )
            lines.append(
                phrase("status.objective_where", objective=objective, where=where)
                if where
                else phrase("status.objective", objective=objective)
            )
        if full and snapshot.access_point is not None:
            where = marker_text(snapshot.access_point.model_copy(update={"radius": 0}), "")
            lines.append(phrase("status.access_point", where=where))
        rows, shown = self.table(snapshot, controller, rows=8 if full else 5)
        if rows:
            lines.append(phrase("status.hostiles"))
            lines += rows
        else:
            lines.append(phrase("status.no_hostiles"))
        if full:
            calm = sorted(
                (e for e in snapshot.enemies if nearby(e) and not hostile(e)),
                key=lambda e: e.distance,
            )[:3]
            if calm:
                lines.append(phrase("status.not_hostile"))
                for enemy in calm:
                    lines.append(self.row(enemy, snapshot, controller))
                    shown.append(enemy.id)
        lines.append(self.order_line(snapshot, controller))
        # Periodic updates leave it out: Pod switches are announced as they happen.
        if full and snapshot.pod and snapshot.mode != "flight":
            kind = phrases("status.pod_kind").get(
                snapshot.pod, phrase("status.selected_pod_unknown")
            )
            lines.append(phrase("status.selected_pod", pod=snapshot.pod, kind=kind))
        if snapshot.capabilities.program:
            lines.append(
                phrase(
                    "status.program.ready" if snapshot.program_ready else "status.program.cooling",
                    program=clean(snapshot.program_name, 40),
                )
            )
        return self._bounded(lines), shown

    @staticmethod
    def _bounded(lines: list[str]) -> str:
        text = ""
        for line in lines:
            candidate = f"{text}\n{line}" if text else line
            if len(candidate) > MESSAGE_LIMIT:
                break
            text = candidate
        return text

    def _event_lines(
        self, events: list[Event], snapshot: Snapshot, controller: Controller
    ) -> tuple[_Lines, bool]:
        out = _Lines()
        loud = False
        player = snapshot.player or phrase("names.player")
        focus_destroyed = {
            e.enemy.id for e in events if isinstance(e, FocusEnded) and e.reason == "destroyed"
        }
        destroyed = [
            e for e in events if isinstance(e, Destroyed) and e.enemy.id not in focus_destroyed
        ]
        gone = {e.enemy.id for e in events if isinstance(e, Destroyed)} | focus_destroyed
        for event in events:
            if isinstance(event, GameStarted):
                where = ""
                if event.location:
                    where = phrase("context.game_started.where", location=event.location)
                out.lines.append(
                    phrase(
                        "context.game_started.switched"
                        if event.switched
                        else "context.game_started.first",
                        human=self.human,
                        player=event.player,
                        where=where,
                        health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                    )
                )
            elif isinstance(event, EncounterStarted):
                count_ = len(event.hostiles)
                big = [e for e in event.hostiles if notable(e)]
                loud |= count_ >= 4 or bool(big)
                out.lines.append(
                    plural(
                        "context.combat_started",
                        count_,
                        count=count_,
                        player=player,
                        health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                    )
                )
                rows, shown = self.table(snapshot, controller)
                out.lines += rows
                out.shown += shown
                out.lines.append(self.order_line(snapshot, controller))
            elif isinstance(event, Reinforcements):
                current = {e.id: e for e in snapshot.enemies}
                fresh = [current.get(e.id, e) for e in event.hostiles][:4]
                loud |= any(notable(e) for e in fresh)
                out.lines.append(
                    phrase(
                        "context.reinforcements.line",
                        hostiles=phrase("context.reinforcements.separator").join(
                            phrase(
                                "context.reinforcements.hostile",
                                target=self.label(e),
                                health=hp_text(e.hp, e.max_hp),
                                distance=round(e.distance),
                            )
                            for e in fresh
                        ),
                    )
                )
                out.shown += [e.id for e in fresh]
            elif isinstance(event, FocusEnded):
                reason = phrases("context.focus_ended.reason")[event.reason]
                loud |= event.reason == "destroyed" and notable(event.enemy)
                out.lines.append(
                    phrase(
                        "context.focus_ended.line",
                        target=self.label(event.enemy),
                        reason=reason,
                        order=controller.strategy,
                    )
                )
            elif isinstance(event, ShotsMissing):
                out.lines.append(
                    phrase(
                        "context.shots_missing.focus"
                        if event.focus
                        else "context.shots_missing.other",
                        target=self.label(event.enemy),
                    )
                )
            elif isinstance(event, EncounterEnded):
                text = phrase(
                    "context.combat_over.line",
                    player=snapshot.player or phrase("names.player_first"),
                    health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                )
                if event.destroyed and snapshot.mode == "flight":
                    # The flight unit fires where the human steers, so it has no target of hers.
                    text += plural(
                        "context.combat_over.destroyed_in_flight",
                        event.destroyed,
                        count=event.destroyed,
                    )
                elif event.destroyed:
                    text += plural(
                        "context.combat_over.destroyed",
                        event.destroyed,
                        count=event.destroyed,
                        by_pod=event.by_neuro,
                    )
                if event.intercept_shots:
                    text += plural(
                        "context.combat_over.intercepted",
                        event.intercept_shots,
                        shots=event.intercept_shots,
                        player=snapshot.player or phrase("context.combat_over.unnamed_player"),
                    )
                out.lines.append(text)
            elif isinstance(event, BossHealth):
                if event.enemy.id in gone:
                    continue  # it died in this batch; its kill is the news
                loud |= event.percent == 10
                state = phrases("context.boss_health.state")[str(event.percent)]
                out.lines.append(
                    phrase(
                        "context.boss_health.line",
                        target=self.label(event.enemy),
                        state=state,
                        hp=event.enemy.hp,
                        max_hp=event.enemy.max_hp,
                    )
                )
            elif isinstance(event, Barrage):
                loud = True
                if event.shooter:
                    text = phrase(
                        "context.barrage.from_enemy",
                        target=self.label(event.shooter),
                        player=player,
                    )
                else:
                    text = phrase("context.barrage.from_unknown", player=player)
                if event.unstoppable:
                    text += phrase(
                        "context.barrage.shooting_some"
                        if controller.shoots_down_fire
                        else "context.barrage.not_shooting_some",
                        shots=event.shots,
                        unstoppable=event.unstoppable,
                    )
                else:
                    text += phrase(
                        "context.barrage.shooting"
                        if controller.shoots_down_fire
                        else "context.barrage.not_shooting",
                        shots=event.shots,
                    )
                out.lines.append(text)
                if event.shooter:
                    out.shown.append(event.shooter.id)
            elif isinstance(event, PlayerHurt):
                loud |= event.critical
                text = phrase(
                    "context.hurt.danger" if event.critical else "context.hurt.hurt",
                    player=player,
                    hp=event.hp,
                    max_hp=event.max_hp,
                )
                if event.by:
                    text += phrase("context.hurt.by", target=self.label(event.by))
                out.lines.append(text)
            elif isinstance(event, PlayerDied):
                loud = True
                text = phrase("context.fallen", player=player)
                if event.by:
                    text += phrase("context.fallen_by", target=self.label(event.by))
                out.lines.append(text)
            elif isinstance(event, Revived):
                out.lines.append(
                    phrase("context.revived_in", player=event.player, location=event.location)
                    if event.location
                    else phrase("context.revived", player=event.player)
                )
            elif isinstance(event, ObjectiveChanged):
                where = marker_text(snapshot.objective_marker, player)
                objective = clean(event.text, 200)
                out.lines.append(
                    phrase("context.objective_where", objective=objective, where=where)
                    if where
                    else phrase("context.objective", objective=objective)
                )
            elif isinstance(event, AreaChanged):
                out.lines.append(
                    phrase("context.area", player=player, location=clean(event.location, 80))
                )
            elif isinstance(event, FastTravelled):
                out.lines.append(
                    phrase(
                        "context.fast_travel_to",
                        player=player,
                        destination=clean(event.destination, 80),
                    )
                    if event.destination
                    else phrase("context.fast_travel", player=player)
                )
            elif isinstance(event, OverrideChanged):
                loud = True
                if event.on:
                    out.lines.append(phrase("context.override_on", Human=sentence(self.human)))
                else:
                    out.lines.append(
                        phrase(
                            "context.override_off",
                            Human=sentence(self.human),
                            order=controller.describe(),
                        )
                    )
            elif isinstance(event, PodSwitched):
                kind = phrases("status.pod_kind").get(
                    event.pod, phrase("context.pod_switched_unknown")
                )
                out.lines.append(
                    phrase("context.pod_switched", player=player, pod=event.pod, kind=kind)
                )
            elif isinstance(event, ModeChanged):
                if event.mode == "flight":
                    out.lines.append(
                        phrase("context.flight_entered", player=player, human=self.human)
                        if event.entered
                        else phrase("context.flight_left", player=player)
                    )
                else:
                    out.lines.append(
                        phrase(
                            "context.hacking_entered"
                            if event.entered
                            else "context.hacking_left",
                            player=player,
                        )
                    )
            elif isinstance(event, AimChanged):
                if event.independent:
                    out.lines.append(phrase("context.aim_independent", player=player))
                else:
                    out.lines.append(
                        phrase("context.aim_shared", player=player, human=self.human)
                    )
            elif isinstance(event, ProgramResult):
                out.lines.append(event.message)
            elif isinstance(event, ProgramReady):
                # The batch goes out up to 1.5 s later; say it only if it still holds.
                if (event.program == snapshot.program_name
                        and controller.program_refusal(snapshot) is None):
                    loud = True
                    out.lines.append(
                        phrase(
                            "context.program.ready.flight"
                            if snapshot.mode == "flight"
                            else "context.program.ready.pod",
                            program=event.program or phrase("names.program"),
                        )
                    )
            elif isinstance(event, PerfectDodge):
                out.lines.append(phrase("context.perfect_dodge", human=self.human))
            elif isinstance(event, QuestNotice):
                out.lines.append(
                    phrase("context.quest", status=event.status, name=clean(event.name, 80))
                )
            elif isinstance(event, LevelUp):
                out.lines.append(phrase("context.level_up", player=player, level=event.level))
        if destroyed:
            loud |= any(notable(e.enemy) for e in destroyed)
            if len(destroyed) <= 2 or any(notable(e.enemy) for e in destroyed):
                names = [self.label(e.enemy) + self._credit(e) for e in destroyed[:6]]
                more = len(destroyed) - len(names)
                line = phrase(
                    "context.destroyed.named",
                    names=phrase("context.destroyed.separator").join(names),
                    more=phrase("context.destroyed.more", count=more) if more else "",
                )
            else:
                mine = sum(e.neuro_target for e in destroyed)
                finished = sum(e.finisher == "neuro" for e in destroyed)
                line = phrase(
                    "context.destroyed.counted",
                    count=len(destroyed),
                    targets=phrase("context.destroyed.counted_targets", count=mine) if mine else "",
                    finished=(
                        phrase("context.destroyed.counted_finished", count=finished)
                        if finished
                        else ""
                    ),
                )
            out.lines.insert(0, line)
        return out, loud

    # Feed --------------------------------------------------------------------

    def add(self, events: list[Event], snapshot: Snapshot, now: float) -> None:
        for event in events:
            self.events.append(_Pending(next(self._keys), snapshot.session, event, now))

    def disclosed_ids(self, snapshot: Snapshot) -> set[str]:
        return self.disclosed if self.disclosed_scope == scope_of(snapshot) else set()

    def context_sent(self, message: ContextMessage) -> None:
        if message.dialogue_keys:
            delivered = set(message.dialogue_keys)
            self.pending = deque(
                (line for line in self.pending if line.key not in delivered), maxlen=32
            )
            self.pickups = deque(
                (line for line in self.pickups if line.key not in delivered), maxlen=32
            )
        if message.event_keys:
            done = set(message.event_keys)
            self.events = deque((p for p in self.events if p.key not in done), maxlen=48)
        if message.scope is not None and message.disclosed:
            if message.scope != self.disclosed_scope:
                self.disclosed_scope = message.scope
                self.disclosed = set()
            self.disclosed.update(message.disclosed)
        if message.kind == "surroundings" and message.scope == self.surroundings_scope:
            self.surroundings_seen.update(message.disclosed)

    def reset_connection(self) -> None:
        self.last_dialogue = -100.0
        self.disclosed_scope = None
        self.disclosed = set()
        self.status_signature = None

    def ingest(self, snapshot: Snapshot):
        if snapshot.session != self.dialogue_session:
            self.pending.clear()
            self.pickups.clear()
            self.seen.clear()
            self.last_dialogue = -100.0
            self.dialogue_session = snapshot.session
        for line in snapshot.dialogue:
            key = (snapshot.session, line.id)
            if key in self.seen or spoken(line):
                continue
            self.seen.append(key)
            shown = clean(line.text, 500)
            if line.choice:
                text = phrase(
                    "context.dialogue.choice",
                    player=snapshot.player or phrase("names.player_first"),
                    line=shown,
                )
            else:
                text = phrase("context.dialogue.unnamed", line=shown)
            self.pending.append(PendingDialogue(key, text))
        for pickup in snapshot.pickups:
            key = (snapshot.session, pickup.id)
            if key not in self.seen:
                self.seen.append(key)
                item = clean(pickup.text, 120).removesuffix(" obtained.")
                self.pickups.append(PendingDialogue(key, item))

    def messages(
        self, snapshot: Snapshot, controller: Controller, now: float
    ) -> list[ContextMessage]:
        self.ingest(snapshot)
        scope = scope_of(snapshot)
        result = []
        # Dialogue gets its own budget so a crowd cannot displace the current conversation.
        if self.pending and now - self.last_dialogue >= DIALOGUE_SECONDS:
            lines, keys, size = [], [], 0
            for line in self.pending:
                if size + len(line.text) >= 1000:
                    break
                lines.append(line.text)
                keys.append(line.key)
                size += len(line.text) + 1
            result.append(
                ContextMessage(
                    phrase("context.dialogue.header") + "\n" + "\n".join(lines),
                    dialogue_keys=tuple(keys),
                    kind="dialogue",
                )
            )
            self.last_dialogue = now
        if self.pickups and now - self.last_pickups >= PICKUP_SECONDS:
            counts: dict[str, int] = {}
            gold = 0
            for line in self.pickups:
                money = re.fullmatch(r"([\d,]+) G", line.text)
                if money:
                    gold += int(money.group(1).replace(",", ""))
                else:
                    counts[line.text] = counts.get(line.text, 0) + 1
            parts = [
                phrase("context.pickups.several", item=item, count=n) if n > 1 else item
                for item, n in counts.items()
            ]
            if gold:
                parts.append(phrase("context.pickups.money", amount=gold))
            result.append(
                ContextMessage(
                    phrase(
                        "context.pickups.line",
                        player=snapshot.player or phrase("names.player_first"),
                        items=phrase("context.pickups.separator").join(parts),
                    ),
                    dialogue_keys=tuple(line.key for line in self.pickups),
                    kind="pickups",
                )
            )
            self.last_pickups = now
        # Events from an earlier game process no longer describe anything real.
        self.events = deque((p for p in self.events if p.session == snapshot.session), maxlen=48)
        if self.events:
            urgent = any(
                isinstance(
                    p.event, (GameStarted, EncounterStarted, Barrage, PlayerDied, OverrideChanged)
                )
                or (isinstance(p.event, PlayerHurt) and p.event.critical)
                for p in self.events
            )
            # Ordinary kills collect for longer so a big fight is a few lines, not dozens.
            minor = all(
                isinstance(p.event, Destroyed) and not notable(p.event.enemy)
                for p in self.events
            )
            wait = MINOR_BATCH_SECONDS if minor else EVENT_BATCH_SECONDS
            if urgent or now - self.events[0].at >= wait:
                batch = list(self.events)
                rendered, loud = self._event_lines([p.event for p in batch], snapshot, controller)
                if rendered.lines:
                    result.append(
                        ContextMessage(
                            self._bounded(rendered.lines),
                            silent=not loud,
                            scope=scope,
                            disclosed=tuple(rendered.shown),
                            event_keys=tuple(p.key for p in batch),
                        )
                    )
                    if any(isinstance(p.event, EncounterStarted) for p in batch):
                        # The combat table already showed everything a status would.
                        self.last_status = now
                        self.status_signature = self._signature(snapshot, controller)
                else:
                    self.events.clear()
        status = self._status(snapshot, controller, now, scope)
        if status:
            result.append(status)
        surroundings = self._surroundings(snapshot, controller, now, scope)
        if surroundings:
            result.append(surroundings)
        return result

    def _status(
        self, snapshot: Snapshot, controller: Controller, now: float, scope
    ) -> ContextMessage | None:
        if not self.tracker.in_combat or snapshot.mode not in ("world", "flight"):
            return None
        if now - self.last_status < STATUS_SECONDS or not hostiles(snapshot):
            return None
        signature = self._signature(snapshot, controller)
        if signature == self.status_signature:
            return None
        self.status_signature = signature
        self.last_status = now
        text, shown = self.status(snapshot, controller)
        return ContextMessage(
            phrase("status.periodic", status=text),
            scope=scope,
            disclosed=tuple(shown),
            kind="status",
        )

    def _signature(self, snapshot: Snapshot, controller: Controller) -> tuple:
        """What a combat status shows, at a resolution worth re-sending."""
        ranked = self._ranked(snapshot, controller)[:5]
        return (
            tuple((e.id, e.hp * 10 // (e.max_hp or e.hp or 1)) for e in ranked),
            (snapshot.player_hp or 0) * 10 // (snapshot.player_max_hp or 1),
            controller.describe(),
        )

    def _surroundings(
        self, snapshot: Snapshot, controller: Controller, now: float, scope
    ) -> ContextMessage | None:
        """Mention calm creatures only when Neuro could deliberately provoke them."""
        if not self.provoke or snapshot.mode != "world":
            return None
        if scope != self.surroundings_scope:
            self.surroundings_scope = scope
            self.surroundings_seen = set()
        if self.tracker.in_combat or now - self.last_surroundings < SURROUNDINGS_SECONDS:
            return None
        fresh = sorted(
            (
                e for e in snapshot.enemies
                if nearby(e) and not hostile(e) and shootable(e) and e.distance <= 40
                and e.id not in self.surroundings_seen
            ),
            key=lambda e: e.distance,
        )[:3]
        if not fresh:
            return None
        self.last_surroundings = now
        lines = [phrase("context.surroundings")]
        lines += [self.row(e, snapshot, controller) for e in fresh]
        return ContextMessage("\n".join(lines), scope=scope, disclosed=tuple(e.id for e in fresh),
                              kind="surroundings")
