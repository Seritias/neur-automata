"""What a program of Neuro's did, read from the snapshots after its launch.

The game keeps the last hit on each machine, and the adapter names the program there when
that hit was one of hers (`Enemy.program_hit`, `Kill.program`). An HP drop with that record
is a hit of the program, and only those drops are added up. A drop is the difference between
two snapshots, so a sword hit in the same tenth of a second is in it too.

The game gives the handle of a dead machine to a new one. A machine is followed only while
its row is there in every snapshot with the same name and maximum HP.

The record is missing in old recordings and for animals, and another hit can replace it
before a snapshot is taken. For the Laser, whose target is known, the line then says what the
target lost in that time and does not claim that the Laser did it.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import ceil

from .models import Enemy, Snapshot
from .neuro_text import Phrase, phrase
from .world import LASER, OBSERVATION_GAP_SECONDS, Destroyed, Hit, ProgramOutcome, scope_of

REPAIR = "Repair"
# Seconds of play from the launch until a Laser with a hit on record is over, and in which
# HP that its target lost without such a record counts. The recorded Lasers land 0.5 to
# 0.6 s after the launch and one 1.3 s. Each Pod that joins a charge fires a third of a
# second after the last.
LASER_SECONDS = 1.5
# For every other program, and for a Laser without a hit on record. It is no longer than
# the calm that ends a fight, so the outcome is there before the end line.
EFFECT_SECONDS = 3.0
# Hostiles that one line lists with their HP before it only counts the rest.
HIT_LIMIT = 3


def same_machine(before: Enemy | None, now: Enemy | None) -> bool:
    """Whether two rows with one handle are the same machine."""
    return bool(before and now and before.name == now.name and before.max_hp == now.max_hp)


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
    target_there: bool = True
    target_hurt_late: bool = False  # after the Laser's time
    hits: dict[str, Hit] = field(default_factory=dict)
    ended: list[Hit] = field(default_factory=list)  # on machines that are gone
    kills: list[Enemy] = field(default_factory=list)
    healed: int = 0
    item_used: bool = False
    # Machines that a hit of it cost no HP.
    unhurt: set[str] = field(default_factory=set)

    def over(self) -> bool:
        landed = self.program == LASER and (self.hits or self.ended or self.kills)
        return self.seconds >= (LASER_SECONDS if landed else EFFECT_SECONDS)

    def lost_sight(self, gone: set[str]) -> None:
        """These handles no longer belong to the machines they did."""
        self.ended += [self.hits.pop(key) for key in list(self.hits) if key in gone]
        if self.target and self.target.after.id in gone:
            self.target_there = False

    def hit(self, before: int, row: Enemy) -> None:
        first = self.hits.get(row.id)
        self.hits[row.id] = Hit(
            first.before if first else before, row,
            (first.damage if first else 0) + before - row.hp,
        )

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
        if not self.target or not self.target_there:
            return
        row = rows.get(self.target.after.id)
        if row is None:  # dead in the snapshot of the launch
            self.target_there = False
            return
        if self.seconds <= LASER_SECONDS:
            self.target = Hit(self.target.before, row, self.target.before - row.hp)
        elif row.hp < self.target.after.hp:
            self.target_hurt_late = True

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
        self.scope: tuple[str, str] | None = None
        self.seen = float("-inf")
        self.played = 0.0
        # The snapshot before: a program can act in the one that reports its launch.
        self.rows: dict[str, Enemy] = {}
        self.dropped: set[str] = set()  # who lost HP in the snapshot before
        self.player_hp: int | None = None
        self.items: int | None = None
        self.runs: list[_Run] = []

    def launched(
        self, snapshot: Snapshot, program: str, pod: str, target: str | None, level: int | None
    ) -> None:
        """`level` is the charge it reached, or None when she asked for none."""
        row = next((e for e in snapshot.enemies if e.id == target), None)
        self.runs.append(_Run(
            program, pod, level,
            Hit(before := self._before(row), row, before - row.hp) if row else None,
            self.player_hp, self.items,
        ))

    def observe(
        self, snapshot: Snapshot, now: float, played: float, destroyed: Sequence[Destroyed]
    ) -> list[ProgramOutcome]:
        """Follow one new snapshot. `played` is the clock that stands still in a pause."""
        if (scope_of(snapshot) != self.scope or now - self.seen > OBSERVATION_GAP_SECONDS
                or not snapshot.player_hp):
            self.runs, self.rows, self.player_hp = [], {}, None
        passed, self.played = max(played - self.played, 0.0), played
        self.scope, self.seen = scope_of(snapshot), now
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
            elif enemy.id not in self.dropped and self._just_hit(enemy):
                run.unhurt.add(enemy.id)
        for kill in destroyed:
            if run := self._run(kill.program):
                run.destroyed(kill.enemy)
        self.dropped = {key for key, row in rows.items() if row.hp < self._before(row)}
        self.rows = rows
        done = []
        for run in list(self.runs):
            run.seconds = 0.0 if run.seconds is None else run.seconds + passed
            run.follow(rows)
            run.recover(snapshot.player_hp, snapshot.recovery_items)
            if run.over():
                self.runs.remove(run)
                if outcome := self._outcome(run):
                    done.append(outcome)
        self.player_hp, self.items = snapshot.player_hp, snapshot.recovery_items
        return done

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
        hits = (*run.ended, *run.hits.values())
        target = None
        if run.target is not None and not hits and not run.kills:
            # One that vanished without losing HP says nothing about the Laser, and
            # neither does one that lost some later.
            if run.target.after.id in run.unhurt:
                # The game counted the hit, and what the target lost was someone else's.
                target = Hit(run.target.after.hp, run.target.after, 0)
            elif run.target.damage > 0 or run.target_there and not run.target_hurt_late:
                target = run.target
        healed = run.healed if run.program == REPAIR and not run.item_used else 0
        if not (hits or run.kills or target or healed or run.level is not None):
            return None
        return ProgramOutcome(
            run.program, run.pod, run.level, tuple(run.kills), hits, target, healed
        )


def outcome_line(
    event: ProgramOutcome,
    snapshot: Snapshot,
    *,
    name: Callable[[Enemy], str],
    grouped: Callable[[Sequence[Enemy]], str],
    health: str,
) -> Phrase:
    """The line for an outcome, with the time until that Pod is ready again."""
    if event.level is None:
        program = phrase("context.program_outcome.plain", program=event.program)
    else:
        program = phrase(
            "context.program_outcome.charged", program=event.program, level=event.level
        )
    # A program of the kit is not the one that the Pod's row names.
    left = next((row.cooldown_left for row in snapshot.pods or () if row.pod == event.pod), None)
    ready = phrase("context.program_outcome.ready", seconds=ceil(left)) if left else ""
    present = {enemy.id: enemy for enemy in snapshot.enemies}

    def who(enemy: Enemy) -> str:
        """Its name, without the ID when another machine has that handle now."""
        row = present.get(enemy.id)
        return name(enemy) if row is None or same_machine(enemy, row) else grouped([enemy])

    listed = [
        phrase(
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
            program=program, hostiles=grouped(event.kills), hits=hits, ready=ready,
        )
    if event.kills:
        return phrase(
            "context.program_outcome.destroyed",
            program=program, hostiles=grouped(event.kills), ready=ready,
        )
    if hits:
        return phrase("context.program_outcome.hit", program=program, hits=hits, ready=ready)
    if event.target is not None:
        before, after = event.target.before, event.target.after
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
    if event.healed:
        return phrase(
            "context.program_outcome.healed",
            program=program, healed=event.healed, health=health,
            player=snapshot.player or phrase("names.player_first"), ready=ready,
        )
    return phrase("context.program_outcome.fired", program=program, ready=ready)
