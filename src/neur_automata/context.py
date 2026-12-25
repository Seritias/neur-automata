"""What Neuro reads: an introduction, game events, unspoken text, and the status she asks for."""

import math
import re
from collections import Counter, deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import count

from .controller import DEFAULT_HUMAN, Controller
from .models import Dialogue, Enemy, ObjectiveMarker, Snapshot
from .neuro_text import Phrase, joined, phrase, phrases, plural
from .world import (
    CRITICAL_FRACTION,
    HURT_FRACTION,
    PLAY_MODES,
    AimChanged,
    AreaChanged,
    BossAppeared,
    BossHealth,
    Destroyed,
    EncounterEnded,
    EncounterStarted,
    Event,
    FastTravelled,
    FocusEnded,
    GameStarted,
    ModeChanged,
    ObjectiveChanged,
    OverrideChanged,
    PlayerDied,
    PlayerHurt,
    PodSwitched,
    ProgramFailed,
    ProgramReady,
    QuestNotice,
    Reinforcements,
    Revived,
    ShotsMissing,
    WorldTracker,
    display_name,
    hostile,
    hostiles,
    nearby,
    scope_of,
    shootable,
)

EVENT_BATCH_SECONDS = 1.5
# A fight is told in few lines: its start, updates at least this far apart, its end.
UPDATE_SECONDS = 5.0
# In a fight shorter than this she hears one update, and a second one only when the
# android drops to a quarter of its health.
SHORT_FIGHT_SECONDS = 30.0
SURROUNDINGS_SECONDS = 45.0
DIALOGUE_SECONDS = 5.0
CARD_SECONDS = 600.0  # of play
CARD_LIMIT = 700
# Kinds of creature or item that one line names before it only counts the rest.
GROUP_LIMIT = 4
ITEM_LIMIT = 8
MESSAGE_LIMIT = 1200


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def intro(
    human: str, *, provoke: bool = False, gun_on: bool = False, rule: str = "nearest"
) -> Phrase:
    """The introduction. The gun and the rule are her setting at that moment: off and
    nearest on a first connection, whatever she left on a later one."""
    state = phrase("status.gun.on" if gun_on else "status.gun.off")
    lines = [
        phrase("intro.opening", human=human, Human=sentence(human), state=state, rule=rule)
    ]
    if provoke:
        lines.append(phrase("intro.pod_engage"))
    lines.append(phrase("intro.closing", Human=sentence(human)))
    return joined("\n", lines)


@dataclass(frozen=True)
class PendingDialogue:
    key: tuple[str, str]
    text: str


@dataclass(frozen=True)
class ContextMessage:
    text: str
    # Whether she may react to it, while the loud budget lasts.
    loud: bool = False
    # The android died: loud whatever the budget says.
    death: bool = False
    scope: tuple[str, str] | None = None
    # Native IDs of creatures this message showed to Neuro.
    disclosed: tuple[str, ...] = ()
    dialogue_keys: tuple[tuple[str, str], ...] = ()
    event_keys: tuple[int, ...] = ()
    # The key of the entry it opens with, which names its type in a replay.
    kind: str = ""


@dataclass
class _Pending:
    key: int
    session: str
    event: Event
    at: float


# Changes in a fight that are told together as one line, the fight update.
UPDATES = (PlayerHurt, Reinforcements, BossHealth, ProgramReady)
# Told at once, with everything that waits: a fight began or ended.
EDGES = (EncounterStarted, EncounterEnded)
# Told at once. In a fight it goes alone, so it uses up none of the fight's updates.
URGENT = (GameStarted, OverrideChanged, ProgramFailed)


def loud(event: Event) -> bool:
    """The events worth a reaction. Everything else is sent silent."""
    return isinstance(event, PlayerDied | BossAppeared) or (
        isinstance(event, QuestNotice) and event.status == "complete"
    )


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


def grouped(enemies: Iterable[Enemy], *, details: bool = False) -> str:
    """Creatures counted by name, such as "2 Small Stubby (level 12), Moose"."""
    groups: dict[str, list[Enemy]] = {}
    for enemy in enemies:
        groups.setdefault(display_name(enemy.name), []).append(enemy)
    parts: list[str] = []
    for name, group in list(groups.items())[:GROUP_LIMIT]:
        facts = []
        if details and any(e.boss for e in group):
            facts.append(phrase("context.group.boss"))
        levels = [e.level for e in group if details and e.level is not None]
        if levels and min(levels) == max(levels):
            facts.append(phrase("context.group.level", level=levels[0]))
        elif levels:
            facts.append(phrase("context.group.levels", low=min(levels), high=max(levels)))
        shown = ""
        if facts:
            shown = phrase(
                "context.group.details", details=phrase("context.group.separator").join(facts)
            )
        if len(group) == 1:
            parts.append(phrase("context.group.one", name=name, details=shown))
        else:
            parts.append(phrase("context.group.many", count=len(group), name=name, details=shown))
    rest = sum(len(group) for group in list(groups.values())[GROUP_LIMIT:])
    if rest:
        parts.append(phrase("context.group.more", count=rest))
    return phrase("context.group.separator").join(parts)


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
        self.last_surroundings = -1e9
        self.surroundings_seen: set[str] = set()
        self.surroundings_scope: tuple[str, str] | None = None
        self.disclosed_scope: tuple[str, str] | None = None
        self.disclosed: set[str] = set()
        # Dialogue nobody speaks, and pickups. Spoken lines are speech.py's.
        self.seen: deque[tuple[str, str]] = deque(maxlen=512)
        self.pending: deque[PendingDialogue] = deque(maxlen=32)
        self.scope: tuple[str, str] | None = None
        # For pod_status: what fell since the last fight or status, and what was
        # picked up since the last status.
        self.kills: list[Destroyed] = []
        self.pickups: Counter[str] = Counter()
        self.gold = 0
        # When she last heard about the current fight, when that began, and whether
        # an update has gone out in it.
        self.fight_told = self.fight_start = float("-inf")
        self.fight_updated = False
        # Whether she knows, on this connection, that the current fight is running.
        self.fight_known = False
        # The play time of the last capability card; None before the first one.
        self.card_at: float | None = None
        self.last_dialogue = -100.0
        self.dialogue_session: str | None = None

    # Rendering ---------------------------------------------------------------

    def label(self, enemy: Enemy) -> str:
        return self.aliases.label(enemy)

    @staticmethod
    def offered(snapshot: Snapshot, controller: Controller) -> set[str]:
        """The creatures pod_target or pod_engage accepts right now."""
        accepted = controller.focus_targets(snapshot) + controller.engage_targets(snapshot)
        return {enemy.id for enemy in accepted}

    def name(self, enemy: Enemy, snapshot: Snapshot, controller: Controller) -> str:
        """A creature in a line of text. Its ID is an offer to name it in an action,
        so the ID is there only while an action accepts it."""
        if enemy.id in self.offered(snapshot, controller):
            return self.label(enemy)
        return display_name(enemy.name)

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
        if enemy.id == controller.aim:
            parts.append(phrase("status.row.pod_target"))
        if not enemy.targetable:
            parts.append(phrase("status.row.untargetable"))
        elif enemy.visible is False:
            parts.append(phrase("status.row.out_of_sight"))
        if enemy.shielded:
            parts.append(phrase("status.row.shielded"))
        return phrase(
            "status.row.row",
            target=self.name(enemy, snapshot, controller),
            parts=phrase("status.row.separator").join(parts),
        )

    @staticmethod
    def _animal(enemy: Enemy) -> bool:
        return enemy.kind == "wildlife"

    def _ranked(self, snapshot: Snapshot, controller: Controller) -> list[Enemy]:
        def key(enemy: Enemy):
            return (
                enemy.id != controller.aim,
                enemy.id != controller.focus,
                not enemy.attacking_player,
                enemy.id != snapshot.human_target,
                enemy.distance,
            )

        return sorted(hostiles(snapshot), key=key)

    @staticmethod
    def gun_state(controller: Controller) -> str:
        return phrase("status.gun.on" if controller.gun_on else "status.gun.off")

    def gun_line(self, snapshot: Snapshot, controller: Controller) -> str:
        """Her setting: whether the gun is on, what it aims at and what it is shooting."""
        shooting = limit = ""
        target = next((e for e in snapshot.enemies if e.id == controller.current_target), None)
        if target is not None and target.id != controller.focus:
            shooting = phrase(
                "status.gun.shooting", target=self.name(target, snapshot, controller)
            )
        suspended = controller.suspension(snapshot)
        if suspended:
            limit = phrase("status.gun.suspended", reason=suspended)
        elif snapshot.mode == "flight":
            limit = phrase("status.gun.flight", human=self.human)
        elif not snapshot.capabilities.independent_target:
            limit = phrase("status.gun.shared_aim", human=self.human)
        return phrase(
            "status.gun.line",
            state=self.gun_state(controller),
            target=controller.describe(lambda e: self.name(e, snapshot, controller)),
            shooting=shooting,
            limit=limit,
        )

    def table(
        self, snapshot: Snapshot, controller: Controller, rows: int = 6
    ) -> tuple[list[str], list[str]]:
        ranked = self._ranked(snapshot, controller)
        shown = ranked[:rows]
        lines = [self.row(enemy, snapshot, controller) for enemy in shown]
        if len(ranked) > rows:
            lines.append(phrase("status.more_hostiles", count=len(ranked) - rows))
        offered = self.offered(snapshot, controller)
        return lines, [enemy.id for enemy in shown if enemy.id in offered]

    def status(self, snapshot: Snapshot, controller: Controller) -> tuple[str, list[str]]:
        """A complete picture, for pod_status and as the state of a force."""
        level = items = ""
        if snapshot.player_level is not None:
            level = phrase("status.player_level", level=snapshot.player_level)
        if snapshot.recovery_items is not None:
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
        if snapshot.partner is not None:
            mate = snapshot.partner
            lines.append(
                phrase("status.partner", name=mate.name, health=hp_text(mate.hp, mate.max_hp))
            )
        if snapshot.objective:
            lines.append(self._objective(snapshot.objective, 160, snapshot))
        if snapshot.access_point is not None:
            where = marker_text(snapshot.access_point.model_copy(update={"radius": 0}), "")
            lines.append(phrase("status.access_point", where=where))
        rows, shown = self.table(snapshot, controller, rows=8)
        if rows:
            lines.append(phrase("status.hostiles"))
            lines += rows
        else:
            lines.append(phrase("status.no_hostiles"))
        calm = sorted(
            (e for e in snapshot.enemies if nearby(e) and not hostile(e)),
            key=lambda e: e.distance,
        )[:3]
        if calm:
            offered = self.offered(snapshot, controller)
            lines.append(phrase("status.not_hostile"))
            for enemy in calm:
                lines.append(self.row(enemy, snapshot, controller))
                if enemy.id in offered:
                    shown.append(enemy.id)
        lines += self.pod_lines(snapshot, controller)
        return self._bounded(lines), shown

    def pod_lines(self, snapshot: Snapshot, controller: Controller) -> list[str]:
        """The gun, the selected Pod and its program."""
        lines = [self.gun_line(snapshot, controller)]
        if snapshot.pod and snapshot.mode != "flight":
            kind = phrases("status.pod_kind").get(
                snapshot.pod, phrase("status.selected_pod_unknown")
            )
            lines.append(phrase("status.selected_pod", pod=snapshot.pod, kind=kind))
        return lines + self._program_line(snapshot)

    @staticmethod
    def _program_line(snapshot: Snapshot) -> list[str]:
        if snapshot.capabilities.program:
            return [
                phrase(
                    "status.program.ready" if snapshot.program_ready else "status.program.cooling",
                    program=clean(snapshot.program_name, 40),
                )
            ]
        # Outside play the adapter reports no program, whatever the Pod carries.
        return [phrase("status.program.none")] if snapshot.mode in PLAY_MODES else []

    def after_action(self, snapshot: Snapshot, controller: Controller) -> str:
        """What is true once an action is done, to end its result."""
        lines = [self.gun_line(snapshot, controller)]
        if not controller.program_requested:
            lines += self._program_line(snapshot)
        return " ".join(lines)

    def recent(self, snapshot: Snapshot) -> str:
        """Kills and pickups since the last fight or status, once, for pod_status."""
        kills = self._kills(self.kills)
        items = [
            phrase("status.recent.several", item=item, count=n) if n > 1 else item
            for item, n in list(self.pickups.items())[:ITEM_LIMIT]
        ]
        if len(self.pickups) > ITEM_LIMIT:
            items.append(phrase("status.recent.more", count=len(self.pickups) - ITEM_LIMIT))
        if self.gold:
            items.append(phrase("status.recent.money", amount=self.gold))
        self._forget_recent()
        pickups = ""
        if items:
            pickups = phrase(
                "status.recent.pickups",
                player=snapshot.player or phrase("names.player_first"),
                items=phrase("status.recent.separator").join(items),
            )
        if not kills and not pickups:
            return ""
        return phrase("status.recent.line", kills=kills, pickups=pickups)

    def _forget_recent(self) -> None:
        """Start the count of kills and pickups for pod_status afresh."""
        self.kills = []
        self.pickups = Counter()
        self.gold = 0

    def _kills(self, kills: Iterable[Destroyed]) -> str:
        """Who destroyed what, by whose hit finished it."""
        by: dict[str, list[Enemy]] = {"neuro": [], "human": [], "other": []}
        for kill in kills:
            by[kill.finisher or "other"].append(kill.enemy)
        text = ""
        if by["neuro"]:
            text += phrase("context.fight_end.by_pod", hostiles=grouped(by["neuro"]))
        if by["human"]:
            text += phrase("context.fight_end.by_human", Human=sentence(self.human),
                           hostiles=grouped(by["human"]))
        if by["other"] and text:
            text += phrase("context.fight_end.by_other", hostiles=grouped(by["other"]))
        elif by["other"]:
            text = phrase("context.fight_end.by_unknown", hostiles=grouped(by["other"]))
        return text

    @staticmethod
    def _objective(text: str, limit: int, snapshot: Snapshot) -> Phrase:
        where = marker_text(snapshot.objective_marker, snapshot.player or phrase("names.player"))
        return phrase(
            "context.objective.line",
            objective=clean(text, limit),
            where=phrase("context.objective.where", where=where) if where else "",
        )

    @staticmethod
    def _bounded(lines: list[str]) -> str:
        text = ""
        for line in lines:
            candidate = f"{text}\n{line}" if text else line
            if len(candidate) > MESSAGE_LIMIT:
                break
            text = candidate
        return text

    def _update_line(
        self, events: list[Event], snapshot: Snapshot, controller: Controller
    ) -> Phrase | None:
        """One line for the changes in a fight, as they stand now rather than when they came."""
        player = snapshot.player or phrase("names.player")
        rows = {e.id: e for e in snapshot.enemies if e.hp > 0}
        parts: list[Phrase] = []
        hurt = [e for e in events if isinstance(e, PlayerHurt)]
        fraction = (snapshot.player_hp or 0) / hurt[-1].max_hp if hurt else 0
        if 0 < fraction <= HURT_FRACTION:
            parts.append(
                phrase(
                    "context.fight_update.danger"
                    if fraction <= CRITICAL_FRACTION
                    else "context.fight_update.hurt",
                    player=player,
                    hp=snapshot.player_hp,
                    max_hp=hurt[-1].max_hp,
                    by=(
                        phrase(
                            "context.fight_update.by",
                            target=self.name(hurt[-1].by, snapshot, controller),
                        )
                        if hurt[-1].by
                        else ""
                    ),
                )
            )
        fresh = [
            rows[e.id] for event in events if isinstance(event, Reinforcements)
            for e in event.hostiles if e.id in rows
        ]
        if fresh:
            parts.append(
                phrase("context.fight_update.reinforcements",
                       hostiles=grouped(fresh, details=True))
            )
        # The latest mark of each boss that still stands.
        marks = {e.enemy.id: e for e in events if isinstance(e, BossHealth)}
        for mark in marks.values():
            if mark.enemy.id in rows:
                parts.append(
                    phrase(
                        "context.fight_update.boss",
                        target=self.name(mark.enemy, snapshot, controller),
                        state=phrases("context.fight_update.boss_state")[str(mark.percent)],
                        hp=rows[mark.enemy.id].hp,
                        max_hp=mark.enemy.max_hp,
                    )
                )
        if (any(isinstance(e, ProgramReady) and e.program == snapshot.program_name for e in events)
                and controller.program_refusal(snapshot) is None):
            parts.append(
                phrase(
                    "context.fight_update.ready.flight"
                    if snapshot.mode == "flight"
                    else "context.fight_update.ready.pod",
                    program=snapshot.program_name or phrase("names.program"),
                )
            )
        return joined(" ", parts) if parts else None

    def _fight_end(self, event: EncounterEnded, snapshot: Snapshot) -> Phrase:
        player = snapshot.player or phrase("names.player_first")
        return phrase(
            "context.fight_end.line",
            seconds=round(event.seconds),
            kills=self._kills(event.kills),
            damage=(
                phrase(
                    "context.fight_end.damage",
                    player=player,
                    damage=event.damage,
                    health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                )
                if event.damage
                else phrase("context.fight_end.no_damage", player=player)
            ),
        )

    def _line(self, event: Event, snapshot: Snapshot, controller: Controller) -> Phrase | None:
        """The line for one event outside the fight update."""
        player = snapshot.player or phrase("names.player")
        if isinstance(event, GameStarted):
            where = ""
            if event.location:
                where = phrase("context.game_started.where", location=event.location)
            return phrase(
                "context.game_started.switched"
                if event.switched
                else "context.game_started.first",
                human=self.human,
                player=event.player,
                where=where,
                health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
            )
        if isinstance(event, EncounterStarted):
            return plural(
                "context.fight_start",
                len(event.hostiles),
                count=len(event.hostiles),
                hostiles=grouped(event.hostiles, details=True),
            )
        if isinstance(event, EncounterEnded):
            return self._fight_end(event, snapshot)
        if isinstance(event, BossAppeared):
            level = ""
            if event.enemy.level is not None:
                level = phrase("context.boss_appeared_level", level=event.enemy.level)
            return phrase(
                "context.boss_appeared",
                target=self.name(event.enemy, snapshot, controller),
                level=level,
                health=hp_text(event.enemy.hp, event.enemy.max_hp),
            )
        if isinstance(event, FocusEnded):
            return phrase(
                "context.focus_ended.line",
                # After a reload its ID belongs to the scene she left.
                target=display_name(event.enemy.name)
                if event.reason == "left"
                else self.name(event.enemy, snapshot, controller),
                reason=phrases("context.focus_ended.reason")[event.reason],
                rule=controller.rule,
            )
        if isinstance(event, ShotsMissing):
            return phrase(
                "context.shots_missing.focus" if event.focus else "context.shots_missing.other",
                target=self.name(event.enemy, snapshot, controller),
            )
        if isinstance(event, PlayerDied):
            by = ""
            if event.by:
                by = phrase(
                    "context.fallen_by", target=self.name(event.by, snapshot, controller)
                )
            return phrase("context.fallen", player=player, by=by)
        if isinstance(event, Revived):
            if event.location:
                return phrase(
                    "context.revived_in", player=event.player, location=event.location
                )
            return phrase("context.revived", player=event.player)
        if isinstance(event, ObjectiveChanged):
            return self._objective(event.text, 200, snapshot)
        if isinstance(event, AreaChanged):
            return phrase("context.area", player=player, location=clean(event.location, 80))
        if isinstance(event, FastTravelled):
            if event.destination:
                return phrase(
                    "context.fast_travel_to",
                    player=player,
                    destination=clean(event.destination, 80),
                )
            return phrase("context.fast_travel", player=player)
        if isinstance(event, OverrideChanged):
            if event.on:
                return phrase("context.override_on", Human=sentence(self.human))
            return phrase(
                "context.override_off",
                Human=sentence(self.human),
                state=self.gun_state(controller),
                target=controller.describe(lambda e: self.name(e, snapshot, controller)),
            )
        if isinstance(event, PodSwitched):
            kind = phrases("status.pod_kind").get(
                event.pod, phrase("context.pod_switched_unknown")
            )
            return phrase("context.pod_switched", player=player, pod=event.pod, kind=kind)
        if isinstance(event, ModeChanged):
            if event.mode == "hacking":
                return phrase(
                    "context.hacking_entered" if event.entered else "context.hacking_left",
                    player=player,
                )
            if event.entered:
                return phrase("context.flight_entered", player=player, human=self.human)
            return phrase("context.flight_left", player=player)
        if isinstance(event, AimChanged):
            if event.independent:
                return phrase("context.aim_independent", player=player)
            return phrase("context.aim_shared", player=player, human=self.human)
        if isinstance(event, ProgramFailed):
            return event.message
        if isinstance(event, QuestNotice):
            return phrase("context.quest", status=event.status, name=clean(event.name, 80))
        return None

    def _told(
        self, batch: list[_Pending], snapshot: Snapshot, controller: Controller
    ) -> ContextMessage | None:
        """One message for these events, or None when none of them still holds."""
        events = [p.event for p in batch]
        updates = [e for e in events if isinstance(e, UPDATES)]
        # The end line covers what changed in the fight before it.
        over = any(isinstance(e, EncounterEnded) for e in events)
        update = None if over else self._update_line(updates, snapshot, controller)
        lines = [line for e in events if (line := self._line(e, snapshot, controller))]
        if update:
            # A fight starts before anything changes in it.
            started = [line.key.startswith("context.fight_start") for line in lines]
            lines.insert(started.index(True) + 1 if True in started else 0, update)
        if not lines:
            return None
        keys = [line.key for line in lines]
        return ContextMessage(
            self._bounded(lines),
            loud=any(
                loud(e) or (isinstance(e, EncounterStarted) and any(h.boss for h in e.hostiles))
                for e in events
            ),
            death=any(isinstance(e, PlayerDied) for e in events),
            event_keys=tuple(p.key for p in batch),
            # A fight names its message, whatever else goes with it.
            kind=next((key for key in keys if key.startswith("context.fight_")), keys[0]),
        )

    # Feed --------------------------------------------------------------------

    def add(self, events: list[Event], snapshot: Snapshot, now: float) -> None:
        """Take the events of a new snapshot; it must be called for each one."""
        if scope_of(snapshot) != self.scope:
            # A load: the fight is gone, and what was killed or picked up may be undone.
            self.scope = scope_of(snapshot)
            self.events = deque(
                (p for p in self.events if not isinstance(p.event, (*UPDATES, ShotsMissing))),
                maxlen=48,
            )
            self._forget_recent()
        for event in events:
            if isinstance(event, Destroyed):
                self.kills.append(event)
                continue
            if isinstance(event, EncounterEnded):
                self.kills = []  # the end line names them
            self.events.append(_Pending(next(self._keys), snapshot.session, event, now))

    def disclosed_ids(self, snapshot: Snapshot) -> set[str]:
        return self.disclosed if self.disclosed_scope == scope_of(snapshot) else set()

    def context_sent(self, message: ContextMessage) -> None:
        if message.dialogue_keys:
            delivered = set(message.dialogue_keys)
            self.pending = deque(
                (line for line in self.pending if line.key not in delivered), maxlen=32
            )
        if message.event_keys:
            done = set(message.event_keys)
            self.events = deque((p for p in self.events if p.key not in done), maxlen=48)
        if message.scope is not None and message.disclosed:
            self.disclose(message.scope, message.disclosed)
            if message.scope == self.surroundings_scope:
                self.surroundings_seen.update(message.disclosed)

    def disclose(self, scope: tuple[str, str], creatures: Iterable[str]) -> None:
        """Remember the creatures whose IDs she has seen."""
        if scope != self.disclosed_scope:
            self.disclosed_scope = scope
            self.disclosed = set()
        self.disclosed.update(creatures)

    def reset_connection(self) -> None:
        self.last_dialogue = -100.0
        self.disclosed_scope = None
        self.disclosed = set()
        self.card_at = None
        self.fight_known = False

    def ingest(self, snapshot: Snapshot):
        if snapshot.session != self.dialogue_session:
            self.pending.clear()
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
                money = re.fullmatch(r"([\d,]+) G", item)
                if money:
                    self.gold += int(money[1].replace(",", ""))
                else:
                    self.pickups[item] += 1

    def messages(
        self,
        snapshot: Snapshot,
        controller: Controller,
        now: float,
        actions: Sequence[str] = (),
    ) -> list[ContextMessage]:
        """What is due now. `actions` are the ones she has, for the capability card."""
        self.ingest(snapshot)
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
            header = phrase("context.dialogue.header")
            result.append(
                ContextMessage(
                    "\n".join([header, *lines]), dialogue_keys=tuple(keys), kind=header.key
                )
            )
            self.last_dialogue = now
        # Events from an earlier game process no longer describe anything real.
        self.events = deque((p for p in self.events if p.session == snapshot.session), maxlen=48)
        reactions = [p for p in self.events if loud(p.event)]
        quiet = [p for p in self.events if not loud(p.event)]
        for batch in (reactions, self._due(quiet, now)):
            if not batch:
                continue
            message = self._told(batch, snapshot, controller)
            if message is None:
                self.events = deque((p for p in self.events if p not in batch), maxlen=48)
                continue
            result.append(message)
            if any(isinstance(p.event, EncounterStarted) for p in batch):
                self.fight_told = self.fight_start = now
                self.fight_updated, self.fight_known = False, True
            elif not all(isinstance(p.event, URGENT) for p in batch):
                self.fight_told, self.fight_updated = now, True
        card = self._card(snapshot, controller, actions)
        if card:
            result.append(card)
        if (self.card_at is not None and self.tracker.in_combat and not self.fight_known
                and (present := hostiles(snapshot))):
            # She connected in the middle of a fight and missed its start.
            line = phrase("context.fight_running", hostiles=grouped(present, details=True))
            result.append(ContextMessage(line, kind=line.key))
            self.fight_told, self.fight_known = now, True
        surroundings = self._surroundings(snapshot, controller, now)
        if surroundings:
            result.append(surroundings)
        return result

    def _due(self, events: list[_Pending], now: float) -> list[_Pending]:
        """The part of the waiting silent news that goes out now."""
        if any(isinstance(p.event, EDGES) for p in events) or self._update_due(events, now):
            return events
        urgent = [p for p in events if isinstance(p.event, URGENT)]
        return events if urgent and not self.tracker.in_combat else urgent

    def _update_due(self, events: list[_Pending], now: float) -> bool:
        if not events:
            return False
        if not self.tracker.in_combat:
            return now - events[0].at >= EVENT_BATCH_SECONDS
        if now - self.fight_told < UPDATE_SECONDS:
            return False
        if any(isinstance(p.event, PlayerHurt) and p.event.critical for p in events):
            return True
        short = now - self.fight_start < SHORT_FIGHT_SECONDS
        return not (short and self.fight_updated) and now - events[0].at >= EVENT_BATCH_SECONDS

    def _card(
        self, snapshot: Snapshot, controller: Controller, actions: Sequence[str]
    ) -> ContextMessage | None:
        """What she can use right now, on connecting and then every ten minutes of play."""
        if snapshot.mode not in PLAY_MODES or not snapshot.capabilities.fire:
            return None
        if controller.focus_missing_since is not None:
            return None  # the enemy it would name is probably gone
        first = self.card_at is None
        if not first and (
            self.tracker.in_combat or self.tracker.played - self.card_at < CARD_SECONDS
        ):
            return None
        self.card_at = self.tracker.played
        names = phrase("context.card.separator").join(actions)
        card = phrase(
            "context.card.line",
            state=" ".join(self.pod_lines(snapshot, controller)),
            # The introduction has just named the actions.
            actions="" if first else phrase("context.card.actions", actions=names),
        )
        return ContextMessage(card[:CARD_LIMIT], kind=card.key)

    def _surroundings(
        self, snapshot: Snapshot, controller: Controller, now: float
    ) -> ContextMessage | None:
        """Mention calm creatures only when Neuro could deliberately provoke them."""
        if not self.provoke or snapshot.mode != "world":
            return None
        scope = scope_of(snapshot)
        if scope != self.surroundings_scope:
            self.surroundings_scope = scope
            self.surroundings_seen = set()
        if self.tracker.in_combat or now - self.last_surroundings < SURROUNDINGS_SECONDS:
            return None
        fresh = sorted(
            (
                e for e in controller.engage_targets(snapshot)
                if not hostile(e) and shootable(e) and e.distance <= 40
                and e.id not in self.surroundings_seen
            ),
            key=lambda e: e.distance,
        )[:3]
        if not fresh:
            return None
        self.last_surroundings = now
        header = phrase("context.surroundings")
        lines = [header]
        lines += [self.row(e, snapshot, controller) for e in fresh]
        return ContextMessage("\n".join(lines), scope=scope, disclosed=tuple(e.id for e in fresh),
                              kind=header.key)
