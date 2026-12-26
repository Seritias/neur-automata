"""Neuro flies the ship of the hacking minigame, and the one of the credits shooter in ending
E: her list of orders, and when she is asked.

The adapter carries the list out, while the game runs on. It is an order of priority and
stays in force until she sends another, also into the next hack. While the ship is hers the
bridge names the board and the list in every control message. The human takes it for the rest
of a hack with F8.

In the credits shooter every try is a board of its own, and names take the place of the
enemies. What happens in it besides is in credits.py.
"""

import math
from collections import deque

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

NAME = "hack_orders"
LIMIT = 8  # one for each kind of enemy
# Everything the list can hold, by how it is written out for her.
ENTRIES: dict[str, HackEntry] = {
    f"attack {target} {distance}": HackAttack(target=target, distance=distance)
    for target in (*HACK_TARGETS, *CREDIT_TARGETS) for distance in DISTANCES
} | {f"move {place}": HackMove(target=place) for place in PLACES}
WRITTEN = {(entry.do, entry.target, getattr(entry, "distance", "")): text
           for text, entry in ENTRIES.items()}

# Hacks of the story with a level to find a way through, some with fights in it. The pilot only
# knows how to fight, so the human flies them from start to end.
STORY = frozenset({"ab5", "ab6", "aba", "abb", "abd", "ac8", "ad1", "aea", "aeb", "aef"})
# The kinds of enemy she is asked about when the first of them arrives on a board and her list
# does not name them. An entry means all of a kind, so the next one of it is nothing to decide.
GUARDS = frozenset({"infantry", "armoured", "turret", "missile-turret"})
# She is told that the ship has damaged nothing for this long.
NO_DAMAGE_SECONDS = 6.0
# From one answer to the next question.
SPACING_SECONDS = 1.0
# A question without an answer for this long is taken back and asked again. The SDK does not
# say when it drops one.
ANSWER_SECONDS = 20.0


def written(entry: HackEntry) -> str:
    return WRITTEN[entry.do, entry.target, getattr(entry, "distance", "")]


def given(entry: object) -> str:
    """An entry as she gave it, written out. Every entry has a distance, and a move needs none."""
    if not isinstance(entry, dict):
        return clean(str(entry), 60)
    fields = ("do", "target") if entry.get("do") == "move" else ("do", "target", "distance")
    return clean(" ".join(str(entry[field]) for field in fields if field in entry), 60)


def direction(dx: float, dz: float) -> str:
    """One of the eight directions, for x to the east and z to the north."""
    return PLACES[round(math.atan2(dx, dz) / (math.pi / 4)) % 8]


class HackDesk:
    def __init__(self, human: str, *, pilot: bool = True):
        self.human = human
        self.pilot = pilot
        self.board: HackBoard | None = None  # the one being played
        self.key: tuple[str, int] | None = None  # which one that is, or was last
        # Whether something on this board could be attacked at some time.
        self.flyable = False
        # Her list, and how many she has sent. The bridge keeps both between hacks.
        self.list: list[HackEntry] = []
        self.orders = 0
        self.moved: set[int] = set()  # the moves of the list that are done, by index
        self.asked_at: float | None = None
        self.answered_at = float("-inf")
        self.opened = False  # whether she knows what this board looks like
        self.told: set[str] = set()  # the kinds of guard on this board that she was asked about
        # Her last answer had nothing the ship could carry out, or there was none.
        self.again = False
        # The action is taken back for one pass, which ends the question that is open.
        self.withdrawn = False
        self.messages: deque[ContextMessage] = deque()
        # Whether this board, or the last one, belongs to the credits shooter.
        self.credits = False
        self.news = CreditsNews(self.messages)

    @property
    def hers(self) -> bool:
        """Whether the ship is Neuro's."""
        return self.board is not None and self.flyable and not self.board.taken

    @property
    def targets(self) -> tuple[str, ...]:
        """What an order can name here."""
        return CREDIT_TARGETS if self.credits else HACK_TARGETS

    @property
    def asked(self) -> bool:
        return self.asked_at is not None

    def reset(self) -> None:
        """Neuro or the game has gone. Her list stays, and she is asked again."""
        self.key = self.board = self.asked_at = None
        self.withdrawn = False
        self.messages.clear()

    def observe(self, snapshot: Snapshot, now: float) -> None:
        self.news.observe(snapshot, now)
        if not self.pilot:
            return
        board, before = snapshot.hack_board, self.board
        if board is None:
            if snapshot.mode != "paused":
                self.board = None
                if self.asked:
                    self._withdraw()
            return
        key = (snapshot.session, board.number)
        if key != self.key:
            self._open(key, in_credits(board))
        self.board = board
        self.flyable |= board.flyable and board.stage not in STORY
        if self.flyable and board.taken and not (before is not None and before.taken):
            text = phrase("context.hack_orders.taken_credits" if self.credits
                          else "context.hack_orders.taken", Human=sentence(self.human))
            self.messages.append(ContextMessage(text, loud=True, kind=text.key))
        if self._follows(board):
            under_way = len(self.list) if board.entry is None else board.entry
            self.moved |= {i for i, entry in enumerate(self.list[:under_way])
                           if isinstance(entry, HackMove)}
        if self.asked and not self.hers:
            self._withdraw()
        elif self.asked and now - self.asked_at >= ANSWER_SECONDS:
            self._withdraw()
            self.again = True

    def _follows(self, board: HackBoard) -> bool:
        """Whether the ship flies by the newest list. The adapter needs a moment to take it."""
        return board.flown_by == "neuro" and board.orders == self.orders

    def _open(self, key: tuple[str, int], credits: bool) -> None:
        """Another board. The moves of her list were for the one before it, and so were its
        targets if that was a hack and this is the credits shooter, or the other way round."""
        self.key, self.credits = key, credits
        self.flyable = self.opened = self.again = False
        self.told = set()
        if self.asked:
            self._withdraw()
        kept = [entry for entry in self.list
                if isinstance(entry, HackAttack) and entry.target in self.targets]
        if kept != self.list:
            self._give(kept)

    def _give(self, entries: list[HackEntry]) -> None:
        self.list, self.moved = entries, set()
        self.orders += 1

    def _withdraw(self) -> None:
        self.asked_at, self.withdrawn = None, True

    def control(self, control: Control, connected: bool) -> Control:
        """The control message with her list, while the ship is hers."""
        if not connected or not self.hers:
            return control
        return control.model_copy(update={"hack": HackOrders(
            number=self.board.number, orders=self.orders, list=self.list)})

    def actions(self) -> list[dict]:
        if not self.hers or self.withdrawn:
            return []
        return [{
            "name": NAME,
            "description": phrase("actions.hack_orders_credits" if self.credits
                                  else "actions.hack_orders"),
            "schema": {
                "type": "object",
                "properties": {"orders": {
                    "type": "array", "minItems": 1, "maxItems": LIMIT,
                    "items": {
                        "type": "object",
                        "properties": {
                            "do": {"type": "string", "enum": ["attack", "move"]},
                            "target": {"type": "string",
                                       "enum": [*sorted(self.targets), *PLACES]},
                            "distance": {"type": "string", "enum": list(DISTANCES)},
                        },
                        "required": ["do", "target", "distance"],
                    },
                }},
                "required": ["orders"],
            },
        }]

    def due(self, snapshot: Snapshot, now: float, *, speaking: bool = False) -> Force | None:
        """The question to ask now, if any. The ship flies on by her list meanwhile."""
        if self.withdrawn:
            self.withdrawn = False
            return None
        board = self.board
        if (
            not self.hers or self.asked
            or now - self.answered_at < SPACING_SECONDS
        ):
            return None
        if self.credits:
            return self._due_credits(snapshot, now, speaking)
        if (
            snapshot.mode != "hacking"
            # With every enemy shielded there is nothing to decide, unless she has no list yet.
            or not any(enemy.open or not self.list for enemy in self._targets(board))
        ):
            return None
        named = {entry.target for entry in self.list}
        guards = {enemy.kind for enemy in board.enemies if enemy.kind in GUARDS} - named
        # On a new board the adapter has yet to take her list over.
        flying = board.entry is not None if self._follows(board) else any(
            entry.target == enemy.kind for entry in self.list for enemy in board.enemies)
        in_vain = (
            (board.no_damage_for or 0) >= NO_DAMAGE_SECONDS
            and now - self.answered_at >= NO_DAMAGE_SECONDS
        )
        idle = not self.list or (self._follows(board) and board.entry is None)
        if not (idle or in_vain or self.again or guards - self.told):
            if not self.opened:
                self.opened = True
                text = phrase("context.hack_orders.board",
                              board=self.describe(board), orders=self._current())
                self.messages.append(ContextMessage(text, kind=text.key))
            return None
        if speaking and flying and not (in_vain or self.again):
            return None  # the ship has something to do until she has finished
        # She may talk about the board when it starts. Later questions come often.
        silent = self.opened
        self.opened, self.again = True, False
        self.told |= guards
        self.asked_at = now
        lines = [self.describe(board)]
        if in_vain:
            lines.append(phrase("forces.hack_orders.no_damage",
                                seconds=int(board.no_damage_for)))
        lines.append(self._current())
        # An idle ship only dodges, and a board lasts 10 to 20 s: she cuts short what she says.
        return Force("hacking minigame", phrase("forces.hack_orders.query"),
                     "high" if idle else "medium", silent,
                     (NAME,), state="\n".join(lines), spaced=False)

    def _due_credits(self, snapshot: Snapshot, now: float, speaking: bool) -> Force | None:
        """The question in the credits shooter: when a try starts, and when nothing that is on
        the screen is in her list."""
        board = self.board
        kinds = {enemy.kind for enemy in self._targets(board)}
        if not kinds or snapshot.mode not in ("cutscene", "hacking"):
            return None
        moving = self._follows(board) and board.entry is not None
        idle = not moving and kinds.isdisjoint(entry.target for entry in self.list)
        # A list can leave a kind out on purpose, so the same kind is not asked about at once.
        news = kinds - self.told or now - self.answered_at >= NO_DAMAGE_SECONDS
        if self.opened and not self.again and not (idle and news):
            return None
        if speaking and not idle and not self.again:
            return None
        silent = self.opened
        self.opened, self.again = True, False
        self.told |= kinds
        self.asked_at = now
        lines = [self.news.last_try()] if self.news.lasted is not None and not silent else []
        lines += [self.describe(board), self._current()]
        return Force("credits shooter", phrase("forces.credits_orders.query"), "medium", silent,
                     (NAME,), state="\n".join(lines), spaced=False)

    def _targets(self, board: HackBoard) -> list[HackEnemy]:
        """What an order can name. Missiles fly on after the last core is destroyed."""
        return [enemy for enemy in board.enemies if enemy.kind in self.targets]

    def _current(self) -> str:
        """The part of her list that still counts."""
        orders = [written(entry) for i, entry in enumerate(self.list) if i not in self.moved]
        if not orders:
            return phrase("forces.hack_orders.no_list")
        return phrase("forces.hack_orders.list",
                      orders=phrase("forces.hack_orders.separator").join(orders))

    def describe(self, board: HackBoard) -> str:
        """What is on the board, and nothing about what to do with it."""
        left = "" if board.time_left is None else phrase(
            "forces.hack_orders.time", seconds=round(board.time_left))
        if board.helpers:
            left = plural("forces.credits_orders.helpers", board.helpers, count=board.helpers)
        lines = [plural("forces.hack_orders.ship", board.lives, lives=board.lives, left=left)]
        kinds: dict[str, list[HackEnemy]] = {}
        # By distance. A small model tends to give its orders in the order of these lines.
        targets = self._targets(board)
        for enemy in sorted(targets, key=lambda enemy: self._distance(board, enemy)):
            kinds.setdefault(enemy.kind, []).append(enemy)
        separator = phrase("forces.hack_orders.separator")
        for kind, group in kinds.items():
            facts = [phrase("forces.hack_orders.nearest",
                            metres=round(self._distance(board, group[0])),
                            direction=direction(group[0].x - board.ship.x,
                                                group[0].z - board.ship.z))]
            # A name of the credits only flies in while it cannot be damaged.
            shielded = 0 if self.credits else sum(not enemy.open for enemy in group)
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

    def answer(self, args: dict, now: float) -> Outcome:
        """Take over her list. An entry the ship cannot carry out is left out, and the rest
        counts. An answer that comes after the board has gone is her list for the next one."""
        orders = args.get("orders")
        self.asked_at, self.answered_at, self.again = None, now, False
        if not isinstance(orders, list):
            self.again = True
            return Outcome(False, phrase("results.hack_orders.invalid"))
        if not orders:
            self.again = True
            return Outcome(False, phrase("results.hack_orders.empty"))
        entries, left_out = [], []
        for item in orders:
            text = given(item)
            entry = ENTRIES.get(text)
            fits = isinstance(entry, HackMove) or entry and entry.target in self.targets
            if not fits or len(entries) == LIMIT:
                left_out.append(text)
            else:
                entries.append(entry)
        separator = phrase("forces.hack_orders.separator")
        if not entries:
            self.again = True
            return Outcome(False, phrase("results.hack_orders.nothing",
                                         entries=separator.join(left_out[:LIMIT])))
        self._give(entries)
        if self.hers:
            text = phrase("results.hack_orders.done")
        elif self.board is not None and self.board.taken:
            text = phrase("results.hack_orders.taken_credits" if self.credits
                          else "results.hack_orders.taken", Human=sentence(self.human))
        else:
            text = phrase("results.hack_orders.over_credits" if self.credits
                          else "results.hack_orders.over")
        if left_out:
            text += phrase("results.hack_orders.left_out",
                           entries=separator.join(left_out[:LIMIT]))
        return Outcome(True, text)
