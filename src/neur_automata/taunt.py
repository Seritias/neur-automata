"""Neuro's taunt: what stands in its way, the request, and what it did."""

from collections.abc import Callable
from math import ceil

from .models import Enemy, Snapshot
from .neuro_text import Phrase, phrase
from .world import TauntEnded, hostile, lockable_first

# How far the game's taunt reaches from the android.
TAUNT_METERS = 17
# How long the game's taunt lasts.
TAUNT_SECONDS = 15.0
# On the damage that a taunted creature deals and takes. More with the Taunt Up chip.
TAUNT_FACTOR = 1.5
# The adapter gives up or is done well before this.
ANSWER_SECONDS = 10.0
# How long after the flashes a calm creature has to show that it turned hostile.
TURN_SECONDS = 1.0
# Creatures in reach that the result names before it only counts the rest.
LISTED = 3


def in_reach(enemy: Enemy) -> bool:
    return enemy.hp > 0 and enemy.distance <= TAUNT_METERS and not enemy.ally


def _reached(snapshot: Snapshot, provoke: bool) -> tuple[list[Enemy], list[Enemy]]:
    """The creatures in reach that Neuro may taunt, and those there that she may not:
    without `provoke`, everything that is not hostile.

    The game looks at distance and direction only, so a wall changes nothing. It never
    taunts a machine that fights for the android (6c4460), so allies are left out.
    """
    rows = sorted((e for e in snapshot.enemies if in_reach(e)), key=lambda e: e.distance)
    wanted = [e for e in rows if provoke or hostile(e)]
    return wanted, [e for e in rows if e not in wanted]


class Taunt:
    """One request at a time. While it runs the gun is silent."""

    def __init__(self, *, provoke: bool = True):
        self.provoke = provoke
        self.nonce = 0
        self.requested = False
        self.target: str | None = None  # the creature that the light points at
        self.since: float | None = None
        self.flashed_at: float | None = None  # the flashes are over, the line is not sent
        # The taunt each creature has left, to notice one that begins.
        self.left: dict[str, float] = {}
        self.taken: dict[str, Enemy] = {}
        # Creatures in reach that were not hostile, and those of them that now are.
        self.calm: set[str] = set()
        self.turned: dict[str, Enemy] = {}
        # The creatures in reach at the start, and those of them that went out of it.
        self.reached: dict[str, Enemy] = {}
        self.away: set[str] = set()
        self.present: set[str] = set()  # alive in the last snapshot
        self.ended: TauntEnded | None = None  # not told yet

    def refusal(self, snapshot: Snapshot, name: Callable[[Enemy], str]) -> Phrase | None:
        if self.requested or self.flashed_at is not None:
            return phrase("results.pod_taunt.pending")
        if not snapshot.capabilities.light:
            return phrase("results.pod_light.unavailable")
        wanted, spared = _reached(snapshot, self.provoke)
        if not wanted:
            return phrase(
                "results.pod_taunt.nothing" if self.provoke else "results.pod_taunt.nobody",
                metres=TAUNT_METERS,
            )
        if spared:
            return phrase(
                "results.pod_taunt.not_hostile", target=name(spared[0]), metres=TAUNT_METERS
            )
        if all(e.taunt_left for e in wanted):
            seconds = ceil(min(e.taunt_left for e in wanted))
            return phrase("results.pod_taunt.already", metres=TAUNT_METERS, seconds=seconds)
        return None

    def request(
        self, snapshot: Snapshot, name: Callable[[Enemy], str], aim: str | None = None
    ) -> Phrase:
        """`aim` is the creature that her gun and the Laser go at."""
        self.nonce += 1
        self.requested = True
        self.since = None
        self.left = {e.id: e.taunt_left or 0.0 for e in snapshot.enemies}
        self.taken, self.turned, self.calm = {}, {}, set()
        self.ended = None  # an outcome not told by now would read like this one's
        reached = _reached(snapshot, self.provoke)[0]
        self.reached, self.away = {e.id: e for e in reached}, set()
        # Flashes do nothing to a creature whose taunt still runs.
        fresh = [e for e in reached if not e.taunt_left]
        hostiles = lockable_first([e for e in fresh if hostile(e)])
        hostiles.sort(key=lambda e: e.paused)
        self.target = next((e.id for e in fresh if e.id == aim),
                           next((e.id for e in hostiles), None))
        self._watch(snapshot)
        listed = [
            phrase("results.pod_taunt.in_reach", target=name(e), distance=round(e.distance))
            if hostile(e) else
            phrase("results.pod_taunt.in_reach_calm", target=name(e), distance=round(e.distance))
            for e in reached[:LISTED]
        ]
        if len(reached) > LISTED:
            listed.append(phrase("context.group.more", count=len(reached) - LISTED))
        return phrase("results.pod_taunt.queued",
                      creatures=phrase("context.group.separator").join(listed))

    def end(self, reason: str = "") -> None:
        """Stop asking for the taunt. A reason says that it did not run its course."""
        if self.requested or self.flashed_at is not None:
            reason = reason if self.requested else ""
            # A machine can also notice the android by itself, so it counts with a taunt
            # on record only. An animal has no such record.
            turned = tuple(
                e for e in self.turned.values()
                if e.id in self.taken or (e.taunt_left is None and not reason)
            )
            left = tuple(e for e in self.reached.values() if e.id in self.away)
            # The game says nothing about the taunt of an animal, and one that was taunted
            # before cannot show a new taunt for sure. The light did point at `target`, but
            # some creatures cannot be taunted at times.
            unlit = tuple(
                e for e in self.reached.values()
                if e.id not in self.away and e.id in self.present and e.taunt_left == 0
                and e.id != self.target
            )
            self.ended = TauntEnded(tuple(self.taken.values()), turned, reason, left, unlit)
            self.requested, self.flashed_at = False, None

    def _watch(self, snapshot: Snapshot) -> None:
        self.present = {e.id for e in snapshot.enemies if e.hp > 0}
        self.away |= {
            e.id for e in snapshot.enemies if e.id in self.reached and e.distance > TAUNT_METERS
        }
        for enemy in snapshot.enemies:
            left = enemy.taunt_left
            if left is not None:
                # A taunt only runs down, so one that goes up has just begun, and so has
                # one that is still whole on a creature that comes into the snapshot.
                if left > self.left.get(enemy.id, TAUNT_SECONDS - 1):
                    self.taken[enemy.id] = enemy
                self.left[enemy.id] = left
            if hostile(enemy):
                if enemy.id in self.calm:
                    self.calm.remove(enemy.id)
                    self.turned[enemy.id] = enemy
            elif in_reach(enemy):
                self.calm.add(enemy.id)

    def observe(self, snapshot: Snapshot, now: float, active: bool) -> list[TauntEnded]:
        if self.requested or self.flashed_at is not None:
            self._watch(snapshot)
        if self.requested:
            self.since = now if self.since is None else self.since
            feedback = snapshot.pod_feedback
            answered = feedback.taunt_nonce == self.nonce
            if answered and feedback.taunt_status == "activated":
                self.requested, self.flashed_at = False, now
            elif answered and feedback.taunt_status == "rejected":
                self.end(feedback.taunt_reason)
            elif not active:
                self.end("ownership_lost")
            elif _reached(snapshot, self.provoke)[1]:
                # It takes the fifth counted flash, so stopping now can still spare it.
                self.end("not_hostile")
            elif now - self.since >= ANSWER_SECONDS:
                self.end("no_activation")
        if self.flashed_at is not None and (
            not self.calm or not active or now - self.flashed_at >= TURN_SECONDS
        ):
            self.end()
        ended, self.ended = self.ended, None
        return [ended] if ended else []
