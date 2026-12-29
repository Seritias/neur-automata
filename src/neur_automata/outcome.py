"""What a program of Neuro's did, read from the snapshots after its launch.

The game keeps the last hit on each machine, and the adapter names the program there when
that hit was one of hers (`Enemy.program_hit`, `Kill.program`). An HP drop with that record
is a hit of the program, and only those drops are added up. A drop is the difference between
two snapshots, so a sword hit in the same tenth of a second is in it too.

The game gives the handle of a dead machine to a new one. A machine is followed only while
its row is there in every snapshot with the same name and maximum HP.

The record is missing in old recordings and for animals, and another hit can replace it
before a snapshot is taken. For the Laser, whose target is known, the line then says what the
target lost in that time and does not claim that the Laser did it. It says that the Laser
missed a machine only when no single loss of HP can have been the Laser's.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import ceil

from .models import Enemy, Snapshot
from .neuro_text import Phrase, phrase
from .world import (
    LASER,
    OBSERVATION_GAP_SECONDS,
    VANISH_SETTLE_SECONDS,
    Destroyed,
    Hit,
    ProgramOutcome,
    beaten,
    body_of,
)

REPAIR = "Repair"
HAMMER = "Hammer"
WIRE = "Wire"
# Seconds of play from the launch until a Laser or a Hammer with a hit on record is over, and in
# which HP that the Laser's target lost without such a record counts. The recorded Lasers land
# 0.4 to 1.3 s after the launch, and 21 of 22 Hammers 0.7 to 0.9 s.
LASER_SECONDS = 1.5
# Each Pod that joins a charge fires this long after the last.
CHARGE_STEP_SECONDS = 1 / 3
# For every other program, and for these two without a hit on record. It is no longer than
# the calm that ends a fight, so the outcome is there before the end line.
EFFECT_SECONDS = 3.0
# These go on for longer. The recorded Bombs hit for up to 6.3 s, with pauses of up to 2.8 s. The
# blades turn for about 10 s after a start of 2 s, by the game's code.
LONG_EFFECT_SECONDS = {"Bomb": 7.0, "Blade": 12.5}
# How long a Wire may take until the adapter knows whether it pulled. One that catches nothing
# ends after 1.2 s when the human moves on, and after 5.25 s when they do not.
WIRE_SECONDS = 8.0
# Hostiles that one line lists with their HP before it only counts the rest.
HIT_LIMIT = 3
# The recorded Lasers took at least 2.8 times as much as a sword hit on the same machine and
# 17 times as much as the gun. Losses that differ by less than this have no Laser among them.
ALIKE = 2
# The record of these looks like the one of a sword hit, so one without a loss of HP may be a hit
# from just before them.
MOVES = ("Mirage", "Missile")


def alike(losses: Sequence[int]) -> bool:
    """Whether none of the losses stands out as a Laser's. A single one has no measure."""
    return not losses or len(losses) > 1 and max(losses) <= ALIKE * min(losses)


def same_machine(before: Enemy | None, now: Enemy | None) -> bool:
    """Whether two rows with one handle are the same machine, whose HP can be compared."""
    return bool(before and now and before.name == now.name and before.max_hp == now.max_hp
                and not now.new_body)


@dataclass
class _Run:
    """A program that has been launched and is being watched."""

    program: str
    pod: str
    level: int | None
    target: Hit | None  # what the Laser's target lost, whoever did it
    player_hp: int | None
    items: int | None
    seconds: float | None = None  # of play since the snapshot that reported the launch
    target_hp: int = 0  # in the snapshot before
    gone_at: float | None = None  # when the target went, on the same clock
    target_destroyed: bool = False  # in the Laser's time
    # What each snapshot took from the target, in the Laser's time and after it.
    losses: list[int] = field(default_factory=list)
    late_losses: list[int] = field(default_factory=list)
    # The target had a hit of this program on record that may be from an earlier launch.
    unclear: bool = False
    hits: dict[str, Hit] = field(default_factory=dict)
    ended: list[Hit] = field(default_factory=list)  # on machines that are gone
    kills: list[Enemy] = field(default_factory=list)
    healed: int = 0
    item_used: bool = False
    wire: str = ""  # PodFeedback.program_wire

    @property
    def fires_for(self) -> float:
        """Seconds until the last Pod of a Laser or a Hammer is through."""
        return LASER_SECONDS + (self.level or 0) * CHARGE_STEP_SECONDS

    def over(self) -> bool:
        if self.program in (LASER, HAMMER) and (
                self.hits or self.ended or self.kills or self.target_destroyed):
            return self.seconds >= self.fires_for
        if self.program == WIRE and not self.wire:
            return self.seconds >= WIRE_SECONDS
        until = LONG_EFFECT_SECONDS.get(self.program, EFFECT_SECONDS)
        if self.gone_at is not None and self.gone_at <= self.fires_for:
            # Without a kill on record it takes this long until it counts as destroyed.
            until = max(until, self.gone_at + VANISH_SETTLE_SECONDS + 0.3)
        return self.seconds >= until

    def lost_sight(self, gone: set[str]) -> None:
        """These handles no longer belong to the machines they did."""
        self.ended += [self.hits.pop(key) for key in list(self.hits) if key in gone]
        if self.target and self.gone_at is None and self.target.after.id in gone:
            self.gone_at = self.seconds or 0.0

    def hit(self, before: int, row: Enemy) -> None:
        first = self.hits.get(row.id)
        self.hits[row.id] = Hit(
            first.before if first else before, row,
            (first.damage if first else 0) + before - row.hp,
        )

    def unhurt(self, row: Enemy) -> None:
        """A hit that cost no HP."""
        self.hits.setdefault(row.id, Hit(row.hp, row, 0))

    def destroyed(self, enemy: Enemy) -> None:
        """Its hits are told as the kill."""
        self.kills.append(enemy)
        last = next((hit for hit in reversed(self.ended) if hit.after.id == enemy.id), None)
        if last:
            self.ended.remove(last)
        else:
            self.hits.pop(enemy.id, None)

    def follow(self, rows: dict[str, Enemy]) -> None:
        """The target's HP until the Laser's time is over."""
        if not self.target or self.gone_at is not None:
            return
        row = rows.get(self.target.after.id)
        if row is None:  # dead in the snapshot of the launch
            self.gone_at = self.seconds
            return
        in_time = self.seconds <= self.fires_for
        if (loss := self.target_hp - row.hp) > 0:
            (self.losses if in_time else self.late_losses).append(loss)
        self.target_hp = row.hp
        if in_time:
            self.target = Hit(self.target.before, row, self.target.before - row.hp)

    def missed(self) -> bool:
        """Whether the Laser went past its target, which has to be one that the game keeps
        a record for."""
        there = self.gone_at is None or self.gone_at > self.fires_for
        losses = self.losses or self.late_losses
        if self.level and losses:
            return False  # the Pods of a charge fire one after the other, alike
        return (there and not self.unclear and self.target.after.kind == "machine"
                and alike(losses))

    def recover(self, player_hp: int, items: int | None) -> None:
        """An item used meanwhile heals too, and the two cannot be told apart."""
        if self.player_hp is not None:
            self.healed += max(player_hp - self.player_hp, 0)
        self.player_hp = player_hp
        if items is not None:
            self.item_used |= self.items is not None and items < self.items
            self.items = items


class Outcomes:
    """Watches each program she launches, and reports once what it did."""

    def __init__(self):
        self.scope: tuple[str, str, str] | None = None
        self.seen = float("-inf")
        self.played = 0.0
        # The snapshot before: a program can act in the one that reports its launch.
        self.rows: dict[str, Enemy] = {}
        self.dropped: set[str] = set()  # who lost HP in the snapshot before
        self.player_hp: int | None = None
        self.items: int | None = None
        self.runs: list[_Run] = []
        self.thrown: _Run | None = None  # the last Wire, the only one the adapter tells of

    def launched(
        self, snapshot: Snapshot, program: str, pod: str, target: str | None, level: int | None
    ) -> None:
        """`level` is the charge it reached, or None when she asked for none."""
        # A target that fell in that same moment is in the snapshot before.
        row = next((e for e in snapshot.enemies if e.id == target), self.rows.get(target))
        self.runs.append(_Run(
            program, pod, level,
            Hit(before := self._before(row), row, before - row.hp) if row else None,
            self.player_hp, self.items, target_hp=before if row else 0,
        ))
        if program == WIRE:
            self.thrown = self.runs[-1]

    def observe(
        self, snapshot: Snapshot, now: float, played: float, destroyed: Sequence[Destroyed]
    ) -> list[ProgramOutcome]:
        """Follow one new snapshot. `played` is the clock that stands still in a pause."""
        done: list[ProgramOutcome | None] = []
        if (body_of(snapshot) != self.scope or now - self.seen > OBSERVATION_GAP_SECONDS
                or not snapshot.player_hp):
            # What a Bomb or a Blade has done by now is told, though it went on.
            done = [self._outcome(run) for run in self.runs
                    if run.program in LONG_EFFECT_SECONDS and (run.seconds or 0) >= EFFECT_SECONDS]
            self.runs, self.rows, self.player_hp = [], {}, None
        passed, self.played = max(played - self.played, 0.0), played
        self.scope, self.seen = body_of(snapshot), now
        rows = {enemy.id: enemy for enemy in snapshot.enemies if enemy.hp > 0}
        gone = {key for key, row in self.rows.items() if not same_machine(row, rows.get(key))}
        for run in self.runs:
            run.lost_sight(gone)
        for enemy in rows.values():
            run = self._run(enemy.program_hit)
            if not run:
                continue
            if enemy.hp < (before := self._before(enemy)):
                run.hit(before, enemy)
            elif run.program in MOVES:
                continue
            elif run.seconds and enemy.id not in self.dropped and self._just_hit(enemy):
                # No program lands within a tenth of a second. A record that shows up in that
                # time is from an earlier launch: the adapter gives it for some seconds after
                # each one.
                run.unhurt(enemy)
            elif run.target and run.target.after.id == enemy.id:
                run.unclear = True
        for kill in destroyed:
            for run in self.runs:
                if (run.target and run.gone_at is not None and run.gone_at <= run.fires_for
                        and run.target.after.id == kill.enemy.id
                        and same_machine(run.target.after, kill.enemy)):
                    run.target_destroyed = True
            if run := self._run(kill.program):
                run.destroyed(kill.enemy)
        self.dropped = {key for key, row in rows.items() if row.hp < self._before(row)}
        self.rows = rows
        if self.thrown:
            self.thrown.wire = snapshot.pod_feedback.program_wire
        for run in list(self.runs):
            run.seconds = 0.0 if run.seconds is None else run.seconds + passed
            run.follow(rows)
            run.recover(snapshot.player_hp, snapshot.recovery_items)
            if run.over():
                self.runs.remove(run)
                done.append(self._outcome(run))
        self.player_hp, self.items = snapshot.player_hp, snapshot.recovery_items
        return [outcome for outcome in done if outcome]

    def _before(self, enemy: Enemy) -> int:
        """Its HP in the snapshot before, or now if it was not in that one."""
        before = self.rows.get(enemy.id)
        return before.hp if before and same_machine(before, enemy) else enemy.hp

    def _just_hit(self, enemy: Enemy) -> bool:
        """Whether its hit record is new. The game keeps one until something else hits."""
        before = self.rows.get(enemy.id)
        return before is not None and before.program_hit != enemy.program_hit

    def _run(self, program: str) -> _Run | None:
        """The last launch of the program that a hit record names."""
        return next((run for run in reversed(self.runs) if run.program == program), None)

    @staticmethod
    def _outcome(run: _Run) -> ProgramOutcome | None:
        # The ones that took HP come first, because only a few are listed.
        hits = tuple(sorted((*run.ended, *run.hits.values()), key=lambda hit: not hit.damage))
        target, fate = None, ""
        if run.target is not None and not hits and not run.kills:
            if run.target_destroyed:
                target, fate = run.target, "destroyed"
            elif run.missed():
                target, fate = run.target, "missed"
            # One that went away without losing HP says nothing about the Laser, and
            # neither does one that lost some later.
            elif run.target.damage > 0 or run.gone_at is None and not run.late_losses:
                target = run.target
        elif run.wire == "missed" and not hits and not run.kills:
            fate = "missed"
        healed = run.healed if run.program == REPAIR and not run.item_used else 0
        if not (hits or run.kills or target or fate or healed or run.level is not None):
            return None
        return ProgramOutcome(
            run.program, run.pod, run.level, tuple(run.kills), hits, target, fate, healed
        )


def seconds_left(event: ProgramOutcome, snapshot: Snapshot) -> float | None:
    """Until that Pod is ready again. A program of the kit is not the one that its row names."""
    return next((row.cooldown_left for row in snapshot.pods or () if row.pod == event.pod), None)


def outcome_line(
    event: ProgramOutcome,
    snapshot: Snapshot,
    *,
    name: Callable[[Enemy], str],
    grouped: Callable[[Sequence[Enemy]], str],
    health: str,
    left: float | None,
) -> Phrase:
    """The line for an outcome. `left` are the seconds until she can fire that program again:
    None leaves them out."""
    if event.level is None:
        program = phrase("context.program_outcome.plain", program=event.program)
    else:
        program = phrase(
            "context.program_outcome.charged", program=event.program, level=event.level
        )
    if left is None:
        ready = ""
    elif left:
        ready = phrase("context.program_outcome.ready", seconds=ceil(left))
    else:
        ready = phrase("context.program_outcome.ready_now")
    present = {enemy.id: enemy for enemy in snapshot.enemies}

    def who(enemy: Enemy) -> str:
        """Its name, without the ID when another machine has that handle now."""
        row = present.get(enemy.id)
        return name(enemy) if row is None or same_machine(enemy, row) else grouped([enemy])

    listed = [
        phrase("context.program_outcome.one_hit_unhurt", target=who(hit.after))
        if not hit.damage
        else phrase(
            "context.program_outcome.one_hit",
            target=who(hit.after), before=hit.before, after=hit.after.hp,
        )
        if hit.damage == hit.before - hit.after.hp
        else phrase(
            "context.program_outcome.one_hit_among_others",
            target=who(hit.after), damage=hit.damage,
        )
        for hit in event.hits[:HIT_LIMIT]
    ]
    if len(event.hits) > HIT_LIMIT:
        listed.append(phrase("context.group.more", count=len(event.hits) - HIT_LIMIT))
    hits = phrase("context.group.separator").join(listed)
    if event.kills and hits:
        return phrase(
            "context.program_outcome.destroyed_and_hit",
            program=program, destroyed=beaten(*event.kills),
            hostiles=grouped(event.kills), hits=hits, ready=ready,
        )
    if event.kills:
        return phrase(
            "context.program_outcome.destroyed",
            program=program, destroyed=beaten(*event.kills),
            hostiles=grouped(event.kills), ready=ready,
        )
    if hits:
        return phrase("context.program_outcome.hit", program=program, hits=hits, ready=ready)
    if event.target is not None:
        before, after = event.target.before, event.target.after
        if event.fate == "destroyed":
            return phrase("context.program_outcome.target_destroyed", program=program,
                          target=who(after), destroyed=beaten(after), ready=ready)
        if event.fate == "missed":
            return phrase("context.program_outcome.missed", program=program,
                          target=who(after), ready=ready)
        if event.target.damage > 0:
            return phrase(
                "context.program_outcome.lost",
                program=program, target=who(after), damage=event.target.damage,
                before=before, after=after.hp, ready=ready,
            )
        return phrase(
            "context.program_outcome.no_damage",
            program=program, target=who(after), ready=ready,
        )
    if event.fate == "missed":
        return phrase("context.program_outcome.no_pull", program=program,
                      player=snapshot.player or phrase("names.player_first"), ready=ready)
    if event.healed:
        return phrase(
            "context.program_outcome.healed",
            program=program, healed=event.healed, health=health,
            player=snapshot.player or phrase("names.player_first"), ready=ready,
        )
    return phrase("context.program_outcome.fired", program=program, ready=ready)
