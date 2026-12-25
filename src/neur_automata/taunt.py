"""Neuro's taunt: what stands in its way, the request, and which hostiles it took."""

from collections.abc import Callable
from math import ceil

from .models import Enemy, Snapshot
from .neuro_text import Phrase, phrase
from .world import TauntEnded, hostile

# How far the game's taunt reaches from the android.
TAUNT_METERS = 17
# The adapter gives up or is done well before this.
ANSWER_SECONDS = 10.0


def _reached(snapshot: Snapshot) -> tuple[list[Enemy], list[Enemy]]:
    """The hostiles in reach, and the creatures there that a taunt must not touch.

    The game looks at distance and direction only, so a wall changes nothing.
    """
    rows = sorted(
        (e for e in snapshot.enemies if e.hp > 0 and e.distance <= TAUNT_METERS),
        key=lambda e: e.distance,
    )
    return [e for e in rows if hostile(e)], [e for e in rows if not hostile(e)]


class Taunt:
    """One request at a time. While it runs the gun is silent."""

    def __init__(self):
        self.nonce = 0
        self.requested = False
        self.since: float | None = None
        # The taunt each creature has left, to notice one that begins.
        self.left: dict[str, float] = {}
        self.taken: dict[str, Enemy] = {}
        self.ended: TauntEnded | None = None  # not told yet

    def refusal(self, snapshot: Snapshot, name: Callable[[Enemy], str]) -> Phrase | None:
        if self.requested:
            return phrase("results.pod_taunt.pending")
        if not snapshot.capabilities.light:
            return phrase("results.pod_light.unavailable")
        hostiles, others = _reached(snapshot)
        if not hostiles:
            return phrase("results.pod_taunt.nobody", metres=TAUNT_METERS)
        if others:
            return phrase(
                "results.pod_taunt.not_hostile", target=name(others[0]), metres=TAUNT_METERS
            )
        if all(e.taunt_left for e in hostiles):
            seconds = ceil(min(e.taunt_left for e in hostiles))
            return phrase("results.pod_taunt.already", metres=TAUNT_METERS, seconds=seconds)
        return None

    def request(self, snapshot: Snapshot) -> Phrase:
        self.nonce += 1
        self.requested = True
        self.since = None
        self.left = {e.id: e.taunt_left or 0.0 for e in snapshot.enemies}
        self.taken = {}
        return phrase("results.pod_taunt.queued")

    def end(self, reason: str = "") -> None:
        """Stop asking for the taunt. A reason says that it did not run its course."""
        if self.requested:
            self.requested = False
            self.ended = TauntEnded(tuple(self.taken.values()), reason)

    def _count(self, snapshot: Snapshot) -> None:
        for enemy in snapshot.enemies:
            left = enemy.taunt_left
            if left is None:
                continue
            # A taunt only runs down, so one that goes up has just begun.
            if left > self.left.get(enemy.id, 0.0):
                self.taken[enemy.id] = enemy
            self.left[enemy.id] = left

    def observe(self, snapshot: Snapshot, now: float, active: bool) -> list[TauntEnded]:
        if self.requested:
            self.since = now if self.since is None else self.since
            self._count(snapshot)
            feedback = snapshot.pod_feedback
            answered = feedback.taunt_nonce == self.nonce
            if answered and feedback.taunt_status == "activated":
                self.end()
            elif answered and feedback.taunt_status == "rejected":
                self.end(feedback.taunt_reason)
            elif not active:
                self.end("ownership_lost")
            elif _reached(snapshot)[1]:
                # It takes the fifth counted flash, so stopping now can still spare it.
                self.end("not_hostile")
            elif now - self.since >= ANSWER_SECONDS:
                self.end("no_activation")
        ended, self.ended = self.ended, None
        return [ended] if ended else []
