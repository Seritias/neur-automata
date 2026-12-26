"""What Neuro hears of the credits shooter of ending E: a checkpoint, a lost try, the ships of
other players, and its end. Told whoever flies the ship. Her orders for it are in hacks.py and
the questions in choices.py.
"""

from collections import deque

from .context import ContextMessage, clean
from .models import ENDING_E, HackBoard, Snapshot
from .neuro_text import Phrase, phrase


def in_credits(board: HackBoard | None) -> bool:
    return board is not None and board.stage == ENDING_E


# Of a player's name. The game stores no more, and shows all of it.
NAME_LENGTH = 16


def player_name(text: str) -> str:
    """The name of another player, who typed it, to be put in quotes: one line without control
    characters and quotes of its own. "" if nothing is left of it."""
    text = "".join(c if c.isprintable() or "\ue000" <= c <= "\ue1a1" else " " for c in text)
    return clean(text.replace('"', "'")[:NAME_LENGTH], 80)


class CreditsNews:
    def __init__(self, messages: deque[ContextMessage]):
        self.messages = messages
        self.key: tuple[str, int] | None = None  # the try that is played, or was last
        self.board: HackBoard | None = None  # its last state
        self.at = 0.0  # when the game was seen last
        self.flown = 0.0  # seconds of this try, without pauses
        self.over = False  # whether she knows how this try ended
        self.helped = False  # whether other players' ships have come in this try

    def observe(self, snapshot: Snapshot, now: float) -> None:
        passed, self.at = now - self.at, now
        board, choice = snapshot.hack_board, snapshot.choice
        if not in_credits(board):
            # The questions after a death, which the last board may not have shown.
            if (self.key is not None and self.key[0] == snapshot.session
                    and choice is not None and choice.about in ("give-up", "connect", "help")):
                self._lost()
            return
        key = (snapshot.session, board.number)
        if key != self.key:
            if self.key is not None and self.key[0] == key[0] and board.deaths:
                self._lost()
            self.key, self.flown, self.over, self.helped = key, 0.0, False, False
        else:
            self._follow(self.board, board)
            if snapshot.mode != "paused":
                self.flown += passed
        if board.helpers and not self.helped:
            self.helped = True
            self._tell(phrase("context.credits.helpers"))
        self.board = board
        if board.cleared and not self.over:
            self.over = True
            self._tell(phrase("context.credits.cleared"), always=True)
        elif not board.lives:
            self._lost()

    def _follow(self, before: HackBoard, board: HackBoard) -> None:
        if (board.part or 0) > (before.part or 0):
            self._tell(phrase("context.credits.checkpoint"))
        name = player_name(board.helper_lost)
        if board.cleared:
            return
        if (board.helpers or 0) < (before.helpers or 0):
            self._tell(phrase("context.credits.helper_lost", name=name) if name
                       else phrase("context.credits.helper_lost_unnamed"))
        elif name and board.helper_lost != before.helper_lost:
            self._tell(phrase("context.credits.helper_data_lost", name=name))

    def _lost(self) -> None:
        """The ship was destroyed. A question of the game follows, so this one is silent."""
        if self.over:
            return
        self.over = True
        self._tell(phrase("context.credits.destroyed", seconds=round(self.flown),
                          number=(self.board.deaths or 0) + 1), loud=False)

    def _tell(self, text: Phrase, *, loud: bool = True, always: bool = False) -> None:
        self.messages.append(ContextMessage(text, loud=loud, always_loud=always, kind=text.key))
