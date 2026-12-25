"""Fishing: what the human's line is doing and what comes in on it."""

import re

from .models import Snapshot
from .neuro_text import phrase, phrases
from .world import FROZEN_MODES, FishingNews, scope_of

# How long the game's "<name> obtained." line may come after the catch is in.
CATCH_NAME_SECONDS = 3.0
NAME_LIMIT = 80
MONEY = re.compile(r"[\d,]+ G")


class Fishing:
    """Follows the line. Neuro has no part in it: a bite is shorter than her answer to it."""

    def __init__(self, human: str):
        self.human = human
        self.phase = ""  # as in models.FishingLine, or "" while the android does not fish
        self.first_cast = True  # none told yet since the android sat down
        self.cast_told = False  # the line that is out now
        self.landed_at: float | None = None  # a catch that is not told yet
        self.items: set[tuple[str, str]] = set()
        self.scope: tuple[str, str] | None = None

    def observe(self, snapshot: Snapshot, now: float) -> list[FishingNews]:
        if snapshot.mode in FROZEN_MODES:
            return []
        if scope_of(snapshot) != self.scope:
            self.scope = scope_of(snapshot)
            self.landed_at = None  # a load undoes a catch
        item = self._new_item(snapshot)
        line = snapshot.fishing
        before, self.phase = self.phase, line.phase if line else ""
        news = []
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
        if self.landed_at is not None:
            news += self._landing(line.catch if line else None, item, now)
        return news

    def _landing(self, kind: str | None, item: str, now: float) -> list[FishingNews]:
        """The catch, once the game has named it."""
        special = phrases("context.fishing.catch")
        catch = special.get(kind) or item  # the special ones get no pickup line
        if not catch and now - self.landed_at < CATCH_NAME_SECONDS:
            return []
        self.landed_at = None
        return [FishingNews(
            phrase("context.fishing.caught", Human=self._human(),
                   catch=catch or special["unnamed"]),
            loud=True,
        )]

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

    def status(self, snapshot: Snapshot) -> list[str]:
        if not self.phase:
            return []
        state = phrases("status.fishing.line")[
            {"out": "out", "bite": "out", "spent": "spent"}.get(self.phase, "none")
        ]
        return [phrase("status.fishing.status",
                       player=snapshot.player or phrase("names.player"), line=state)]
