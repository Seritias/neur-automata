"""With which answer Neuro took on a quest, kept from one stream to the next.

The game does not know her answers, so the bridge keeps them in a file of its own, by the name
of the quest. What has become of a quest is read from the running game. A quest that its save
does not have is not told, so older saves, other slots and new games need no care here.
"""

import logging
import os
from dataclasses import replace
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from .models import Model, Snapshot
from .neuro_text import phrase
from .world import PLAY_MODES, EarlierDecisions, Event, QuestNotice

LOG = logging.getLogger(__name__)


class Kept(Model):
    """The whole file."""

    version: Literal[1] = 1
    answers: dict[str, str] = Field(default_factory=dict)  # by quest, the latest last


def default_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(state) / "neur-automata" / "decisions.json"


class Decisions:
    """Without a path nothing is written."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.answers: dict[str, str] = {}
        self.told = False  # she has heard since she connected what she took on
        if path is None:
            return
        try:
            self.answers = Kept.model_validate_json(path.read_bytes()).answers
        except FileNotFoundError:
            pass
        except (OSError, ValidationError) as error:
            LOG.warning("Cannot read what Neuro decided earlier, in %s: %s", path,
                        type(error).__name__)

    def reset_connection(self) -> None:
        self.told = False

    def _write(self) -> None:
        if self.path is None:
            return
        # Another bridge can write at the same time.
        part = self.path.with_suffix(f".{os.getpid()}.part")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part.write_text(Kept(answers=self.answers).model_dump_json(), encoding="utf-8")
            part.replace(self.path)
        except OSError as error:
            LOG.warning("Cannot keep what Neuro decided: %s", error)

    def observe(self, snapshot: Snapshot, events: list[Event], given: str) -> list[Event]:
        """Returns the events, with her answer on the end of a quest that she took on. `given`
        is her answer in the conversation that is going on."""
        result: list[Event] = []
        for event in events:
            if isinstance(event, QuestNotice):
                if event.status == "accepted":
                    before = self.answers.pop(event.name, "")
                    if given:
                        self.answers[event.name] = given
                    if before or given:
                        self._write()
                elif event.status in ("complete", phrase("context.quest_failed")):
                    event = replace(event, answer=self.answers.get(event.name, ""))
            result.append(event)
        if not self.told and snapshot.quest_log is not None and snapshot.mode in PLAY_MODES:
            self.told = True
            if quests := tuple(
                QuestNotice(status, name, answer) for name, answer in self.answers.items()
                if (status := snapshot.quest_log.get(name))
            ):
                result.append(EarlierDecisions(quests))
        return result
