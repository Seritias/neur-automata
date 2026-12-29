"""Creature rules, friendly target IDs and snapshot-to-event tracking."""

import re
import unicodedata
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from typing import Literal

from .game_catalog import shipped_catalog
from .models import (
    Enemy,
    Hack,
    HackBoard,
    HackedMachine,
    Kill,
    Partner,
    PodState,
    Snapshot,
    Trial,
)
from .neuro_text import Phrase, phrase

RANGE_METERS = 80
# An animal squares up to the android from about this close. Further away it takes the same
# pose for minutes and never charges.
STANDOFF_METERS = 20
# Flight-unit fights (Goliaths, Engels, flyer waves) stand much farther off.
FLIGHT_RANGE_METERS = 200
# Bodies that lie or stand in the world. The game keeps them among its machines.
BODIES = frozenset({"Android Body"})
# A creature that vanishes this close was not left behind.
VANISH_METERS = 50
# He stands up to 1.5 m from it.
NEXT_MACHINE_METERS = 2
# The game can take a boss away for its end before the last of its HP is gone.
BOSS_KILL_FRACTION = 0.1
# Rows can blink out for a moment and return. Under COMBAT_CALM_SECONDS, so a
# kill judged after the wait still counts toward the fight it ended.
VANISH_SETTLE_SECONDS = 2.0
COMBAT_CALM_SECONDS = 3.0
# Hostiles that come within this time after a fight belong to it, so its end is held back for
# that long. Not play time: a pause does not hold it back any longer.
JOIN_SECONDS = 10.0
# After a fight on foot this long, in which nothing big is left, fewer come: its end is held back
# only for LONG_JOIN_SECONDS.
LONG_FIGHT_SECONDS = 30.0
LONG_JOIN_SECONDS = 2.0
# A machine whose target leaves its area pauses its fight, often for a frame at a time. Of the
# unhurt ones that fought on in the recordings, 98 % did so within this time.
PAUSE_SECONDS = 10.0
# After this long without fighting, the rules prefer one that fights.
IDLE_SECONDS = 1.0
AIM_SETTLE_SECONDS = 1.5
# After a longer gap in observation (Neuro disconnected), creature diffs are stale.
OBSERVATION_GAP_SECONDS = 2.0
# After a gap this long, the lines and the news from before it are old, and the fight is over
# unless one of its hostiles is still there.
AWAY_SECONDS = 10.0
LASER = "Laser"
# The one program that holding the button does not charge.
SCANNER = "Scanner"
# The programs that go at her target, as in native/programs.hpp. The Laser needs one; the
# others fire without, and the game aims them then.
AIMED = frozenset({LASER, "Hammer", "Spear", "Wave", "Slow", "Bomb", "Gravity", "Volt"})
HURT_FRACTION = 0.5
CRITICAL_FRACTION = 0.25
# Big enough to be a boss or a set-piece machine worth reacting to.
NOTABLE_HP = 5000
# These two are as strong as a boss and have no boss bar when 9S fights A2, or Adam and Eve.
# The snapshot calls them machines, like everything that is no animal.
BARLESS = ("A2", "Eve")
# The game leaves a machine that is about to fall at 1 or 2 HP, where nothing hurts it any more.
DYING_HP = 2
AREA_SETTLE_SECONDS = 3.0
# Recorded program cooldowns last 8 s or more; a shorter dip in program_ready is a
# misread or a brief block, not a recharge.
MIN_PROGRAM_COOLDOWN_SECONDS = 3.0
# A "hurt" announcement credits a hit landed this recently.
HIT_MEMORY_SECONDS = 3.0
# One that the game takes the lock-on from can be free to it for one or two snapshots.
UNLOCKABLE_SECONDS = 0.5
FLIGHT_UNIT, RIDER = "YoRHa (Flight Unit)", "YoRHa (Heavy Armament)"
# How far the distances of a flight unit and of the body that rides on it can be apart.
RIDER_METERS = 2.0
MODE_SETTLE_SECONDS = 1.0
NOWHERE = ("", "")  # the scope of no scene
# What a snapshot calls the android while it self-destructs or goes berserk.
SELF_DESTRUCT_ACTIONS = ("self_destruct", "self_destruct_final", "berserk")
# The explosion of a self-destruct shows in the HP within this long.
EXPLOSION_SECONDS = 1.0
# A pat that stops for less than this goes on.
PAT_SETTLE_SECONDS = 3.0


def _areas(names: dict[str, tuple[int, ...]]) -> dict[int, str]:
    return {code: name for name, codes in names.items() for code in codes}


# Current-area codes of build 7020666 mapped to the game's own CORE_MAP_AREA_*
# English names. Unlisted codes (transitions, scripted sequences) have no name.
AREAS = _areas(
    {
        # 0 shows up in City Ruins and the Forest alike (live), so it names nothing.
        # Nor does 20, which the game's own map calls "???".
        "City Ruins": (10, 15, 170, 175, 180),
        "Copied City": (25,),
        "Desert Zone": (30, 35, 40, 45, 50, 190),
        "Amusement Park": (55, 60, 65, 70, 135),
        "Forest Zone": (75, 125),
        "Forest Castle": (85, 90, 185),
        "Flooded City": (95, 130, 195),
        # Not 200: flights on the way to the factory have it, and those over the Flooded City.
        "Abandoned Factory": (105, 115, 120, 210),
        "The Tower": (140, 145, 150),
        "The Bunker": (155,),
        "Resistance Camp": (160,),
        "Pascal's Village": (165,),
    }
)


# Room ids of build 7020666: open-world streaming regions (0x1xx) and closed
# areas (0x5xx). After a load, the room says where the player is: the area code
# can be stale. Area 0 means nothing.
ROOMS = {
    0x100: "City Ruins", 0x200: "City Ruins", 0x502: "City Ruins", 0x503: "City Ruins",
    0x110: "Resistance Camp",
    0x120: "Abandoned Factory", 0x520: "Abandoned Factory",
    0x130: "Amusement Park", 0x530: "Amusement Park",
    0x140: "Pascal's Village",
    0x150: "Desert Zone",
    0x160: "Forest Zone",
    0x170: "Flooded City",
    0x500: "The Tower",
    0x501: "Copied City",
    0x550: "The Bunker",
    0x5A0: "Resource Unit (Forest Zone)",
    0x5A1: "Resource Unit (Flooded City)",
    0x5A2: "Resource Unit (Amusement Park)",
}
# Rooms that are a single named place; their name beats a broader area name.
_PLACES = frozenset({0x110, 0x140, 0x501, 0x550, 0x5A0, 0x5A1, 0x5A2})
_REGIONS = (
    ({0x100, 0x110, 0x200, 0x502, 0x503}, {0, 10, 15, 20, 160, 170, 175, 180}),
    ({0x150}, {30, 35, 40, 45, 50, 190}),
    ({0x130, 0x530, 0x5A2}, {55, 60, 65, 70, 135}),
    ({0x160, 0x5A0}, {75, 85, 90, 125, 185}),
    ({0x170, 0x5A1}, {95, 130, 195}),
    ({0x120, 0x520}, {105, 115, 120, 200, 210}),
    ({0x500}, {140, 145, 150}),
    ({0x550}, {155}),
    ({0x140}, {165}),
    ({0x501}, {25}),
)

# Fast-travel ids of build 7020666 mapped to the game's CORE_MAP_TRANS_0001-0022
# English names, in the order of its own id table.
ACCESS_POINTS: dict[str, str] = {
    "ft_BK": "Bunker",
    "ft_RC": "Resistance Camp",
    "ft_CC": "City Ruins: Center",
    "ft_CRb": "City Ruins: Near Factory",
    "ft_CS": "City Ruins: Near the Tower",
    "ft_DC": "Desert: Camp",
    "ft_DI": "Desert: Center",
    "ft_DO": "Desert: Oil Field",
    "ft_DD": "Desert: Housing Complex",
    "ft_AP": "Park Ruins: Attraction Sq.",
    "ft_AP_C": "Park Ruins: Coaster",
    "ft_AP_T2": "Park Ruins: Above Theater",
    "ft_AP_T": "Park Ruins: Theater",
    "ft_PV": "Pascal's Village",
    "ft_FC": "Forest Zone: Center",
    "ft_FC2": "Forest Castle: Front",
    "ft_FC3": "Forest Castle: Royal Chamber",
    "ft_RME": "Factory: Entrance",
    "ft_RMI2": "Factory: Hangar",
    "ft_RMI": "Factory: Furnace",
    "ft_SC": "Flooded City: Coast",
    "ft_AS": "City Ruins: Cave",
}


def shown_place(name: str, snapshot: Snapshot) -> str:
    """A place name as the game would show it now, so Neuro hears no spoilers."""
    # The game shows "???" for Pascal's Village until the story sets UI_namePV.
    if name == "Pascal's Village" and snapshot.pascal_named is not True:
        return phrase("names.unnamed_village")
    return name


def location_of(snapshot: Snapshot, area_newer: bool = False) -> str:
    """Where the player is. The area and the room change at slightly different borders;
    area_newer means that the area was the last of the two to change during play."""
    name = " ".join(snapshot.location.split())
    if not name:
        area = AREAS.get(snapshot.area, "") if snapshot.area is not None else ""
        # A flight plays over any piece of the map, so the room below it says nothing.
        room = ROOMS.get(snapshot.room or 0, "") if snapshot.mode != "flight" else ""
        inside = any(
            snapshot.room in rooms and snapshot.area in areas for rooms, areas in _REGIONS
        )
        # The area adds finer detail inside the same region, such as Forest Castle.
        use_area = snapshot.room not in _PLACES if inside else area_newer
        name = area if area and use_area or not room else room
    return shown_place(name, snapshot)


@cache
def _catalog() -> dict[str, str]:
    entries = shipped_catalog()["em_ids"]
    return {em_id: entry["name"] for em_id, entry in entries.items()}


def display_name(name: str) -> str:
    # The adapter falls back to the model ID when its own catalog lacks a name.
    model = re.fullmatch(r"\s*(Machine) \((em[0-9a-f]{4})\)\s*", name)
    if model:
        name = _catalog().get(model.group(2), model.group(1))
    name = re.sub(r"\s*\(variant unknown\)", "", name)
    if "/" in name:
        # Ambiguous family labels: "Medium Flyer/Small Flyer" -> "Flyer".
        parts = [part.split() for part in name.split("/") if part.split()]
        last = {words[-1] for words in parts}
        # Unrelated characters sharing a model ("Adam/Eve") keep both names.
        name = last.pop() if len(last) == 1 else phrase("names.or").join(
            " ".join(w) for w in parts
        )
    return " ".join(name.split())[:40] or phrase("names.creature")


def _dashed(text: str) -> str:
    """A text in the form of an ID: "Grün 1" is "grun-1"."""
    letters = unicodedata.normalize("NFKD", text)
    plain = "".join(letter for letter in letters if not unicodedata.combining(letter))
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def slug(name: str) -> str:
    base = _dashed(re.sub(r"\s*\(.*?\)", "", name))
    return base[:24].strip("-") or phrase("names.creature_id")


def scenery(enemy: Enemy) -> bool:
    """Dead bodies, which the game keeps among its creatures and nobody can fight."""
    return display_name(enemy.name) in BODIES


def nearby(enemy: Enemy, reach: float = RANGE_METERS) -> bool:
    # A boss's root can stand far from where it is fought (an Engels's is over 80 m away).
    return enemy.hp > 0 and not scenery(enemy) and (enemy.distance <= reach or enemy.boss)


def shootable(enemy: Enemy) -> bool:
    # Pod shots hurt allies, and nothing about a fight makes shooting one right.
    return nearby(enemy) and enemy.targetable and enemy.visible is not False and not enemy.ally


def dying(enemy: Enemy) -> bool:
    return enemy.hp <= DYING_HP


def hostile(enemy: Enemy) -> bool:
    """Fair game for the target rules.

    Measured aggression counts. So does an unclassified creature that is already
    damaged (the fight has started) or whose AI is actively targeting the android.
    Passive machines never qualify, and neither does a distant animal that is not attacking.
    """
    if enemy.ally:
        return False
    if (enemy.kind == "wildlife" and enemy.distance > STANDOFF_METERS
            and not enemy.attacking_player and not enemy.boss):
        return False
    # The game puts its boss bar up only for the boss the android is fighting.
    if enemy.hostile is True or enemy.boss:
        return True
    if enemy.hostile is not None:
        return False
    damaged = enemy.max_hp is not None and enemy.hp < enemy.max_hp
    return damaged or enemy.attacking_player is True


class Pauses:
    """Keeps a machine hostile while its fight pauses, whoever it fights."""

    def __init__(self) -> None:
        self.fought: dict[str, float] = {}  # when each machine last did, by the clock below
        # Seconds in which the machines could move, and when the last snapshot came.
        self.play = self.at = 0.0

    def bridge(self, snapshot: Snapshot, now: float) -> Snapshot:
        # The machines stand still in a menu and in a hack, during which the game lists none.
        still = snapshot.mode in (*FROZEN_MODES, "hacking")
        if not still:
            self.play += now - self.at
        self.at = now
        if snapshot.mode in ("dead", "loading"):
            # The android goes on elsewhere, and the first snapshot there can still have the
            # machines from where it was.
            self.fought = {}
            return snapshot
        fought = dict(self.fought) if still else {}
        enemies = [self._bridged(enemy, self.play, fought) for enemy in snapshot.enemies]
        self.fought = fought
        return snapshot.model_copy(update={"enemies": enemies})

    def _bridged(self, enemy: Enemy, now: float, fought: dict[str, float]) -> Enemy:
        if enemy.kind != "machine" or enemy.ally or enemy.boss or enemy.hostile is False:
            return enemy
        if enemy.hostile or enemy.attacking_player:
            fought[enemy.id] = now
            return enemy
        last = self.fought.get(enemy.id, float("-inf"))
        if now - last <= PAUSE_SECONDS:
            fought[enemy.id] = last
        elif not hostile(enemy):
            return enemy
        return enemy.model_copy(update={"hostile": True if enemy.id in fought else None,
                                        "paused": now - last > IDLE_SECONDS})


class Riders:
    """Leaves out what the game adds to the flight units of others. Each carries a second body
    with a name and HP of its own, which nobody can lock on to. One that only waits to be boarded
    has the low level of that body, while those that fight have the level of the place."""

    def __init__(self) -> None:
        self.known: set[str] = set()  # a rider can outlast its unit for a while
        self.unlockable: dict[str, float] = {}  # when nobody could last lock on to each

    def without(self, snapshot: Snapshot, now: float) -> Snapshot:
        self.unlockable.update((e.id, now) for e in snapshot.enemies if not e.lockable)
        idle = [enemy for enemy in snapshot.enemies if enemy.hp == enemy.max_hp
                and now - self.unlockable.get(enemy.id, float("-inf")) <= UNLOCKABLE_SECONDS]
        units = [enemy for enemy in snapshot.enemies if enemy.name == FLIGHT_UNIT]
        riders = [enemy for enemy in idle if enemy.name == RIDER and (
            enemy.id in self.known
            or any(abs(unit.distance - enemy.distance) <= RIDER_METERS for unit in units))]
        self.known = {rider.id for rider in riders}
        levels = {rider.level for rider in riders}
        out = self.known | {
            enemy.id for enemy in idle if enemy.name == FLIGHT_UNIT and enemy.level in levels}
        return snapshot.model_copy(update={
            "enemies": [enemy for enemy in snapshot.enemies if enemy.id not in out]})


def with_one_body_each(snapshot: Snapshot) -> Snapshot:
    """The game can give a boss another body in the middle of its fight. The next one is placed
    while the last one still stands, and an old one can stay in the scene for the rest of the
    fight. It is one boss, so only the body that it fights with shows up."""
    def boss(enemy: Enemy) -> tuple:
        return enemy.name, enemy.level, enemy.max_hp

    def use(enemy: Enemy) -> int:
        if not enemy.lockable and not enemy.shielded and enemy.visible is not True:
            return 0  # left behind; one that is only down is shielded
        waits = not enemy.boss and enemy.hostile is None and enemy.visible is None
        return 1 if waits else 2

    most = {boss(enemy): 0 for enemy in snapshot.enemies if enemy.boss}
    for enemy in snapshot.enemies if most else ():
        if boss(enemy) in most:
            most[boss(enemy)] = max(most[boss(enemy)], use(enemy))
    shown = [e for e in snapshot.enemies if use(e) >= most.get(boss(e), 0)]
    if len(shown) == len(snapshot.enemies):
        return snapshot
    return snapshot.model_copy(update={"enemies": shown})


class Bodies:
    """Gives a boss one ID for all its bodies. The game can replace it with a new creature in the
    middle of its fight, as it does with Simone in a cutscene and after a hack, and with one that
    comes back when the scene returns to the android who fights it. It is one boss to the player,
    so the bridge knows it by the ID of its first body, and only here by that of the others."""

    def __init__(self) -> None:
        self.scope, self.at = NOWHERE, float("-inf")
        self.names: dict[str, str] = {}  # the bridge's IDs by the game's, where they can differ
        # The body of each boss that nobody destroyed, and every ID so far, all of them the game's.
        self.bosses: dict[tuple, str] = {}
        self.met: set[str] = set()

    def follow(self, snapshot: Snapshot, now: float) -> Snapshot:
        if (scope := scope_of(snapshot)) != self.scope:
            self.scope, self.names, self.met, self.bosses = scope, {}, set(), {}
        if now - self.at > OBSERVATION_GAP_SECONDS:
            self.bosses = {}  # the next of that name can be another one
        self.at = now
        new = self._new(snapshot)
        if not self.names:
            return snapshot

        def named(row, key="id"):
            name = row and self.names.get(getattr(row, key))
            return row.model_copy(update={key: name}) if name else row

        return named(snapshot, "human_target").model_copy(update={
            "enemies": [named(enemy).model_copy(update={"new_body": enemy.id in new})
                        for enemy in snapshot.enemies],
            "kills": [named(kill) for kill in snapshot.kills],
            "hack": named(snapshot.hack, "machine"),
            "incoming": named(snapshot.incoming, "shooter"),
            "last_hit": named(snapshot.last_hit, "by"),
        })

    def _new(self, snapshot: Snapshot) -> set[str]:
        """The bodies that a boss has changed to in this snapshot."""
        new = set()
        alive = {enemy.id: enemy for enemy in snapshot.enemies if enemy.hp > 0}
        dead = {row.id for row in (*snapshot.kills, *snapshot.enemies)} - alive.keys()
        self.bosses = {boss: body for boss, body in self.bosses.items() if body not in dead}
        for enemy in alive.values():
            boss = enemy.name, enemy.level, enemy.max_hp
            old = self.bosses.get(boss)
            if old and old not in alive and enemy.id not in self.met:
                new.add(enemy.id)
                self.names[enemy.id] = self.names.get(old, old)
                # The old body can still fall, and the game can give its ID to another creature.
                self.names[old] = f"{old}~"
                self.met.discard(old)
            if enemy.id in new or enemy.boss and not enemy.ally:
                self.bosses[boss] = enemy.id
        self.met |= alive.keys()
        return new

    def of(self, name: str | None) -> str | None:
        """The ID under which the game has this creature now."""
        return next((body for body, known in self.names.items() if known == name), name)


def with_next_machine(snapshot: Snapshot) -> Snapshot:
    """When 9S loses the machine that he steers, the story can place him at the next one, and he
    takes it over about two seconds later. Until then the game calls that one hostile, though
    nobody can lock on to it. It is as much on his side as the one that he steers."""
    if snapshot.player != "9S" or snapshot.mode != "world":
        return snapshot
    waiting = [enemy for enemy in snapshot.enemies
               if enemy.kind == "machine" and not enemy.lockable and not enemy.boss]
    # Where there are more, they are enemies that nobody can lock on to.
    if len(waiting) != 1 or waiting[0].distance >= NEXT_MACHINE_METERS:
        return snapshot
    enemies = [enemy.model_copy(update={"ally": True}) if enemy is waiting[0] else enemy
               for enemy in snapshot.enemies]
    return snapshot.model_copy(update={"enemies": enemies})


def reach(snapshot: Snapshot) -> float:
    return FLIGHT_RANGE_METERS if snapshot.mode == "flight" else RANGE_METERS


def beaten(*enemies: Enemy) -> str:
    """The word for what became of them. The loser of a training fight is only defeated."""
    training = all(enemy.training for enemy in enemies)
    return phrase("context.fight_end.defeated" if training else "context.fight_end.destroyed")


def health_percent(enemy: Enemy) -> int:
    # Rounded, because the game stops Simone a fraction of a point above half.
    return round(enemy.hp * 100 / enemy.max_hp)


def health_mark(enemy: Enemy) -> int:
    """The lowest quarter that its HP have come down to, and 100 above three quarters."""
    return next((mark for mark in (25, 50, 75) if health_percent(enemy) <= mark), 100)


def hostiles(snapshot: Snapshot) -> list[Enemy]:
    return [
        enemy for enemy in snapshot.enemies if nearby(enemy, reach(snapshot)) and hostile(enemy)
    ]


def locked_object(snapshot: Snapshot) -> str | None:
    """What the human is locked onto, when it is no creature. The adapter names only those
    that the game wants shot: the steel frame in the way into the Abandoned Factory, and
    the truck of Emil's shop while it drives."""
    locked = snapshot.human_target
    return None if any(enemy.id == locked for enemy in snapshot.enemies) else locked


@dataclass(frozen=True)
class Slot:
    """A program that pod_program can fire, and the Pod that fires it. The Pod is
    empty for the flight unit, and when an adapter does not say which one it is."""

    pod: str
    program: str
    ready: bool
    cooldown_left: float | None = None
    # It goes at her target if she has one.
    aimed: bool = False
    # The Pod does not carry it, and fires it by the kit (program_kit.py).
    kit: bool = False

    @property
    def needs_target(self) -> bool:
        return self.aimed and self.program == LASER

    @property
    def busy(self) -> bool:
        """Whether something other than a cooldown keeps it, of which the end is not known."""
        return not self.ready and not self.cooldown_left


def aims(program: str, snapshot: Snapshot) -> bool:
    """Whether the adapter sends this program at her target."""
    can = snapshot.capabilities
    return can.laser if program == LASER else can.program_aim and program in AIMED


def slots(snapshot: Snapshot) -> list[Slot]:
    """Every program she could fire once it is ready, in the order of the Pods."""
    if not snapshot.capabilities.program:
        return []
    if snapshot.mode == "flight" or not snapshot.pods:
        if snapshot.program_name == LASER and not snapshot.capabilities.laser:
            return []
        pod = "" if snapshot.mode == "flight" else snapshot.pod
        return [Slot(pod, snapshot.program_name, snapshot.program_ready,
                     aimed=aims(snapshot.program_name, snapshot))]
    return [
        Slot(row.pod, row.program, can_fire(row, row.program, snapshot), row.cooldown_left,
             aims(row.program, snapshot))
        for row in snapshot.pods if offered(row, snapshot)
    ]


def offered(row: PodState, snapshot: Snapshot) -> bool:
    """Whether a Pod has a program that the adapter can fire."""
    return bool(row.program) and (row.program != LASER or snapshot.capabilities.laser)


def pod_ready(row: PodState) -> bool:
    return row.cooldown_left == 0 if row.ready is None else row.ready


def can_fire(row: PodState, program: str, snapshot: Snapshot) -> bool:
    """Whether a Pod can fire a program now. A second scan would end the one that runs."""
    return pod_ready(row) and not (program == SCANNER and snapshot.scan)


@dataclass(frozen=True)
class Loadout:
    """What the android carries, which decides the Pod actions she has."""

    pods: tuple[str, ...] = ()
    programs: tuple[tuple[str, str], ...] = ()  # (Pod, program)
    flight: bool = False
    kit: tuple[str, ...] = ()  # with the kit, every program she can fire


def loadout(snapshot: Snapshot) -> Loadout | None:
    """The current loadout, or None when this snapshot does not say."""
    if snapshot.mode == "flight":
        return Loadout(flight=True)
    if snapshot.mode != "world":
        return None
    if snapshot.pods:
        if any(row.program is None for row in snapshot.pods):
            return None
        return Loadout(
            tuple(row.pod for row in snapshot.pods),
            tuple((row.pod, row.program) for row in snapshot.pods if offered(row, snapshot)),
        )
    if not snapshot.capabilities.program:
        return None
    return Loadout((), (("", snapshot.program_name),))


def automatic_targets(
    snapshot: Snapshot, in_aim: Callable[[Enemy], bool] = shootable
) -> list[Enemy]:
    return [enemy for enemy in snapshot.enemies if in_aim(enemy) and hostile(enemy)]


def lockable_first(enemies: list[Enemy]) -> list[Enemy]:
    """Those the human could lock on to, or all when there is none. Another one may be
    scenery that never loses HP."""
    return [enemy for enemy in enemies if enemy.lockable] or enemies


def notable(enemy: Enemy) -> bool:
    return enemy.boss or (enemy.max_hp or enemy.hp) >= NOTABLE_HP


class Aliases:
    """Readable per-scene target IDs such as small-stubby-2."""

    def __init__(self, limit: int = 4096):
        self.limit = limit
        self.scope: tuple[str, str] | None = None
        self.by_native: OrderedDict[str, str] = OrderedDict()
        self.by_alias: dict[str, str] = {}
        self.counters: dict[str, int] = {}
        # The kinds that had an ID in any scene, such as small-stubby.
        self.kinds: set[str] = set()

    def enter(self, scope: tuple[str, str]) -> None:
        if scope != self.scope:
            self.scope = scope
            self.by_native.clear()
            self.by_alias.clear()
            self.counters.clear()

    def alias(self, enemy: Enemy) -> str:
        known = self.by_native.get(enemy.id)
        if known is not None:
            return known
        base = slug(display_name(enemy.name))
        self.kinds.add(base)
        self.counters[base] = self.counters.get(base, 0) + 1
        alias = f"{base}-{self.counters[base]}"
        self.by_native[enemy.id] = alias
        self.by_alias[alias] = enemy.id
        while len(self.by_native) > self.limit:
            _, evicted = self.by_native.popitem(last=False)
            self.by_alias.pop(evicted, None)
        return alias

    def candidates(self, text: str, present: Iterable[str] = ()) -> list[str]:
        """The native IDs a text fits, forgiving how it was typed.

        "Small Stubby [small-stubby-2]", "small stubby 2" and "Small_Stubby #2" all
        name one creature. A bare kind such as "moose" fits every creature of
        that kind in `present`.
        """
        if text in self.by_native:
            return [text]
        bracket = re.search(r"\[([^\[\]]+)\]", text)
        key, numbered = self._keys(bracket[1] if bracket else text)
        if numbered in self.by_alias:
            return [self.by_alias[numbered]]
        if not key:
            return []
        # An ID typed in round brackets names that one creature, or nobody once it is gone.
        # "Goliath Tank (Desert)" is no ID and falls through to the name.
        aside = re.search(r"\(([^()]+)\)", text)
        if aside and not bracket:
            inner = _dashed(aside[1])
            inner = re.sub(r"(?<=[a-z])(\d+)$", r"-\1", inner)
            if inner in self.by_alias:
                return [self.by_alias[inner]]
            if re.search(r"-\d+$", inner):
                return []
        # A bare name, also one that ends in a digit ("A2") or carries a place in
        # brackets ("Goliath Tank (Desert)"), which an alias leaves out.
        bases = {numbered[:24].strip("-"), key[:24].strip("-"), self._plain(text)}
        live = set(present)
        return [
            native
            for alias, native in self.by_alias.items()
            if alias.rsplit("-", 1)[0] in bases and native in live
        ]

    def known(self, text: str) -> bool:
        """Whether a text names a creature that had an ID in any scene, gone or not."""
        if text in self.by_native:
            return True
        names = {self._plain(text)}
        for part in (text, *re.findall(r"[\[(]([^\[\]()]+)[\])]", text)):
            names.update(self._keys(part))
        return any(name[:24].strip("-") in self.kinds or re.sub(r"-\d+$", "", name) in self.kinds
                   for name in names)

    @staticmethod
    def _keys(text: str) -> tuple[str, str]:
        """A text in the form of an ID, and the same with a dash before the number at its end."""
        key = re.sub(r"^the-", "", _dashed(text))
        return key, re.sub(r"(?<=[a-z])(\d+)$", r"-\1", key)

    @staticmethod
    def _plain(text: str) -> str:
        """The kind that a name stands for, without the place in brackets."""
        return slug(re.sub(r"^the\s+", "", text.strip(), flags=re.IGNORECASE))

    def label(self, enemy: Enemy) -> str:
        return f"{display_name(enemy.name)} [{self.alias(enemy)}]"


@dataclass(frozen=True)
class EncounterStarted:
    hostiles: tuple[Enemy, ...]


@dataclass(frozen=True)
class Reinforcements:
    hostiles: tuple[Enemy, ...]
    # They came while the end of the fight was held back.
    after_lull: bool = False


@dataclass(frozen=True)
class Destroyed:
    enemy: Enemy
    # Whose blow finished it ("neuro", "human", "partner", "other"), when the game recorded it.
    finisher: str | None = None
    # Neuro's program, when the blow was its.
    program: str = ""
    # The partner's name, when the blow was theirs.
    partner: str = ""


@dataclass(frozen=True)
class PeacefulDestroyed:
    """A peaceful machine that was destroyed near the android. It belongs to no fight."""

    kill: Destroyed


@dataclass(frozen=True)
class EncounterEnded:
    seconds: float  # until the last hostile was gone
    kills: tuple[Destroyed, ...] = ()
    player: str = ""  # the android played at the end; the next three are only this one's
    damage: int = 0  # HP the android lost, healing left out
    self_damage: int = 0  # HP it lost to its self-destruct or berserk mode
    dodges: int = 0  # the human's perfect dodges
    left: tuple[Enemy, ...] = ()  # hostiles of the fight that nobody destroyed, as last seen
    bullet_seconds: float = 0.0  # how long the gun was on with enemy bullets as its target
    bullet_shots: int = 0  # shots it sent at them; how many hit is not known


@dataclass(frozen=True)
class BossAppeared:
    """The game put its boss bar up, for an enemy that did not open the fight."""

    enemy: Enemy


@dataclass(frozen=True)
class BossHealth:
    enemy: Enemy
    percent: int  # 75, 50 or 25


@dataclass(frozen=True)
class BossRecovered:
    """A boss has HP again that it had lost in this scene."""

    enemy: Enemy
    percent: int  # the lowest quarter it had come down to


@dataclass(frozen=True)
class PlayerHurt:
    hp: int
    max_hp: int
    critical: bool
    by: Enemy | None = None


@dataclass(frozen=True)
class QuestNotice:
    status: str  # accepted, complete, failed, reported, updated
    name: str


@dataclass(frozen=True)
class DocumentOpened:
    title: str
    text: str


@dataclass(frozen=True)
class EndingReached:
    letter: str
    title: str  # empty when unknown


@dataclass(frozen=True)
class TrialStarted:
    """An arena fight with a rule of its own is about to begin."""

    trial: Trial
    # What broke the rule was on, and has been switched off.
    switched_off: bool = False


QUEST_REPEAT_SECONDS = 30
_QUEST = re.compile(r'"(?P<a>.+)" (?P<s>accepted|complete)\.|"(?P<b>.+)" (?P<u>updated)!'
                    r'|Reported "(?P<c>.+)"\.')


@dataclass(frozen=True)
class PlayerDied:
    by: Enemy | None = None
    fight: EncounterEnded | None = None  # the one that the android lost


@dataclass(frozen=True)
class Revived:
    player: str
    location: str = ""
    # The maximum HP now and before the death, when it is lower than before.
    lost_max_hp: tuple[int, int] | None = None


@dataclass(frozen=True)
class BodyRecovered:
    """The player has the plug-in chips back that stayed with the body at a death."""


@dataclass(frozen=True)
class LevelReached:
    level: int


@dataclass(frozen=True)
class ObjectiveChanged:
    text: str


@dataclass(frozen=True)
class AreaChanged:
    location: str


@dataclass(frozen=True)
class FastTravelled:
    destination: str


@dataclass(frozen=True)
class PodSwitched:
    pod: str  # A, B or C


@dataclass(frozen=True)
class PodFound:
    """The player has a Pod that was not there before."""

    pod: str  # A, B or C


@dataclass(frozen=True)
class FirstProgram:
    """The story gave a Pod a program in play, and no Pod had one before."""

    pod: str
    program: str


@dataclass(frozen=True)
class ProgramEquipped:
    """The human changed a Pod's program in the menu; either name can be empty."""

    pod: str
    program: str
    before: str


@dataclass(frozen=True)
class ModeChanged:
    mode: str  # flight or hacking
    entered: bool
    # How a hack ended, for one that `HackEnded` does not tell of.
    outcome: Literal["won", "time", "lives"] | None = None
    first: bool = False  # after the flight that the game begins with, before she had the Pod
    switched: bool = False  # the human plays the other android now, who is not in there
    gun_on: bool = False  # as she hears that a flight's guns are hers


@dataclass(frozen=True)
class HackEnded:
    """9S hacked a machine, or failed to."""

    hack: Hack
    machine: Enemy | None  # its row, None when it has none
    lost_by: Literal["time", "lives"] | None = None


@dataclass(frozen=True)
class RemoteControl:
    """The human began or ended to control a machine or a character of the story; None when it
    is not known which."""

    machine: HackedMachine | None
    entered: bool
    # Whether 9S was seen to hack it. The story also hands one over, and the bridge can start in
    # the middle.
    hacked: bool = True


@dataclass(frozen=True)
class PodSteered:
    """The human steers the Pod itself now, see `Snapshot.pod_steered`."""


@dataclass(frozen=True)
class AimChanged:
    independent: bool


@dataclass(frozen=True)
class GameStarted:
    player: str
    location: str = ""
    # Another character in the same game: Chapter Select, a load or a script.
    switched: bool = False


@dataclass(frozen=True)
class FocusEnded:
    enemy: Enemy
    reason: str  # destroyed, lost, peaceful or left (a reload or another scene)


@dataclass(frozen=True)
class ShotsMissing:
    """The Pod kept firing at this target without hurting it."""

    enemy: Enemy
    focus: bool


@dataclass(frozen=True)
class ShotsMissingOver:
    """A creature that a ShotsMissing was about loses HP after all."""

    enemy: Enemy


@dataclass(frozen=True)
class ProgramFailed:
    """A program or a Pod switch she asked for that the game did not carry out."""

    message: Phrase
    # The program, when it failed only because another android is played now.
    again: str = ""


@dataclass(frozen=True)
class SelfDestructStarted:
    """The human holds both sticks: the android's self-destruct, or A2's berserk mode."""

    berserk: bool = False


@dataclass(frozen=True)
class FishingNews:
    message: Phrase
    loud: bool = False


@dataclass(frozen=True)
class ScanResult:
    """What the Scanner found, once for each scan."""

    message: Phrase
    found: bool


@dataclass(frozen=True)
class StanceEnded:
    """The combat style she gave the partner no longer applies."""

    partner: str
    setting: str = ""  # what the game's setting was changed to, if that ended it
    left: bool = False  # whether the partner is gone while the same android is played


@dataclass(frozen=True)
class TauntEnded:
    """The taunt she asked for is over."""

    taken: tuple[Enemy, ...]  # as they were when the taunt took them
    turned: tuple[Enemy, ...] = ()  # those that were not hostile before
    reason: str = ""  # why it ended early, as a code
    # Of those in reach at the start that it did not take: the ones that went out of reach,
    # and the ones that the light did not fall on.
    left: tuple[Enemy, ...] = ()
    unlit: tuple[Enemy, ...] = ()


@dataclass(frozen=True)
class Patted:
    """The human pats the Pod."""


@dataclass(frozen=True)
class HealEnded:
    """What became of a recovery item she asked to use."""

    message: Phrase


@dataclass(frozen=True)
class HumanHealed:
    """The human used a recovery item."""

    size: str
    before: int  # HP
    after: int
    max_hp: int | None


@dataclass(frozen=True)
class ProgramReady:
    program: str
    pod: str = ""  # as in Slot


@dataclass(frozen=True)
class Hit:
    before: int  # HP
    after: Enemy
    # Less than the difference when something else hurt it in between.
    damage: int


@dataclass(frozen=True)
class ProgramOutcome:
    """What a program she fired did, as far as the snapshots show it."""

    program: str
    pod: str
    level: int | None  # the charge it reached, when she asked for one
    kills: tuple[Enemy, ...] = ()
    hits: tuple[Hit, ...] = ()
    # The Laser's target over the same time, when no hit is on record.
    target: Hit | None = None
    # What is known of that target: "missed", "destroyed" in the Laser's time, or "". "missed"
    # without a target is a Wire that pulled nobody.
    fate: str = ""
    healed: int = 0


Event = (
    EncounterStarted
    | Reinforcements
    | EncounterEnded
    | Destroyed
    | PeacefulDestroyed
    | BossAppeared
    | BossHealth
    | BossRecovered
    | PlayerHurt
    | PlayerDied
    | Revived
    | BodyRecovered
    | LevelReached
    | ObjectiveChanged
    | AreaChanged
    | FastTravelled
    | AimChanged
    | ModeChanged
    | HackEnded
    | RemoteControl
    | PodSwitched
    | PodFound
    | FirstProgram
    | PodSteered
    | ProgramEquipped
    | GameStarted
    | FocusEnded
    | ShotsMissing
    | ShotsMissingOver
    | ProgramFailed
    | SelfDestructStarted
    | StanceEnded
    | TauntEnded
    | Patted
    | HealEnded
    | HumanHealed
    | ProgramReady
    | FishingNews
    | ProgramOutcome
    | ScanResult
    | QuestNotice
    | DocumentOpened
    | EndingReached
    | TrialStarted
)


def partner_of(snapshot: Snapshot) -> Partner | None:
    """The partner android. A2 has none; the game still lists the last one for a while."""
    return None if snapshot.player == "A2" else snapshot.partner


def scope_of(snapshot: Snapshot) -> tuple[str, str]:
    return snapshot.session, snapshot.scene or snapshot.location


def body_of(snapshot: Snapshot) -> tuple[str, str, str]:
    """Whose HP, Pods and hits a snapshot shows. The game can hand the human the other
    android in the middle of a fight, and the scene goes on."""
    return *scope_of(snapshot), snapshot.player


def settling(candidate: tuple | None, value: object, now: float) -> tuple:
    """A value that counts once it has settled, with the time since when it is seen."""
    return candidate if candidate is not None and candidate[0] == value else (value, now)


def hurt_level(snapshot: Snapshot) -> int:
    """0, 1 for hurt or 2 for critical."""
    if snapshot.player_hp is None or not snapshot.player_max_hp:
        return 0
    fraction = snapshot.player_hp / snapshot.player_max_hp
    return 2 if fraction <= CRITICAL_FRACTION else 1 if fraction <= HURT_FRACTION else 0


# The game stands still: creature rows can drop out of a paused frame, and no
# fight ends while nobody plays.
FROZEN_MODES = ("paused", "menu")
# Ordinary play, on foot or in a flight unit.
PLAY_MODES = ("world", "flight")
# The human fights in these, though the Pod cannot in the last one.
FIGHT_MODES = (*PLAY_MODES, "controlling")


@dataclass
class _Toll:
    """What a fight cost one android so far, and the dodges."""

    damage: int = 0
    self_damage: int = 0
    hardest_hit: int = 0
    dodges: int = 0


@dataclass
class Fight:
    """What holds for one fight only. The next one starts with a new object, and between two
    fights there is a blank one."""

    began: float | None = None  # play time
    kills: list[Destroyed] = field(default_factory=list)
    # What it cost, by android.
    tolls: defaultdict[str, _Toll] = field(default_factory=lambda: defaultdict(_Toll))
    bullet_seconds: float = 0.0
    bullet_shots: int = 0
    # The IDs of all that took part, without the destroyed ones.
    engaged: set[str] = field(default_factory=set)
    # Those of them that still stand, as last seen.
    standing: dict[str, Enemy] = field(default_factory=dict)
    # Since when it has had no hostiles, in play time.
    calm_since: float | None = None
    # Since when its end is held back, on the clock.
    held_since: float | None = None
    # What the narrator has told Neuro of it: whether she knows, on this connection, that it is
    # running, whether an update has gone out, and how many hostiles had fallen by then.
    known: bool = False
    updated: bool = False
    kills_told: int = 0

    @property
    def kills_untold(self) -> bool:
        return len(self.kills) > self.kills_told


@dataclass(frozen=True)
class _Missing:
    """A tracked creature whose row left the snapshot, until it is judged."""

    enemy: Enemy  # its last row with HP left
    since: float  # play time
    # It went in ordinary play. A cutscene, a load or a cut to another android removes
    # creatures that nobody killed.
    ordinary: bool
    neuro_target: bool
    lost: int  # HP it lost since it was first seen

    def presumed_killed(self) -> bool:
        """Whether it was destroyed although there is no kill record.

        A machine that the game has at 0 HP gets one, also when it explodes or falls. Without
        one the game has taken it away, as it does with whole groups at full HP."""
        before = self.enemy
        if before.boss:
            if before.max_hp and self.lost < before.max_hp * BOSS_KILL_FRACTION:
                return False  # it had so little from the start
            if dying(before) and before.shielded:
                return False  # it is only down
            return dying(before) or bool(
                self.ordinary and before.max_hp
                and before.hp <= before.max_hp * BOSS_KILL_FRACTION
            )
        # The adapter has records of machines only, so an animal that was hurt counts too.
        hurt = before.max_hp is not None and before.hp < before.max_hp
        return self.ordinary and before.distance <= VANISH_METERS and (
            dying(before) or before.kind == "wildlife" and hurt
        )


@dataclass
class _Hacking:
    """The hacking minigame that goes on."""

    told: bool = False  # what came of a machine, which says that this is over
    board: HackBoard | None = None  # as last seen
    core_seen: bool = False  # on that board, at some time

    def see(self, board: HackBoard | None) -> None:
        if board is None:
            return
        if self.board is not None and self.board.number != board.number:
            self.core_seen = False
        self.core_seen |= any(enemy.kind == "core" for enemy in board.enemies)
        self.board = board

    def lost_by(self) -> Literal["time", "lives"] | None:
        """What it was lost by, from the last sight of its board."""
        if (board := self.board) is None:
            return None
        if not board.lives:
            return "lives"
        return "time" if board.time_left is not None and board.time_left < 1 else None

    def outcome(self) -> Literal["won", "time", "lives"] | None:
        """How a hack in one arena ended. None when that is not known, or it was left."""
        board = self.board
        if board is None or board.walk is not None or not self.core_seen:
            return None
        if board.lives and board.time_left != 0 and not any(
                enemy.kind == "core" for enemy in board.enemies):
            return "won"
        return self.lost_by()


class WorldTracker:
    """Turn successive snapshots into the few changes worth telling Neuro."""

    def __init__(self):
        self.aliases = Aliases()
        self.scope = NOWHERE
        self.seq: tuple[str, int] | None = None
        # Seconds of unfrozen play, the clock for vanished rows and the calm before a fight ends.
        self.play_time = 0.0
        # Seconds of ordinary play watched, the clock for what Neuro hears every so often.
        self.played = 0.0
        self.last_mode = ""
        self.seen_mode = self.seen_player = ""
        # The game's counters as last read. They run on from one fight to the next.
        self.last_dodges: int | None = None
        self.last_bullet_shots: int | None = None
        # The level last seen, in this scene and for this android.
        self.level: tuple[tuple[str, str], str, int] | None = None
        self.last_max_hp: int | None = None
        # The session, android, level and maximum HP last seen alive on foot.
        self.alive_max_hp: tuple[str, str, int | None, int] | None = None
        self.finishers: dict[str, Kill] = {}
        self.quests_seen: deque[tuple[str, str]] = deque(maxlen=64)
        self.quest_told: dict[tuple[str, str], float] = {}
        self.document_seen: tuple[str, str] | None = None
        self.ending_seen: tuple[str, str] | None = None
        # Since when each program is seen cooling down in play, by its Pod and name.
        self.cooling: dict[tuple[tuple[str, str, str], str, str], float] = {}
        self.program_seen = float("-inf")
        # The player's hit counter, per player struct (a load or switch starts another).
        self.hit_seq: tuple[tuple[str, str, str], int] | None = None
        self.hit_by: tuple[Enemy, float] | None = None
        # Whether the HP lost since the last snapshot is the android's own doing.
        self.self_inflicted = False
        self.final_at = float("-inf")  # when a self-destruct was last past its countdown
        self.berserk = False
        self.hurt_level = 0
        self.dead = False
        # The game reached an ending after the death: what is played next is no return from it.
        self.ended = False
        self.objective = ""
        self.location = ""
        self.last_update = float("-inf")
        self.started_session: str | None = None
        self.started_player = ""
        self.area_candidate: tuple[str, float] | None = None
        # The last area and room since a load, which can leave the save's area code behind.
        self.play_area: int | None = None
        self.play_room: int | None = None
        self.area_newer = False
        # The access point id of a fast travel that is still loading.
        self.travel: str | None = None
        self.mode_player = ""  # whom the special mode, or none, was last seen with
        self.patted_at = float("-inf")
        self.pod: str = ""
        self.pod_candidate: tuple[str, float] | None = None
        self.pod_steered = False
        self.pod_steered_since: float | None = None  # play with the other value, without a break
        # The android died in the section and play went on, perhaps somewhere else.
        self.special_died = False
        # The Pods the player is known to have in this scene, and those in the last snapshot.
        self.owned: tuple[tuple[str, str, str], frozenset[str], frozenset[str]] | None = None
        # The program on each Pod when it was last seen, and whether a menu opened since.
        self.equipped: tuple[tuple[str, str, str], dict[str, str]] | None = None
        self.menu_opened = False
        self._new_process()

    def _new_process(self) -> None:
        """What a game process that has closed takes with it."""
        # Seen, but not yet for long enough to be the special mode.
        self.special_candidate: tuple[str | None, float] | None = None
        # The scene in which she last knew that the guns of this flight are hers, NOWHERE when
        # she has not been told, and None on foot.
        self.flight_told: tuple[str, str] | None = None
        self.had_pod = False  # Neuro could use the Pod of an android on foot
        self.hacking: _Hacking | None = None
        self.hack_seen = 0  # the last hack she heard the end of
        self.taken = ""  # the ID of the last machine that a hack gave 9S to steer
        # The machine that 9S steers, as last seen, and the ID of the one she was told of: ""
        # when it is not known, None for none.
        self.controlled: HackedMachine | None = None
        self.steering: str | None = None
        self.last_recovered: int | None = None
        self._new_scene()

    def _new_scene(self) -> None:
        """What a load or a respawn ends."""
        # The announced ones that were not destroyed, as last seen. One that comes back in a later
        # fight of the scene is not announced again.
        self.bosses: dict[str, Enemy] = {}
        # The lowest quarter that she was told of for each boss, and the most HP that each creature
        # was seen with. They keep them after a fight. A boss that is in its last quarter from the
        # first moment is a body that the game sets up so, which says nothing about a fight.
        self.health_marks: dict[str, int] = {}
        self.most_hp: dict[str, int] = {}
        self.aim: bool | None = None
        self.aim_candidate: tuple[bool, float] | None = None
        self._forget_fight()

    def _forget_fight(self) -> None:
        """Drop the current fight and its creatures without an end to tell. The time and
        the HP that pass until tracking goes on belong to no fight."""
        self.fight = Fight()
        # Everything below is followed between fights too: a kill or a hit can come before one.
        self.alive: dict[str, Enemy] = {}
        self.unlockable: dict[str, float] = {}  # when nobody could last lock on to each
        self.missing: dict[str, _Missing] = {}
        # Whether play has not been watched since a gap of AWAY_SECONDS.
        self.away = False
        self.last_hp: int | None = None
        self.played_at: float | None = None

    @property
    def flying(self) -> bool:
        """Whether the android fights in a flight unit, also while 9S hacks from it."""
        return self.flight_told is not None

    def hacked(self, machine: HackedMachine | None) -> bool:
        """Whether 9S was seen to get this machine by a hack."""
        return machine is not None and machine.id == self.taken

    @property
    def special_mode(self) -> str | None:
        """Hacking comes on top of a flight and of a machine that is steered."""
        return ("hacking" if self.hacking is not None else "controlling"
                if self.steering is not None else "flight" if self.flying else None)

    @property
    def in_combat(self) -> bool:
        return self.fight.began is not None

    @property
    def fight_seconds(self) -> float:
        """How long the current fight has run, without pauses and menus."""
        return self.play_time - self.fight.began if self.in_combat else 0.0

    @property
    def holding(self) -> bool:
        """Whether the current fight is over unless more hostiles come. Its end is held back."""
        return self.fight.held_since is not None

    @property
    def toll(self) -> _Toll:
        """What the current fight cost the android the human plays."""
        return self.fight.tolls[self.started_player]

    @property
    def fighting(self) -> bool:
        return self.in_combat and not self.holding

    def update(
        self, snapshot: Snapshot, now: float, neuro_targets: frozenset[str] = frozenset(),
        *, at_bullets: bool = False,
    ) -> list[Event]:
        """Process each new snapshot once; repeated calls with the same one are no-ops.
        `at_bullets`: her gun is on and enemy bullets are its target."""
        key = (snapshot.session, snapshot.seq)
        if key == self.seq:
            return []
        self.seq = key
        if now - self.last_update <= OBSERVATION_GAP_SECONDS:
            if snapshot.mode in PLAY_MODES and self.last_mode in PLAY_MODES:
                self.played += now - self.last_update
        else:
            # Whatever vanished while we were not looking is not a kill we saw.
            self.alive = {}
            self.missing = {}
            self.fight.standing = {}
            self.bosses = {}
            self.away = self.away or now - self.last_update >= AWAY_SECONDS
            if self.away and self.holding:
                self._forget_fight()  # its end would be old news
        self.last_update = now
        self.last_mode = snapshot.mode
        events: list[Event] = []
        scope = scope_of(snapshot)
        if (scope == self.scope
                and snapshot.player not in ("", self.started_player)
                and not self.bosses.keys().isdisjoint(self.fight.standing)):
            # The scene cuts to the other android while a boss still stands. The fight goes on.
            self.fight.calm_since = self.fight.held_since = None
        if self.holding and self._no_more_to_come(snapshot, now):
            events.append(self._end())
        if scope != self.scope:
            if scope[0] != self.scope[0]:
                self._new_process()
            else:
                self._new_scene()
            self.scope = scope
            self.aliases.enter(scope)
        objective = " ".join(snapshot.objective.split())
        if objective and objective != self.objective:
            events.append(ObjectiveChanged(objective))
            self.objective = objective
        events += self._fast_travel(snapshot)
        area = self._area(snapshot, now)
        if area and self.holding:
            events.append(self._end())
        events += area
        if self.hacking is not None:
            self.hacking.see(snapshot.hack_board)
        events += self._hack(snapshot)
        events += self._special_mode(snapshot, now)
        events += self._pod(snapshot, now)
        events += self._pods_found(snapshot)
        events += self._equipped(snapshot)
        events += self._pod_steered(snapshot, now)
        events += self._program(snapshot, now)
        events += self._quests(snapshot, now)
        events += self._document(snapshot)
        events += self._ending(snapshot)
        events += self._pat(snapshot, now)
        events += self._level(snapshot)
        events += self._body(snapshot)
        self._dodged(snapshot)
        self._shot_at_bullets(snapshot)
        if snapshot.player_hp is None:
            # Loading or title screen: creature rows are absent, not destroyed.
            self.hit_seq = None
            self.seen_mode = snapshot.mode
            return events
        # Pauses, menus and cutscenes inside a section switch nothing, nor does a hack in the air.
        switching = snapshot.mode in PLAY_MODES and (snapshot.mode == "flight") != self.flying
        if switching:
            # A flight unit fights other creatures than the android on foot. Tracking
            # restarts quietly once the switch is confirmed. Only a boss that the scene before
            # it has shown is still the same fight.
            if not any(enemy.id in self.bosses and enemy.id in self.fight.standing
                       for enemy in snapshot.enemies):
                self._forget_fight()
            return events + self._player(snapshot, now)
        if "hacking" in (snapshot.mode, self.special_mode):
            # The Pod sits out hacking, and the fight goes on after it. Its end is told
            # first. The time and the HP that the hacking takes are not the fight's.
            self.fight.calm_since = self.last_hp = self.played_at = None
            self.seen_mode = "hacking"
            events += self._player(snapshot, now)
            if self.dead:
                self._forget_fight()  # the death has ended it
            return events
        # A new game, or another character after a chapter select, a load or a script.
        switched = bool(snapshot.player and self.started_player
                        and snapshot.player != self.started_player)
        if snapshot.mode != "loading" and (snapshot.session != self.started_session or switched):
            switched = snapshot.session == self.started_session
            self.started_session = snapshot.session
            self.started_player = snapshot.player
            self.location = location_of(snapshot) or self.location
            self.area_candidate = None
            self.pod, self.pod_candidate = snapshot.pod, None
            self.dead = False
            # The line names this android's HP. What the other one had is no loss.
            self.last_hp, self.hurt_level = None, hurt_level(snapshot)
            events = [e for e in events if not isinstance(e, AreaChanged | PodSwitched)]
            events.insert(0, GameStarted(
                snapshot.player or phrase("names.player"), location_of(snapshot), switched=switched
            ))
        elif snapshot.player and snapshot.mode != "loading":
            # A load can show the next character before play resumes; announce it then.
            self.started_player = snapshot.player
        events += self._player(snapshot, now)
        if self.dead:
            # The death ends the fight, and what the scene still shows is not another one.
            self._forget_fight()
        else:
            events += self._creatures(snapshot, now, neuro_targets, at_bullets)
        events += self._aim(snapshot, now)
        return events

    def _no_more_to_come(self, snapshot: Snapshot, now: float) -> bool:
        """Whether a fight whose end is held back is over for good: nobody came in time, or the
        game goes on with something else. A death tells the end itself."""
        if snapshot.player_hp == 0 or snapshot.mode == "dead":
            return False
        if snapshot.session != self.scope[0]:
            return False
        return (
            now - self.fight.held_since >= self._patience()
            or scope_of(snapshot) != self.scope
            or snapshot.player_hp is None
            or snapshot.mode not in (*FIGHT_MODES, "paused")
            or snapshot.mode in PLAY_MODES
            and (snapshot.mode == "flight") != (self.special_mode == "flight")
        )

    def _patience(self) -> float:
        """How long the end of the fight is held back. A boss that still stands may only be away
        for a phase of its fight, or the scene shows the other android. The hostiles of a flight
        come in waves."""
        short = self.fight.calm_since - self.fight.began < LONG_FIGHT_SECONDS
        if short or self.flying or any(notable(enemy) for enemy in self.fight.standing.values()):
            return JOIN_SECONDS
        return LONG_JOIN_SECONDS

    def _end(self) -> EncounterEnded:
        result = self._result()
        self.fight = Fight()
        return result

    def _quests(self, snapshot: Snapshot, now: float) -> list[Event]:
        events: list[Event] = []
        for notice in snapshot.quests:
            key = (snapshot.session, notice.id)
            match = _QUEST.fullmatch(notice.text)
            if key in self.quests_seen or match is None:
                continue
            self.quests_seen.append(key)
            status = match["s"] or match["u"] or phrase("context.quest_reported")
            if notice.failed:
                status = phrase("context.quest_failed")
            notice_key = (status, match["a"] or match["b"] or match["c"])
            # Two quest windows on screen at once can each look like a new notice
            # every frame; the same notice is news once per QUEST_REPEAT_SECONDS.
            # The game also shows "updated" beside "accepted" and "complete" of the same quest.
            told = [notice_key]
            if status == "updated":
                told += [(other, notice_key[1]) for other in ("accepted", "complete")]
            if any(now - self.quest_told.get(k, -1e9) < QUEST_REPEAT_SECONDS for k in told):
                continue
            if len(self.quest_told) > 64:
                self.quest_told.clear()
            self.quest_told[notice_key] = now
            # A quest can fail, be taken up again and fail again in that time.
            failed = phrase("context.quest_failed")
            for other in ("accepted", "updated") if status == failed else (failed,):
                self.quest_told.pop((other, notice_key[1]), None)
            if status != "updated":
                events = [e for e in events if e != QuestNotice("updated", notice_key[1])]
            events.append(QuestNotice(*notice_key))
        return events

    def _document(self, snapshot: Snapshot) -> list[Event]:
        document = snapshot.document
        if document is None or (snapshot.session, document.id) == self.document_seen:
            return []
        self.document_seen = (snapshot.session, document.id)
        return [DocumentOpened(document.title, document.text)]

    def _ending(self, snapshot: Snapshot) -> list[Event]:
        ending = snapshot.ending
        if ending is None or (snapshot.session, ending.id) == self.ending_seen:
            return []
        self.ending_seen = (snapshot.session, ending.id)
        self.ended = self.dead
        return [EndingReached(ending.letter, ending.title)]

    def _level(self, snapshot: Snapshot) -> list[Event]:
        """A level the android has gained. A load or another android has a level of its own."""
        if snapshot.mode == "loading" or not snapshot.player or snapshot.player_level is None:
            return []
        before = self.level
        self.level = (scope_of(snapshot), snapshot.player, snapshot.player_level)
        if before is None or before[:2] != self.level[:2] or self.level[2] <= before[2]:
            return []
        return [LevelReached(snapshot.player_level)]

    def _body(self, snapshot: Snapshot) -> list[Event]:
        # Counted from zero again in a new game process, like the dodges.
        before, self.last_recovered = self.last_recovered, snapshot.bodies_recovered
        return [BodyRecovered()] if before is not None and before < self.last_recovered else []

    def _dodged(self, snapshot: Snapshot) -> None:
        # The adapter counts from zero again in a new game process.
        before, self.last_dodges = self.last_dodges, snapshot.perfect_dodges
        if self.fighting and before is not None:
            self.toll.dodges += max(snapshot.perfect_dodges - before, 0)

    def _shot_at_bullets(self, snapshot: Snapshot) -> None:
        shots = snapshot.pod_feedback.intercept_shots
        before, self.last_bullet_shots = self.last_bullet_shots, shots
        if self.fighting and before is not None:
            self.fight.bullet_shots += max(shots - before, 0)

    def _pat(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Report a pat when it begins."""
        if snapshot.player_action != "pat":
            return []
        before, self.patted_at = self.patted_at, now
        return [Patted()] if now - before > PAT_SETTLE_SECONDS else []

    def _pod(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Report a settled change of the selected Pod (the first one quietly)."""
        if not snapshot.pod or snapshot.mode != "world" or snapshot.pod == self.pod:
            self.pod_candidate = None
            return []
        if not self.pod:
            self.pod = snapshot.pod
            return []
        self.pod_candidate = settling(self.pod_candidate, snapshot.pod, now)
        if now - self.pod_candidate[1] < AIM_SETTLE_SECONDS:
            return []
        self.pod, self.pod_candidate = snapshot.pod, None
        return [PodSwitched(snapshot.pod)]

    def _pods_found(self, snapshot: Snapshot) -> list[Event]:
        """The Pods the player gets during play. A load or another android brings its own."""
        if snapshot.mode != "world" or not snapshot.pods:
            return []
        scope, now = body_of(snapshot), frozenset(row.pod for row in snapshot.pods)
        known, last = self.owned[1:] if self.owned and self.owned[0] == scope else (now, now)
        # One snapshot can show a Pod whose flag the adapter could not read.
        found = (now & last) - known
        self.owned = (scope, known | found, now)
        return [PodFound(pod) for pod in sorted(found)]

    def _equipped(self, snapshot: Snapshot) -> list[Event]:
        """The programs the human changed in a menu, and the first one, which the story gives
        in play. What a load or the story changes otherwise is not told."""
        if snapshot.mode in FROZEN_MODES:
            self.menu_opened = True
        elif snapshot.mode != "world":
            self.equipped = None
        if snapshot.mode != "world" or not snapshot.pods:
            return []
        if any(row.program is None for row in snapshot.pods):
            return []
        now = {row.pod: row.program or "" for row in snapshot.pods}
        scope, before = self.equipped or (None, {})
        opened, self.menu_opened = self.menu_opened, False
        self.equipped = (body_of(snapshot), now)
        if scope != body_of(snapshot) or now.keys() != before.keys():
            return []
        if not opened:
            return [FirstProgram(pod, program) for pod, program in now.items()
                    if program and not any(before.values())]
        return [ProgramEquipped(pod, program, before[pod])
                for pod, program in now.items() if program != before[pod]]

    def _pod_steered(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Told once play has settled: a tenth of a second of it can come before a cutscene."""
        if snapshot.mode == "loading":
            self.pod_steered = False  # after a death it is told again
        if snapshot.mode != "world" or snapshot.pod_steered == self.pod_steered:
            self.pod_steered_since = None
            return []
        if self.pod_steered_since is None:
            self.pod_steered_since = now
        if now - self.pod_steered_since < MODE_SETTLE_SECONDS:
            return []
        self.pod_steered, self.pod_steered_since = snapshot.pod_steered, None
        return [PodSteered()] if snapshot.pod_steered else []

    def _program(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Report each program coming back from a cooldown seen in play, with hostiles near."""
        if snapshot.mode == "loading" or now - self.program_seen > OBSERVATION_GAP_SECONDS:
            self.cooling = {}
        self.program_seen = now
        # Outside play the adapter reports no program, which is not a cooldown.
        if snapshot.mode not in PLAY_MODES or not snapshot.capabilities.program:
            return []
        before, self.cooling = self.cooling, {}
        events: list[Event] = []
        for slot in slots(snapshot):
            here = body_of(snapshot), slot.pod, slot.program
            since = before.get(here)
            # While one program charges, no other is ready, cooldown or not.
            cooling = slot.cooldown_left is None or slot.cooldown_left > 0 or since is not None
            if not slot.ready and cooling:
                self.cooling[here] = now if since is None else since
            elif since is not None and now - since >= MIN_PROGRAM_COOLDOWN_SECONDS:
                events.append(ProgramReady(slot.program, slot.pod))
        return events if hostiles(snapshot) else []

    def _hack(self, snapshot: Snapshot) -> list[Event]:
        hack = snapshot.hack
        if hack is None or hack.id == self.hack_seen:
            return []
        self.hack_seen = hack.id
        if hack.outcome == "controlled":
            self.taken = hack.machine
        if hack.destroyed:
            # The machine's own record can name the hit before the hack.
            self.finishers[hack.machine] = Kill(id=hack.machine, by="human")
        missing = self.missing.get(hack.machine)
        rows = {enemy.id: enemy for enemy in snapshot.enemies}
        lost_by = None
        if self.hacking is not None:
            lost_by = self.hacking.lost_by() if hack.outcome == "failed" else None
            self.hacking = _Hacking(told=True)  # the board says nothing about the next hack
        return [HackEnded(hack, rows.get(hack.machine) or self.alive.get(hack.machine)
                          or (missing and missing.enemy), lost_by)]

    def _special_mode(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Flight units, hacking and remote control, which change what Neuro controls for a
        while."""
        if snapshot.mode == "controlling":
            self.controlled = snapshot.controlled or (
                self.controlled if self.steering is not None else None)
        # Cutscenes and deaths inside such a section don't end it.
        if snapshot.mode in ("paused", "menu", "loading", "cutscene", "dead"):
            return []
        mode = snapshot.mode if snapshot.mode in ("flight", "hacking", "controlling") else None
        player = snapshot.player or self.mode_player
        if mode == self.special_mode:
            self.special_candidate, self.special_died = None, False
            self.had_pod |= mode is None and snapshot.capabilities.fire
            self.mode_player = player
            return self._flight_guns(snapshot)
        self.special_candidate = settling(self.special_candidate, mode, now)
        outcome = self.hacking and self.hacking.outcome()
        # One android fights in a flight unit and the other on foot, and a script or the load
        # after a death goes from one to the other.
        other = (mode == "flight" or self.flying) and player != self.mode_player
        # Neuro is asked about a hacking board at once, and hears first that a hack has started.
        # What came of a hack of 9S's own can take a moment more.
        certain = (other or mode == "hacking" and snapshot.hack_board is not None
                   or outcome is not None and mode is None and snapshot.player != "9S")
        if now - self.special_candidate[1] < MODE_SETTLE_SECONDS and not certain:
            return []
        self.special_candidate, self.mode_player = None, player
        events: list[Event] = []
        if self.hacking is not None and not self.hacking.told:
            events.append(ModeChanged("hacking", entered=False, outcome=outcome))
        self.hacking = None
        # 9S also hacks from the flight unit and from a machine, and is still in it afterwards.
        if mode not in ("flight", "hacking"):
            if self.flight_told not in (None, NOWHERE):
                events.append(ModeChanged("flight", entered=False, switched=other,
                                          first=not self.had_pod))
            self.flight_told = None
        if self.steering is not None and mode not in ("hacking", "controlling"):
            events.append(RemoteControl(self.controlled, entered=False,
                                        hacked=self.hacked(self.controlled)))
            self.steering = self.controlled = None
        if self.special_died:  # the death has said that it is over
            events, self.special_died = [], False
        if mode == "controlling":
            # 9S can hack another machine from this one, and keeps it when that fails.
            steered = self.controlled.id if self.controlled else ""
            if steered != self.steering:
                self.steering = steered
                events.append(RemoteControl(self.controlled, entered=True,
                                            hacked=self.hacked(self.controlled)))
        elif mode == "flight":
            self.flight_told = self.flight_told or NOWHERE
            events += self._flight_guns(snapshot)
        elif mode == "hacking":
            self.hacking = _Hacking()
            self.hacking.see(snapshot.hack_board)
            events.append(ModeChanged(mode, entered=True))
        return events

    def _flight_guns(self, snapshot: Snapshot) -> list[Event]:
        """A flight is told once its guns are Neuro's. The story can keep them locked for the
        first minute, and again after a load."""
        if snapshot.mode != "flight":
            return []
        if not snapshot.capabilities.fire:
            if self.flight_told != self.scope:
                self.flight_told = NOWHERE
            return []
        untold, self.flight_told = self.flight_told == NOWHERE, self.scope
        return [ModeChanged("flight", entered=True)] if untold else []

    def _fast_travel(self, snapshot: Snapshot) -> list[Event]:
        """Name the access point once the trip's load is over."""
        if snapshot.mode == "loading":
            self.travel = snapshot.fast_travel or self.travel
            return []
        if self.travel is None:
            return []
        point = ACCESS_POINTS.get(self.travel, "")
        destination = shown_place(point, snapshot) or location_of(snapshot)
        self.travel = None
        # The arrival is the news; the area it lands in is not a second one.
        self.location = location_of(snapshot) or self.location
        self.area_candidate = None
        return [FastTravelled(destination)]

    def _area(self, snapshot: Snapshot, now: float) -> list[Event]:
        """Announce a named area once it has been stable for a few seconds."""
        # In a hack, the area is the board's. Nobody walks anywhere while dead or paused.
        if snapshot.mode in ("hacking", "dead", "paused", "menu"):
            self.area_candidate = None
            return []
        if snapshot.mode == "loading":
            self.play_area = self.play_room = None
            self.area_newer = False
        else:
            if snapshot.room not in (None, self.play_room):
                self.play_room, self.area_newer = snapshot.room, False
            if snapshot.area not in (None, self.play_area):
                self.area_newer = self.play_area is not None
                self.play_area = snapshot.area
        location = location_of(snapshot, self.area_newer)
        if not location or snapshot.mode == "loading" or location == self.location:
            self.area_candidate = None
            return []
        self.area_candidate = settling(self.area_candidate, location, now)
        if now - self.area_candidate[1] < AREA_SETTLE_SECONDS:
            return []
        self.location = location
        self.area_candidate = None
        return [AreaChanged(location)]

    def _attacker(self, snapshot: Snapshot, now: float) -> Enemy | None:
        """Who landed the latest hit on the player, if it was recent."""
        hit, here = snapshot.last_hit, body_of(snapshot)
        if self.hit_seq is not None and self.hit_seq[0] != here:
            self.hit_by = None
        elif hit is not None and self.hit_seq is not None and hit.seq != self.hit_seq[1]:
            row = next((e for e in snapshot.enemies if e.id == hit.by), None)
            self.hit_by = (row, now) if row is not None else None
        self.hit_seq = (here, hit.seq) if hit is not None else None
        if self.hit_by is None or now - self.hit_by[1] > HIT_MEMORY_SECONDS:
            return None
        return self.hit_by[0]

    def _own_doing(self, snapshot: Snapshot, now: float) -> bool:
        """Whether HP the android has just lost went to its self-destruct, which leaves
        1 HP, or to berserk mode, which drains it. The game counts neither as a hit."""
        if snapshot.player_action == "self_destruct_final":
            self.final_at = now
        berserk, self.berserk = self.berserk or bool(snapshot.berserk), bool(snapshot.berserk)
        if snapshot.player_hp == 1 and now - self.final_at <= EXPLOSION_SECONDS:
            return True
        hit = snapshot.last_hit is not None and self.hit_seq is not None and (
            self.hit_seq != (body_of(snapshot), snapshot.last_hit.seq)
        )
        return berserk and not hit

    def _player(self, snapshot: Snapshot, now: float) -> list[Event]:
        hp, maximum = snapshot.player_hp, snapshot.player_max_hp
        self.self_inflicted = self._own_doing(snapshot, now)
        attacker = self._attacker(snapshot, now)
        if hp == 0 or snapshot.mode == "dead":
            if not self.dead:
                self.dead = True
                self.ended = False
                return [PlayerDied(attacker, self._result() if self.in_combat else None)]
            return []
        events: list[Event] = []
        if self.dead:
            if snapshot.mode in ("paused", "menu", "loading", "cutscene"):
                # Still on a game-over or system screen, or the game has the new HP and
                # goes on loading for another ten seconds. In a cutscene, the maximum HP
                # and the marker of the objective are not there yet.
                return []
            # Continue or reload after a death, in whatever mode play resumes.
            self.dead = False
            self.special_died = True
            self.hurt_level = 0
            if not self.ended:
                here = location_of(snapshot)
                events.append(Revived(
                    snapshot.player or phrase("names.player"), here, self._lost_max_hp(snapshot)
                ))
                # The line about the return names the place; the area is not a second one.
                self.location = here or self.location
                self.area_candidate = None
        if not maximum:
            return events
        if snapshot.mode == "world":
            self.alive_max_hp = (snapshot.session, snapshot.player, snapshot.player_level, maximum)
        fraction, level = hp / maximum, hurt_level(snapshot)
        # Re-arm only after healing clearly above a threshold.
        if level < self.hurt_level:
            limit = CRITICAL_FRACTION if self.hurt_level == 2 else HURT_FRACTION
            if fraction > limit + 0.1:
                self.hurt_level = level
            return events
        if level > self.hurt_level:
            self.hurt_level = level
            events.append(PlayerHurt(hp, maximum, critical=level == 2,
                                     by=None if self.self_inflicted else attacker))
        return events

    def _lost_max_hp(self, snapshot: Snapshot) -> tuple[int, int] | None:
        """The maximum HP now and before the death, when the chips that stay with the body
        lowered it. Another level or android means that another save was loaded."""
        if self.alive_max_hp is None or not snapshot.player_max_hp:
            return None
        *who, before = self.alive_max_hp
        if who != [snapshot.session, snapshot.player, snapshot.player_level]:
            return None
        return (snapshot.player_max_hp, before) if snapshot.player_max_hp < before else None

    def _fighting(self, enemy: Enemy, neuro_targets: frozenset[str]) -> bool:
        """Whether this creature is part of a fight right now.

        Without the game's word for it, damage alone does not count: a machine that somebody
        hurt stays damaged for good, also far away and out of sight.
        """
        if hostile(enemy) and (enemy.hostile or enemy.boss or enemy.attacking_player):
            return True
        before = self.alive.get(enemy.id)
        hurt = before is not None and enemy.hp < before.hp
        if not (self.in_combat and enemy.id in self.fight.engaged):
            return hurt and hostile(enemy)
        # The game can call an animal calm for moments while she shoots at it.
        return not enemy.ally and (
            hurt or enemy.id in neuro_targets or (hostile(enemy) and enemy.visible is not False)
        )

    def _starts_fight(self, enemy: Enemy, snapshot: Snapshot, now: float) -> bool:
        """In a talk the game can call those who speak hostile, though nothing hurts them and
        nobody can lock on to them, except for moments."""
        return (
            enemy.lockable
            and now - self.unlockable.get(enemy.id, float("-inf")) > UNLOCKABLE_SECONDS
            or enemy.boss or enemy.shielded or snapshot.mode == "flight"
            or enemy.max_hp is not None and enemy.hp < enemy.max_hp
        )

    def _result(self) -> EncounterEnded:
        """What happened in the fight so far."""
        end = self.play_time if self.fight.calm_since is None else self.fight.calm_since
        return EncounterEnded(
            end - self.fight.began, tuple(self.fight.kills), self.started_player,
            self.toll.damage, self.toll.self_damage, self.toll.dodges,
            # Whether one that has just vanished was destroyed is not known yet.
            tuple(e for e in self.fight.standing.values() if e.id not in self.missing),
            self.fight.bullet_seconds, self.fight.bullet_shots,
        )

    def _creatures(
        self, snapshot: Snapshot, now: float, neuro_targets: frozenset[str], at_bullets: bool
    ) -> list[Event]:
        lost = max((self.last_hp or 0) - (snapshot.player_hp or 0), 0)
        if self.seen_mode in FROZEN_MODES or snapshot.player_max_hp != self.last_max_hp:
            lost = 0  # The menu took a chip out. No hit did.
        self.last_hp, self.last_max_hp = snapshot.player_hp, snapshot.player_max_hp
        own = lost if self.self_inflicted else 0
        current = [
            enemy for enemy in snapshot.enemies
            if nearby(enemy, reach(snapshot)) and self._fighting(enemy, neuro_targets)
        ]
        attacked = lost > own or (
            self.hit_by is not None and now - self.hit_by[1] <= HIT_MEMORY_SECONDS)
        if not (self.in_combat or attacked
                or any(self._starts_fight(enemy, snapshot, now) for enemy in current)):
            current = []
        self.unlockable.update((e.id, now) for e in snapshot.enemies if not e.lockable)
        if self.fighting or self.in_combat and current:
            self.toll.hardest_hit = max(self.toll.hardest_hit, lost - own)
            self.toll.damage += lost - own
            self.toll.self_damage += own
        frozen = snapshot.mode in FROZEN_MODES
        if self.played_at is not None and not frozen:
            self.play_time += now - self.played_at
            if (at_bullets and self.in_combat and self.fight.calm_since is None
                    and snapshot.mode == "world"):
                self.fight.bullet_seconds += now - self.played_at
        self.played_at = now
        if frozen:
            return []
        found = False  # a fight that was already running when she came back
        if self.away and not any(enemy.id in self.fight.engaged for enemy in current):
            self._forget_fight()  # it ended while nobody watched
            found, lost, own = True, 0, 0
        self.away = False
        events: list[Event] = []
        rows = {enemy.id: enemy for enemy in snapshot.enemies}
        if len(self.finishers) > 256:
            self.finishers.clear()
        self.finishers.update((kill.id, kill) for kill in snapshot.kills)
        for enemy in snapshot.enemies:
            if enemy.hp > 0:
                # A new machine can take a dead one's id; its kill is not that one's.
                self.finishers.pop(enemy.id, None)
            if nearby(enemy, reach(snapshot)):
                self.aliases.alias(enemy)
        ordinary = (self.seen_mode in FIGHT_MODES and snapshot.mode in FIGHT_MODES
                    and snapshot.player == self.seen_player)
        for enemy_id, before in list(self.alive.items()):
            after = rows.get(enemy_id)
            if after is None or after.hp == 0:
                del self.alive[enemy_id]
                self.missing[enemy_id] = _Missing(
                    before, self.play_time, ordinary, enemy_id in neuro_targets,
                    self.most_hp.get(enemy_id, before.hp) - before.hp,
                )
        for kill_id in self.finishers.keys() & self.fight.standing.keys() - self.missing.keys():
            if kill_id not in rows:  # destroyed after it had gone out of range
                self.missing[kill_id] = _Missing(
                    self.fight.standing[kill_id], self.play_time, False, False, 0)
        resumed = self.seen_mode == "cutscene"
        self.seen_mode, self.seen_player = snapshot.mode, snapshot.player
        for enemy_id, gone in list(self.missing.items()):
            after = rows.get(enemy_id)
            if after is not None and after.hp > 0:
                del self.missing[enemy_id]  # it blinked out and came back
                continue
            settled = self.play_time - gone.since >= VANISH_SETTLE_SECONDS
            # A dead row or the game's kill record settles it at once.
            killed = after is not None or enemy_id in self.finishers or (
                settled and gone.presumed_killed()
            )
            if not (killed or settled):
                continue
            del self.missing[enemy_id]
            before = gone.enemy
            if killed or not notable(before) and (
                    not gone.ordinary or before.distance <= VANISH_METERS):
                # What the game takes away can be alive or not.
                self.fight.standing.pop(enemy_id, None)
            if not killed:
                continue
            self.bosses.pop(enemy_id, None)
            self.health_marks.pop(enemy_id, None)
            self.most_hp.pop(enemy_id, None)
            # The game can send a new machine with its ID into the same fight.
            fought = enemy_id in self.fight.engaged
            self.fight.engaged.discard(enemy_id)
            if before.ally:
                continue  # one that 9S turned in this fight
            kill = self.finishers.get(enemy_id)
            mate = partner_of(snapshot)
            partner = mate.name if mate else ""
            if kill is None or (kill.by == "partner" and not partner):
                destroyed = Destroyed(before)
            else:
                destroyed = Destroyed(before, kill.by, kill.program,
                                      partner if kill.by == "partner" else "")
            # Her first strike on a machine that had not noticed the android: the game has not
            # called it hostile yet, and only its kill record says that it was destroyed.
            struck = kill and kill.by == "neuro" and before.hostile is None
            if hostile(before) or gone.neuro_target or fought or struck:
                events.append(destroyed)
                if self.in_combat:
                    self.fight.kills.append(destroyed)
            elif (before.kind == "machine" and before.hostile is False
                    and (after is not None or kill)):
                # One that only vanished may have walked off or been removed by the story.
                events.append(PeacefulDestroyed(destroyed))
        for enemy in snapshot.enemies:
            if nearby(enemy, reach(snapshot)):
                self.alive[enemy.id] = enemy
            if enemy.ally:
                self.fight.standing.pop(enemy.id, None)
            elif enemy.id in self.fight.standing and enemy.hp > 0:
                self.fight.standing[enemy.id] = enemy
        for enemy in snapshot.enemies:
            if not enemy.max_hp or enemy.hp == 0:
                continue
            most = self.most_hp.get(enemy.id, 0)
            self.most_hp[enemy.id] = max(enemy.hp, most)
            mark = health_mark(enemy)
            # The next body of a boss can lack the boss bar at first.
            boss = enemy.boss or enemy.id in self.bosses or enemy.name in BARLESS
            if not (boss and nearby(enemy, reach(snapshot))):
                continue
            # After a death a boss can start with half of its HP, and she is told of that.
            low = self.health_marks.setdefault(enemy.id, 100 if mark > 25 else mark)
            # A body without its boss bar can stand there at full HP between two phases.
            if (mark > low and snapshot.mode in FIGHT_MODES
                    and (enemy.boss or enemy.name in BARLESS)
                    and (resumed or enemy.hp == enemy.max_hp)):
                # It loses the HP that it got back, or that its next body has, once more.
                self.health_marks[enemy.id] = mark
                if enemy.hostile is not False and most * 100 > low * enemy.max_hp:
                    events.append(BossRecovered(enemy, low))
            if mark < low and hostile(enemy):
                self.health_marks[enemy.id] = mark
                events.append(BossHealth(enemy, mark))
        if len(self.health_marks) > 1024:
            self.health_marks = {i: m for i, m in self.health_marks.items() if i in rows}
            self.most_hp = {i: hp for i, hp in self.most_hp.items() if i in rows}
        if current:
            started = not self.in_combat
            if started:
                self.fight = Fight(
                    self.play_time, [event for event in events if isinstance(event, Destroyed)])
                self.fight.tolls[self.started_player] = _Toll(lost - own, own, lost - own)
            after_lull = self.holding
            self.fight.calm_since = self.fight.held_since = None
            new = [enemy for enemy in current if enemy.id not in self.fight.engaged]
            self.fight.engaged.update(enemy.id for enemy in current)
            self.fight.standing.update((enemy.id, enemy) for enemy in current)
            # One she has been told of does not appear again when its boss bar comes up, nor
            # when it comes back.
            bosses = [enemy for enemy in new if enemy.boss and enemy.id not in self.bosses]
            self.bosses.update((enemy.id, enemy) for enemy in current if enemy.boss)
            if started:
                if not found:
                    events.append(EncounterStarted(tuple(current)))
            else:
                events += [BossAppeared(boss) for boss in bosses]
                new = [enemy for enemy in new if enemy not in bosses]
                if new:
                    events.append(Reinforcements(tuple(new), after_lull))
        elif snapshot.mode == "cutscene" and any(
                enemy.id in self.bosses and enemy.id in self.fight.standing
                for enemy in snapshot.enemies):
            # A boss that takes part in the scene can fight on after it.
            self.fight.calm_since = None
        elif self.fighting:
            if self.fight.calm_since is None:
                self.fight.calm_since = self.play_time
            elif self.play_time - self.fight.calm_since >= COMBAT_CALM_SECONDS:
                self.fight.held_since = now
        return events

    def _aim(self, snapshot: Snapshot, now: float) -> list[Event]:
        if snapshot.mode != "world" or not snapshot.capabilities.fire:
            self.aim_candidate = None
            return []
        independent = snapshot.capabilities.independent_target
        if self.aim is None:
            self.aim = independent
            return []
        if independent == self.aim:
            self.aim_candidate = None
            return []
        self.aim_candidate = settling(self.aim_candidate, independent, now)
        if now - self.aim_candidate[1] < AIM_SETTLE_SECONDS:
            return []
        self.aim = independent
        self.aim_candidate = None
        return [AimChanged(independent)]
