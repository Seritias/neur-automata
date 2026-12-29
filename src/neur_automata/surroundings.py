"""When Neuro hears which peaceful creatures are near."""

from collections.abc import Iterable
from dataclasses import dataclass

from .models import Enemy, Snapshot
from .world import display_name, hostile, shootable

# A line is due once one of them is this close and in sight.
NOTICE_METERS = 40
# At most one line in this time, which names this many kinds.
LINE_SECONDS = 45.0
KINDS = 3
# Those that exist once in the game and are no ordinary kind of machine, as far as they can be
# peaceful. Each is worth a line, also when the others in the area have been told.
CHARACTERS = frozenset({
    "Amusement Park Rabbit", "Animal Machine", "Animal-loving Machine", "Blood-drenched Machine",
    "Child Machine", "Dying Goliath Biped", "Emil", "Engels", "Father Machine", "Father Servo",
    "Gravekeeper", "High-speed Machine", "Immanuel", "Jean-Paul", "Juliet", "Machine in Love",
    "Machine with Makeup", "Machine with a Dream", "Masamune", "Mother Machine", "Plato",
    "Repaired Android", "Romeo", "Scientist Machine", "Weird Machine",
})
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


@dataclass(frozen=True)
class News:
    """What a line names: all creatures of these kinds."""

    place: str
    kinds: dict[str, list[Enemy]]
    others: bool  # there are more kinds


class Surroundings:
    """The places whose peaceful creatures she has been told about, when the android was last in
    each, and which characters she has been told of there."""

    def __init__(self) -> None:
        self.visited: dict[str, float] = {}
        self.characters: dict[str, set[str]] = {}
        self.last_line = float("-inf")

    def news(
        self, creatures: Iterable[Enemy], snapshot: Snapshot, now: float, place: str, *,
        fighting: bool,
    ) -> News | None:
        """What is due now: on a visit first a line about all that are near, the characters
        and then the largest kinds, and later one for each further character.

        `creatures` are the ones she can make her target.
        """
        self.visited = {
            name: now if name == place else seen
            for name, seen in self.visited.items() if now - seen < AWAY_SECONDS
        }
        self.characters = {
            name: told for name, told in self.characters.items() if name in self.visited
        }
        if fighting or snapshot.mode != "world" or now - self.last_line < LINE_SECONDS:
            return None
        kinds: dict[str, list[Enemy]] = {}
        for enemy in sorted(creatures, key=lambda e: e.distance):
            if peaceful(enemy):
                kinds.setdefault(display_name(enemy.name), []).append(enemy)
        close = {
            kind for kind, group in kinds.items()
            if any(shootable(e) and e.distance <= NOTICE_METERS for e in group)
        }
        if place in self.visited:
            fresh = {kind: kinds[kind] for kind in kinds
                     if kind in close & CHARACTERS - self.characters[place]}
            return News(place, fresh, others=False) if fresh else None
        if not close:
            return None
        characters = [kind for kind in kinds if kind in CHARACTERS]
        rest = sorted(kinds.keys() - CHARACTERS, key=lambda kind: (-len(kinds[kind]),
                                                              kinds[kind][0].distance))
        return News(place, {kind: kinds[kind] for kind in characters + rest[:KINDS]},
                    others=len(rest) > KINDS)

    def told(self, news: News, now: float) -> None:
        self.visited[news.place] = self.last_line = now
        self.characters.setdefault(news.place, set()).update(news.kinds.keys() & CHARACTERS)

    def forget(self) -> None:
        """A new connection can be a model that has heard nothing yet."""
        self.visited, self.characters = {}, {}
        self.last_line = float("-inf")
