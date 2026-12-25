from dataclasses import dataclass
from math import ceil, inf

from .models import RecoveryItems, Snapshot
from .neuro_text import Phrase, phrase, phrases
from .world import PLAY_MODES

# Between two uses. A use that did not happen does not count.
COOLDOWN_SECONDS = 60.0
# The adapter answers within a frame; after this long the request is taken back.
UNANSWERED_SECONDS = 2.0
# Once this many snapshots have followed the last control with the request, the adapter
# can no longer act on it: it refuses a control that is more than 10 snapshots old, and
# an order lasts for at most a second, which is 10 more.
SETTLED_SNAPSHOTS = 22
# From the smallest to the largest.
SIZES = tuple(RecoveryItems.model_fields)


@dataclass
class _Request:
    nonce: int
    size: str
    session: str
    since: float
    # The snapshot its last control answered to; None while the adapter was given none.
    sent: int | None = None
    # Why it is no longer sent; its outcome may still be open.
    withdrawn: str = ""


class Healing:
    """Neuro's use of the human's recovery items, one request at a time.

    A request is a number that the adapter acts on once. It ends with the adapter's
    answer, or when the adapter can no longer act on it, so a new request never
    overlaps an old one. Each one ends in one line for Neuro.
    """

    def __init__(self) -> None:
        self.nonce = 0
        # The sizes in stock when the game was last in play.
        self.stock: tuple[str, ...] = ()
        self.now = -inf
        self.ready_at = -inf
        self.request: _Request | None = None
        self.told: Phrase | None = None  # the line for a request that has ended

    @property
    def cooldown_left(self) -> int:
        """Whole seconds until the next use, 0 when there is nothing to wait for."""
        return ceil(max(0.0, self.ready_at - self.now)) if self.ready_at > self.now else 0

    @staticmethod
    def sizes(snapshot: Snapshot) -> tuple[str, ...]:
        stock = snapshot.recovery_by_size
        return tuple(size for size in SIZES if stock is not None and getattr(stock, size))

    def refusal(self, snapshot: Snapshot) -> str | None:
        """Why pod_heal would be refused in play right now, or None when it would work."""
        if not snapshot.capabilities.heal:
            return phrase("results.pod_heal.unavailable")
        if not self.sizes(snapshot):
            return phrase("results.pod_heal.none")
        if self.request is not None:
            return phrase("results.pod_heal.pending")
        if self.cooldown_left:
            return phrase("results.pod_heal.cooling", seconds=self.cooldown_left)
        if snapshot.player_max_hp and snapshot.player_hp == snapshot.player_max_hp:
            return phrase("results.pod_heal.full", player=self._player(snapshot))
        return None

    def use(self, args: dict, snapshot: Snapshot) -> tuple[bool, str]:
        """Request one item: whether it was accepted, and the line that says so."""
        sizes = self.sizes(snapshot)
        size = args.get("item")
        if isinstance(size, str):
            size = size.strip().lower().removesuffix(" recovery")
        elif size is None and sizes:
            size = sizes[0]
        if sizes and (set(args) - {"item"} or size not in sizes):
            listed = phrase("results.pod_heal.separator").join(sizes)
            return False, phrase("results.pod_heal.invalid", sizes=listed)
        refusal = self.refusal(snapshot)
        if refusal:
            return False, refusal
        self.nonce += 1
        self.request = _Request(self.nonce, size, snapshot.session, self.now)
        return True, phrase("results.pod_heal.queued", item=self._item(size),
                            player=self._player(snapshot))

    def withdraw(self, reason: str) -> None:
        """Stop sending the request. `reason` is a code of the adapter."""
        if self.request is not None and not self.request.withdrawn:
            self.request.withdrawn = reason

    def forget(self) -> None:
        """The game has closed, and what it had in stock or was asked for went with it."""
        self.stock, self.request, self.told = (), None, None

    def fields(self) -> dict:
        """What a control carries of the request."""
        if self.request is None or self.request.withdrawn:
            return {}
        return dict(heal_nonce=self.request.nonce, heal_item=self.request.size)

    def sending(self, nonce: int, seq: int) -> None:
        """Note that a control with the request is about to go to the adapter."""
        if self.request is not None and nonce == self.request.nonce:
            self.request.sent = seq

    def observe(self, snapshot: Snapshot, now: float) -> None:
        self.now = max(now, self.now)
        if snapshot.mode in PLAY_MODES and snapshot.recovery_by_size is not None:
            self.stock = self.sizes(snapshot)
        request, answer = self.request, snapshot.pod_feedback
        if request is None:
            return
        if snapshot.session != request.session:
            # Another connection of the adapter, which knows nothing of the request.
            self._end(snapshot, request, "ownership_lost", unknown=request.sent is not None)
        elif answer.heal_nonce == request.nonce and answer.heal_status == "activated":
            self.ready_at = self.now + COOLDOWN_SECONDS
            self.request = None
            after, most = answer.heal_hp_after, snapshot.player_max_hp
            self.told = phrase(
                "context.heal.used", item=self._item(request.size),
                player=self._player(snapshot), before=answer.heal_hp_before,
                health=phrase("status.health.known", hp=after, max_hp=most) if most
                else phrase("status.health.no_maximum", hp=after),
                left=answer.heal_left,
                ready=phrase("context.heal.ready", seconds=round(COOLDOWN_SECONDS))
                if self.sizes(snapshot) else "",
            )
        elif answer.heal_nonce == request.nonce and answer.heal_status == "rejected":
            self._end(snapshot, request, answer.heal_reason)
        elif request.withdrawn:
            if request.sent is None:
                self._end(snapshot, request, request.withdrawn)
            elif snapshot.seq >= request.sent + SETTLED_SNAPSHOTS:
                # With its number in the feedback, the adapter began and never finished.
                self._end(snapshot, request, request.withdrawn,
                          unknown=answer.heal_nonce == request.nonce)
        elif self.now - request.since >= UNANSWERED_SECONDS:
            self.withdraw("no_answer")

    def _end(self, snapshot: Snapshot, request: _Request, code: str, *, unknown=False) -> None:
        """End a request that used nothing, or one that may have used an item."""
        self.request = None
        if unknown:
            self.ready_at = self.now + COOLDOWN_SECONDS
            self.told = phrase("context.heal.unknown", item=self._item(request.size))
            return
        reasons = phrases("context.heal.reason", player=self._player(snapshot))
        reason = reasons.get(code) or " ".join(code.split())[:80]
        self.told = phrase("context.heal.failed", item=self._item(request.size), reason=reason)

    @staticmethod
    def _item(size: str) -> str:
        return phrases("names.recovery_item")[size]

    @staticmethod
    def _player(snapshot: Snapshot) -> str:
        return snapshot.player or phrase("names.player")

    def observed(self) -> Phrase | None:
        """The line for a request that has ended, once."""
        line, self.told = self.told, None
        return line


def heal_action(sizes: tuple[str, ...], human: str) -> dict:
    """pod_heal with the sizes that are in stock."""
    return {
        "name": "pod_heal",
        "description": phrase(
            "actions.pod_heal", human=human, cooldown=round(COOLDOWN_SECONDS)
        ),
        "schema": {
            "type": "object",
            "properties": {"item": {"type": "string", "enum": list(sizes)}},
            "required": [],
            "additionalProperties": False,
        },
    }
