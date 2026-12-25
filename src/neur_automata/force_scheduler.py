from .world import Event, PlayerHurt

# A trigger that could not be sent in time is dropped instead of arriving late.
TRIGGER_TTL_SECONDS = 10.0
# A rescue request is urgent; it only keeps clear of her last action and the last force.
SPACING_SECONDS = 2.0


class ForceScheduler:
    """One outstanding SDK force: the rescue request.

    Neuro is asked when the android drops into danger while a program that
    protects or heals it is ready. Nothing else forces a decision.
    """

    def __init__(self):
        self.pending = False
        self.last_force = float("-inf")
        self.last_action = float("-inf")
        # When the android dropped into danger, until the request is sent or dropped.
        self.trigger: float | None = None

    def observe(self, events: list[Event], now: float, *, support_ready: bool) -> None:
        if support_ready and any(isinstance(e, PlayerHurt) and e.critical for e in events):
            # A ready Repair or shield can save the android right now.
            self.trigger = now

    def due(self, now: float) -> bool:
        """Whether the rescue request should be sent now."""
        # A later force queues behind an unanswered one, which Neuro still answers late.
        if self.pending or self.trigger is None:
            return False
        if now - self.trigger > TRIGGER_TTL_SECONDS:
            self.trigger = None
            return False
        return now - max(self.last_force, self.last_action) >= SPACING_SECONDS

    def sending(self, now: float):
        # Set before awaiting the websocket send; receive may process a reply while it yields.
        self.pending = True
        self.last_force = now
        self.trigger = None

    def succeeded(self, now: float):
        self.pending = False
        self.last_action = now
        self.trigger = None

    def reset_connection(self):
        self.pending = False
        self.trigger = None
