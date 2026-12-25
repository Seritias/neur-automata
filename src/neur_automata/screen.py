"""The line the human sees in the game when Neuro changes her target or the gun."""

import unicodedata
from dataclasses import dataclass

from .controller import Controller
from .models import SCREEN_TEXT_MAX, Control
from .neuro_text import phrase, phrases
from .world import display_name

# A change waits this long for another one, so that both give one line.
SETTLE_SECONDS = 2.0
# How long the adapter may look for a free moment in the radio window. A radio talk in a
# fight of the story lasts for several seconds.
OFFER_SECONDS = 10.0
# From one line to the next. The game shows a line for 3 s. One that was shown late does not
# need more, because the adapter posts nothing while a line stands in the window.
SPACING_SECONDS = 4.0


def printable(text: str) -> str:
    """The text in the characters the adapter accepts: plain ASCII without markup."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    kept = "".join(c for c in plain if c.isprintable() and c not in "<>")
    return " ".join(kept.split())


@dataclass(frozen=True)
class Setting:
    """What she has decided about the gun."""

    rule: str
    focus: str | None
    gun_on: bool

    @classmethod
    def of(cls, controller: Controller) -> "Setting":
        return cls(controller.rule, controller.focus, controller.gun_on)


class ScreenText:
    """Turns her changes of the target and the gun into at most one line at a time."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.session = ""
        self.nonce = 0
        # The target she set and its line, and whether she switched the gun, until the offer
        # of the line ends.
        self.target: tuple[Setting, str] | None = None
        self.gun_switched = False
        self.due: float | None = None
        self.text = ""
        self.until = float("-inf")
        self.next_at = float("-inf")

    def acted(self, before: Setting, controller: Controller, now: float) -> None:
        """Note what an action of hers changed. The game's own changes never come here."""
        after = Setting.of(controller)
        if not self.enabled or after == before:
            return
        if self.text:  # it is out of date, and what it said may have been seen
            self.text, self.target, self.gun_switched = "", None, False
        if (after.rule, after.focus) != (before.rule, before.focus):
            self.target = after, self._target_line(controller)
        self.gun_switched |= after.gun_on != before.gun_on
        self.due = max(now + SETTLE_SECONDS, self.next_at)

    @staticmethod
    def _target_line(controller: Controller) -> str:
        if controller.focus_enemy is not None:
            name = printable(display_name(controller.focus_enemy.name))
            name = name or phrase("names.creature")
        else:
            name = phrases("screen.rule")[controller.rule]
        return phrase("screen.target", target=name)

    def _line(self, controller: Controller) -> str:
        now = Setting.of(controller)
        if not now.gun_on:
            return phrase("screen.gun_off") if self.gun_switched else ""
        if self.target is not None and self.target[0] == now:
            return self.target[1]
        return phrase("screen.gun_on") if self.gun_switched else ""

    def _printed(self, controller: Controller) -> str:
        return printable(self._line(controller))[:SCREEN_TEXT_MAX].rstrip()

    def fill(self, control: Control, controller: Controller, now: float) -> None:
        """Put the line that is due into a control message."""
        if control.session != self.session:
            # The adapter counts the numbers of each connection from the start.
            self.session = control.session
            self.text, self.due = "", None
            self.target, self.gun_switched = None, False
        if self.due is not None and now >= self.due:
            self.text = self._printed(controller)
            if self.text:
                self.nonce += 1
                # Counted from when it was due, so that no old line follows a gap.
                self.until = self.due + OFFER_SECONDS
                self.next_at = self.due + SPACING_SECONDS
            self.due = None
        elif self.text and self.text != self._printed(controller):
            self.text = ""  # the game has changed what it says
        if self.text and now >= self.until:
            self.text = ""
        if self.due is None and not self.text:
            self.target, self.gun_switched = None, False
        if self.text and control.takeover:
            control.screen_nonce, control.screen_text = self.nonce, self.text
