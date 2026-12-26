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


class CreditsNews:
    def __init__(self, messages: deque[ContextMessage]):
        self.messages = messages
        self.key: tuple[str, int] | None = None  # the try that is played, or was last
        self.board: HackBoard | None = None  # its last state
        self.at = 0.0  # when the game was seen last
        self.flown = 0.0  # seconds of this try, without pauses
        self.over = False  # whether she knows how this try ended
        self.helped = False  # whether other players' ships have come in this try
        # How long the last try took, None before the first one was lost.
        self.lasted: float | None = None

    def observe(self, snapshot: Snapshot, now: float) -> None:
        passed, self.at = now - self.at, now
        board, choice = snapshot.hack_board, snapshot.choice
        if not in_credits(board):
            # The questions after a death, which the last board may not have shown.
            if choice is not None and choice.kind == "ending-e" and choice.about != "pods":
                self._lost()
            return
        key = (snapshot.session, board.number)
        if key != self.key:
            if self.key is not None and self.key[0] == key[0] and board.deaths:
                self._lost()
            if not board.deaths:
                self.lasted = None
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
        if (board.helpers or 0) < (before.helpers or 0) and not board.cleared:
            name = clean(board.helper_lost, 40)
            self._tell(phrase("context.credits.helper_lost", name=name) if name
                       else phrase("context.credits.helper_lost_unnamed"))

    def _lost(self) -> None:
        """The ship was destroyed. A question of the game follows, so this one is silent."""
        if self.key is None or self.over:
            return
        self.over, self.lasted = True, self.flown
        self._tell(phrase("context.credits.destroyed", seconds=round(self.flown),
                          number=(self.board.deaths or 0) + 1), loud=False)

    def last_try(self) -> Phrase:
        return phrase("forces.credits_orders.last_try", seconds=round(self.lasted))

    def _tell(self, text: Phrase, *, loud: bool = True, always: bool = False) -> None:
        self.messages.append(ContextMessage(text, loud=loud, always_loud=always, kind=text.key))
