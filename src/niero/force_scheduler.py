from .world import EncounterStarted, Event, GameStarted, PlayerHurt, notable

# Requests are always at least this far apart, and from her last action.
MIN_SPACING_SECONDS = 8.0
# A notable fight can ask again for a decision, at most this often.
NOTABLE_COOLDOWN_SECONDS = 180.0
# A trigger that could not be sent in time is dropped instead of arriving late.
TRIGGER_TTL_SECONDS = 10.0
# A rescue request is urgent; it only keeps clear of her very last action.
RESCUE_SPACING_SECONDS = 2.0
# The start-of-game request may wait out an opening cutscene or menu.
START_TTL_SECONDS = 120.0
# The SDK has no force cancellation. A later force replaces an unanswered one.
PENDING_TIMEOUT_SECONDS = 60.0


class ForceScheduler:
    """One outstanding SDK force, sent only when a decision actually helps.

    By default Neuro is asked once when the game starts and she has no order
    (again at the first fight if she still has none), and when a notable fight
    starts (a boss, or four or more hostiles) at most every few minutes.
    Standing orders cover everything in between.
    """

    def __init__(self, notable_cooldown: float = NOTABLE_COOLDOWN_SECONDS):
        self.notable_cooldown = notable_cooldown
        self.pending = False
        self.last_force = float("-inf")
        self.last_action = float("-inf")
        self.last_notable = float("-inf")
        self.trigger: tuple[float, str] | None = None

    def observe(
        self, events: list[Event], now: float, *, has_order: bool, support_ready: bool = False
    ) -> None:
        for event in events:
            if isinstance(event, PlayerHurt) and event.critical and support_ready:
                # A ready Repair or shield can save the android right now.
                self.trigger = (now, "rescue")
                continue
            if isinstance(event, GameStarted) and not has_order:
                self.trigger = (now, "start")
            if not isinstance(event, EncounterStarted):
                continue
            big = len(event.hostiles) >= 4 or any(notable(e) for e in event.hostiles)
            if not has_order:
                self.trigger = (now, "first")
            elif big and now - self.last_notable >= self.notable_cooldown:
                self.trigger = (now, "notable")

    def due(self, now: float, interval: float | None, *, in_combat: bool) -> str | None:
        """Return why a force should be sent now, or None."""
        if self.pending and now - self.last_force >= PENDING_TIMEOUT_SECONDS:
            self.pending = False
        if self.pending or interval == 0:
            return None
        spacing = now - max(self.last_force, self.last_action)
        if interval is not None:
            return "periodic" if spacing >= interval else None
        if self.trigger is None:
            return None
        at, reason = self.trigger
        ttl = START_TTL_SECONDS if reason == "start" else TRIGGER_TTL_SECONDS
        if now - at > ttl or (not in_combat and reason not in ("start", "rescue")):
            self.trigger = None
            return None
        minimum = RESCUE_SPACING_SECONDS if reason == "rescue" else MIN_SPACING_SECONDS
        return reason if spacing >= minimum else None

    def sending(self, now: float, reason: str):
        # Set before awaiting the websocket send; receive may process a reply while it yields.
        self.pending = True
        self.last_force = now
        self.trigger = None
        if reason == "notable":
            self.last_notable = now

    def succeeded(self, now: float):
        self.pending = False
        self.last_action = now
        self.trigger = None

    def reset_connection(self):
        self.pending = False
        self.trigger = None
