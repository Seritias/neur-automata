"""A hack of the story that is larger than one arena: which way the ship takes, which node it opens.

The adapter knows the ways and flies them. Here is what Neuro is told of them, when she is asked,
and what her answer means. A way has an ID that she never sees: she names the side it leads to.
"""

import math

from .models import PLACES, HackBoard, HackGo, HackNode, HackOpen, HackWalk, HackWay, Point
from .neuro_text import phrase

# With nothing to fight a question waits until she has stopped speaking, for at most this long.
SPEECH_SECONDS = 8.0
# A node that opens is mostly followed by a text window, which comes up after a moment. After a
# document comes a second window with what was found.
OPENED_SECONDS = 1.5
# She is asked again when the ship has got no farther than this for this long.
STUCK_METRES = 6.0
STUCK_SECONDS = 20.0
# When every way closes, she hears it from the question that mostly follows at once. Without one
# she is told after this long.
SHUT_SECONDS = 1.0


def direction(dx: float, dz: float) -> str:
    """One of the eight directions, for x to the east and z to the north."""
    return PLACES[round(math.atan2(dx, dz) / (math.pi / 4)) % 8]


class Walk:
    """One such space, from its start to its end."""

    def __init__(self) -> None:
        self.names: dict[int, str] = {}  # of the nodes that wait, by the order they were seen in
        self.given: dict[int, str] = {}  # of all
        self.offered = HackWalk()  # what her answer goes by
        self.shut = False  # as far as she knows
        self.shut_since: float | None = None
        self.asked_ways: set[int] = set()
        self.asked_nodes: set[int] = set()
        self.opened_at = self.held_since = float("-inf")
        self.written = ""  # her order, in the words of the state
        self.left_from: Point | None = None  # where the ship was when it last got farther
        self.left_at = float("-inf")

    def observe(self, walk: HackWalk, now: float, *, asked: bool) -> list[str]:
        """Take over what the picture shows, and return the news."""
        waiting = {node.id for node in walk.nodes}
        gone = [self.names.pop(id) for id in list(self.names) if id not in waiting]
        for node in walk.nodes:
            self.names[node.id] = self.given.setdefault(node.id, f"node-{len(self.given) + 1}")
        if gone:
            self.opened_at = now
        if not asked:
            self.offered = walk
        news = [phrase("context.hack_walk.opened", node=name) for name in gone]
        if not walk.shut:
            self.shut_since = None
        elif self.shut_since is None:
            self.shut_since = now
        if self.shut and not walk.shut:
            self.shut = False
            news.append(phrase("context.hack_walk.free"))
        elif walk.shut and not self.shut and now - self.shut_since >= SHUT_SECONDS:
            self.shut = True
            news.append(phrase("context.hack_walk.shut"))
        return news

    def window(self, now: float) -> None:
        """A text window is open."""
        self.opened_at = now

    def back(self) -> None:
        """The ship was put back. For a moment there was no board, which was no text window."""
        self.opened_at = float("-inf")

    def fields(self, walk: HackWalk) -> tuple[list[str], list[str]]:
        """The sides and the nodes that she can name."""
        return ([way.side for way in walk.ways if way.free],
                [self.names[node.id] for node in walk.nodes if node.in_reach])

    def quiet(self, walk: HackWalk, now: float) -> bool:
        """Whether a text window is open or may come up in a moment, or a fight may start."""
        if walk.text_open or walk.arriving or now - self.opened_at < OPENED_SECONDS:
            self.held_since = float("-inf")
            return True
        return False

    def still(self, ship: Point, now: float) -> float:
        """For how long the ship has got no farther. A long way through blocks takes a while, and
        a question in the middle of it only turned the ship round."""
        old = self.left_from
        if old is None or math.hypot(ship.x - old.x, ship.z - old.z) > STUCK_METRES:
            self.left_from, self.left_at = ship, now
        return now - self.left_at

    def due(self, walk: HackWalk, now: float, *, idle: bool, opening: bool, again: bool,
            speaking: bool, stuck_for: float) -> bool:
        """Whether there is something to decide. The ship flies on with her order meanwhile, and
        while that is to open a node nothing on the way there is a question."""
        news = not opening and (
            again
            or walk.fork is not None and {way.id for way in walk.ways} != self.asked_ways
            or not {node.id for node in walk.nodes} <= self.asked_nodes
        )
        if not any(self.fields(walk)) or not (idle or news or stuck_for >= STUCK_SECONDS):
            self.held_since = float("-inf")
            return False
        if speaking:
            if self.held_since == float("-inf"):
                self.held_since = now
            if now - self.held_since < SPEECH_SECONDS:
                return False
        self.held_since = float("-inf")
        self.ask(walk)
        return True

    def ask(self, walk: HackWalk) -> None:
        """Take note of what a question is about."""
        self.offered = walk
        self.asked_ways = {way.id for way in walk.ways}
        self.asked_nodes = {node.id for node in walk.nodes}

    def describe(self, board: HackBoard) -> list[str]:
        """What the picture shows, and nothing about what a way or a node holds."""
        walk = board.walk
        # Next to a new way the ones farther back only led small models to and fro. One behind
        # blocks that the ship can shoot is new too.
        visited = all(way.state != "new" and not way.can_open for way in walk.ways)
        ways = phrase("forces.hack_orders.separator").join(
            self._way(way, visited) for way in walk.ways)
        # The scene also starts at a place with one way, which is new then. Ahead of the ship such a
        # place is a dead end, though the one way from there can be new when it comes by another.
        # The ship stops at its near end, and is not told that it is at the end of the way while a
        # node farther in still waits.
        dead_end = len(walk.ways) == 1 and (
            walk.fork is not None or visited and not walk.node_here)
        if walk.shut:
            self.shut = True
            lines = [phrase("forces.hack_walk.shut")]
        elif walk.fork is None:
            lines = [phrase("forces.hack_walk.dead_end_here" if dead_end else
                            "forces.hack_walk.here", ways=ways)]
        elif len(walk.ways) == 2:
            lines = [phrase("forces.hack_walk.node_ahead", ways=ways)]
        else:
            lines = [phrase("forces.hack_walk.dead_end_ahead" if dead_end else
                            "forces.hack_walk.fork_ahead",
                            ways=ways, place=self._place(board, walk.fork)
                            if walk.to_fork is None else
                            phrase("forces.hack_walk.ahead", metres=round(walk.to_fork)))]
        if walk.red_blocks:
            near = min(walk.red_blocks,
                       key=lambda at: math.hypot(at.x - board.ship.x, at.z - board.ship.z))
            lines.append(phrase("forces.hack_walk.red_blocks", count=len(walk.red_blocks),
                                place=self._place(board, near)))
        for node in sorted(walk.nodes, key=lambda node: self._distance(board, node)
                           if node.metres is None else node.metres):
            if not node.in_reach:
                continue
            place = self._place(board, node) if node.metres is None else phrase(
                "forces.hack_walk.to_fly", metres=round(node.metres),
                direction=direction(node.x - board.ship.x, node.z - board.ship.z))
            lines.append(
                phrase("forces.hack_walk.node", node=self.names[node.id], place=place)
                if node.in_sight else
                phrase("forces.hack_walk.unseen", node=self.names[node.id], place=place))
        return lines

    def _way(self, way: HackWay, visited: bool) -> str:
        """A side, and what the picture has shown of the way there."""
        length = "" if way.metres is None else phrase(
            "forces.hack_walk.length", metres=round(way.metres))
        if way.state == "new":
            end = (phrase("forces.hack_walk.fork") if way.fork
                   else self.names.get(way.node) if way.node is not None else None)
            return phrase("forces.hack_walk.ends_at", side=way.side, end=end,
                          length=length) if end else way.side
        if way.state == "blocked":
            return phrase("forces.hack_walk.can_open" if way.can_open else
                          "forces.hack_walk.blocked", side=way.side)
        return phrase("forces.hack_walk.dead_end" if way.state == "dead-end" else
                      "forces.hack_walk.leads_on" if way.leads_on and visited else
                      "forces.hack_walk.flown", side=way.side, length=length)

    @staticmethod
    def _distance(board: HackBoard, at: Point | HackNode) -> float:
        return math.hypot(at.x - board.ship.x, at.z - board.ship.z)

    def _place(self, board: HackBoard, at: Point | HackNode) -> str:
        """In a straight line."""
        return phrase("forces.hack_orders.nearest", metres=round(self._distance(board, at)),
                      direction=direction(at.x - board.ship.x, at.z - board.ship.z))

    def go(self, side: str) -> HackGo | None:
        """The order for the way that leads to this side, if there is one."""
        way = next((way for way in self.offered.ways
                    if way.side == side and way.free), None)
        if way is None:
            return None
        self.written = phrase("forces.hack_orders.move", place=side)
        return HackGo(way=way.id)

    def open(self, name: str) -> HackOpen | None:
        """The order for this node, while it waits."""
        id = next((id for id, given in self.names.items() if given == name), None)
        if id is None:
            return None
        self.written = phrase("forces.hack_walk.open", node=name)
        return HackOpen(node=id)
