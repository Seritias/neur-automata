"""When a program or a recovery item that Neuro asks for waits instead of being refused, and
when the game keeps something locked for so long that she is no longer offered it."""

from dataclasses import dataclass
from math import inf

from .models import Snapshot

# A program with no more than this left of its cooldown is accepted, and fired once the
# cooldown is over.
WAIT_SECONDS = 10.0
# How long that may then take, for example because the android lies on the ground.
WAIT_GRACE_SECONDS = 5.0
# How long a program that is aimed at her target waits for one that the Pod can hit.
TARGET_SECONDS = 30.0
# How often a program that something interrupts, such as a pause during its charge, is asked
# for again before she is told that it did not fire.
INTERRUPTIONS = 3
# What she asks for in one of these is carried out when play goes on.
HELD_MODES = ("paused", "menu", "cutscene", "hacking", "controlling")
# After this many seconds of play in which the game did not take something, it is taken to keep
# it locked: recovery items from Simone's first hacking attack to the end of the fight, for
# example. After a self-destruct or a load it takes them again sooner.
LOCKED_SECONDS = 15.0
# The most that one snapshot adds to that. After a gap in the snapshots nobody knows what the
# game allowed meanwhile.
STEP_SECONDS = 1.0


@dataclass
class Waiting:
    """A program with its charge, or the size of an item, that she has asked for."""

    what: int | str
    # The seconds of play in which it must be carried out. A hold takes none of them.
    patience: float
    # The same for the time without anything to aim at, which `patience` leaves out.
    target_patience: float = TARGET_SECONDS
    interrupted: int = 0


class Lock:
    """Whether the game keeps something locked, and not just for a moment."""

    def __init__(self, *play: str) -> None:
        self.play = play  # the modes in which the game could take it
        self.reset()

    def reset(self) -> None:
        # The seconds of play since the game last took it, and in which session. A new
        # session or a closed game starts the count again.
        self.seconds = 0.0
        self.now = -inf
        self.in_play = False
        # A death or a load has come since, after which the game may take it again.
        self.interrupted = False
        self.session = ""

    @property
    def closed(self) -> bool:
        return self.seconds >= LOCKED_SECONDS

    def observe(self, snapshot: Snapshot, now: float, taken: bool) -> None:
        """`taken`: whether the game would take it in this snapshot."""
        in_play = snapshot.mode in self.play
        if not (in_play or snapshot.mode in HELD_MODES):
            self.interrupted = True
        if taken or snapshot.session != self.session or in_play and self.interrupted:
            self.seconds, self.interrupted = 0.0, False
        elif in_play and self.in_play:
            self.seconds += min(max(0.0, now - self.now), STEP_SECONDS)
        self.in_play, self.session = in_play, snapshot.session
        self.now = max(now, self.now)


def waiting(what: int | str, cooldown_left: float) -> Waiting:
    return Waiting(what, cooldown_left + WAIT_GRACE_SECONDS)
