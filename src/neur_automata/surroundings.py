"""When Neuro hears which peaceful creatures are near."""

from collections.abc import Iterable

from .models import Enemy, Snapshot
from .world import display_name, hostile, shootable

# A kind is news once one of its creatures is this close and in sight.
NOTICE_METERS = 40
# At most one line in this time, about this many kinds.
LINE_SECONDS = 45.0
KINDS = 4
# After this long without one near, the same kind counts as a new group.
AWAY_SECONDS = 300.0


def peaceful(enemy: Enemy) -> bool:
    """A machine the game marks as peaceful, or an animal that is not fighting.

    An idle machine without that mark is left out: it attacks once it notices the android.
    """
    if enemy.ally or hostile(enemy):
        return False
    return enemy.hostile is False or enemy.kind == "wildlife"


def unaware(enemy: Enemy) -> bool:
    """A machine that would fight the android and has not noticed it."""
    return enemy.kind == "machine" and not (enemy.ally or hostile(enemy) or peaceful(enemy))


class Surroundings:
    """The kinds of peaceful creature she has been told about, and when each was last near."""

    def __init__(self) -> None:
        self.near: dict[str, float] = {}
        self.last_line = float("-inf")

    def news(
        self, creatures: Iterable[Enemy], snapshot: Snapshot, now: float, *, fighting: bool
    ) -> dict[str, list[Enemy]]:
        """The kinds worth a line now, nearest first, each with all of its creatures.

        `creatures` are the ones she can make her target.
        """
        kinds: dict[str, list[Enemy]] = {}
        for enemy in sorted(creatures, key=lambda e: e.distance):
            if peaceful(enemy):
                kinds.setdefault(display_name(enemy.name), []).append(enemy)
        self.near = {
            kind: now if kind in kinds else seen
            for kind, seen in self.near.items() if now - seen < AWAY_SECONDS
        }
        if fighting or snapshot.mode != "world" or now - self.last_line < LINE_SECONDS:
            return {}
        fresh = [
            kind for kind, group in kinds.items()
            if kind not in self.near
            and any(shootable(e) and e.distance <= NOTICE_METERS for e in group)
        ]
        return {kind: kinds[kind] for kind in fresh[:KINDS]}

    def told(self, kinds: Iterable[str], now: float) -> None:
        self.near.update(dict.fromkeys(kinds, now))
        self.last_line = now

    def forget(self) -> None:
        """A new connection can be a model that has heard nothing yet."""
        self.near = {}
        self.last_line = float("-inf")
