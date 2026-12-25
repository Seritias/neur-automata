"""When Neuro is told that the human pressed a Pod button that is hers."""

from .controller import Controller
from .models import LostPresses, Snapshot
from .world import ButtonPressed

# Presses of the program button this close together are one burst, told in one line. The
# line comes this long after the last of them, or after BURST_LIMIT_SECONDS of hammering.
BURST_SECONDS = 1.0
BURST_LIMIT_SECONDS = 2.5
# No further line for this long. In the recordings, nine in ten actions that followed a
# message Neuro's side may react to came within 24 s of it.
PROGRAM_QUIET_SECONDS = 30.0
# A program of hers answers the presses before it and those just after it.
ANSWERED_SECONDS = 5.0
# The gun usually goes on a few seconds into a fight. Then the press is no news.
FIRE_WAIT_SECONDS = 3.0
FIRE_QUIET_SECONDS = 60.0


class PodButtons:
    """Turns the adapter's count of presses into few events."""

    def __init__(self):
        self.session: str | None = None
        self.counted: LostPresses | None = None
        # The burst of the program button that is not told yet.
        self.burst = 0
        self.burst_began = self.burst_last = 0.0
        self.program_quiet_until = float("-inf")
        self.program_nonce: int | None = None  # of her last request that was seen here
        # The fire button: a press that is not told yet, and whether this fight had its line.
        self.fire_at: float | None = None
        self.fire_told = False
        self.fire_quiet_until = float("-inf")

    def observe(
        self, snapshot: Snapshot, now: float, controller: Controller, *, fighting: bool
    ) -> list[ButtonPressed]:
        program, fire = self._new_presses(snapshot)
        if snapshot.fishing is not None:
            program = 0  # the button casts and reels in there, and fires no program
        return (
            self._program(program, now, controller)
            + self._fire(fire, now, gun_on=controller.gun_on, fighting=fighting)
        )

    def _new_presses(self, snapshot: Snapshot) -> tuple[int, int]:
        """The presses since the snapshot before. A connection starts with none."""
        before, self.counted = self.counted, snapshot.lost_presses
        if snapshot.session != self.session:
            self.session, before = snapshot.session, None
            self.burst, self.fire_at = 0, None
        if before is None or self.counted is None:
            return 0, 0
        return (max(0, self.counted.program - before.program),
                max(0, self.counted.fire - before.fire))

    def _program(self, presses: int, now: float, controller: Controller) -> list[ButtonPressed]:
        asked = self.program_nonce not in (None, controller.program_nonce)
        self.program_nonce = controller.program_nonce
        if asked or controller.program_requested or controller.due:
            self.burst = 0
            self.program_quiet_until = max(self.program_quiet_until, now + ANSWERED_SECONDS)
            return []
        if presses and now >= self.program_quiet_until:
            if not self.burst:
                self.burst_began = now
            self.burst += presses
            self.burst_last = now
        if not self.burst or (now - self.burst_last < BURST_SECONDS
                              and now - self.burst_began < BURST_LIMIT_SECONDS):
            return []
        told, self.burst = ButtonPressed("program", self.burst), 0
        self.program_quiet_until = now + PROGRAM_QUIET_SECONDS
        return [told]

    def _fire(
        self, presses: int, now: float, *, gun_on: bool, fighting: bool
    ) -> list[ButtonPressed]:
        if not fighting:
            self.fire_told = False
        if gun_on or not fighting:
            self.fire_at = None
            return []
        if self.fire_told or now < self.fire_quiet_until:
            return []
        if presses and self.fire_at is None:
            self.fire_at = now
        if self.fire_at is None or now - self.fire_at < FIRE_WAIT_SECONDS:
            return []
        self.fire_at, self.fire_told = None, True
        self.fire_quiet_until = now + FIRE_QUIET_SECONDS
        return [ButtonPressed("fire")]
