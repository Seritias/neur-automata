"""Neuro's self-destruct and, as A2, berserk mode: one request at a time, and what the human
starts. The game has one input for both, and Neuro has an action for each."""

from math import ceil

from .healing import SETTLED_SNAPSHOTS
from .models import Control, Snapshot
from .neuro_text import Phrase, phrase, phrases
from .world import SELF_DESTRUCT_ACTIONS, ProgramFailed, SelfDestructStarted

# A request that makes no progress in this much play is given up. The adapter gives one
# 2 s to start and 10 s to count down.
ANSWER_SECONDS = 15.0
# The human's countdown runs this long before she hears of it: the two sticks are also
# pressed by accident, and the whole countdown takes 2 s.
SETTLE_SECONDS = 0.5
# After an explosion the android lies on the ground for 10 s and then limps for 12.3 s,
# whatever the human does. The game starts no other self-destruct until both are over.
LIMP_SECONDS = 12.5


def berserk(snapshot: Snapshot) -> bool:
    """Whether holding both sticks starts berserk mode instead of an explosion."""
    return snapshot.player == "A2"


class SelfDestruct:
    """The state of `self_destruct` and `berserk`.

    A request is numbered, and the adapter carries out each number once. It is sent
    again with every control until the adapter answers. When the bridge stops sending
    it, the adapter lets go of the sticks and the game cancels a countdown, so only
    the adapter's answer says whether it went off.
    """

    def __init__(self):
        self.nonce = 0
        self.pending = False  # not known yet whether it went off
        self.sending = False  # a part of every control
        self.sent: int | None = None  # the last snapshot the adapter was given it after
        self.answered = True
        self.status = ""  # the adapter's last word on it
        self.progress_at = 0.0
        self.went_off_at: float | None = None
        self.down_at = float("-inf")  # when the android was last seen on the ground after one
        self.failed: Phrase | None = None  # the line for one that is not told yet
        self.session = ""
        self.now = 0.0
        # Whom the action works on, and whether the game's setting allows it, as last known.
        self.player = ""
        self.berserk = False
        self.allowed = False
        self.asked_for = "", False  # the same two for her request
        # The self-destruct on screen: since when, whether it is hers, whether it was told.
        self.since: float | None = None
        self.hers = self.told = False

    # Following the game -----------------------------------------------------

    def observe(self, snapshot: Snapshot, now: float) -> list[ProgramFailed | SelfDestructStarted]:
        self.now = now
        if snapshot.player_action == "self_destruct_final":
            self.down_at = now
        if snapshot.mode == "world" and snapshot.player:
            self.player = snapshot.player
            self.berserk = berserk(snapshot)
            if self.berserk or snapshot.self_destruct_enabled is not None:
                self.allowed = self.berserk or bool(snapshot.self_destruct_enabled)
                if not self.allowed:
                    self.withdraw()
        events: list[ProgramFailed | SelfDestructStarted] = []
        self._answer(snapshot)
        if self._human_started(snapshot):
            events.append(SelfDestructStarted(berserk(snapshot)))
        if self.failed is not None:
            events.append(ProgramFailed(self.failed))
            self.failed = None
        return events

    def _answer(self, snapshot: Snapshot) -> None:
        feedback = snapshot.pod_feedback
        if snapshot.session != self.session:
            # Another connection of the adapter, which knows nothing of the request.
            self.session = snapshot.session
            self.answered = True
            self.since = None
            if self.pending and self.status == "committed":
                self._went_off()
            else:
                self._fail("ownership_lost")
        elif not self.answered and feedback.self_destruct_nonce == self.nonce:
            if feedback.self_destruct_status != self.status:
                self.status = feedback.self_destruct_status
                self.progress_at = self.now
            if self.status == "activated":
                self.answered = True
                self._went_off()
            elif self.status == "rejected":
                self.answered = True
                self._fail(feedback.self_destruct_reason)
        elif (not self.answered and not self.sending and self.sent is not None
              and snapshot.seq >= self.sent + SETTLED_SNAPSHOTS):
            self.answered = True  # the adapter never took it up and no longer can
            self._fail("ownership_lost")
        if snapshot.mode != "world" or self.status == "committed":
            self.progress_at = self.now
        elif self.now - self.progress_at > ANSWER_SECONDS:
            self._fail("no_activation")

    def _went_off(self) -> None:
        # Also for one that was given up before the answer came.
        self.pending = self.sending = False
        self.went_off_at = self.now

    def _fail(self, reason: str) -> None:
        if not self.pending:
            return
        self.pending = self.sending = False
        player, as_berserk = self.asked_for
        reasons = phrases("context.self_destruct.reason", player=player)
        self.failed = phrase(
            "context.self_destruct.failed_berserk"
            if as_berserk
            else "context.self_destruct.failed",
            reason=reasons.get(reason) or " ".join(reason.split())[:80],
        )

    def _human_started(self, snapshot: Snapshot) -> bool:
        """Whether this snapshot shows a self-destruct of the human's that is news."""
        action = snapshot.player_action
        if action is None:
            return False
        if action not in SELF_DESTRUCT_ACTIONS:
            self.since = None
            return False
        if self.since is None:
            self.since = self.now
            self.told = self.hers = False
        if self.went_off_at == self.now or (
            self.pending and self.status in ("countdown", "committed")
        ):
            self.hers = True
        if self.pending or self.hers or self.told:
            return False
        if action == "self_destruct" and self.now - self.since < SETTLE_SECONDS:
            return False
        self.told = True
        return True

    # Her request ------------------------------------------------------------

    @staticmethod
    def action(snapshot: Snapshot) -> str | None:
        """The action that this android has, or None when the adapter cannot do it."""
        if not snapshot.capabilities.self_destruct:
            return None
        return "berserk" if berserk(snapshot) else "self_destruct"

    def refusal(self, snapshot: Snapshot, suspended: str | None) -> str | None:
        """Why she cannot start one right now, or None when she can."""
        as_berserk = berserk(snapshot)
        if snapshot.mode == "flight":
            return phrase("results.self_destruct.in_flight")
        if suspended:
            return phrase("results.not_now", reason=suspended)
        if self.pending or snapshot.player_action in SELF_DESTRUCT_ACTIONS:
            return phrase("results.berserk.running" if as_berserk
                          else "results.self_destruct.running")
        left = LIMP_SECONDS - (self.now - self.down_at)
        if left > 0:
            return phrase(
                "results.self_destruct.limping",
                player=snapshot.player or phrase("names.player"), seconds=ceil(left),
            )
        if snapshot.berserk:
            return phrase("results.berserk.already", player=snapshot.player)
        if not as_berserk and snapshot.self_destruct_enabled is False:
            return phrase("results.self_destruct.setting_off")
        if snapshot.player_hp is not None and snapshot.player_hp <= 1:
            return phrase(
                "results.berserk.one_hp" if as_berserk else "results.self_destruct.one_hp",
                player=snapshot.player or phrase("names.player"),
            )
        return None

    def start(self, snapshot: Snapshot, suspended: str | None) -> tuple[bool, str]:
        """Take her request; whether it was accepted, and the result she reads."""
        refusal = self.refusal(snapshot, suspended)
        if refusal:
            return False, refusal
        self.nonce += 1
        self.pending = self.sending = True
        self.asked_for = snapshot.player, berserk(snapshot)
        self.sent, self.answered = None, False
        self.status = ""
        self.progress_at = self.now
        return True, phrase(
            "results.berserk.started" if berserk(snapshot)
            else "results.self_destruct.started"
        )

    def request(self, active: bool) -> int:
        """The number for the next control. Without the lease the request is withdrawn."""
        if not active:
            self.withdraw()
        return self.nonce if self.sending else 0

    def withdraw(self) -> None:
        """Stop sending the request. If the adapter was given it, its answer still counts."""
        self.sending = False
        if self.sent is None:
            self._fail("ownership_lost")

    def note_sent(self, control: Control) -> None:
        if control.self_destruct_nonce:
            self.sent = control.based_on_seq
