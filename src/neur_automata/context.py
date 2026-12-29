"""What Neuro reads: an introduction, game events, unspoken text, and the status she asks for."""

import math
import re
from collections import deque
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum
from itertools import count

from .controller import BULLET_POD, DEFAULT_HUMAN, Controller
from .healing import listed
from .models import (
    Dialogue,
    DialogueChoice,
    Enemy,
    ObjectiveMarker,
    PodState,
    Snapshot,
    Trial,
)
from .neuro_text import Phrase, joined, phrase, phrases, plural
from .outcome import outcome_line, seconds_left
from .pictures import name_pictures
from .program_kit import kit_programs
from .self_destruct import berserk
from .surroundings import News, Surroundings, unaware
from .taunt import TAUNT_FACTOR
from .world import (
    CRITICAL_FRACTION,
    FIGHT_MODES,
    FROZEN_MODES,
    HURT_FRACTION,
    LONG_FIGHT_SECONDS,
    PLAY_MODES,
    AimChanged,
    AreaChanged,
    BodyRecovered,
    BossAppeared,
    BossHealth,
    BossRecovered,
    Destroyed,
    DocumentOpened,
    EncounterEnded,
    EncounterStarted,
    EndingReached,
    Event,
    FastTravelled,
    FirstProgram,
    FishingNews,
    FocusEnded,
    GameStarted,
    HackEnded,
    HealEnded,
    HumanHealed,
    LevelReached,
    ModeChanged,
    ObjectiveChanged,
    Patted,
    PeacefulDestroyed,
    PlayerDied,
    PlayerHurt,
    PodFound,
    PodSteered,
    PodSwitched,
    ProgramEquipped,
    ProgramFailed,
    ProgramOutcome,
    ProgramReady,
    QuestNotice,
    Reinforcements,
    RemoteControl,
    Revived,
    ScanResult,
    SelfDestructStarted,
    ShotsMissing,
    ShotsMissingOver,
    Slot,
    StanceEnded,
    TauntEnded,
    TrialStarted,
    WorldTracker,
    beaten,
    display_name,
    health_percent,
    hostile,
    hostiles,
    location_of,
    nearby,
    notable,
    partner_of,
    pod_ready,
    scope_of,
    slots,
)

EVENT_BATCH_SECONDS = 1.5
# The start of a fight is told this long after its first hostile, with all that came by then.
# Hostiles that join later are told once no other has come for this long.
GATHER_SECONDS = 1.0
# A fight is told in few lines: its start, updates at least this far apart, its end. Only a
# line that the android is hurt waits for nothing.
UPDATE_SECONDS = 5.0
# After the first update of a fight, more hostiles alone are told only this far apart: they
# come one by one, and every line about them would say the same.
REINFORCEMENT_SECONDS = 15.0
# In a fight shorter than this she hears one update, besides those that the android is hurt.
SHORT_FIGHT_SECONDS = 30.0
# This many more hostiles of the same kinds are worth a line.
WAVE = 2
# The end of a fight with ordinary machines that was over within this time, in which she gave no
# order and the android lost less than this part of its HP, says only that it is over.
SKIRMISH_SECONDS = 15.0
SCRATCH_FRACTION = 0.1
# After this long in a fight without hearing anything she gets the number of hostiles left,
# if some fell since she last heard about the fight.
FIGHT_QUIET_SECONDS = 30.0
# She is told who is shooting at the android this long after the last of its bullets. The
# adapter names the shooter only while a bullet flies at the android, for moments at a time.
SHOOTER_SECONDS = 5.0
DIALOGUE_SECONDS = 5.0
# The card and the line about peaceful creatures wait until no line of dialogue has come for
# this long.
TALK_SECONDS = 5.0
# A line that she had this recently has told her that her target was destroyed.
FALLEN_SECONDS = 10.0
# In a fight, the same words of the same speaker are told again only after this much play.
SHOUT_REPEAT_SECONDS = 300
# A pause this long is told. In a shorter one, the result of an action says so.
PAUSE_SECONDS = 60.0
CARD_LIMIT = 700
# The request at the start of a fight leaves out what a card has said this short a time before.
CARD_FRESH_SECONDS = 10.0
# An area line leaves out the objective that she was last told, unless that is this long ago.
OBJECTIVE_REPEAT_SECONDS = 600.0
# A marker this far above or below is worth a word, if the way there is also this steep.
HEIGHT_METERS = 8
HEIGHT_SLOPE = 0.1
# Kinds of creature that one line names before it only counts the rest.
GROUP_LIMIT = 4
# Of a kind of which only some hold a shield, how many are listed by ID.
IDS_LIMIT = 4
MESSAGE_LIMIT = 1200
# Hostiles that pod_status lists when they fit.
STATUS_ROWS = 8
# What the status says of a gun that takes no target.
WHERE_IT_FIRES = ("status.gun.flight", "status.gun.shared_aim")


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def intro(
    human: str,
    *,
    provoke: bool = True,
    program_kit: bool = True,
    movement_programs: bool = False,
    hack_pilot: bool = True,
) -> Phrase:
    """The introduction. The gun and the rule follow in the Pod status."""
    lines = [
        phrase("intro.opening", human=human, Human=sentence(human),
               own_program="" if program_kit else phrase("intro.own_program"),
               a_program=phrase("intro.any_program" if program_kit else "intro.a_program"),
               peaceful=phrase("intro.peaceful") if provoke else ""),
        joined("", [phrase("intro.program_kit"),
                    phrase("intro.movement_programs") if movement_programs else ""])
        if program_kit else "",
        phrase("intro.hack_pilot") if hack_pilot else "",
        phrase("intro.closing"),
    ]
    return joined("\n", [line for line in lines if line])


@dataclass(frozen=True)
class PendingDialogue:
    key: tuple[str, str]
    text: str


@dataclass(frozen=True)
class ContextMessage:
    text: str
    # Whether she may react to it, while the loud budget lasts.
    loud: bool = False
    # The android died or the game ended: loud whatever the budget says.
    always_loud: bool = False
    # Loud for something the human does with the Pod: it leaves room for the rest.
    minor: bool = False
    # The kinds of peaceful creature it told her about.
    # The peaceful creatures it names.
    surroundings: News | None = None
    # The IDs of the hostiles that it says are left.
    left: frozenset[str] = frozenset()
    dialogue_keys: tuple[tuple[str, str], ...] = ()
    event_keys: tuple[int, ...] = ()
    # The key of the entry it opens with, which names its type in a replay.
    kind: str = ""
    # What it tells about the fight: its "start", an "update", or that one is "running".
    fight: str = ""
    # The lines of the status card, when it is one.
    card: tuple[str, ...] = ()
    # Whether it is the moment to ask her to shoot, if nobody else can.
    shoot: bool = False
    # Whether it says that the android is hurt, with its HP.
    hurt: bool = False
    # Whether it says what the objective is, and the game's text of that one.
    objective: bool = False
    objective_text: str = ""


@dataclass
class _Pending:
    key: int
    session: str
    event: Event
    at: float


# Changes in a fight that are told together as one line, the fight update.
UPDATES = (PlayerHurt, Reinforcements, BossHealth, BossRecovered, ProgramReady)
# Told with everything that waits: a fight ended, or it began GATHER_SECONDS ago.
EDGES = (EncounterStarted, EncounterEnded)
# Silent news that is told at once. In a fight it goes alone, so it uses up none of the fight's
# updates. Neither does what is loud.
URGENT = (
    GameStarted, ProgramOutcome, ScanResult, HumanHealed, FishingNews, ModeChanged, HackEnded,
    RemoteControl, ShotsMissing, ShotsMissingOver,
)


# News that waits while she is speaking. Not among them are a death, an ending, what became of
# something she did (a scan included), and the human's self-destruct, over within seconds.
WAITS = (
    EncounterStarted, BossAppeared, EncounterEnded, PodFound, FirstProgram, DocumentOpened,
    QuestNotice,
    Patted, FishingNews,
)


# How a fight goes, which no line of a cutscene leaves room to react to.
FIGHT_NEWS = (EncounterStarted, EncounterEnded, BossAppeared)


class Loudness(IntEnum):
    """Whether she may react to a message. It is as loud as the loudest event in it."""

    SILENT = 0
    MINOR = 1  # the human can cause it again and again, so it leaves room for the rest
    LOUD = 2  # while the loud budget lasts
    ALWAYS = 3  # whatever the budget says


def loudness(event: Event) -> Loudness:
    worth = False
    match event:
        case PlayerDied() | EndingReached() | TrialStarted():
            return Loudness.ALWAYS
        case Patted() | ScanResult(found=True) | FishingNews(loud=True):
            return Loudness.MINOR
        # The last three are what became of something she did, when it comes after the result.
        case (BossAppeared() | SelfDestructStarted() | PodFound() | FirstProgram() | PodSteered()
              | DocumentOpened() | ProgramFailed() | TauntEnded() | HealEnded()):
            return Loudness.LOUD
        case ProgramOutcome():
            # Some HP off a hostile is the usual thing.
            took = [hit.damage for hit in (*event.hits, event.target) if hit is not None]
            worth = event.kills or event.fate or took and not any(took)
        case EncounterStarted():
            worth = any(enemy.boss for enemy in event.hostiles)
        case EncounterEnded():  # a long one is worth a reaction
            worth = event.seconds >= LONG_FIGHT_SECONDS
        case QuestNotice():
            worth = event.status in ("accepted", "complete", phrase("context.quest_failed"))
        case ModeChanged():  # nobody else can shoot now
            worth = event.mode == "flight" and event.entered and not event.settled
    return Loudness.LOUD if worth else Loudness.SILENT


def told_fallen(event: Event) -> tuple[str, ...]:
    """The IDs of the creatures that the line for this event says were destroyed."""
    match event:
        case ProgramOutcome():
            target = (event.target.after,) if event.target and event.fate == "destroyed" else ()
            return tuple(enemy.id for enemy in (*event.kills, *target))
        case EncounterEnded(kills=kills) | PlayerDied(fight=EncounterEnded(kills=kills)):
            return tuple(kill.enemy.id for kill in kills)
    return ()


def pressing(event: Event, earlier: Sequence[Event], later: Sequence[Event]) -> bool:
    """Whether an event cannot wait because of the others in the queue: those that came `later`
    would make no sense to her before it, or silent news would have to wait with it."""
    match event:
        case EncounterStarted() | BossAppeared():
            return bool(later) or not all(loudness(e) for e in earlier)
        case EncounterEnded():
            return any(isinstance(e, EncounterStarted) for e in later)
        case PodFound():
            return any(isinstance(e, PodSwitched | ProgramEquipped) for e in later)
        case FishingNews():
            return any(isinstance(e, FishingNews) and not loudness(e) for e in later)
    return False


# Voice and subtitle IDs end in a speaker code; the adapter passes it through.
SPEAKERS = {
    "a2b": "2B", "a9s": "9S", "a2": "A2", "pod": "Pod", "pod042": "Pod 042",
    "pod153": "Pod 153", "op60": "Operator 6O", "op210": "Operator 21O",
    "cmd": "Commander", "adam": "Adam", "eve": "Eve", "pascal": "Pascal",
    "ane": "Anemone", "eml": "Emil", "jackas": "Jackass", "js": "Jackass", "dbl": "Devola",
    "ppl": "Popola", "girlA": "Red Girl A", "girlB": "Red Girl B", "girls": "Red Girls",
    "prst": "Priest", "prsts": "Priests", "vw": "Simone", "robo": "Machine",
    "smachine": "Machine", "core": "Core", "plato": "Plato 1728",
    "robolarge": "Machine", "robomedium": "Machine", "robosmall": "Machine",
    "robochildren": "Children Machines", "human": "Council of Humanity",
    # Generic voice sets: n02 is the stock machine voice (forest and village
    # machines alike), not the character No. 2.
    "n02": "Machine", "villager": "Villager", "resi": "Resistance Member",
    "resiman": "Resistance Member",
    "n4": "Number 4", "sku": "Resource Recovery Unit", "man": "Narrator",
    "yall": "Everyone", "bys": "Androids", "announce": "Announcement",
    # On-screen captions and titles have no speaker.
    "telo": "", "ttl": "",
}


ANDROIDS = re.compile(r"\b(2B|9S|A2)\b")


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


def answerer(answer: Dialogue, before: Sequence[Dialogue], player: str) -> str:
    """The player when the option in `answer` is theirs, or "" when that is not certain.
    The game says who asks, but not who answers. A question of the player's own character
    can be for another, as when 9S sets 2B up, and one that nobody asks is for the human.
    An option that names an android is said to that one, or picks one."""
    question = next((line.text for line in reversed(before) if not line.choice), "")
    # The game shows a question again over its options, without its speaker.
    asker = next((name for line in before
                  if line.text == question and (name := speaker_name(line.speaker))), "")
    return "" if asker in ("", player) or ANDROIDS.search(answer.text) else player


def marker_text(marker: ObjectiveMarker, player: str, *, direction: bool = True) -> str:
    """Where a marker is, in words the human can act on. The direction holds for a few
    seconds only, because the camera turns."""
    high = abs(marker.up) > max(HEIGHT_METERS, marker.distance * HEIGHT_SLOPE)
    height = round(abs(marker.up) / 10) * 10
    step = 10 if marker.distance < 200 else 50
    metres = round(math.hypot(marker.distance, marker.up) / step) * step
    if high and (marker.distance < 10 or metres == height):
        text = phrase("status.marker.overhead" if marker.up > 0 else "status.marker.underneath",
                      metres=height, player=player)
    elif marker.distance < 10:
        text = phrase("status.marker.close")
    else:
        text = phrase("status.marker.far", metres=metres)
        if high:
            text += phrase("status.marker.above" if marker.up > 0 else "status.marker.below",
                           metres=height, player=player)
    if (direction and marker.distance >= 10
            and marker.ahead is not None and marker.right is not None):
        angle = math.degrees(math.atan2(marker.right, marker.ahead)) % 360
        words = phrases("status.marker.directions")[str(round(angle / 45) % 8 * 45)]
        text += phrase("status.marker.direction", direction=words)
    return text


def clean(text: str, limit: int) -> str:
    return " ".join(name_pictures(text).split())[:limit]


def grouped(
    enemies: Iterable[Enemy], ids: Mapping[str, str] | None = None, *, levels: bool = True,
    limit: int = GROUP_LIMIT,
) -> str:
    """Creatures counted by name, such as "2 Small Stubby, Moose".

    With `ids`, those that pod_target accepts right now, also their `levels` and shields. When
    only some of a kind hold a shield, IDs let her pick either sort."""
    groups: dict[str, list[Enemy]] = {}
    for enemy in enemies:
        groups.setdefault(display_name(enemy.name), []).append(enemy)
    parts: list[str] = []
    between = separator = phrase("context.group.separator")
    for name, group in list(groups.items())[:limit]:
        facts, named, listed = [], [], ""
        if ids is not None:
            if any(e.boss for e in group):
                facts.append(phrase("context.group.boss"))
            known = [e.level for e in group if levels and e.level is not None]
            if known and min(known) == max(known):
                facts.append(phrase("context.group.level", level=known[0]))
            elif known:
                facts.append(phrase("context.group.levels", low=min(known), high=max(known)))
            shields = sum(e.carries_shield for e in group)
            if shields == len(group):
                facts.append(phrase("context.group.shield"))
            elif shields:
                named, whole = _either_sort(group, ids)
                listed = separator.join(
                    phrase("context.group.id_shield", id=ids[e.id]) if e.carries_shield
                    else ids[e.id] for e in named)
                if not whole:
                    facts.append(phrase("context.group.shields", count=shields))
        shown = phrase("context.group.details", details=separator.join(facts)) if facts else ""
        if len(group) == 1:
            part = phrase("context.group.one", name=name, details=shown)
        else:
            part = phrase("context.group.many", count=len(group), name=name, details=shown)
        if named:
            part = phrase("context.group.ids" if whole else "context.group.examples",
                          group=part, ids=listed)
            between = phrase("context.group.separator_ids")
        parts.append(part)
    rest = sum(len(group) for group in list(groups.values())[limit:])
    if rest:
        parts.append(phrase("context.group.more", count=rest))
    return between.join(parts)


def _either_sort(group: list[Enemy], ids: Mapping[str, str]) -> tuple[list[Enemy], bool]:
    """Those of a kind to list by ID, the ones without a shield first, and whether that is all
    of them. Nothing when one of the two sorts cannot be her target."""
    near = sorted((e for e in group if e.id in ids), key=lambda e: e.distance)
    sorts = [[e for e in near if e.carries_shield is shield] for shield in (False, True)]
    if not all(sorts):
        return [], False
    if len(near) == len(group) <= IDS_LIMIT:
        return sorts[0] + sorts[1], True
    return sorts[0][:IDS_LIMIT // 2] + sorts[1][:IDS_LIMIT // 2], False


def hp_text(hp: int | None, max_hp: int | None) -> str:
    if hp is None:
        return phrase("status.health.unknown")
    if max_hp is not None:
        return phrase("status.health.known", hp=hp, max_hp=max_hp)
    return phrase("status.health.no_maximum", hp=hp)


class Pause:
    """The two lines about a long pause: that the game is paused, and that this is over.
    A pause she was not told about gets no second line."""

    def __init__(self) -> None:
        self.session = ""
        self.since: float | None = None
        self.told = False
        self.last_line: list[str] = []
        self.story = False

    def line(self, snapshot: Snapshot, now: float, *, asked: bool) -> ContextMessage | None:
        """The line due now. The first one waits while she is `asked` something."""
        if snapshot.session != self.session:
            self.__init__()
            self.session = snapshot.session
        text = None
        # The game also reports a pause while the story goes on over a menu or a text screen.
        # A new line of dialogue in it shows that.
        before, self.last_line = self.last_line, [line.id for line in snapshot.dialogue[-1:]]
        self.story = snapshot.mode == "paused" and (
            self.story or self.since is not None and self.last_line != before)
        if snapshot.mode == "paused" and not self.story:
            self.since = now if self.since is None else self.since
            if not (self.told or asked) and now - self.since >= PAUSE_SECONDS:
                text = phrase("context.paused")
        elif not self.told:
            self.since = None
        elif snapshot.mode != "loading":
            text = phrase("context.pause_over")
        return text and ContextMessage(text, kind=text.key)

    def sent(self) -> None:
        """The line that was due has reached her."""
        self.told, self.since = not self.told, None


class Narrator:
    """Bound both the outgoing text and the memory retained by this process."""

    def __init__(
        self,
        tracker: WorldTracker,
        *,
        human: str = DEFAULT_HUMAN,
        provoke: bool = True,
    ):
        self.tracker = tracker
        self.human = human
        self.provoke = provoke
        self._keys = count(1)
        self.events: deque[_Pending] = deque(maxlen=48)
        self.surroundings = Surroundings()
        self.disclosed_scope: tuple[str, str] | None = None
        # When the result of a program last said when she can fire it again, by the Pod that fired.
        self.ready_told: dict[str, float] = {}
        self.disclosed: set[str] = set()
        # Dialogue nobody speaks. Spoken lines are speech.py's.
        self.seen: deque[tuple[str, str]] = deque(maxlen=512)
        self.pending: deque[PendingDialogue] = deque(maxlen=32)
        # The last choice that was on screen.
        self.choice: DialogueChoice | None = None
        # When each spoken line of a fight was last told, in play time. The next fight can bring
        # the same ones.
        self.shouts: dict[str, float] = {}
        self.scope: tuple[str, str] | None = None
        # For pod_status: what fell since the last fight or status.
        self.kills: list[Destroyed] = []
        # The last snapshot that had each android in it. A load has none.
        self.androids: dict[str, Snapshot] = {}
        # When she last heard about a fight. It spaces the lines, also across two fights.
        self.fight_told = float("-inf")
        # The creature behind most of the bullets that last flew at the android, and the
        # tracker's play time then.
        self.shooter = ("", float("-inf"))
        # When a line told her that a creature was destroyed, by its ID.
        self.fallen: dict[str, float] = {}
        # The tracker's play time when she last heard, was asked or was answered anything.
        self.heard_at = 0.0
        self.pause = Pause()
        # The last snapshot of play, for the markers while the game stands still.
        self.played: Snapshot | None = None
        # The creatures around the android, as last listed outside a hacking minigame.
        self.around: list[Enemy] = []
        # Whether the capability card has gone out: "" before it, "flight" when she has had it
        # or the line that a flight has begun, so that the one for the android on foot follows
        # after the flight, and "told".
        self.card = ""
        # When it went out, and its lines.
        self.card_told: tuple[float, tuple[str, ...]] = float("-inf"), ()
        # When she last heard what the objective is, on this connection, and which one.
        self.objective_told = float("-inf")
        self.objective_heard: str | None = None
        # Whether she has the line about who is playing which android where, on this connection.
        self.game_told = False
        self.last_dialogue = -100.0
        self.dialogue_session: str | None = None
        # The newest line of dialogue, whoever tells it to her, and when it came.
        self.talk = ("", float("-inf"))

    # Rendering ---------------------------------------------------------------

    def row(self, enemy: Enemy, snapshot: Snapshot, controller: Controller) -> str:
        """A creature in the status. That one is not fighting is left out of a row about one
        that has not noticed the android: the header says so."""
        parts = [
            phrase(
                "status.row.health",
                health=hp_text(enemy.hp, enemy.max_hp),
                distance=round(enemy.distance),
            )
        ]
        if enemy.level is not None:
            parts.append(phrase("status.row.level", level=enemy.level))
        if enemy.carries_shield:
            parts.append(phrase("status.row.shield"))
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
        elif not hostile(enemy) and not unaware(enemy):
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
        if enemy.taunt_left:
            parts.append(phrase("status.row.taunted", seconds=math.ceil(enemy.taunt_left)))
        return phrase(
            "status.row.row",
            target=controller.name(enemy, snapshot),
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
                not enemy.boss,
                not enemy.attacking_player,
                enemy.id != snapshot.human_target,
                enemy.distance,
            )

        return sorted(hostiles(self._field(snapshot)), key=key)

    def _field(self, snapshot: Snapshot) -> Snapshot:
        """The snapshot with the creatures around the android. During a hacking minigame the
        game lists none of them, or measures how far they are from the board."""
        if snapshot.mode != "hacking":
            return snapshot
        return snapshot.model_copy(update={"enemies": self.around})

    def gun_line(self, snapshot: Snapshot, controller: Controller, *, idle: bool = True) -> str:
        """Her setting: whether the gun is on, what it aims at and what it is shooting. That
        it has nothing to shoot is left out without `idle`."""
        why = self.gun_limit(snapshot, controller)
        limit = why or ""
        if why and why.key in WHERE_IT_FIRES:
            state = phrase("status.gun.on" if controller.gun_on else "status.gun.off")
            if why.key == "status.gun.flight" and not controller.gun_on:
                limit = ""  # "The flight unit fires" reads as if it still did.
            return phrase("status.gun.line_untargeted", state=state, limit=limit)
        aim = controller.describe(snapshot)
        if not controller.gun_on:
            return phrase("status.gun.line_off", target=aim, limit=limit)
        shooting = ""
        target = next((e for e in snapshot.enemies if e.id == controller.current_target), None)
        if target is not None and target.id != controller.focus:
            shooting = phrase("status.gun.shooting", target=controller.name(target, snapshot))
        elif idle and not limit and not (
            controller.intercepts(snapshot) if controller.aims_at_bullets(snapshot)
            else controller.current_target or controller.choose_target(snapshot)
        ):
            shooting = self._idle(snapshot, controller)
        return phrase("status.gun.line_on", target=aim, shooting=shooting, limit=limit)

    def gun_limit(self, snapshot: Snapshot, controller: Controller) -> Phrase | None:
        """What keeps the gun from doing what she has set, or nothing."""
        if suspended := controller.suspension(snapshot):
            return phrase("status.gun.suspended" if controller.has_programs
                          else "status.gun.suspended_gun", reason=suspended)
        if snapshot.mode == "flight":
            return phrase("status.gun.flight", human=self.human)
        if not snapshot.capabilities.independent_target:
            return phrase("status.gun.shared_aim", human=self.human)
        if controller.aims_at_bullets(snapshot) and not controller.can_shoot_bullets(snapshot):
            return phrase("status.gun.no_bullets", pod=BULLET_POD)
        return None

    @staticmethod
    def _idle(snapshot: Snapshot, controller: Controller) -> str:
        """Why the gun is silent while it is on."""
        incoming = snapshot.incoming
        if not controller.aims_at_bullets(snapshot) or incoming.interceptable:
            return phrase("status.gun.idle")
        if incoming.unstoppable:
            return phrase("status.gun.only_purple")
        return phrase("status.gun.no_bullets_near")

    def table(
        self, snapshot: Snapshot, controller: Controller, rows: int = 6
    ) -> tuple[list[str], list[str]]:
        ranked = self._ranked(snapshot, controller)
        shown = ranked[:rows]
        lines = [self.row(enemy, snapshot, controller) for enemy in shown]
        if len(ranked) > rows:
            left = len(ranked) - rows
            lines.append(plural("status.more_hostiles", left, count=left))
        offered = controller.offered(snapshot)
        return lines, [enemy.id for enemy in shown if enemy.id in offered]

    def status(
        self, snapshot: Snapshot, controller: Controller, recent: str = "", *,
        brief: bool = False, health: bool = True, known: Container[str] = (),
    ) -> tuple[str, list[str]]:
        """A complete picture, for pod_status. As the state of a force it is `brief`: the
        android (not without `health`, when the request gives its HP), the items, the partner,
        the hostiles, the gun and the Pods. She has seconds to answer, and the way to the
        objective is no part of that. The lines that are `known` are left out."""
        place = self._place(snapshot)
        level = items = ""
        if snapshot.player_level is not None:
            level = phrase("status.player_level", level=snapshot.player_level)
        if snapshot.recovery_by_size is None and snapshot.recovery_items is not None:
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
        ] if health else []
        if (machine := snapshot.controlled) is not None:
            lines.append(phrase(
                "status.controlled", Human=sentence(self.human),
                machine=clean(display_name(machine.name), 80),
                health=hp_text(machine.hp, machine.max_hp),
            ))
        if snapshot.trial is not None:
            lines.append(self._rule(snapshot.trial))
        lines += self._healing_line(snapshot, controller)
        if (mate := partner_of(snapshot)) is not None:
            lines.append(
                phrase("status.partner", name=mate.name, health=hp_text(mate.hp, mate.max_hp),
                       stance=controller.partner.shown(snapshot))
            )
        if not brief and (place.objective or place.objective_marker is not None):
            lines.append(self._objective(place, 160, direction=place is snapshot))
        lines += controller.fishing.status(snapshot)
        purple = snapshot.incoming.unstoppable
        # During a hack they are counted around the board, not around the android.
        if snapshot.mode != "hacking" and (bullets := snapshot.incoming.interceptable + purple):
            lines.append(phrase("status.bullets_purple", count=bullets, purple=purple)
                         if purple else phrase("status.bullets", count=bullets))
        if shooter := self._shooter(snapshot):
            lines.append(self._shooting(shooter, snapshot, controller))
        calm = [] if brief else sorted(
            (e for e in self._field(snapshot).enemies
             if nearby(e) and not hostile(e)),
            key=lambda e: e.distance,
        )[:3]
        after = self.pod_lines(snapshot, controller)
        if snapshot.light_on and not brief:
            after.append(phrase("status.light_on"))
        if recent:
            after.append(recent)
        lines = [line for line in lines if line not in known]
        after = [line for line in after if line not in known]
        # When it gets too long, the creatures that are not hostile give up their rows first,
        # then the hostiles, and the gun, Pod and program lines stay.
        sizes = [(STATUS_ROWS, few) for few in range(len(calm), -1, -1)]
        sizes += [(rows, 0) for rows in range(STATUS_ROWS - 1, 0, -1)]
        for rows, few in sizes:
            calm = calm[:few]
            table, shown = self.table(snapshot, controller, rows=rows)
            header = [phrase("status.hostiles" if table else "status.no_hostiles")]
            idle = [self.row(e, snapshot, controller) for e in calm if unaware(e)]
            if idle:
                player = snapshot.player or phrase("names.player")
                idle.insert(0, phrase("status.unaware", player=player))
                if not table:
                    header = []  # read as an answer, and the machines below it were missed
            peaceful = [self.row(e, snapshot, controller) for e in calm if not unaware(e)]
            if peaceful:
                peaceful.insert(0, phrase("status.not_hostile"))
            whole = [*lines, *header, *table, *idle, *peaceful, *after]
            if len("\n".join(whole)) <= MESSAGE_LIMIT:
                break
        offered = controller.offered(snapshot)
        return self._bounded(whole), shown + [e.id for e in calm if e.id in offered]

    def _shooter(self, snapshot: Snapshot) -> Enemy | None:
        """The hostile that shot at the android just now, while it stands. Not in a
        flight unit, where Neuro has no rule `bullets` against it."""
        shooter, at = self.shooter
        if snapshot.mode == "flight" or self.tracker.play_time - at > SHOOTER_SECONDS:
            return None
        return next((e for e in hostiles(snapshot) if e.id == shooter), None)

    @staticmethod
    def _shooting(shooter: Enemy, snapshot: Snapshot, controller: Controller) -> Phrase:
        return phrase("status.shooter", target=controller.name(shooter, snapshot),
                      player=snapshot.player or phrase("names.player"))

    def _place(self, snapshot: Snapshot) -> Snapshot:
        """The snapshot, with the last marker of play while the game stands still: the
        adapter reads it in play only."""
        last = self.played
        if last is None or snapshot.mode not in FROZEN_MODES:
            return snapshot
        same = snapshot.objective == last.objective
        return snapshot.model_copy(update={
            "objective_marker": last.objective_marker if same else None,
        })

    @staticmethod
    def _healing_line(snapshot: Snapshot, controller: Controller) -> list[str]:
        """The recovery items by size, and whether she can use one. A flight unit takes none."""
        stock, healing = snapshot.recovery_by_size, controller.healing
        if stock is None or snapshot.mode == "flight":
            return []
        if not (items := listed(stock)):
            return [phrase("status.healing.none")]
        ready = snapshot.capabilities.heal and not healing.open
        state = phrase("status.healing.ready") if ready else ""
        if healing.locked:
            state = phrase("status.healing.locked")
        return [phrase("status.healing.line", items=items, state=state)]

    def pod_lines(
        self, snapshot: Snapshot, controller: Controller, *, idle: bool = True
    ) -> list[str]:
        """The gun, and each Pod with its program."""
        lines = [self.gun_line(snapshot, controller, idle=idle)]
        if snapshot.mode == "flight":
            return lines + self._program_line(snapshot)
        pods = snapshot.pods or ()
        kinds = phrases("status.pod_kind")
        if len(pods) > 1 or pods and controller.kit:
            # The selected one, which has the gun, comes first.
            return lines + [
                phrase(
                    "status.pods.selected" if row.pod == snapshot.pod else "status.pods.other",
                    pod=row.pod,
                    kind=kinds[row.pod],
                    program=self._pod_program(row, controller),
                )
                for row in sorted(pods, key=lambda row: row.pod != snapshot.pod)
            ]
        if snapshot.pod:
            lines.append(phrase(
                "status.selected_pod", pod=snapshot.pod, kind=kinds[snapshot.pod]))
        return lines + self._program_line(snapshot)

    @staticmethod
    def _pod_program(row: PodState, controller: Controller) -> str:
        if not row.program:
            return phrase("status.pods.none" if row.program == "" else "status.pods.unknown")
        if controller.kit:  # it can fire any program
            if pod_ready(row):
                return phrase("status.pods.any.ready")
            if row.cooldown_left:
                return phrase("status.pods.any.cooling", seconds=math.ceil(row.cooldown_left))
            return phrase("status.pods.any.busy")
        program = clean(row.program, 40)
        if pod_ready(row):
            return phrase("status.pods.ready", program=program)
        if row.cooldown_left:
            return phrase(
                "status.pods.cooling", program=program, seconds=math.ceil(row.cooldown_left)
            )
        return phrase("status.pods.busy", program=program)

    @staticmethod
    def _program_line(snapshot: Snapshot) -> list[str]:
        if snapshot.capabilities.program:
            return [
                phrase(
                    "status.program.ready" if snapshot.program_ready
                    else "status.program.locked" if snapshot.mode == "flight"
                    else "status.program.cooling",
                    program=clean(snapshot.program_name, 40),
                )
            ]
        # Outside play the adapter reports no program, whatever the Pod carries.
        return [phrase("status.program.none")] if snapshot.mode in PLAY_MODES else []

    def recent(self) -> str:
        """The kills since the last fight or status, once, for pod_status."""
        kills, self.kills = self._kills(self.kills), []
        return phrase("status.recent", kills=kills) if kills else ""

    def _kills(self, kills: Iterable[Destroyed]) -> str:
        """Who destroyed what, by whose hit finished it."""
        kills = list(kills)
        trained = [kill for kill in kills if kill.enemy.training]
        if 0 < len(trained) < len(kills):
            return self._kills(k for k in kills if not k.enemy.training) + self._kills(trained)
        word = beaten(*(kill.enemy for kill in kills))
        by: dict[str, list[Enemy]] = {"neuro": [], "human": [], "other": []}
        programs: dict[str, list[Enemy]] = {}
        partners: dict[str, list[Enemy]] = {}
        for kill in kills:
            if kill.program:
                programs.setdefault(kill.program, []).append(kill.enemy)
            elif kill.partner:
                partners.setdefault(kill.partner, []).append(kill.enemy)
            else:
                by[kill.finisher or "other"].append(kill.enemy)
        text = ""
        for program, enemies in programs.items():
            text += phrase("context.fight_end.by_program", program=program,
                           destroyed=word, hostiles=grouped(enemies))
        if by["neuro"]:
            text += phrase("context.fight_end.by_pod", destroyed=word,
                           hostiles=grouped(by["neuro"]))
        if by["human"]:
            text += phrase("context.fight_end.by_human", Human=sentence(self.human),
                           destroyed=word, hostiles=grouped(by["human"]))
        for partner, enemies in partners.items():
            text += phrase("context.fight_end.by_partner", partner=partner,
                           destroyed=word, hostiles=grouped(enemies))
        if by["other"] and text:
            text += phrase("context.fight_end.by_other", destroyed=word,
                           hostiles=grouped(by["other"]))
        elif by["other"]:
            text = phrase("context.fight_end.by_unknown", Destroyed=sentence(word),
                          hostiles=grouped(by["other"]))
        return text

    def _outcome(self, fight: EncounterEnded, *, fallen: bool = False) -> str:
        """What became of the hostiles of a fight that is over, and what the target bullets did.
        When the android has `fallen`, only who destroyed what and how far the bosses were."""
        text = self._kills(fight.kills)
        if fallen:
            pass
        elif fight.bullet_shots and fight.bullet_seconds:
            text += plural("context.fight_end.bullets", fight.bullet_shots,
                           count=fight.bullet_shots)
        elif fight.bullet_seconds >= 1:
            text += phrase("context.fight_end.no_bullets")
        # Late in the game every small machine has the HP of a big one.
        strong = [enemy for enemy in fight.left if notable(enemy) and not enemy.boss]
        fallen_names = {display_name(kill.enemy.name) for kill in fight.kills}
        rest = []
        for enemy in fight.left:
            # "Your Pod destroyed Medium Biped. Medium Biped had ..." would sound like the same one.
            if enemy.boss or strong == [enemy] and display_name(enemy.name) not in fallen_names:
                text += phrase("context.fight_end.boss_left", target=display_name(enemy.name),
                               health=hp_text(enemy.hp, enemy.max_hp))
            else:
                rest.append(enemy)
        if rest and not fallen:
            text += phrase("context.fight_end.left", hostiles=grouped(rest))
        return text

    @staticmethod
    def _objective(
        snapshot: Snapshot, limit: int, *, direction: bool = False, marker: bool = True,
    ) -> Phrase:
        """The objective, and with `marker` where its marker is now. A missing marker is reported as
        such in the world only, because the adapter reads it nowhere else."""
        at, where = snapshot.objective_marker, ""
        player = snapshot.player or phrase("names.player")
        if not marker:
            pass
        elif at is None:
            if snapshot.mode == "world":
                where = phrase("context.objective.unmarked")
        elif at.radius and at.distance <= at.radius:
            where = phrase("context.objective.inside", player=player)
        else:
            where = phrase("context.objective.where",
                           where=marker_text(at, player, direction=direction))
        objective = clean(snapshot.objective, limit) or phrase("context.objective.unnamed")
        # The game ends most objectives with a period, but not all.
        if objective[-1] not in ".!?":
            objective += "."
        return phrase("context.objective.line", objective=objective, where=where)

    @staticmethod
    def _bounded(lines: list[str]) -> str:
        """The lines that fit in one message. The first one always does: a document is one line."""
        text = ""
        for line in lines:
            candidate = f"{text}\n{line}" if text else line
            if text and len(candidate) > MESSAGE_LIMIT:
                break
            text = candidate
        return text

    def _update_line(
        self, events: list[Event], snapshot: Snapshot, controller: Controller,
        *, quiet: bool = False,
    ) -> tuple[Phrase | None, frozenset[str]]:
        """One line for the changes in a fight, as they stand now rather than when they came, and
        the IDs of the hostiles that it says are left. After a `quiet` stretch those are news
        enough."""
        player = snapshot.player or phrase("names.player")
        rows = {e.id: e for e in snapshot.enemies if e.hp > 0}
        parts: list[Phrase] = []
        hurt = [e for e in events if isinstance(e, PlayerHurt)]
        # A new level or a chip can have changed the maximum since.
        most = snapshot.player_max_hp or hurt[-1].max_hp if hurt else 1
        fraction = (snapshot.player_hp or 0) / most if hurt else 0
        if 0 < fraction <= HURT_FRACTION:
            parts.append(
                phrase(
                    "context.fight_update.danger"
                    if fraction <= CRITICAL_FRACTION
                    else "context.fight_update.hurt",
                    player=player,
                    hp=snapshot.player_hp,
                    max_hp=most,
                    by=(
                        phrase(
                            "context.fight_update.by",
                            target=controller.name(hurt[-1].by, snapshot),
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
                       hostiles=self._creatures(fresh, snapshot, controller, levels=False))
            )
        # The latest news of the HP of each boss that still stands.
        marks = {e.enemy.id: e for e in events if isinstance(e, BossHealth | BossRecovered)}
        for mark in marks.values():
            row = rows.get(mark.enemy.id)
            if row is None:
                continue
            target = controller.name(row, snapshot)
            if isinstance(mark, BossHealth):
                parts.append(phrase(
                    "context.fight_update.boss", target=target,
                    state=phrases("context.fight_update.boss_state")[str(mark.percent)],
                    hp=row.hp, max_hp=row.max_hp,
                ))
            elif health_percent(row) > mark.percent:  # a new body can have them for a moment only
                parts.append(phrase(
                    "context.fight_update.recovered", target=target, hp=row.hp, max_hp=row.max_hp,
                ))
        back = {(e.pod, e.program) for e in events if isinstance(e, ProgramReady)}
        ready = [
            slot for slot in self._ready_slots(snapshot, controller)
            if (slot.pod, slot.program) in back
        ]
        kit = bool(kit_programs(snapshot, controller.kit))
        if ready and (kit or len(snapshot.pods or ()) > 1 and snapshot.mode != "flight"):
            parts.append(phrase(
                "context.fight_update.ready.pods",
                ready=phrase("context.fight_update.ready.separator").join(
                    phrase("context.fight_update.ready.kit", pod=slot.pod) if kit else
                    phrase("context.fight_update.ready.one", program=slot.program, pod=slot.pod)
                    for slot in ready
                ),
            ))
        elif ready:
            parts.append(
                phrase(
                    "context.fight_update.ready.flight"
                    if snapshot.mode == "flight"
                    else "context.fight_update.ready.pod",
                    program=ready[0].program or phrase("names.program"),
                )
            )
        # Who is shooting is no reason for a line, and nothing new about her own target or the
        # one that this line says has hit the android.
        shooter = self._shooter(snapshot)
        named = (controller.focus, controller.current_target,
                 hurt[-1].by.id if hurt and hurt[-1].by else None)
        if parts and shooter and shooter.id not in named:
            parts.append(self._shooting(shooter, snapshot, controller))
        standing = hostiles(snapshot)
        left = frozenset(e.id for e in standing)
        fight = self.tracker.fight
        # Those that have just come may be all there are.
        if ((parts or quiet) and len(left) > len(fresh) and fight.kills_untold
                and left != fight.left_told):
            parts.append(
                phrase("context.fight_update.left.one",
                       target=controller.name(standing[0], snapshot)) if len(left) == 1
                else phrase("context.fight_update.left.many", count=len(left))
            )
        else:
            left = frozenset()
        return joined(" ", parts) if parts else None, left

    @staticmethod
    def _ready_slots(snapshot: Snapshot, controller: Controller) -> list[Slot]:
        return [
            slot for slot in slots(snapshot)
            # With the kit, another Pod could fire the program while this one cools again.
            if slot.ready and controller.program_refusal(snapshot, slot.program) is None
        ]

    @staticmethod
    def _recovered(event: Event, snapshot: Snapshot) -> bool:
        """Whether this is a mark that the enemy has healed above again."""
        return isinstance(event, BossHealth) and any(
            e.id == event.enemy.id and e.max_hp and health_percent(e) > event.percent
            for e in snapshot.enemies
        )

    def fresh_card(self, now: float) -> tuple[str, ...]:
        """The lines of a status card that she has read a moment ago."""
        told, lines = self.card_told
        return lines if now - told <= CARD_FRESH_SECONDS else ()

    def status_read(self, status: str, snapshot: Snapshot, controller: Controller) -> None:
        """Leave out of the waiting fight update what a status has told her: the result of
        pod_status, or the state of a request that she remembers. The state of the others does
        not count, because she forgets it once she has answered."""
        ready = {(s.pod, s.program) for s in self._ready_slots(snapshot, controller)}

        def listed(enemy: Enemy) -> bool:
            return f"{controller.name(enemy, snapshot)}:" in status

        for p in self.events:
            if isinstance(p.event, Reinforcements):
                p.event = replace(p.event, hostiles=tuple(
                    enemy for enemy in p.event.hostiles if not listed(enemy)))
        self._drop(
            lambda e: isinstance(e, Reinforcements) and not e.hostiles
            or isinstance(e, ProgramReady) and (e.pod, e.program) in ready
            or isinstance(e, BossHealth) and listed(e.enemy) and not self._recovered(e, snapshot)
        )
        self.tracker.fight.kills_told = len(self.tracker.fight.kills)
        self.tracker.fight.untold.clear()

    def _peaceful_line(self, events: list[PeacefulDestroyed]) -> Phrase:
        kills = self._kills(event.kill for event in events)
        return plural("context.peaceful_destroyed", len(events), kills=kills.strip())

    @staticmethod
    def _skirmish(event: EncounterEnded, snapshot: Snapshot) -> bool:
        """Whether nothing in this fight is worth a word: ordinary machines, all destroyed
        within seconds, none of them by Neuro, and hardly a scratch."""
        return (
            event.seconds < SKIRMISH_SECONDS and not event.left and not event.hers
            and not any(kill.finisher == "neuro" or kill.enemy.boss or notable(kill.enemy)
                        for kill in event.kills)
            and not event.self_damage and event.bullet_seconds < 1
            and event.damage < (snapshot.player_max_hp or 0) * SCRATCH_FRACTION
        )

    def _fight_end(self, event: EncounterEnded, snapshot: Snapshot) -> Phrase:
        # A load or a cut to another android can have ended it.
        snapshot = self.androids.get(event.player, snapshot)
        player = snapshot.player or phrase("names.player_first")
        health = hp_text(snapshot.player_hp, snapshot.player_max_hp)
        if self._skirmish(event, snapshot):
            return phrase("context.fight_end.short", outcome="", damage="", dodges="")
        long = event.seconds >= LONG_FIGHT_SECONDS
        if event.self_damage:
            damage = phrase(
                "context.fight_end.berserk"
                if berserk(snapshot)
                else "context.fight_end.self_destruct",
                player=player, damage=event.damage, lost=event.self_damage, health=health,
            )
        elif event.damage:
            damage = phrase("context.fight_end.damage",
                            player=player, damage=event.damage, health=health)
        else:
            # How long a skirmish took and that it cost nothing is no news.
            damage = phrase("context.fight_end.no_damage", player=player) if long else ""
        dodges = plural(
            "context.fight_end.dodges", event.dodges, player=player, count=event.dodges
        ) if event.dodges else ""
        outcome = self._outcome(event)
        if long:
            return phrase("context.fight_end.line", seconds=round(event.seconds),
                          outcome=outcome, damage=damage, dodges=dodges)
        return phrase("context.fight_end.short", outcome=outcome, damage=damage, dodges=dodges)

    @staticmethod
    def _taunt_end(event: TauntEnded) -> Phrase:
        taken, parts = event.taken, []
        if taken:
            factor = max(e.taunt_multiplier or TAUNT_FACTOR for e in taken)
            parts.append(phrase(
                "context.taunt.took", count=len(taken), creatures=grouped(taken)))
            if factor != TAUNT_FACTOR:
                parts.append(plural(
                    "context.taunt.more", len(taken),
                    seconds=math.ceil(max(e.taunt_left for e in taken)),
                    percent=round((factor - 1) * 100),
                ))
        if event.turned:
            parts.append(phrase("context.taunt.turned", creatures=grouped(event.turned)))
        if parts:
            return joined(" ", parts)
        if not event.reason:
            parts.append(phrase("context.taunt.took_none"))
            if event.left:
                parts.append(phrase("context.taunt.left", creatures=grouped(event.left)))
            if event.unlit:
                parts.append(phrase("context.taunt.unlit", creatures=grouped(event.unlit)))
            return joined(" ", parts)
        reasons = phrases("context.taunt.reason")
        return phrase("context.taunt.failed",
                      reason=reasons.get(event.reason) or clean(event.reason, 80))

    def _line(self, event: Event, snapshot: Snapshot, controller: Controller,
              fallen: Container[str] = ()) -> Phrase | None:
        """The line for one event outside the fight update. She knows that the `fallen` ones
        were destroyed."""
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
            # Some can have fallen while the line waited.
            left = [enemy for enemy in event.hostiles if enemy.id in self.tracker.fight.standing]
            if not left:
                return None
            creatures = self._creatures(left, snapshot, controller)
            if len({display_name(enemy.name) for enemy in left}) == 1:
                return phrase("context.fight_start.kind", hostiles=creatures)
            return phrase("context.fight_start.kinds", count=len(left), hostiles=creatures)
        if isinstance(event, EncounterEnded):
            return self._fight_end(event, snapshot)
        if isinstance(event, BossAppeared):
            level = ""
            if event.enemy.level is not None:
                level = phrase("context.boss_appeared_level", level=event.enemy.level)
            return phrase(
                "context.boss_appeared",
                target=controller.name(event.enemy, snapshot),
                level=level,
                health=hp_text(event.enemy.hp, event.enemy.max_hp),
            )
        if isinstance(event, FocusEnded):
            lines = []
            if event.reason != "left" and event.enemy.id not in fallen:
                lines.append(phrase(
                    "context.focus_ended.line",
                    target=controller.name(event.enemy, snapshot),
                    reason=phrases("context.focus_ended.reason")[event.reason],
                ))
            if controller.focus is None:  # she may have picked another enemy since
                lines.append(controller.rule_effect(snapshot))
            return joined(" ", lines) if lines else None
        if isinstance(event, ShotsMissing):
            target = controller.name(event.enemy, snapshot)
            if event.focus:
                return phrase("context.shots_missing.focus", target=target)
            others = controller.current_target not in (None, event.enemy.id)
            return phrase(
                "context.shots_missing.other", target=target,
                others=phrase("context.shots_missing.others") if others else "",
            )
        if isinstance(event, ShotsMissingOver):
            return phrase("context.shots_missing.over",
                          target=controller.name(event.enemy, snapshot),
                          health=hp_text(event.enemy.hp, event.enemy.max_hp))
        if isinstance(event, PlayerDied):
            by = ""
            if event.by:
                by = phrase("context.fallen_by", target=controller.name(event.by, snapshot))
            fight = self._outcome(event.fight, fallen=True) if event.fight else ""
            return phrase("context.fallen", player=player, by=by, fight=fight)
        if isinstance(event, Revived):
            chips = ""
            if event.lost_max_hp:
                now, before = event.lost_max_hp
                chips = phrase("context.revived_chips", player=event.player,
                               max_hp=now, before=before)
            if event.location:
                return phrase("context.revived_in", player=event.player,
                              location=event.location, chips=chips)
            return phrase("context.revived", player=event.player, chips=chips)
        if isinstance(event, BodyRecovered):
            return phrase("context.body_recovered", player=player)
        if isinstance(event, LevelReached):
            return phrase("context.level", player=player, level=event.level)
        if isinstance(event, ObjectiveChanged):
            return self._objective(
                snapshot, 200, marker=not self.tracker.in_combat) if snapshot.objective else None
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
        if isinstance(event, PodSwitched):
            if snapshot.pod and snapshot.pod != event.pod:
                return None  # another one was selected while the line waited
            return phrase("context.pod_switched", pod=event.pod,
                          kind=phrases("status.pod_kind")[event.pod])
        if isinstance(event, PodFound):
            return phrase("context.pod_found", player=player, pod=event.pod,
                          kind=phrases("status.pod_kind")[event.pod])
        if isinstance(event, FirstProgram):
            return phrase("context.first_program", pod=event.pod, program=event.program)
        if isinstance(event, PodSteered):
            state = phrase("status.gun.on" if controller.gun_on else "status.gun.off")
            return phrase("context.pod_steered", player=player, human=self.human, state=state)
        if isinstance(event, ProgramEquipped):
            who = sentence(self.human)
            if not event.program:
                return phrase("context.program_equipped.removed", Human=who, pod=event.pod,
                              before=event.before)
            if not event.before:
                return phrase("context.program_equipped.added", Human=who, pod=event.pod,
                              program=event.program)
            return phrase("context.program_equipped.swapped", Human=who, pod=event.pod,
                          program=event.program, before=event.before)
        if isinstance(event, ModeChanged):
            if event.outcome == "won":
                return phrase("context.hack.won")
            if event.outcome is not None:
                return phrase("context.hack.lost",
                              reason=phrases("context.hack.failed_reason")[event.outcome])
            if event.mode == "hacking":
                if player == "9S":
                    return phrase(
                        "context.hacking_entered" if event.entered else "context.hacking_left",
                        player=player,
                    )
                return phrase(
                    "context.hacked_entered" if event.entered else "context.hacked_left",
                    player=player,
                )
            if event.entered:
                return phrase(
                    "context.flight_entered", player=player,
                    human=self.human,
                    state=phrase("status.gun.on" if controller.gun_on else "status.gun.off"),
                )
            if event.switched:
                return phrase("context.flight_left_by_switch")
            return phrase("context.flight_left", player=player)
        if isinstance(event, HackEnded):
            if event.hack.outcome == "controlled":
                return None  # RemoteControl follows and says it.
            return self._hack(event, snapshot, controller, player)
        if isinstance(event, RemoteControl):
            return self._remote_control(event, player, snapshot.player)
        if isinstance(event, AimChanged):
            if event.independent:
                return phrase("context.aim_independent")
            return phrase("context.aim_shared", human=self.human)
        if isinstance(event, ProgramFailed) and event.again in controller.ready_programs(snapshot):
            return joined("", [event.message, phrase("context.program.again")])
        if isinstance(event, ProgramFailed | ScanResult | HealEnded | FishingNews):
            return event.message
        if isinstance(event, HumanHealed):
            return phrase(
                "context.heal.by_human", Human=sentence(self.human),
                item=phrases("names.recovery_item")[event.size], player=player,
                before=event.before, health=hp_text(event.after, event.max_hp),
            )
        if isinstance(event, SelfDestructStarted):
            return phrase(
                "context.self_destruct.human_berserk"
                if event.berserk
                else "context.self_destruct.human",
                player=player,
                human=self.human,
                Human=sentence(self.human),
            )
        if isinstance(event, ProgramOutcome):
            return outcome_line(
                event, snapshot, name=lambda enemy: controller.name(enemy, snapshot),
                grouped=grouped, health=hp_text(snapshot.player_hp, snapshot.player_max_hp),
                left=controller.ready_in(event.program, event.pod, snapshot),
            )
        if isinstance(event, StanceEnded):
            if event.setting:
                return phrase("context.stance_ended.setting", partner=event.partner,
                              stance=event.setting)
            return phrase("context.stance_ended.left" if event.left
                          else "context.stance_ended.other", partner=event.partner)
        if isinstance(event, TauntEnded):
            return self._taunt_end(event)
        if isinstance(event, Patted):
            return phrase("context.pat", Human=sentence(self.human))
        if isinstance(event, QuestNotice):
            return phrase("context.quest", status=event.status, name=clean(event.name, 80))
        if isinstance(event, DocumentOpened):
            return phrase("context.document", title=clean(event.title, 200),
                          text=event.text.strip())
        if isinstance(event, EndingReached):
            title = clean(event.title, 200)
            if title:
                return phrase("context.ending", letter=event.letter, title=title)
            return phrase("context.ending_untitled", letter=event.letter)
        if isinstance(event, TrialStarted):
            return self._rule(event.trial, event.switched_off)
        return None

    @staticmethod
    def _rule(trial: Trial, switched_off: bool = False) -> Phrase:
        """The rule of an arena fight, with what of hers breaks it."""
        lines = [phrase("context.trial.rule", rule=phrases("context.trial.name")[trial])]
        if (breaks := phrases("context.trial.breaks").get(trial)) is not None:
            lines.append(breaks)
        if switched_off:
            lines.append(phrases("context.trial.off")[trial])
        return joined(" ", lines)

    @staticmethod
    def _hack(
        event: HackEnded, snapshot: Snapshot, controller: Controller, player: str
    ) -> Phrase:
        hack, enemy = event.hack, event.machine
        if enemy is None:
            machine = phrase("context.hack.unknown")
        else:
            machine = display_name(enemy.name) if hack.destroyed else controller.name(
                enemy, snapshot)
        if hack.destroyed:
            return phrase("context.hack.destroyed", player=player, machine=machine)
        if hack.outcome == "detonated":
            health = "" if enemy is None or hack.hp is None else phrase(
                "context.hack.health", health=hp_text(hack.hp, enemy.max_hp))
            return phrase("context.hack.hurt", player=player, machine=machine, health=health)
        if hack.outcome == "failed":
            reason = phrases("context.hack.failed_reason")[event.lost_by] if event.lost_by else ""
            return phrase("context.hack.failed", player=player, machine=machine, reason=reason)
        return phrase(
            "context.hack.subjugated" if hack.outcome == "subjugated"
            else "context.hack.succeeded",
            player=player, machine=machine,
        )

    def _remote_control(self, event: RemoteControl, player: str, android: str) -> Phrase:
        machine = event.machine
        if machine is None:
            return phrase("context.remote_control.entered_unknown" if event.entered
                          else "context.remote_control.left_unknown", player=player)
        name = clean(display_name(machine.name), 80)
        if not event.hacked:
            if not event.entered:
                return phrase("context.remote_control.controls_over",
                              Human=sentence(self.human), machine=name)
            instead = phrase("context.remote_control.instead", player=android) if android else ""
            return phrase("context.remote_control.controls", Human=sentence(self.human),
                          machine=name, instead=instead)
        if event.entered:
            level = "" if machine.level is None else phrase(
                "context.remote_control.level", level=machine.level)
            return phrase("context.remote_control.entered", player=player, machine=name,
                          level=level, health=hp_text(machine.hp, machine.max_hp))
        return phrase("context.remote_control.left" if machine.hp
                      else "context.remote_control.destroyed", player=player, machine=name)

    def _told(
        self, batch: list[_Pending], snapshot: Snapshot, controller: Controller, now: float,
        *, quiet: bool = False,
    ) -> ContextMessage | None:
        """One message for these events, or None when none of them still holds. `quiet` is
        for the update that ends a silence in a fight, with or without events."""
        events = [p.event for p in batch]
        # The peaceful machines destroyed in the meantime share a line, where the last one is.
        peaceful = [e for e in events if isinstance(e, PeacefulDestroyed)]
        events = [e for e in events if e not in peaceful[:-1]]
        updates = [e for e in events if isinstance(e, UPDATES)]
        # The end line covers what changed in the fight before it.
        over = next((i for i, e in enumerate(events) if isinstance(e, EncounterEnded)), None)
        if over is not None:
            # What a program did in the fight comes before its end.
            late = [e for e in events[over:] if isinstance(e, ProgramOutcome)]
            events = events[:over] + late + [e for e in events[over:] if e not in late]
        # After a death she hears first that the android is back.
        events.sort(key=lambda e: isinstance(e, FocusEnded) and e.reason == "left")
        fallen = {id for id, at in self.fallen.items() if now - at < FALLEN_SECONDS}
        fallen.update(
            id for e in events if not isinstance(e, EncounterEnded) for id in told_fallen(e))
        # A boss that she just heard of is not told again with the end of the fight.
        events = [
            replace(e, kills=tuple(
                kill for kill in e.kills if not (kill.enemy.boss and kill.enemy.id in fallen)))
            if isinstance(e, EncounterEnded) else e for e in events
        ]
        fallen.update(id for e in events for id in told_fallen(e))
        update, left = (None, frozenset()) if over is not None else self._update_line(
            updates, snapshot, controller, quiet=quiet
        )
        lines = [
            line for e in events
            if (line := self._peaceful_line(peaceful) if isinstance(e, PeacefulDestroyed)
                else self._line(e, snapshot, controller, fallen))
        ]
        arrivals = [
            i for i, line in enumerate(lines)
            if line.key in ("context.area", "context.fast_travel", "context.fast_travel_to",
                            "context.revived", "context.revived_in")
        ]
        objective = any(line.key == "context.objective.line" for line in lines)
        known = (snapshot.objective == self.objective_heard
                 and now - self.objective_told < OBJECTIVE_REPEAT_SECONDS)
        guided = bool(
            arrivals and not objective and snapshot.objective_marker is not None and not known
        )
        if guided:
            lines[arrivals[-1]] = joined(
                " ", [lines[arrivals[-1]], self._objective(snapshot, 200)]
            )
        if update:
            # The game and a fight start before anything changes in them, hacking is over by
            # then, and what a program did is older than the state the update gives.
            before = [
                i for i, line in enumerate(lines, 1)
                if line.key.startswith(
                    ("context.game_started", "context.fight_start", "context.program_outcome",
                     "context.hacking_left", "context.hacked_left", "context.hack.",
                     "context.remote_control"))
            ]
            lines.insert(max(before, default=0), update)
        if not lines:
            return None
        self.ready_told.update(
            (e.pod, now) for e in events
            if isinstance(e, ProgramOutcome) and seconds_left(e, snapshot))
        keys = [line.key for line in lines]
        loudest = max(
            (loudness(e) for e in events
             if not (snapshot.mode == "cutscene" and isinstance(e, FIGHT_NEWS))),
            default=Loudness.SILENT)
        return ContextMessage(
            self._bounded(lines),
            loud=loudest > Loudness.SILENT,
            always_loud=loudest is Loudness.ALWAYS,
            minor=loudest is Loudness.MINOR,
            event_keys=tuple(p.key for p in batch),
            # A fight names its message, whatever else goes with it.
            kind=next((key for key in keys if key.startswith("context.fight_")), keys[0]),
            # A start is not told when all its hostiles have fallen by then.
            fight="start" if any(key.startswith("context.fight_start") for key in keys)
            else "update" if update or any(
                isinstance(e, EncounterEnded) or not (loudness(e) or isinstance(e, URGENT))
                for e in events
            )
            else "",
            shoot=any(
                isinstance(e, EncounterStarted) or isinstance(e, ModeChanged)
                # The start of the fight can be about to follow.
                and e.mode == "flight" and e.entered and self._start() is None for e in events
            ),
            hurt=any(key in ("context.fight_update.hurt", "context.fight_update.danger")
                     for key in (*keys, update.key if update else "")),
            objective=guided or objective,
            objective_text=snapshot.objective,
            left=left,
        )

    # Feed --------------------------------------------------------------------

    def add(self, events: list[Event], snapshot: Snapshot, now: float) -> None:
        """Take the events of a new snapshot; it must be called for each one."""
        if snapshot.mode not in FROZEN_MODES:
            self.played = snapshot if snapshot.mode == "world" else None
        if snapshot.mode != "hacking":
            self.around = snapshot.enemies
        if snapshot.player_hp is not None:
            self.androids[snapshot.player] = snapshot
        if scope_of(snapshot) != self.scope:
            # A load: the fight is gone, and what was killed may be undone.
            self.scope = scope_of(snapshot)
            self._forget_updates()
            for p in self.events:
                if isinstance(p.event, FocusEnded):  # only the rule still matters here
                    p.event = replace(p.event, reason="left")
            self.kills = []
            self.shouts.clear()
            self.shooter = ("", float("-inf"))
        if snapshot.incoming.shooter:
            self.shooter = (snapshot.incoming.shooter, self.tracker.play_time)
        for event in events:
            if isinstance(event, Destroyed):
                self.kills.append(event)
                continue
            if isinstance(event, EncounterEnded) or (
                    isinstance(event, PlayerDied) and event.fight):
                self.kills = []  # the line names them
                self._drop(lambda e: isinstance(e, Reinforcements | BossHealth | BossRecovered))
            if isinstance(event, ShotsMissingOver):  # its line has the HP
                self._drop(lambda e, foe=event.enemy.id:
                           isinstance(e, BossRecovered) and e.enemy.id == foe)
            if isinstance(event, ShotsMissingOver) and self._drop(
                    lambda e, foe=event.enemy.id:
                    isinstance(e, ShotsMissing) and e.enemy.id == foe):
                continue  # she has not heard yet what is over now
            if isinstance(event, Reinforcements | BossAppeared) and (start := self._start()):
                # They are part of a start that she has not heard yet.
                came = event.hostiles if isinstance(event, Reinforcements) else (event.enemy,)
                rows = {enemy.id: enemy for enemy in (*start.event.hostiles, *came)}
                start.event = EncounterStarted(tuple(rows.values()))
                continue
            if isinstance(event, Reinforcements):
                event = self._arrivals(event, snapshot)
                if event is None:
                    continue
            if isinstance(event, FocusEnded):
                self.tracker.fight.hers = True
            if isinstance(event, QuestNotice):  # it says more than an update that still waits
                self._drop(lambda e, name=event.name: e == QuestNotice("updated", name))
            if isinstance(event, ObjectiveChanged):  # the line gives the current one
                self._drop(lambda e: isinstance(e, ObjectiveChanged))
            self.events.append(_Pending(next(self._keys), snapshot.session, event, now))
        if any(isinstance(event, PlayerDied) for event in events):
            self._forget_updates()  # the death ended the fight they are about

    def _arrivals(self, event: Reinforcements, snapshot: Snapshot) -> Reinforcements | None:
        """The hostiles that she has not been told of, once they are worth a line: a boss, a new
        kind, or a wave that is at least as large as what is left. Until then they are kept."""
        untold = self.tracker.fight.untold
        untold.update((enemy.id, enemy) for enemy in event.hostiles)
        there = {enemy.id for enemy in hostiles(snapshot)}
        came = {id: enemy for id, enemy in untold.items() if id in there}
        if not (
            event.after_lull or event.new_kind or any(e.boss for e in event.hostiles)
            or len(came) >= max(WAVE, len(there) - len(came))
            or any(isinstance(p.event, Reinforcements) for p in self.events)
        ):
            return None
        rows = came | {enemy.id: enemy for enemy in event.hostiles}
        untold.clear()
        return replace(event, hostiles=tuple(rows.values()))

    def _drop(self, gone: Callable[[Event], bool]) -> bool:
        """Drop the waiting events that are `gone`. Whether there were any."""
        before = len(self.events)
        self.events = deque((p for p in self.events if not gone(p.event)), maxlen=48)
        return len(self.events) < before

    def _start(self) -> _Pending | None:
        """The start of a fight that waits to be told."""
        return next((p for p in self.events if isinstance(p.event, EncounterStarted)), None)

    def _forget_updates(self) -> None:
        """Drop what still waits about a fight that is over, its start included."""
        gone = (*UPDATES, ShotsMissing, ShotsMissingOver, EncounterStarted, BossAppeared,
                ProgramOutcome, LevelReached, PeacefulDestroyed)
        self._drop(lambda e: isinstance(e, gone))

    def disclosed_ids(self, snapshot: Snapshot) -> set[str]:
        return self.disclosed if self.disclosed_scope == scope_of(snapshot) else set()

    def context_sent(self, message: ContextMessage, now: float) -> None:
        if message.card:
            self.card_told = now, message.card
        if message.objective:
            self.objective_told = now
            self.objective_heard = message.objective_text
        if message.fight:
            fight = self.tracker.fight
            self.fight_told = now
            if message.kind.startswith("context.fight_"):  # other news waits for the same slot
                fight.kills_told = len(fight.kills)
            if message.left:
                fight.left_told = message.left
                fight.untold.clear()
            if message.fight == "update":
                fight.updated = True
            else:
                fight.known = True
            if message.fight == "start":
                fight.updated = False
            elif message.fight == "running":
                # It named every hostile there is.
                self._drop(lambda e: isinstance(e, Reinforcements))
                fight.untold.clear()
        if message.dialogue_keys:
            delivered = set(message.dialogue_keys)
            self.pending = deque(
                (line for line in self.pending if line.key not in delivered), maxlen=32
            )
        if message.event_keys:
            done = set(message.event_keys)
            self.fallen = {
                id: at for id, at in self.fallen.items() if now - at < FALLEN_SECONDS
            } | {id: now for p in self.events if p.key in done for id in told_fallen(p.event)}
            self.events = deque((p for p in self.events if p.key not in done), maxlen=48)
        if message.surroundings is not None:
            self.surroundings.told(message.surroundings, now)

    def disclose(self, scope: tuple[str, str], creatures: Iterable[str]) -> None:
        """Remember the creatures whose IDs she has seen."""
        if scope != self.disclosed_scope:
            self.disclosed_scope = scope
            self.disclosed = set()
        self.disclosed.update(creatures)

    def skip(self, snapshot: Snapshot) -> None:
        """Drop the news that waits and the lines on screen: nobody was there to hear them.
        What became of a program of hers stays, and an objective, which is told as it is now."""
        self.ingest(snapshot)
        self.pending.clear()
        self.shouts.clear()
        self._drop(lambda e: not isinstance(e, ProgramFailed | ProgramOutcome | ObjectiveChanged))
        self.tracker.fight.known = False

    def reset_connection(self) -> None:
        self.last_dialogue = -100.0
        self.disclosed_scope = None
        self.disclosed = set()
        self.card = ""
        self.card_told = float("-inf"), ()
        self.ready_told = {}
        self.tracker.fight.known = False
        self.objective_told = float("-inf")
        self.objective_heard = None
        self.game_told = False
        self.surroundings.forget()
        # What she was told on the last connection still holds: the end of that pause is due.
        self.pause.since = None

    def ingest(self, snapshot: Snapshot, started: Container[tuple[str, str]] | None = None):
        """Take in the dialogue of a snapshot. Lines that somebody speaks are
        speech.py's, unless `started` is there: the ones among them that it has begun."""
        if snapshot.session != self.dialogue_session:
            self.pending.clear()
            self.seen.clear()
            self.shouts.clear()
            self.last_dialogue = -100.0
            self.dialogue_session = snapshot.session
        self.choice = snapshot.choice or self.choice
        voices = {line.text for line in snapshot.dialogue if spoken(line)}
        for index, line in enumerate(snapshot.dialogue):
            key = (snapshot.session, line.id)
            voiced = spoken(line)
            if key in self.seen or voiced and (started is None or key in started):
                continue
            self.seen.append(key)
            if not voiced and not line.choice and line.text in voices:
                # Over the options of a choice the game shows the question once more,
                # without its speaker.
                continue
            shown = clean(line.text, 1000)
            if line.choice:
                player = snapshot.player or phrase("names.player_first")
                # Around the shooter of ending E, no android is there to answer.
                ending = (self.choice is not None and self.choice.menu == line.menu
                          and self.choice.kind == "ending-e")
                if not ending and answerer(line, snapshot.dialogue[:index], player):
                    text = phrase("context.dialogue.choice", player=player, line=shown)
                else:
                    text = phrase("context.dialogue.choice_unnamed", line=shown)
            elif voiced:
                text = phrase("context.dialogue.spoken", speaker=speaker_name(line.speaker),
                              line=shown)
                if self.tracker.play_time - self.shouts.get(text, -1e9) < SHOUT_REPEAT_SECONDS:
                    continue
                self.shouts[text] = self.tracker.play_time
            else:
                text = phrase("context.dialogue.unnamed", line=shown)
            self.pending.append(PendingDialogue(key, text))

    def conversation(self, now: float) -> ContextMessage:
        """The oldest lines that wait."""
        lines, keys, size = [], [], 0
        for line in self.pending:
            if lines and size + len(line.text) >= 1000:
                break
            lines.append(line.text)
            keys.append(line.key)
            size += len(line.text) + 1
        self.last_dialogue = now
        header = phrase("context.dialogue.header")
        return ContextMessage(
            "\n".join([header, *lines]), dialogue_keys=tuple(keys), kind=header.key
        )

    def messages(
        self,
        snapshot: Snapshot,
        controller: Controller,
        now: float,
        *,
        speaking: bool = False,
        asks: bool = False,
        start_waits: bool = False,
        critical: bool = False,
    ) -> list[ContextMessage]:
        """What is due now. While she is `speaking`, news that invites a reaction waits, and
        is put into words afterwards. With `start_waits` the start of a fight does so too.
        When the start of a fight `asks` her to shoot, the line about a flight's guns does not.
        In a `critical` moment it waits for nothing, not even for more hostiles."""
        self.ingest(snapshot)
        if snapshot.dialogue and snapshot.dialogue[-1].id != self.talk[0]:
            self.talk = (snapshot.dialogue[-1].id, now)
        self._introduce_game(snapshot, now)
        result = []
        # Dialogue gets its own budget so a crowd cannot displace the current conversation.
        if self.pending and now - self.last_dialogue >= DIALOGUE_SECONDS:
            result.append(self.conversation(now))
        # Events from an earlier game process no longer describe anything real.
        self.events = deque(
            (p for p in self.events if p.session == snapshot.session), maxlen=48
        )
        for p in self.events:
            if isinstance(p.event, ModeChanged) and p.event.entered:
                p.event = replace(p.event, settled=controller.gun_on or asks)
            elif (isinstance(p.event, ObjectiveChanged) and snapshot.mode not in FIGHT_MODES
                    or self._returning(p.event, snapshot)):
                p.at = now  # it waits for play
        if kit_programs(snapshot, controller.kit):  # any Pod could fire what this one did
            self._drop(lambda e: isinstance(e, ProgramReady) and e.spared_since is not None
                       and self.ready_told.get(e.pod, float("-inf")) >= e.spared_since)
        held = self._held(snapshot) if speaking else []
        ready = [
            p for p in self.events
            if p not in held and not self._awaits_marker(p, snapshot, now)
            # Outside play the game may not list the hostiles that the line would name.
            and not (isinstance(p.event, Reinforcements) and snapshot.mode not in FIGHT_MODES)
            and not self._recovered(p.event, snapshot)
            and not self._returning(p.event, snapshot)
        ]
        # The start of a fight waits for all its hostiles, however loud it is.
        reactions = [
            p for p in ready if loudness(p.event) and not isinstance(p.event, EncounterStarted)
        ]
        if any(isinstance(p.event, EncounterEnded) for p in reactions):
            reactions = ready  # the end of a fight takes along everything that waits
        elif reactions:
            # Who is played comes before the news about them.
            reactions = [p for p in ready if p in reactions or isinstance(p.event, GameStarted)]
        quiet = [p for p in ready if p not in reactions]
        silent = (
            not reactions and self._silent_fight(snapshot) and not self._gathering(quiet, now)
        )
        due = quiet if silent else self._due(quiet, now, start_waits, critical)
        # A document goes alone, because it can be longer than a message with several lines.
        documents = [p for p in reactions if isinstance(p.event, DocumentOpened)]
        together = [p for p in reactions if p not in documents]
        for batch in (*([p] for p in documents), together, due):
            ends_silence = silent and batch is due
            if not batch and not ends_silence:
                continue
            message = self._told(batch, snapshot, controller, now, quiet=ends_silence)
            if message is None:
                self.events = deque((p for p in self.events if p not in batch), maxlen=48)
                continue
            result.append(message)
        if not self.card and any(
            isinstance(p.event, ModeChanged) and p.event.mode == "flight" and p.event.entered
            for p in (*reactions, *due)
        ):
            self.card = "flight"  # that line has just told her of the gun
        card = self._card(snapshot, controller, now)
        if card:
            result.append(card)
        known = self.tracker.fight.known or self._start() or any(
            message.fight == "start" for message in result)
        if (self.card and self.tracker.fighting and not known
                and (present := hostiles(snapshot))):
            # She connected in the middle of a fight and missed its start.
            line = phrase("context.fight_running", hostiles=self._creatures(
                present, snapshot, controller))
            result.append(ContextMessage(line, kind=line.key, fight="running", shoot=True))
        surroundings = self._surroundings(snapshot, controller, now)
        if surroundings:
            result.append(surroundings)
        return result

    def _returning(self, event: Event, snapshot: Snapshot) -> bool:
        """Whether this is what her target is after a load, while the android is not back yet."""
        return isinstance(event, FocusEnded) and event.reason == "left" and (
            self.tracker.dead or snapshot.mode == "loading")

    def _held(self, snapshot: Snapshot) -> list[_Pending]:
        """The events that wait for the end of what she is saying."""
        if snapshot.mode in ("loading", "dead"):
            return []  # nobody could say afterwards whether they still hold
        waiting = list(self.events)
        events = [p.event for p in waiting]
        if any(loudness(event) and not isinstance(event, WAITS) for event in events):
            return []  # she is invited now, so the rest goes along
        held: list[_Pending] = []
        for index, p in enumerate(waiting):
            if not loudness(p.event) or pressing(p.event, events[:index], events[index + 1:]):
                continue
            if isinstance(p.event, EncounterEnded):  # its line covers what changed before it
                held += [
                    q for q in waiting[:index] if isinstance(q.event, (*UPDATES, ShotsMissing))
                ]
            elif isinstance(p.event, Patted):  # one line is enough for several
                for q in [q for q in held if isinstance(q.event, Patted)]:
                    held.remove(q)
                    self.events.remove(q)
            held.append(p)
        return held

    def _introduce_game(self, snapshot: Snapshot, now: float) -> None:
        """Queue what a new connection missed of a game that has started before it: who is
        playing which android where, the objective, and the rule of an arena fight."""
        waiting = [p.event for p in self.events if p.session == snapshot.session]
        self.game_told |= any(isinstance(event, GameStarted) for event in waiting)
        if (self.game_told or self.tracker.started_session != snapshot.session
                or not snapshot.player_hp or snapshot.mode in ("loading", "dead")):
            return
        self.game_told = True
        events: list[Event] = [GameStarted(
            snapshot.player or phrase("names.player"), location_of(snapshot)
        )]
        if snapshot.objective and not any(isinstance(e, ObjectiveChanged) for e in waiting):
            events.append(ObjectiveChanged(snapshot.objective))
        if snapshot.trial and not any(isinstance(e, TrialStarted) for e in waiting):
            events.append(TrialStarted(snapshot.trial))
        # Before anything that still waits from the last connection.
        self.events.extendleft(
            _Pending(next(self._keys), snapshot.session, event, now) for event in reversed(events)
        )

    def _silent_fight(self, snapshot: Snapshot) -> bool:
        """Whether a fight went on for a while without a word to her, and hostiles fell."""
        return (
            snapshot.mode in FIGHT_MODES and self.tracker.fighting and self.tracker.fight.known
            and self.tracker.play_time - max(self.heard_at, self.tracker.fight.began)
            >= FIGHT_QUIET_SECONDS
            and self.tracker.fight.kills_untold and bool(hostiles(snapshot))
        )

    @staticmethod
    def _awaits_marker(p: _Pending, snapshot: Snapshot, now: float) -> bool:
        """Whether this is an objective whose marker the adapter may still find.

        It reads markers in play only, and the first ones come a moment after a cutscene.
        """
        return (
            isinstance(p.event, ObjectiveChanged)
            and now - p.at < EVENT_BATCH_SECONDS
            and snapshot.objective_marker is None
            and (snapshot.mode == "world" or snapshot.mode not in PLAY_MODES)
        )

    def _due(
        self, events: list[_Pending], now: float, start_waits: bool, critical: bool
    ) -> list[_Pending]:
        """The part of the waiting silent news that goes out now."""
        urgent = [p for p in events if isinstance(p.event, URGENT)]
        start = self._start()
        if start is not None and not any(isinstance(p.event, EncounterEnded) for p in events):
            if critical:
                return events
            if start_waits or now - start.at < GATHER_SECONDS:
                return urgent
        if (any(isinstance(p.event, EDGES) for p in events) or self._update_due(events, now)
                or urgent and not self.tracker.in_combat):
            return events
        return urgent

    @staticmethod
    def _gathering(events: list[_Pending], now: float) -> bool:
        """Whether a wave of hostiles is still coming in, though not for longer than the time
        between two updates."""
        arrivals = [p.at for p in events if isinstance(p.event, Reinforcements)]
        if not arrivals or now - arrivals[-1] >= GATHER_SECONDS:
            return False
        first = arrivals[-1]
        for at in reversed(arrivals):
            if first - at >= GATHER_SECONDS:
                break  # an earlier wave, which waits for the next update
            first = at
        return now - first < UPDATE_SECONDS

    def _update_due(self, events: list[_Pending], now: float) -> bool:
        if not events:
            return False
        if not self.tracker.in_combat:
            return now - events[0].at >= EVENT_BATCH_SECONDS
        # A level waits for the next line: alone it is worth none of the few updates of a fight.
        # So does the end of her target in a fight that seems to be over.
        fight = self.tracker.fight
        over = self.tracker.holding or fight.calm_since is not None
        patient = (LevelReached, FocusEnded) if over else LevelReached
        events = [p for p in events if not isinstance(p.event, patient)]
        if not events or self.tracker.fighting and not fight.known:
            return False  # after a reconnect "A fight is running" comes first
        if any(isinstance(p.event, PlayerHurt) for p in events):
            return True
        if self._gathering(events, now):
            return False
        back = next((p for p in events if isinstance(p.event, Reinforcements)
                     and (p.event.after_lull or any(e.boss for e in p.event.hostiles))), None)
        if back is not None:  # the fight had looked over, or a boss is back: news like its start
            return now - back.at >= EVENT_BATCH_SECONDS
        alone = fight.updated and all(isinstance(p.event, Reinforcements) for p in events)
        if now - self.fight_told < (REINFORCEMENT_SECONDS if alone else UPDATE_SECONDS):
            return False
        short = self.tracker.fight_seconds < SHORT_FIGHT_SECONDS
        return not (short and fight.updated) and now - events[0].at >= EVENT_BATCH_SECONDS

    def _talking(self, now: float) -> bool:
        return now - self.talk[1] < TALK_SECONDS

    def _card(
        self, snapshot: Snapshot, controller: Controller, now: float
    ) -> ContextMessage | None:
        """Her setting and what is ready, once, when she connects or the game starts. What changes
        later has a line of its own or shows in the actions she has."""
        if self.card == "told" or snapshot.mode not in PLAY_MODES or not snapshot.capabilities.fire:
            return None
        if snapshot.mode == "flight" and not self.tracker.flying:
            return None  # the line that a flight has begun is about to take its place
        if controller.focus_missing_since is not None:
            return None  # the enemy it would name is probably gone
        if self.card == "flight" and (
                snapshot.mode == "flight" or self.tracker.in_combat or self._talking(now)):
            return None
        self.card = "flight" if snapshot.mode == "flight" else "told"
        # It comes outside a fight, where the gun has nothing to shoot.
        state = self.pod_lines(snapshot, controller, idle=False)
        healing = controller.healing
        if snapshot.capabilities.heal and not healing.open:
            if healing.sizes(snapshot):
                state += self._healing_line(snapshot, controller)
        if controller.partner.stance is not None:
            state.append(phrase("context.card.partner_stance", partner=controller.partner.partner,
                                stance=controller.partner.stance))
        card = phrase("context.card.line", state=" ".join(state))
        return ContextMessage(card[:CARD_LIMIT], kind=card.key, card=tuple(state))

    def _creatures(
        self, creatures: Iterable[Enemy], snapshot: Snapshot, controller: Controller,
        *, levels: bool = True, limit: int = GROUP_LIMIT,
    ) -> str:
        """Creatures counted by name with what is known of them now."""
        rows = {e.id: e for e in snapshot.enemies}
        ids = {id: self.tracker.aliases.alias(rows[id]) for id in controller.offered(snapshot)}
        return grouped([rows.get(e.id, e) for e in creatures], ids, levels=levels, limit=limit)

    def _surroundings(
        self, snapshot: Snapshot, controller: Controller, now: float
    ) -> ContextMessage | None:
        """A line about peaceful creatures, while pod_target takes them. It waits until she
        knows the place they are in."""
        arriving = self.tracker.area_candidate is not None or any(
            isinstance(p.event, AreaChanged | FastTravelled | Revived) for p in self.events
        )
        if not self.provoke or arriving:
            return None
        news = self.surroundings.news(
            controller.named_targets(snapshot), snapshot, now, self.tracker.location,
            fighting=self.tracker.in_combat
        )
        if news is None or self._talking(now):
            return None
        creatures = self._creatures(
            [e for group in news.kinds.values() for e in group], snapshot, controller,
            levels=False, limit=len(news.kinds))
        line = phrase("context.surroundings.more" if news.others
                      else "context.surroundings.all", creatures=creatures)
        return ContextMessage(line, kind=line.key, surroundings=news)
