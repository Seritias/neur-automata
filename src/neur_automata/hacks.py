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
from .hack_walk import Walk, direction
from .models import (
    CREDIT_TACTICS,
    CREDIT_TARGETS,
    HACK_TARGETS,
    PLACES,
    TACTICS,
    Control,
    HackAttack,
    HackBoard,
    HackEnemy,
    HackEntry,
    HackGo,
    HackMove,
    HackOpen,
    HackOrders,
    Snapshot,
)
from .neuro_text import Phrase, phrase, phrases, plural
from .world import FIGHT_MODES

ATTACK, MOVE, OPEN = "hack_attack", "hack_move", "hack_open"
NAMES = (ATTACK, MOVE, OPEN)

# Hacks of the story with a level to find a way through, some with fights in it. The adapter
# does not know their ways, so the human flies them from start to end. In `aa0` the camera is
# low behind the ship, where her directions do not fit the picture.
STORY = frozenset({"aa0", "aeb", "aef"})
# When the ship has shot at her target for this long without damage, she is asked at once. Bullets
# stop many shots at the others, and then the next ones often hit. Armour goes on to stop them.
NO_DAMAGE_SECONDS = 5.0
ARMOURED_SECONDS = 3.0
# The same once it is at a target that is shielded, where it does not shoot.
SHIELDED_SECONDS = 3.0
# From her order to the next question: at least this long when something has changed, and this
# long when nothing has.
SPACING_SECONDS = 1.0
REPEAT_SECONDS = 5.0
# The same in the credits shooter, which goes on for 20 minutes.
CREDITS_REPEAT_SECONDS = 15.0
# She is asked for the next order while the ship still has something to do: on a move, which
# takes 3 s at most, and when this many of her target are left.
FEW = 3
# The first enemies arrive a moment after the core. Without one that can be hurt the first
# question comes after this long.
ARRIVAL_SECONDS = 1.0
# The shield of a core falls up to 0.6 s after the last enemy that guards it.
SHIELD_SECONDS = 0.7
# She hears the rules of a hack again when the last one with the same rules was this long ago.
RULES_SECONDS = 1800.0
# A question without an answer for this long is taken back and asked again. The SDK does not
# say when it drops one.
ANSWER_SECONDS = 20.0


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
        self.core_seen = False  # on this board
        # What she has been told in this hack, over all its boards.
        self.introduced = self.handed_over = self.clock_told = self.fight_told = False
        # When the last hack with each of these rules began.
        self.rules_at: dict[str, float] = {}
        # The last board of a hack with ways. Some of its nodes lead to an arena of their own.
        self.arena_told = False
        self.last: HackBoard | None = None
        self.absent = False  # the game shows no board at the moment
        self.order: HackEntry | None = None
        self.next: HackEntry | None = None  # what comes after that
        self.orders = 0  # counts her orders, and every end of one
        self.asked_at: float | None = None
        # The open question waits for the end of what she is saying.
        self.waiting = False
        self.answered_at = float("-inf")
        self.seen: Situation | None = None  # with the last question about this board
        self.returned = False  # the human has given the ship back, and she is asked at once
        self.offered: list[dict] = []  # the actions of the last question
        self.asked_ahead = False  # for what comes after this order
        self.walk = Walk()
        self.arena = False  # what `place` meant in the last question: a part of it, or a way
        self.after_this = False  # whether the question said so
        # Since when nothing that could guard a shielded core has been in sight, or there.
        self.unguarded_since: float | None = None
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
        """Whether the ship is Neuro's. Some hacks of the story go on after the last core, and then
        only once the ship has reached a place she cannot name, so the human flies there."""
        return (self.board is not None and self.flyable and not self.board.taken
                and not self.over and not self._decided)

    @property
    def over(self) -> bool:
        """Whether this try in the credits is won or lost, or the time of a hack with ways is up.
        The game shows it for a moment more."""
        return (self.credits and (self.board.cleared or not self.board.lives)
                or self._time_up(self.board))

    @property
    def _decided(self) -> bool:
        """Whether a hack in one arena is won or lost. Its board stays for half a second more."""
        board = self.board
        return board.walk is None and not self.credits and (
            not board.lives
            or self.core_seen and not any(enemy.kind == "core" for enemy in board.enemies))

    @staticmethod
    def _time_up(board: HackBoard | None) -> bool:
        return board is not None and board.walk is not None and board.time_left == 0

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
        self.withdrawn = False
        self._forget()
        self.rules_at.clear()
        self.messages.clear()

    def _forget(self) -> None:
        """What she has been told in a hack: it is over, or she has to hear it again."""
        if self.handed_over:  # the ship is hers again in the next one
            self.rules_at.clear()
        self.introduced = self.handed_over = self.clock_told = self.fight_told = False
        self.arena_told = False
        self.last = None

    def observe(self, snapshot: Snapshot, now: float) -> None:
        self.news.observe(snapshot, now)
        if not self.pilot:
            return
        if snapshot.mode in FIGHT_MODES:  # 9S also hacks from a machine that he steers
            self._forget()
        board = snapshot.hack_board
        self.absent = board is None and snapshot.mode != "paused"
        if (board is None and snapshot.mode == "hacking" and self.board is not None
                and self.board.walk is not None):
            # The game stands still for a text window, and the adapter sees no board meanwhile.
            walk = self.board.walk.model_copy(update={"text_open": True})
            board = self.board.model_copy(update={"walk": walk})
            self.walk.window(now)
        if board is None:
            if snapshot.mode != "paused":
                self.board = None
                if self.asked:
                    self._withdraw()
            return
        key = (snapshot.session, board.number)
        goes_on: list[HackAttack] = []
        if key != self.key:
            last = self.last if self.last and self.last.stage == board.stage else None
            if self._time_up(last):
                last = None
            if last:
                self.walk.back()
            if last and last.walk is not None and board.walk is not None:
                goes_on = [order for order in (self.order, self.next)
                           if isinstance(order, HackAttack)]
            self._open(key, in_credits(board), now, self.walk if last else Walk())
            if last and self.introduced:
                self._tell(self._change(last, board))
            elif board.walk is not None:  # the bridge has joined in an arena: other rules
                self.introduced = False
        if self._time_up(board) and not self._time_up(self.board):
            self._tell(phrase("context.hack_walk.time_up"))
            self._forget()  # the next try starts like the first
        self.board = board
        self.core_seen |= any(enemy.kind == "core" for enemy in board.enemies)
        if not self._guards_unseen(board):
            self.unguarded_since = None
        elif self.unguarded_since is None:
            self.unguarded_since = now
        if board.walk is not None or self.last is not None and self.last.stage == board.stage:
            self.last = board
        if self.opened_at == now:
            self.arena = self._in_arena()
        # The ship would stand under fire until she has answered. A way or a place that she named
        # was meant from where the ship was.
        kinds = self._situation(board).kinds
        if goes_on := [order for order in goes_on if order.target in kinds]:
            self._give(*goes_on)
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
            self.seen, self.returned = None, True
            text = phrase("context.hack_orders.given_back", Human=sentence(self.human))
            self._tell(text)
        fight = self._fights(self._situation(board))
        if self.hers and not self.introduced:
            if board.walk is None or fight or now - self.opened_at >= ARRIVAL_SECONDS:
                self.introduced = True
                rules = phrases("context.hack_walk.scene").get(board.stage) or phrase(
                    "context.credits.rules" if self.credits else
                    "context.hack_orders.rules" if board.walk is None else
                    "context.hack_walk.fight" if board.walk.cores else "context.hack_walk.rules")
                # The credits are one long hack of many tries.
                if self.credits or self._forgotten(rules, now):
                    self._tell(rules)
        if self.hers and self.introduced and board.walk is not None:
            # In some scenes the first enemies come later. Neither blocks nor Eve have shields.
            if self._situation(board).kinds - {"block", "eve"} and not self.fight_told:
                self.fight_told = True
                if self._forgotten(shields := phrase("context.hack_walk.shields"), now):
                    self._tell(shields)
            if board.time_left is not None and not self.clock_told:
                self.clock_told = True
                if self._forgotten(clock := phrase("context.hack_walk.clock"), now):
                    self._tell(clock)
        if self.flyable and self.introduced and board.walk is not None:
            for text in self.walk.observe(board.walk, now, asked=self.asked):
                self._tell(text)
        if self.asked and not self.hers:
            self._withdraw()
        elif self.asked and (now - self.asked_at >= ANSWER_SECONDS
                             or board.walk is not None and board.walk.text_open
                             or self.arena != self._in_arena()):
            self._withdraw()
            self.again = True

    def _change(self, last: HackBoard, board: HackBoard) -> Phrase:
        """Why a hack with ways goes on with another board: an arena, its end, or a ship that had
        no lives left."""
        if last.walk is not None and board.walk is None:
            first, self.arena_told = not self.arena_told, True
            return phrase("context.hack_walk.arena_first" if first else "context.hack_walk.arena")
        # A board that is lost can be empty at its end too.
        if last.walk is None and board.walk is not None and last.lives and not any(
                enemy.kind == "core" for enemy in last.enemies):
            return phrase("context.hack_walk.won")
        return phrase("context.hack_walk.restarted")

    def _forgotten(self, rules: Phrase, now: float) -> bool:
        """Whether the last hack with these rules was long ago. This one is the last from now on."""
        before = self.rules_at.get(rules.key, float("-inf"))
        self.rules_at[rules.key] = now
        return now - before >= RULES_SECONDS

    def _tell(self, text: Phrase) -> None:
        self.messages.append(ContextMessage(text, kind=text.key))

    def _open(self, key: tuple[str, int], credits: bool, now: float, walk: Walk) -> None:
        """Another board. Her order was for the one before it."""
        if credits != self.credits:
            self.introduced = False
        if credits:
            self.handed_over = False  # F8 counts for one try at most
        self.key, self.credits = key, credits
        self.seen, self.opened_at = None, now
        self.unguarded_since = None
        self.flyable = self.core_seen = self.again = self.returned = False
        self.walk = walk
        self.answered_at = float("-inf")
        if self.asked:
            self._withdraw()
        self._give(None)

    def _give(self, order: HackEntry | None, then: HackEntry | None = None) -> None:
        self.asked_ahead &= order == self.order
        self.order, self.next = order, then
        self.orders += 1

    def _in_arena(self) -> bool:
        """Whether the ship can only fly within one arena now. A space with ways can turn into one
        for a fight."""
        return self.board.walk is None or self.board.walk.arena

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
        if self.board.walk is not None and not self.introduced:
            return []  # she has not been told the rules, nor the names of the nodes
        actions = self._actions()
        if self.asked and self.board.walk is not None:
            # One taken back would void the question that offers it.
            names = {action["name"] for action in actions}
            actions += [action for action in self.offered if action["name"] not in names]
        return actions

    def _actions(self) -> list[dict]:
        """What the ship can do now."""
        actions = []
        # In the credits every kind comes again within seconds, and an order can wait for it.
        if kinds := self._offered_targets():
            actions.append(self._action(
                ATTACK, phrase("actions.credits_attack" if self.credits else "actions.hack_attack"),
                target=kinds, tactic=self._tactics()))
        if not self._in_arena():
            sides, nodes = self.walk.fields(self.board.walk)
            if sides:
                actions.append(self._action(MOVE, phrase("actions.hack_move_way"), place=sides))
            if nodes:
                actions.append(self._action(OPEN, phrase("actions.hack_open"), node=nodes))
            return actions
        return [*actions, self._action(MOVE, phrase("actions.hack_move"), place=PLACES)]

    def _offered_targets(self) -> tuple[str, ...]:
        return (self.targets if self.credits
                else tuple(sorted({enemy.kind for enemy in self._targets(self.board)})))

    def _tactics(self) -> tuple[str, ...]:
        return CREDIT_TACTICS if self.credits else TACTICS

    @staticmethod
    def _action(name: str, description: str, **fields) -> dict:
        return {
            "name": name,
            "description": description,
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
        if board.walk is not None and (not self.introduced or self.walk.quiet(board.walk, now)):
            return None
        if board.time_left is not None and board.time_left < 0.5:
            return None  # no answer comes in time
        if self._decided or not board.lives:
            return None  # the hack ends in a second, or the ship starts again
        situation = self._situation(board)
        if not self._fights(situation) and not self._in_arena():
            return None if self.asked else self._way_due(board, now, speaking)
        if self.unguarded_since is not None and now - self.unguarded_since < SHIELD_SECONDS:
            return None  # the shield may be about to fall
        idle = self.order is None or self._done(board)
        attacks = isinstance(self.order, HackAttack) and self._follows(board)
        shielded = attacks and self.order.target in situation.kinds - situation.open
        no_damage = attacks and (board.no_damage_for or 0) >= (
            SHIELDED_SECONDS if shielded else
            ARMOURED_SECONDS if self.order.target == "armoured" else NO_DAMAGE_SECONDS)
        in_vain = no_damage and not self.credits  # there it is often far to the next name
        # Some arenas send the next enemies only when the ship flies on.
        stands = ((idle or in_vain) and self.seen is not None
                  and self.unguarded_since is not None and not self.credits)
        if board.walk is None and not situation.open and not stands and (
                self.seen or not situation.kinds or now - self.opened_at < ARRIVAL_SECONDS):
            return None  # nothing to decide while every enemy is shielded
        # Nothing is left of the kind she named, or it was not there yet. The ship attacks the
        # next one that comes.
        waits = idle and self.credits and isinstance(self.order, HackAttack)
        # She knew that when she gave the order, so there is no hurry to ask again.
        chosen = (waits and self.seen is not None and self.order.target not in self.seen.kinds
                  and now - self.answered_at < REPEAT_SECONDS)
        # Her order attacks the only kind that is left in an arena. A life or a shield less gives
        # her nothing else to choose, and such a hack is mostly over before she has answered.
        settled = (board.walk is None and not self.credits and not idle
                   and isinstance(self.order, HackAttack)
                   and situation.kinds == {self.order.target})
        changed = self.seen is None or not settled and self.seen.changed(situation)
        if self.asked:
            if idle and not chosen or changed or in_vain and self.waiting:
                self._withdraw()  # to ask again without waiting
            return None
        soon = self._soon_done(board, situation)
        ahead = soon and not self.asked_ahead
        if not (idle and not chosen or changed or ahead or in_vain or self.again
                or now - self.answered_at >= (
                CREDITS_REPEAT_SECONDS if self.credits else REPEAT_SECONDS)):
            return None
        # A target that the ship cannot hurt is no better than no order.
        urgent = idle or changed or in_vain or (
            isinstance(self.order, HackAttack) and self.order.target not in situation.open)
        if speaking and not (urgent or ahead):
            return None  # the ship has something to do until she has finished
        self.waiting = speaking and not urgent
        # She may talk about the board when it starts. Later questions come often.
        silent = self.seen is not None
        names = self._ask(situation, now)
        self.asked_ahead = soon
        # An order that leads to nothing would never end, so her answer replaces it.
        self.after_this = (soon and not idle and not changed and not no_damage
                           and board.walk is None)
        lines = [self.describe(board)]
        if board.walk is not None:
            self.walk.ask(board.walk)
            if not self._fights(situation):
                lines.append(phrase("forces.hack_walk.nobody"))
            elif self.unguarded_since is not None:
                lines.append(phrase("forces.hack_walk.guards"))
            lines += self.walk.describe(board)
        if no_damage:
            lines.append(phrase("forces.hack_orders.shield", target=self.order.target) if shielded
                         else phrase("forces.hack_orders.no_damage", target=self.order.target,
                                     seconds=int(board.no_damage_for)))
        lines.append(phrase("forces.credits_orders.waits", order=self._written(self.order),
                            target=self.order.target) if waits
                     else self._last_order(board, idle))
        if self.next is not None and not idle:
            lines.append(phrase("forces.hack_orders.next", order=self._written(self.next)))
        # A board of a hack lasts 10 to 20 s, so there she cuts short what she is saying for what
        # is urgent.
        if self.credits:
            query = phrase("forces.credits_orders.after" if self.after_this
                           else "forces.credits_orders.query")
        else:
            query = phrase("forces.hack_orders.after" if self.after_this
                           else "forces.hack_orders.query")
        if self.next is not None and not idle and self._replaces(situation):
            query += phrase("forces.hack_orders.replaces")
        return Force("credits shooter" if self.credits else "hacking minigame", query,
                     "high" if urgent and not self.credits else "medium", silent, names,
                     state="\n".join(lines), spaced=False)

    def _replaces(self, situation: Situation) -> bool:
        """Whether every answer takes the place of both of her orders at once. In the credits one
        for a kind that is not on the board waits, as does one for a shielded kind while the ship
        attacks another."""
        now = situation.open if (isinstance(self.order, HackAttack)
                                 and self.order.target in situation.open) else situation.kinds
        return not self.after_this and set(self._offered_targets()) <= now

    def _ask(self, situation: Situation, now: float) -> tuple[str, ...]:
        """Take note of a question, and return the names of the actions for it."""
        self.seen, self.asked_at = situation, now
        self.again = self.returned = self.after_this = False
        self.arena, self.offered = self._in_arena(), self._actions()
        return tuple(action["name"] for action in self.offered)

    def _way_due(self, board: HackBoard, now: float, speaking: bool) -> Force | None:
        """The same in a space with ways, with nothing but blocks to attack."""
        opening = isinstance(self.order, HackOpen)
        idle = (self.order is None or self._done(board)
                or opening and self.order.node not in self.walk.names)
        returned = self.returned
        still = self.walk.still(board.ship, now)
        if not self.walk.due(board.walk, now, idle=idle or returned, opening=opening,
                             again=self.again, speaking=speaking and not returned,
                             stuck_for=min(still, now - self.answered_at)
                             if self.order else 0.0):
            return None
        silent = self.seen is not None
        names = self._ask(self._situation(board), now)
        lines = [*self.walk.describe(board), *self._enemies(board),
                 self._last_order(board, idle)]
        if board.time_left is not None:
            lines.insert(0, phrase("forces.hack_walk.time", seconds=round(board.time_left)))
        return Force("hacking minigame", phrase("forces.hack_orders.query"),
                     "high" if returned else "medium", silent, names,
                     state="\n".join(lines), spaced=False)

    def _last_order(self, board: HackBoard, idle: bool) -> str:
        if self.order is None:
            return phrase("forces.hack_orders.no_order")
        if idle:
            return phrase("forces.hack_orders.cut_short" if board.walk and board.walk.cut_short
                          else "forces.hack_orders.order_done")
        return phrase("forces.hack_orders.order", order=self._written(self.order))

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
        return (isinstance(self.order, HackAttack) and self.next is None
                and self.order.target not in ("core", "eve")
                and self.order.target in situation.open and len(situation.kinds) > 1
                and sum(enemy.kind == self.order.target for enemy in board.enemies) <= FEW)

    def _targets(self, board: HackBoard) -> list[HackEnemy]:
        """What an order can name. Missiles fly on after the last core is destroyed. On a way the
        ship shoots the blocks that stand in it by itself, and the others are nothing to her. In an
        arena she can name them only while nothing else can be hurt: models took them for the
        guards of the core and shot nothing else."""
        targets = [enemy for enemy in board.enemies if enemy.kind in self.targets]
        if not self._in_arena() or any(
                enemy.kind != "block" and self._open_to_shots(enemy) for enemy in targets):
            return [enemy for enemy in targets if enemy.kind != "block"]
        return targets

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
    def _guards_unseen(board: HackBoard) -> bool:
        """Whether every core is shielded and no other enemy is known. An arena can be empty too."""
        enemies = [enemy for enemy in board.enemies if enemy.kind != "block"]
        return bool(enemies or board.walk is None) and all(
            enemy.kind == "core" and not enemy.open for enemy in enemies)

    @staticmethod
    def _fights(situation: Situation) -> bool:
        """Blocks alone do nothing to the ship."""
        return bool(situation.kinds - {"block"})

    def _written(self, order: HackEntry) -> str:
        if isinstance(order, HackGo | HackOpen):
            return self.walk.written
        if isinstance(order, HackMove):
            return phrase("forces.hack_orders.move", place=order.target)
        return phrase("forces.hack_orders.attack", target=order.target, tactic=order.tactic)

    def describe(self, board: HackBoard) -> str:
        """What is on the board, and nothing about what to do with it."""
        left = "" if board.time_left is None else phrase(
            "forces.hack_orders.time", seconds=round(board.time_left))
        if board.helpers:
            left = plural("forces.credits_orders.helpers", board.helpers, count=board.helpers)
        return "\n".join([plural("forces.hack_orders.ship", board.lives, lives=board.lives,
                                 left=left), *self._enemies(board)])

    def _enemies(self, board: HackBoard) -> list[str]:
        """A line for each kind that an order can name."""
        lines = []
        kinds: dict[str, list[HackEnemy]] = {}
        # By distance. A small model tends to pick from the top.
        targets = self._targets(board)
        for enemy in sorted(targets, key=lambda enemy: (
                not enemy.in_sight, self._distance(board, enemy))):
            kinds.setdefault(enemy.kind, []).append(enemy)
        separator = phrase("forces.hack_orders.separator")
        for kind, group in kinds.items():
            facts = [phrase("forces.hack_orders.nearest" if group[0].in_sight else
                            "forces.hack_orders.last_seen",
                            metres=round(self._distance(board, group[0])),
                            direction=direction(group[0].x - board.ship.x,
                                                group[0].z - board.ship.z))]
            shielded = sum(not self._open_to_shots(enemy) for enemy in group)
            if shielded == len(group):
                facts.append(phrase("forces.hack_orders.shielded"))
            elif shielded:
                facts.append(phrase("forces.hack_orders.some_shielded", count=shielded))
            if kind == "armoured":
                facts.append(phrase("forces.hack_orders.armoured"))
            words = phrases("forces.hack_orders.trait")
            for trait in dict.fromkeys(trait for enemy in group for trait in enemy.traits):
                facts.append(words.get(trait) or clean(trait, 40))
            if group[0].wall_between:
                facts.append(phrase("forces.hack_orders.behind_wall"))
            elif group[0].blocks_between and kind != "block":
                facts.append(phrase("forces.hack_orders.behind_blocks"))
            lines.append(phrase("forces.hack_orders.row", kind=kind, count=len(group),
                                facts=separator.join(facts)))
        return lines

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
        walking = self.board is not None and not self._in_arena()
        after_this = self.asked and self.after_this
        self.unreadable(now)  # until it turns out to be one
        if name == OPEN:
            if not isinstance(args.get("node"), str):
                raise ValueError("Unknown node.")
            order = None
        elif name == MOVE:
            if args.get("place") not in PLACES:
                raise ValueError("Unknown place.")
            order = HackMove(target=args["place"])
        else:
            if args.get("target") not in self.targets or args.get("tactic") not in self._tactics():
                raise ValueError("Unknown target or tactic.")
            order = HackAttack(target=args["target"], tactic=args["tactic"])
        if self.board is None or self.absent or not self.flyable or self.over or self._decided:
            if self.last is not None and (self.board is None or not self.over):
                # The hack goes on: the ship is on its way into an arena or out of it.
                return Outcome(False, phrase("results.hack_walk.not_now"))
            return Outcome(False, phrase("results.credits_orders.over" if self.credits
                                         else "results.hack_orders.over"))
        if self.board.taken:
            return Outcome(False, phrase("results.hack_orders.taken", Human=sentence(self.human)))
        if name == MOVE and self.arena == walking:  # the ship was shut in or freed since
            self.answered_at = float("-inf")
            return Outcome(False, phrase("results.hack_walk.free" if walking else
                                         "results.hack_walk.shut"))
        if name == OPEN or walking and name == MOVE:
            return self._way_answer(name, args)
        situation = self._situation(self.board)
        gone = isinstance(order, HackAttack) and order.target not in situation.kinds
        if gone and not self.credits:
            self.answered_at = float("-inf")  # the board has changed, so she is asked at once
            if any(enemy.kind == order.target == "block" for enemy in self.board.enemies):
                text = phrase("results.hack_orders.blocks")
                if situation.open:
                    text += phrase("results.hack_orders.open", targets=phrase(
                        "forces.hack_orders.separator").join(sorted(situation.open)))
                return Outcome(False, text)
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

    def _way_answer(self, name: str, args: dict) -> Outcome:
        """The same in a space with ways."""
        order = self.walk.open(args["node"]) if name == OPEN else self.walk.go(args["place"])
        if order is None:
            self.answered_at = float("-inf")
            return Outcome(False, phrase("results.hack_walk.no_node", node=clean(args["node"], 40))
                           if name == OPEN else
                           phrase("results.hack_walk.no_way", side=args["place"]))
        self.again = False
        self._give(order)
        return Outcome(True, phrase("results.hack_orders.done"))
