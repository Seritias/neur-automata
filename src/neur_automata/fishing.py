"""Fishing: what the human's line is doing, and Neuro's request to reel it in."""

import re

from .models import Snapshot
from .neuro_text import phrase, phrases
from .world import FROZEN_MODES, PLAY_MODES, FishingNews, scope_of

# How long the game's "<name> obtained." line may come after the catch is in.
CATCH_NAME_SECONDS = 3.0
NAME_LIMIT = 80
MONEY = re.compile(r"[\d,]+ G")


class Fishing:
    """Follows the line and holds one request. A bite is shorter than Neuro's answer to
    it, so reel_in is given before it and the adapter presses the button when it comes."""

    def __init__(self, human: str):
        self.human = human
        self.phase = ""  # as in models.FishingLine, or "" while the android does not fish
        self.usable = False  # the Pod's buttons are hers here
        self.nonce = 0
        self.requested = False
        # Who reeled in the line that her last request was for: "her", "human", or ""
        # once she has heard how it ended.
        self.reeled_by = ""
        self.first_cast = True  # none told yet since the android sat down
        self.cast_told = False  # the line that is out now
        self.landed_at: float | None = None  # a catch that is not told yet
        self.items: set[tuple[str, str]] = set()
        self.scope: tuple[str, str] | None = None

    @property
    def offered(self) -> bool:
        return bool(self.phase) and self.usable

    def observe(self, snapshot: Snapshot, now: float) -> list[FishingNews]:
        if snapshot.mode in FROZEN_MODES:
            return []
        if snapshot.mode in PLAY_MODES:
            self.usable = snapshot.capabilities.fire
        if scope_of(snapshot) != self.scope:
            self.scope = scope_of(snapshot)
            # A load undoes a catch, and what comes next is another line.
            self.landed_at, self.reeled_by = None, ""
        item = self._new_item(snapshot)
        line = snapshot.fishing
        before, self.phase = self.phase, line.phase if line else ""
        news = self._request(snapshot)
        if self.phase in ("out", "bite") and not self.cast_told:
            told = phrase(
                "context.fishing.first_cast" if self.first_cast else "context.fishing.cast",
                Human=self._human(),
            )
            news.append(FishingNews(told, loud=self.first_cast))
            self.cast_told, self.first_cast = True, False
        elif self.phase == "spent" and before != "spent":
            self.cast_told = True
            news.append(FishingNews(phrase("context.fishing.got_away")))
        elif self.phase in ("", "seated"):
            self.cast_told = False
            self.first_cast = self.first_cast or not self.phase
        if self.phase == "landed" and before != "landed":
            self.landed_at = now
        elif self.phase == "returning" and self.reeled_by == "her":
            self.reeled_by = ""
            news.append(FishingNews(phrase("context.fishing.empty")))
        if self.landed_at is not None:
            news += self._landing(line.catch if line else None, item, now)
        elif self.reeled_by and self.phase in ("", "seated"):
            # A hit throws the android off the chair, and a fish on the line is lost.
            self.reeled_by = ""
            if not self.phase:
                news.append(self._failed("not_fishing", snapshot))
        return news

    def _request(self, snapshot: Snapshot) -> list[FishingNews]:
        """What became of her request."""
        feedback = snapshot.pod_feedback
        if not self.requested:
            return []
        reason = "" if self.phase else "not_fishing"
        if feedback.reel_nonce == self.nonce:
            if feedback.reel_status == "activated":
                self.requested, self.reeled_by = False, "her"
                return []
            if feedback.reel_status == "rejected":
                reason = feedback.reel_reason
        if not reason:
            return []
        self.requested = False
        if reason == "human_reeled":
            self.reeled_by = "human"
            return []  # the line about the catch says who reeled it in
        self.reeled_by = ""
        return [self._failed(reason, snapshot)]

    def _failed(self, reason: str, snapshot: Snapshot) -> FishingNews:
        reasons = phrases("context.fishing.reason", player=self._player(snapshot))
        return FishingNews(phrase("context.fishing.failed", reason=reasons.get(reason, reason)))

    def _landing(self, kind: str | None, item: str, now: float) -> list[FishingNews]:
        """The catch, once the game has named it."""
        special = phrases("context.fishing.catch")
        catch = special.get(kind) or item  # the special ones get no pickup line
        if not catch and now - self.landed_at < CATCH_NAME_SECONDS:
            return []
        catch = catch or special["unnamed"]
        hers = self.reeled_by == "her"
        if hers:
            message = phrase("context.fishing.caught", catch=catch)
        else:
            message = phrase("context.fishing.human_caught", Human=self._human(), catch=catch)
        self.landed_at, self.reeled_by = None, ""
        return [FishingNews(message, loud=hers, hers=hers)]

    def _new_item(self, snapshot: Snapshot) -> str:
        """The item in a pickup line that the last snapshot did not have, money aside."""
        rows = {(snapshot.session, row.id): row.text for row in snapshot.pickups}
        new = [
            " ".join(text.split()).removesuffix(" obtained.")
            for key, text in rows.items() if key not in self.items
        ]
        self.items = set(rows)
        return next((item for item in new if not MONEY.fullmatch(item)), "")[:NAME_LIMIT]

    def _human(self) -> str:
        return self.human[:1].upper() + self.human[1:]

    @staticmethod
    def _player(snapshot: Snapshot) -> str:
        return snapshot.player or phrase("names.player")

    def reel_in(self, args: dict, snapshot: Snapshot) -> tuple[bool, str]:
        if args:
            return False, phrase("results.reel_in.parameters")
        if not self.phase:
            return False, phrase("results.reel_in.not_fishing", player=self._player(snapshot))
        if not self.usable:
            return False, phrase("results.not_now", reason=phrase("results.suspended.no_fire"))
        if not self.requested:
            self.nonce += 1
            self.requested = True
        if self.phase in ("out", "bite"):
            return True, phrase("results.reel_in.waiting")
        return True, phrase(
            "results.reel_in.spent" if self.phase == "spent" else "results.reel_in.next_line"
        )

    def disconnected(self) -> None:
        self.requested = False

    def status(self, snapshot: Snapshot) -> list[str]:
        if not self.phase:
            return []
        state = phrases("status.fishing.line")[
            {"out": "out", "bite": "out", "spent": "spent"}.get(self.phase, "none")
        ]
        waiting = phrase("status.fishing.waiting") if self.requested else ""
        return [phrase("status.fishing.status", player=self._player(snapshot),
                       line=state, waiting=waiting)]
