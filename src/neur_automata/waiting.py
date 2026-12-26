"""When a program or a recovery item that Neuro asks for waits instead of being refused."""

from dataclasses import dataclass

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


@dataclass
class Waiting:
    """A program with its charge, or the size of an item, that she has asked for."""

    what: int | str
    # The seconds of play in which it must be carried out. A hold takes none of them.
    patience: float
    # The same for the time without anything to aim at, which `patience` leaves out.
    target_patience: float = TARGET_SECONDS
    interrupted: int = 0


def waiting(what: int | str, cooldown_left: float) -> Waiting:
    return Waiting(what, cooldown_left + WAIT_GRACE_SECONDS)
