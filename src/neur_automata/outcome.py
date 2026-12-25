"""What a program of Neuro's did, read from the snapshots after its launch.

The game keeps the last hit on each machine, and the adapter names the program there when
that hit was one of hers (`Enemy.program_hit`, `Kill.program`). An HP drop with that record
is a hit of the program. The numbers are the machine's HP in the snapshots before and after,
so a sword hit in the same tenth of a second is in them too.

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
# the HP its target lost counts. The recorded Lasers land 0.5 to 0.6 s after the launch
# and one 1.3 s. Each Pod that joins a charge fires a third of a second after the last.
LASER_SECONDS = 1.5
# For every other program, and for a Laser without a hit on record. It is no longer than
# the calm that ends a fight, so the outcome is there before the end line.
EFFECT_SECONDS = 3.0
# Hostiles that one line lists with their HP before it only counts the rest.
HIT_LIMIT = 3


@dataclass
class _Run:
    """A program that has been launched and is being watched."""

    program: str
    pod: str
    level: int | None
    target: Hit | None  # the Laser's, with its HP at the launch
    player_hp: int | None
    items: int | None
    seconds: float = 0.0
    hits: dict[str, Hit] = field(default_factory=dict)
    kills: list[Enemy] = field(default_factory=list)
    healed: int = 0

    def over(self) -> bool:
        landed = self.program == LASER and (self.hits or self.kills)
        return self.seconds >= (LASER_SECONDS if landed else EFFECT_SECONDS)

    def follow(self, target: Enemy) -> None:
        """The target's HP, until it has lost some and the Laser's time is over."""
        if self.seconds <= LASER_SECONDS or self.target.after.hp >= self.target.before:
            self.target = Hit(self.target.before, target)


class Outcomes:
    """Watches each program she launches, and reports once what it did."""

    def __init__(self):
        self.scope: tuple[str, str] | None = None
        self.seen = float("-inf")
        self.played = 0.0
        # The snapshot before: a program can act in the one that reports its launch.
        self.hp: dict[str, int] = {}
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
            Hit(self.hp.get(row.id, row.hp), row) if row else None,
            self.player_hp, self.items,
        ))

    def observe(
        self, snapshot: Snapshot, now: float, played: float, destroyed: Sequence[Destroyed]
    ) -> list[ProgramOutcome]:
        """Follow one new snapshot. `played` is the clock that stands still in a pause."""
        if (scope_of(snapshot) != self.scope or now - self.seen > OBSERVATION_GAP_SECONDS
                or not snapshot.player_hp):
            self.runs, self.hp, self.player_hp = [], {}, None
        passed, self.played = max(played - self.played, 0.0), played
        self.scope, self.seen = scope_of(snapshot), now
        rows = {enemy.id: enemy for enemy in snapshot.enemies if enemy.hp > 0}
        for enemy in rows.values():
            before = self.hp.get(enemy.id, enemy.hp)
            run = self._run(enemy.program_hit)
            if run and enemy.hp < before:
                first = run.hits.get(enemy.id)
                run.hits[enemy.id] = Hit(first.before if first else before, enemy)
        for kill in destroyed:
            if run := self._run(kill.program):
                run.kills.append(kill.enemy)
        self.hp = {enemy.id: enemy.hp for enemy in rows.values()}
        done = []
        for run in list(self.runs):
            run.seconds += passed
            if run.target is not None and (row := rows.get(run.target.after.id)):
                run.follow(row)
            if run.player_hp is not None and snapshot.player_hp:
                run.healed += max(snapshot.player_hp - run.player_hp, 0)
            run.player_hp = snapshot.player_hp
            if run.over():
                self.runs.remove(run)
                if outcome := self._outcome(run, snapshot, rows):
                    done.append(outcome)
        self.player_hp, self.items = snapshot.player_hp, snapshot.recovery_items
        return done

    def _run(self, program: str) -> _Run | None:
        """The last launch of the program that a hit record names."""
        return next((run for run in reversed(self.runs) if run.program == program), None)

    @staticmethod
    def _outcome(
        run: _Run, snapshot: Snapshot, rows: dict[str, Enemy]
    ) -> ProgramOutcome | None:
        dead = {enemy.id for enemy in run.kills}
        hits = tuple(hit for key, hit in run.hits.items() if key not in dead)
        target = None
        if run.target is not None and not hits and not dead:
            # One that vanished without losing HP says nothing about the Laser.
            if run.target.after.hp < run.target.before or run.target.after.id in rows:
                target = run.target
        healed = 0
        # An item used meanwhile heals too, and the two cannot be told apart.
        if run.program == REPAIR and (snapshot.recovery_items or 0) >= (run.items or 0):
            healed = run.healed
        if not (hits or dead or target or healed or run.level is not None):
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
    left = next((row.cooldown_left for row in snapshot.pods or ()
                 if row.pod == event.pod and row.program == event.program), None)
    ready = phrase("context.program_outcome.ready", seconds=ceil(left)) if left else ""
    listed = [
        phrase(
            "context.program_outcome.one_hit",
            target=name(hit.after), before=hit.before, after=hit.after.hp,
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
        if after.hp < before:
            return phrase(
                "context.program_outcome.lost",
                program=program, target=name(after), damage=before - after.hp,
                before=before, after=after.hp, ready=ready,
            )
        return phrase(
            "context.program_outcome.no_damage",
            program=program, target=name(after), ready=ready,
        )
    if event.healed:
        return phrase(
            "context.program_outcome.healed",
            program=program, healed=event.healed, health=health,
            player=snapshot.player or phrase("names.player_first"), ready=ready,
        )
    return phrase("context.program_outcome.fired", program=program, ready=ready)
