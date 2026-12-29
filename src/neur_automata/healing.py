from dataclasses import dataclass
from math import inf

from .models import RecoveryItems, Snapshot
from .neuro_text import Phrase, phrase, phrases
from .waiting import HELD_MODES, Waiting, waiting
from .world import PLAY_MODES, HumanHealed, body_of

# The adapter answers within a frame; after this long the request is taken back.
UNANSWERED_SECONDS = 2.0
# Once this many snapshots have followed the last control with the request, the adapter
# can no longer act on it: it refuses a control that is more than 10 snapshots old, and
# an order lasts for at most a second, which is 10 more.
SETTLED_SNAPSHOTS = 22
# After this many seconds of play in which the game took no item, it is taken to keep them
# locked: from Simone's first hacking attack to the end of the fight, for example. After a
# self-destruct or a load it takes one again sooner.
LOCKED_SECONDS = 15.0
# The most that one snapshot adds to that. After a gap in the snapshots nobody knows what the
# game allowed meanwhile.
STEP_SECONDS = 1.0
# From the smallest to the largest.
SIZES = tuple(RecoveryItems.model_fields)


def listed(stock: RecoveryItems) -> str:
    """The items by size, such as "3 small, 1 medium"; empty when there are none."""
    return phrase("status.healing.separator").join(
        phrase("status.healing.item", count=count, size=size)
        for size in SIZES if (count := getattr(stock, size))
    )


@dataclass
class _Request:
    nonce: int
    size: str
    asked: Snapshot  # the one she asked for it on
    since: float
    # The snapshot its last control answered to; None while the adapter was given none.
    sent: int | None = None
    # Why it is no longer sent; its outcome may still be open.
    withdrawn: str = ""


class Healing:
    """Neuro's use of the human's recovery items, one request at a time.

    A request is a number that the adapter acts on once. It ends with the adapter's
    answer, or when the adapter can no longer act on it, so a new request never
    overlaps an old one. Each one ends in one line for Neuro, and until that line has
    gone out she cannot know what became of it, so the next one is refused.
    """

    def __init__(self) -> None:
        self.nonce = 0
        # The sizes in stock when the game was last in play.
        self.stock: tuple[str, ...] = ()
        self.counts = RecoveryItems(small=0, medium=0, large=0, full=0)
        # The last snapshot of play or a pause and its stock, to see what the human uses.
        self.last: tuple[Snapshot, RecoveryItems] | None = None
        self.now = -inf
        # The seconds of play since the game last took an item, and in which session. A new
        # session or a closed game starts the count again.
        self.locked_for = 0.0
        self.in_play = False
        # A death or a load has come since, after which the game may take items again.
        self.interrupted = False
        self.session = ""
        self.request: _Request | None = None
        # What she asked for while play was held.
        self.due: Waiting | None = None
        # The line for a request that has ended, until it goes out, and whether it says that
        # an item was used.
        self.told: Phrase | None = None
        self.used = False

    @property
    def open(self) -> bool:
        """Whether she has not heard yet what became of her last request."""
        return self.request is not None or self.told is not None

    @property
    def locked(self) -> bool:
        """Whether the game keeps recovery items locked."""
        return self.locked_for >= LOCKED_SECONDS

    @staticmethod
    def sizes(snapshot: Snapshot) -> tuple[str, ...]:
        stock = snapshot.recovery_by_size
        return tuple(size for size in SIZES if stock is not None and getattr(stock, size))

    def refusal(self, snapshot: Snapshot, stock: tuple[str, ...] | None = None) -> str | None:
        """Why pod_heal would be refused in play right now, or None when it would work.
        `stock` is there for a snapshot that does not say what is in stock."""
        if self.locked or not snapshot.capabilities.heal:
            return phrase("results.pod_heal.unavailable")
        if not (self.sizes(snapshot) if stock is None else stock):
            return phrase("results.pod_heal.none")
        if self.open:
            return phrase("results.pod_heal.pending")
        if self._full(snapshot):
            return phrase("results.pod_heal.full", player=self._player(snapshot))
        return None

    @staticmethod
    def _full(snapshot: Snapshot) -> bool:
        return bool(snapshot.player_max_hp) and snapshot.player_hp == snapshot.player_max_hp

    def use(self, args: dict, snapshot: Snapshot, held: str | None = None) -> tuple[bool, str]:
        """Request one item: whether it was accepted, and the line that says so. `held` says
        why play is held, and the item then waits for its end. The snapshot is then as it
        would be in play."""
        sizes = self.stock if held else self.sizes(snapshot)
        size = args.get("item") or None
        if isinstance(size, str):
            size = size.strip().lower().removesuffix(" recovery")
        elif size is None and sizes:
            size = sizes[0]
        if sizes and (set(args) - {"item"} or size not in sizes):
            listed = phrase("results.pod_heal.separator").join(sizes)
            return False, phrase("results.pod_heal.invalid", sizes=listed)
        if refusal := self.refusal(snapshot, sizes):
            return False, refusal
        if self.due is not None:  # it would take the place of the one that waits
            return False, phrase("results.pod_heal.pending")
        if held:
            self.due = waiting(size, 0.0)
            return True, phrase("results.pod_heal.waits_for_play", item=self._item(size),
                                reason=held)
        self._request(size, snapshot)
        return True, phrase("results.pod_heal.queued", item=self._item(size),
                            player=self._player(snapshot))

    def _request(self, size: str, snapshot: Snapshot) -> None:
        self.nonce += 1
        self.due = None
        self.request = _Request(self.nonce, size, snapshot, self.now)

    def use_due(self, snapshot: Snapshot, seconds: float) -> None:
        """Request the item that waits, once it can be used. `seconds` of play have passed
        since the snapshot before."""
        if self.due is None or snapshot.mode in HELD_MODES:
            return
        self.due.patience -= seconds
        size = self.due.what
        if self.due.patience < 0:
            self._drop_due(snapshot, "not_in_play")
        elif self._full(snapshot):
            self._drop_due(snapshot, "full_hp")
        elif self.refusal(snapshot) is None:
            if size in self.sizes(snapshot):
                self._request(size, snapshot)
            else:
                self._drop_due(snapshot, "out_of_stock")

    def _drop_due(self, snapshot: Snapshot, code: str) -> None:
        self._tell(self._not_used(snapshot, self.due.what, code))
        self.due = None

    def end_due(self, reason: str) -> None:
        """Drop the item that waits, for this reason in words."""
        if self.due is not None:
            self._tell(phrase("context.heal.failed", item=self._item(self.due.what),
                              reason=reason))
            self.due = None

    def withdraw(self, reason: str) -> None:
        """Stop sending the request. `reason` is a code of the adapter."""
        if self.request is not None and not self.request.withdrawn:
            self.request.withdrawn = reason

    def forget(self) -> None:
        """The game has closed, and what it had in stock or was asked for went with it."""
        self.stock, self.request, self.due, self.told = (), None, None, None
        self.locked_for = 0.0

    def fields(self) -> dict:
        """What a control carries of the request."""
        if self.request is None or self.request.withdrawn:
            return {}
        return dict(heal_nonce=self.request.nonce, heal_item=self.request.size)

    def sending(self, nonce: int, seq: int) -> None:
        """Note that a control with the request is about to go to the adapter."""
        if self.request is not None and nonce == self.request.nonce:
            self.request.sent = seq

    def observe(self, snapshot: Snapshot, now: float) -> list[HumanHealed]:
        if now - self.now > STEP_SECONDS:
            self.last = None  # nobody watched, so who used an item is not known
        used = self._used_by_human(snapshot)
        self._observe(snapshot, now)
        return used

    def _used_by_human(self, snapshot: Snapshot) -> list[HumanHealed]:
        """The recovery item that has left the stock since the last snapshot and healed the
        android, unless it was hers."""
        stock, answer, request = snapshot.recovery_by_size, snapshot.pod_feedback, self.request
        hers = request is not None and answer.heal_nonce == request.nonce
        if hers and answer.heal_status == "sent":
            return []  # the stock can be from before or after it
        last, self.last = self.last, None
        if stock is None or not snapshot.player_hp or snapshot.mode not in ("world", "paused"):
            return []
        if hers and answer.heal_status == "activated":
            # This snapshot can still have the stock from before the use.
            self.last = snapshot, stock.model_copy(update={request.size: answer.heal_left})
            return []
        self.last = snapshot, stock
        if last is None or body_of(last[0]) != body_of(snapshot):
            return []
        before, had = last
        # The Auto-Use Item chip works in play while the Pod is not hers, also for a moment after
        # a pause.
        controlled = before.pod_feedback.controlled and snapshot.pod_feedback.controlled
        if "world" in (before.mode, snapshot.mode) and not controlled:
            return []
        changed = {size: getattr(stock, size) - getattr(had, size) for size in SIZES}
        gone = [size for size, change in changed.items() if change]
        if (len(gone) != 1 or changed[gone[0]] != -1
                or not before.player_hp < snapshot.player_hp):
            return []
        return [HumanHealed(gone[0], before.player_hp, snapshot.player_hp,
                            snapshot.player_max_hp)]

    def _observe(self, snapshot: Snapshot, now: float) -> None:
        in_play = snapshot.mode == "world"
        if not (in_play or snapshot.mode in HELD_MODES):
            self.interrupted = True
        if (snapshot.capabilities.heal or snapshot.session != self.session
                or in_play and self.interrupted):
            self.locked_for, self.interrupted = 0.0, False
        elif in_play and self.in_play:
            self.locked_for += min(max(0.0, now - self.now), STEP_SECONDS)
        self.in_play, self.session = in_play, snapshot.session
        self.now = max(now, self.now)
        if snapshot.mode in PLAY_MODES and snapshot.recovery_by_size is not None:
            self.stock, self.counts = self.sizes(snapshot), snapshot.recovery_by_size
        request, answer = self.request, snapshot.pod_feedback
        if request is None:
            return
        if snapshot.session != request.asked.session:
            # Another connection of the adapter, which knows nothing of the request.
            self._end(snapshot, request, "ownership_lost", unknown=request.sent is not None)
        elif answer.heal_nonce == request.nonce and answer.heal_status == "activated":
            self.request = None
            after, most = answer.heal_hp_after, request.asked.player_max_hp
            # This snapshot can still have the stock from before the use.
            left = listed(self.counts.model_copy(update={request.size: answer.heal_left}))
            self._tell(phrase(
                "context.heal.used", item=self._item(request.size),
                player=self._player(request.asked), before=answer.heal_hp_before,
                health=phrase("status.health.known", hp=after, max_hp=most) if most
                else phrase("status.health.no_maximum", hp=after),
                left=phrase("context.heal.left", items=left) if left
                else phrase("context.heal.none_left"),
            ), used=True)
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
        self._tell(phrase("context.heal.unknown", item=self._item(request.size)) if unknown
                   else self._not_used(request.asked, request.size, code))

    def _tell(self, line: Phrase, *, used: bool = False) -> None:
        self.told, self.used = line, used

    def _not_used(self, snapshot: Snapshot, size: str, code: str) -> Phrase:
        reasons = phrases("context.heal.reason", player=self._player(snapshot))
        reason = reasons.get(code) or " ".join(code.split())[:80]
        return phrase("context.heal.failed", item=self._item(size), reason=reason)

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


def heal_action(sizes: tuple[str, ...], human: str, *, alone: bool = False) -> dict:
    """pod_heal with the sizes that are in stock. `alone`: in a fight, the human cannot use
    them."""
    return {
        "name": "pod_heal",
        "description": phrase(
            "actions.pod_heal", human=human,
            alone=phrase("actions.pod_heal_alone", human=human) if alone else ""),
        "schema": {
            "type": "object",
            "properties": {"item": {"type": "string", "enum": list(sizes)}},
            "required": [],
        },
    }
