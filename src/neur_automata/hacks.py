"""Neuro commands the ship of the hacking minigame: one order at a time, and when she is asked.

The adapter carries the order out, while the game runs on. It holds until she gives another
one, for this board only, and with nothing of it left to do the ship only defends itself. An
order for a target that is still shielded waits for the one before it. While the ship is hers the
bridge names the board and her orders in every control message. The human takes it with F8, and
gives it back with F8.

In the credits shooter of ending E every try is a board of its own, and names take the place of
the enemies. What happens in it besides is in credits.py.
"""

import math
from collections import deque
from dataclasses import dataclass

from .context import ContextMessage, clean, sentence
from .controller import Outcome
from .credits import CreditsNews, in_credits
from .force_scheduler import Force
from .models import (
    CREDIT_TARGETS,
    DISTANCES,
    HACK_TARGETS,
    PLACES,
    Control,
    HackAttack,
    HackBoard,
    HackEnemy,
    HackEntry,
    HackMove,
    HackOrders,
    Snapshot,
)
from .neuro_text import phrase, phrases, plural
from .world import PLAY_MODES

ATTACK, MOVE = "hack_attack", "hack_move"
NAMES = (ATTACK, MOVE)

# Hacks of the story with a level to find a way through, some with fights in it. The pilot only
# knows how to fight, so the human flies them from start to end.
STORY = frozenset({"ab5", "ab6", "aba", "abb", "abd", "ac8", "ad1", "aea", "aeb", "aef"})
# She is told that the ship has damaged nothing for this long.
NO_DAMAGE_SECONDS = 6.0
# From her order to the next question: at least this long when something has changed, and this
# long when nothing has.
SPACING_SECONDS = 1.0
REPEAT_SECONDS = 5.0
# The same in the credits shooter, which goes on for 20 minutes.
CREDITS_REPEAT_SECONDS = 15.0
# She is asked for the next order while the ship still has something to do: on a move, which
# takes 3 s at most, and when this many of her target are left.
FEW = 2
# The first enemies arrive a moment after the core. Without one that can be hurt the first
# question comes after this long.
ARRIVAL_SECONDS = 1.0
# A question without an answer for this long is taken back and asked again. The SDK does not
# say when it drops one.
ANSWER_SECONDS = 20.0


def direction(dx: float, dz: float) -> str:
    """One of the eight directions, for x to the east and z to the north."""
    return PLACES[round(math.atan2(dx, dz) / (math.pi / 4)) % 8]


@dataclass(frozen=True)
class Situation:
    """What an order goes by, as she saw it with a question."""

    kinds: frozenset[str] = frozenset()
    open: frozenset[str] = frozenset()  # those with one that no shield covers
    lives: int = 0

    def changed(self, now: "Situation") -> bool:
        """Whether a kind has arrived, a shield fallen or a life gone since."""
        return bool(now.kinds - self.kinds or now.open - self.open) or now.lives < self.lives


class HackDesk:
    def __init__(self, human: str, *, pilot: bool = True):
        self.human = human
        self.pilot = pilot
        self.board: HackBoard | None = None  # the one being played
        self.key: tuple[str, int] | None = None  # which one that is, or was last
        self.opened_at = float("-inf")
        # Whether something on this board could be attacked at some time.
        self.flyable = False
        # What she has been told in this hack, over all its boards.
        self.introduced = self.handed_over = False
        self.order: HackEntry | None = None
        self.next: HackEntry | None = None  # what comes after that
        self.orders = 0  # counts her orders, and every end of one
        self.asked_at: float | None = None
        # The open question waits for the end of what she is saying.
        self.waiting = False
        self.answered_at = float("-inf")
        self.seen: Situation | None = None  # with the last question about this board
        self.asked_ahead = False  # for what comes after this order
        self.after_this = False  # whether the question in the credits said so
        # Her last answer had nothing the ship could carry out, or there was none.
        self.again = False
        # The actions are taken back for one pass, which ends the question that is open.
        self.withdrawn = False
        self.messages: deque[ContextMessage] = deque()
        # Whether this board, or the last one, belongs to the credits shooter.
        self.credits = False
        self.news = CreditsNews(self.messages)

    @property
    def hers(self) -> bool:
        """Whether the ship is Neuro's."""
        return (self.board is not None and self.flyable and not self.board.taken
                and not self.over)

    @property
    def over(self) -> bool:
        """Whether this try in the credits is won or lost. The game shows it for a moment more."""
        return self.credits and (self.board.cleared or not self.board.lives)

    @property
    def targets(self) -> tuple[str, ...]:
        """What an order can name here."""
        return CREDIT_TARGETS if self.credits else HACK_TARGETS

    @property
    def asked(self) -> bool:
        return self.asked_at is not None

    def reset(self) -> None:
        """Neuro or the game has gone. She is asked again."""
        self.key = self.board = self.asked_at = None
        self.withdrawn = self.introduced = self.handed_over = False
        self.messages.clear()

    def observe(self, snapshot: Snapshot, now: float) -> None:
        self.news.observe(snapshot, now)
        if not self.pilot:
            return
        if snapshot.mode in PLAY_MODES:
            self.introduced = self.handed_over = False  # the hack is over
        board = snapshot.hack_board
        if board is None:
            if snapshot.mode != "paused":
                self.board = None
                if self.asked:
                    self._withdraw()
            return
        key = (snapshot.session, board.number)
        if key != self.key:
            self._open(key, in_credits(board), now)
        self.board = board
        if self.next is not None and self._follows(board) and board.entry == 1:
            self._give(self.next)
            self.again = self.order.target not in self._situation(board).open
        self.flyable |= board.flyable and board.stage not in STORY
        if self.flyable and board.taken and not self.handed_over and not self.over:
            self.handed_over = True
            text = phrase("context.hack_orders.taken", Human=sentence(self.human))
            self.messages.append(ContextMessage(text, loud=True, kind=text.key))
        elif self.hers and self.handed_over:  # F8 once more, on this board or before it
            self.handed_over = False
            self.seen = None  # she is asked at once
            text = phrase("context.hack_orders.given_back", Human=sentence(self.human))
            self.messages.append(ContextMessage(text, kind=text.key))
        if self.hers and not self.introduced:
            self.introduced = True
            text = phrase("context.credits.rules" if self.credits
                          else "context.hack_orders.rules")
            self.messages.append(ContextMessage(text, kind=text.key))
        if self.asked and not self.hers:
            self._withdraw()
        elif self.asked and now - self.asked_at >= ANSWER_SECONDS:
            self._withdraw()
            self.again = True

    def _open(self, key: tuple[str, int], credits: bool, now: float) -> None:
        """Another board. Her order was for the one before it."""
        if credits != self.credits:
            self.introduced = False
        if credits:
            self.handed_over = False  # F8 counts for one try at most
        self.key, self.credits = key, credits
        self.seen, self.opened_at = None, now
        self.flyable = self.again = False
        self.answered_at = float("-inf")
        if self.asked:
            self._withdraw()
        self._give(None)

    def _give(self, order: HackEntry | None, then: HackEntry | None = None) -> None:
        self.asked_ahead &= order == self.order
        self.order, self.next = order, then
        self.orders += 1

    def _withdraw(self) -> None:
        self.asked_at, self.withdrawn = None, True

    def control(self, control: Control, connected: bool) -> Control:
        """The control message with her order, while the ship is hers."""
        if not connected or not self.hers:
            return control
        return control.model_copy(update={"hack": HackOrders(
            number=self.board.number, orders=self.orders,
            list=[order for order in (self.order, self.next) if order])})

    def actions(self) -> list[dict]:
        if not self.hers or self.withdrawn:
            return []
        actions = []
        # In the credits every kind comes again within seconds, and an order can wait for it.
        if kinds := (self.targets if self.credits
                     else sorted({enemy.kind for enemy in self._targets(self.board)})):
            actions.append(self._action(ATTACK, target=kinds, distance=DISTANCES))
        return [*actions, self._action(MOVE, place=PLACES)]

    @staticmethod
    def _action(name: str, **fields) -> dict:
        return {
            "name": name,
            "description": phrase(
                "actions.hack_attack" if name == ATTACK else "actions.hack_move"),
            "schema": {
                "type": "object",
                "properties": {field: {"type": "string", "enum": list(options)}
                               for field, options in fields.items()},
                "required": list(fields),
            },
        }

    def due(self, snapshot: Snapshot, now: float, *, speaking: bool = False) -> Force | None:
        """The question to ask now, if any. The ship carries on with her order meanwhile."""
        if self.withdrawn:
            self.withdrawn = False
            return None
        self.waiting &= speaking
        board = self.board
        if (
            not self.hers or self.asked and not self.waiting
            or snapshot.mode != ("cutscene" if self.credits else "hacking")
            or now - self.answered_at < SPACING_SECONDS
        ):
            return None
        if self.seen is None and self.order is not None and board.flown_by == "human":
            return None  # given back a moment ago: what is left of her order shows soon
        situation = self._situation(board)
        if not situation.open and (
                self.seen or not situation.kinds or now - self.opened_at < ARRIVAL_SECONDS):
            return None  # nothing to decide while every enemy is shielded
        idle = self.order is None or self._done(board)
        # Nothing is left of the kind she named, or it was not there yet. The ship attacks the
        # next one that comes.
        waits = idle and self.credits and isinstance(self.order, HackAttack)
        # She knew that when she gave the order, so there is no hurry to ask again.
        chosen = (waits and self.seen is not None and self.order.target not in self.seen.kinds
                  and now - self.answered_at < REPEAT_SECONDS)
        changed = self.seen is None or self.seen.changed(situation)
        if self.asked:
            if idle and not chosen or changed:
                self._withdraw()  # to ask again without waiting
            return None
        soon = self._soon_done(board, situation)
        ahead = soon and not self.asked_ahead
        if not (idle and not chosen or changed or ahead or self.again
                or now - self.answered_at >= (
                CREDITS_REPEAT_SECONDS if self.credits else REPEAT_SECONDS)):
            return None
        # A target that the ship cannot hurt is no better than no order.
        urgent = idle or changed or (
            isinstance(self.order, HackAttack) and self.order.target not in situation.open)
        if speaking and not (urgent or ahead):
            return None  # the ship has something to do until she has finished
        self.waiting = speaking and not urgent
        # She may talk about the board when it starts. Later questions come often.
        silent = self.seen is not None
        self.seen, self.again, self.asked_at = situation, False, now
        self.asked_ahead = soon
        self.after_this = self.credits and soon and not idle and not changed
        lines = [self.describe(board)]
        if (board.no_damage_for or 0) >= NO_DAMAGE_SECONDS:
            lines.append(phrase("forces.hack_orders.no_damage",
                                seconds=int(board.no_damage_for)))
        if self.order is None:
            lines.append(phrase("forces.hack_orders.no_order"))
        elif waits:
            lines.append(phrase("forces.credits_orders.waits", order=self._written(self.order),
                                target=self.order.target))
        elif idle:
            lines.append(phrase("forces.hack_orders.order_done"))
        else:
            lines.append(phrase("forces.hack_orders.order", order=self._written(self.order)))
            if self.next is not None:
                lines.append(phrase("forces.hack_orders.next", order=self._written(self.next)))
        # A board of a hack lasts 10 to 20 s, so there she cuts short what she is saying for what
        # is urgent.
        return Force("credits shooter" if self.credits else "hacking minigame",
                     phrase("forces.credits_orders.after" if self.after_this
                            else "forces.credits_orders.query" if self.credits
                            else "forces.hack_orders.query"),
                     "high" if urgent and not self.credits else "medium", silent,
                     tuple(action["name"] for action in self.actions()),
                     state="\n".join(lines), spaced=False)

    def _follows(self, board: HackBoard) -> bool:
        """Whether the ship has her last order already."""
        return board.flown_by == "neuro" and board.orders == self.orders

    def _done(self, board: HackBoard) -> bool:
        """Whether nothing is left of her order."""
        return self._follows(board) and board.entry is None

    def _soon_done(self, board: HackBoard, situation: Situation) -> bool:
        """Whether the ship will need another order in a moment. The core is mostly the last."""
        if isinstance(self.order, HackMove):
            return self.next is None
        return (self.order is not None and self.next is None and self.order.target != "core"
                and self.order.target in situation.open and len(situation.kinds) > 1
                and sum(enemy.kind == self.order.target for enemy in board.enemies) <= FEW)

    def _targets(self, board: HackBoard) -> list[HackEnemy]:
        """What an order can name. Missiles fly on after the last core is destroyed."""
        return [enemy for enemy in board.enemies if enemy.kind in self.targets]

    def _open_to_shots(self, enemy: HackEnemy) -> bool:
        """Whether no shield covers it. A name of the credits only flies in while it is closed."""
        return enemy.open or self.credits

    def _situation(self, board: HackBoard) -> Situation:
        targets = self._targets(board)
        return Situation(frozenset(enemy.kind for enemy in targets),
                         frozenset(enemy.kind for enemy in targets if self._open_to_shots(enemy)),
                         # The ship of a helper takes a hit in place of a life.
                         board.lives + (board.helpers or 0))

    @staticmethod
    def _written(order: HackEntry) -> str:
        if isinstance(order, HackMove):
            return phrase("forces.hack_orders.move", place=order.target)
        return phrase("forces.hack_orders.attack", target=order.target, distance=order.distance)

    def describe(self, board: HackBoard) -> str:
        """What is on the board, and nothing about what to do with it."""
        left = "" if board.time_left is None else phrase(
            "forces.hack_orders.time", seconds=round(board.time_left))
        if board.helpers:
            left = plural("forces.credits_orders.helpers", board.helpers, count=board.helpers)
        lines = [plural("forces.hack_orders.ship", board.lives, lives=board.lives, left=left)]
        kinds: dict[str, list[HackEnemy]] = {}
        # By distance. A small model tends to pick from the top.
        targets = self._targets(board)
        for enemy in sorted(targets, key=lambda enemy: self._distance(board, enemy)):
            kinds.setdefault(enemy.kind, []).append(enemy)
        separator = phrase("forces.hack_orders.separator")
        for kind, group in kinds.items():
            facts = [phrase("forces.hack_orders.nearest",
                            metres=round(self._distance(board, group[0])),
                            direction=direction(group[0].x - board.ship.x,
                                                group[0].z - board.ship.z))]
            shielded = sum(not self._open_to_shots(enemy) for enemy in group)
            if shielded == len(group):
                facts.append(phrase("forces.hack_orders.shielded"))
            elif shielded:
                facts.append(phrase("forces.hack_orders.some_shielded", count=shielded))
            words = phrases("forces.hack_orders.trait")
            for trait in dict.fromkeys(trait for enemy in group for trait in enemy.traits):
                facts.append(words.get(trait) or clean(trait, 40))
            if group[0].wall_between:
                facts.append(phrase("forces.hack_orders.behind_wall"))
            lines.append(phrase("forces.hack_orders.row", kind=kind, count=len(group),
                                facts=separator.join(facts)))
        return "\n".join(lines)

    @staticmethod
    def _distance(board: HackBoard, enemy: HackEnemy) -> float:
        return math.hypot(enemy.x - board.ship.x, enemy.z - board.ship.z)

    def unreadable(self, now: float) -> None:
        """She has answered, with nothing in it that is an order."""
        self.asked_at, self.again = None, True
        # An answer before the first question of a board was meant for the board before it.
        self.answered_at = now if self.seen else float("-inf")

    def answer(self, name: str, args: dict, now: float) -> Outcome:
        """Take over her order. ValueError for one that names nothing it could."""
        after_this = self.asked and self.after_this
        self.unreadable(now)  # until it turns out to be one
        if name == MOVE:
            if args.get("place") not in PLACES:
                raise ValueError("Unknown place.")
            order = HackMove(target=args["place"])
        else:
            if args.get("target") not in self.targets or args.get("distance") not in DISTANCES:
                raise ValueError("Unknown target or distance.")
            order = HackAttack(target=args["target"], distance=args["distance"])
        if self.board is None or not self.flyable or self.over:
            return Outcome(False, phrase("results.credits_orders.over" if self.credits
                                         else "results.hack_orders.over"))
        if self.board.taken:
            return Outcome(False, phrase("results.hack_orders.taken", Human=sentence(self.human)))
        situation = self._situation(self.board)
        gone = isinstance(order, HackAttack) and order.target not in situation.kinds
        if gone and not self.credits:
            self.answered_at = float("-inf")  # the board has changed, so she is asked at once
            return Outcome(False, phrase("results.hack_orders.gone", target=order.target))
        self.again = False
        if gone and (self.order is None or self._done(self.board)):
            self._give(order)
            return Outcome(True, phrase("results.credits_orders.gone", target=order.target))
        if (after_this or gone) and not self._done(self.board) and (
                order.target != self.order.target):
            self._give(self.order, order)
            return Outcome(True, phrase("results.credits_orders.next",
                                        order=self._written(self.order)))
        if (isinstance(order, HackAttack) and order.target not in situation.open
                and isinstance(self.order, HackAttack) and self.order.target in situation.open):
            self._give(self.order, order)
            return Outcome(True, phrase("results.hack_orders.next", target=order.target,
                                        order=self._written(self.order)))
        self._give(order)
        return Outcome(True, phrase("results.hack_orders.done"))
