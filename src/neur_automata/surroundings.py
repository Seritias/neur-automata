"""When Neuro hears which peaceful creatures are near."""

from collections.abc import Iterable

from .models import Enemy, Snapshot
from .world import display_name, hostile, shootable

# A line is due once one of them is this close and in sight.
NOTICE_METERS = 40
# At most one line in this time, which names this many kinds.
LINE_SECONDS = 45.0
KINDS = 3
# After this long somewhere else, coming back is a new visit.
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
    """The places whose peaceful creatures she has been told about, and when the android was
    last in each."""

    def __init__(self) -> None:
        self.visited: dict[str, float] = {}
        self.last_line = float("-inf")

    def news(
        self, creatures: Iterable[Enemy], snapshot: Snapshot, now: float, place: str, *,
        fighting: bool,
    ) -> list[list[Enemy]]:
        """The kinds near the android, the largest first, each with all of its creatures.
        Nothing when no line is due.

        `creatures` are the ones she can make her target.
        """
        self.visited = {
            name: now if name == place else seen
            for name, seen in self.visited.items() if now - seen < AWAY_SECONDS
        }
        if (fighting or snapshot.mode != "world" or place in self.visited
                or now - self.last_line < LINE_SECONDS):
            return []
        kinds: dict[str, list[Enemy]] = {}
        for enemy in sorted(creatures, key=lambda e: e.distance):
            if peaceful(enemy):
                kinds.setdefault(display_name(enemy.name), []).append(enemy)
        if not any(shootable(e) and e.distance <= NOTICE_METERS
                   for group in kinds.values() for e in group):
            return []
        return sorted(kinds.values(), key=len, reverse=True)

    def told(self, place: str, now: float) -> None:
        self.visited[place] = self.last_line = now

    def forget(self) -> None:
        """A new connection can be a model that has heard nothing yet."""
        self.visited = {}
        self.last_line = float("-inf")
