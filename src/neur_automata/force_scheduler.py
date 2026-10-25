from .world import (
    Barrage,
    EncounterStarted,
    Event,
    GameStarted,
    PlayerHurt,
    Reinforcements,
    notable,
)

# Requests are always at least this far apart, and from her last action.
MIN_SPACING_SECONDS = 8.0
# A notable fight can ask again for a decision, at most this often.
NOTABLE_COOLDOWN_SECONDS = 180.0
# A barrage she could have the Pod shoot down asks once per fight, at most this often.
BARRAGE_COOLDOWN_SECONDS = 180.0
# A trigger that could not be sent in time is dropped instead of arriving late.
TRIGGER_TTL_SECONDS = 10.0
# A rescue request is urgent; it only keeps clear of her very last action.
RESCUE_SPACING_SECONDS = 2.0
# The start-of-game request may wait out an opening cutscene or menu.
START_TTL_SECONDS = 120.0


class ForceScheduler:
    """One outstanding SDK force, sent only when a decision actually helps.

    Neuro is asked once when the game starts and she has no order
    (again at the first fight if she still has none), and when a notable fight
    starts or grows that big (a boss, or four or more hostiles) at most every
    few minutes, once per fight. A hostile under the game's boss bar is always
    asked about, once. A barrage the Pod could shoot down, while her orders
    don't, asks once per fight and at most every few minutes.
    Standing orders cover everything in between.
    """

    def __init__(self):
        self.pending = False
        self.last_force = float("-inf")
        self.last_action = float("-inf")
        self.last_notable = float("-inf")
        self.last_barrage = float("-inf")
        self.trigger: tuple[float, str] | None = None
        # Hostiles seen in the current fight, and whether it has asked as notable.
        self.fight_size = 0
        self.fight_asked = False
        self.barrage_asked = False
        # The last boss asked about. A boss skips the cooldown, since a set-piece
        # machine can use it up just before the real boss fight.
        self.last_boss: str | None = None

    def observe(
        self,
        events: list[Event],
        now: float,
        *,
        has_order: bool,
        support_ready: bool = False,
        shoots_down_fire: bool = False,
    ) -> None:
        for event in events:
            if isinstance(event, Barrage):
                # An earlier trigger already asks for her orders; a barrage never replaces it.
                if (not shoots_down_fire and not self.barrage_asked and self.trigger is None
                        and now - self.last_barrage >= BARRAGE_COOLDOWN_SECONDS):
                    self.trigger = (now, "barrage")
                    self.barrage_asked = True
                continue
            if isinstance(event, PlayerHurt) and event.critical and support_ready:
                # A ready Repair or shield can save the android right now.
                self.trigger = (now, "rescue")
                continue
            if isinstance(event, GameStarted) and not has_order:
                self.trigger = (now, "start")
            if isinstance(event, EncounterStarted):
                self.fight_size = 0
                self.fight_asked = self.barrage_asked = False
                if not has_order:
                    self.trigger = (now, "first")
            elif not isinstance(event, Reinforcements):
                continue
            self.fight_size += len(event.hostiles)
            big = self.fight_size >= 4 or any(notable(e) for e in event.hostiles)
            boss = next((e.id for e in event.hostiles if e.boss), None)
            new_boss = boss is not None and boss != self.last_boss
            cooled = now - self.last_notable >= NOTABLE_COOLDOWN_SECONDS
            if has_order and (new_boss or (big and not self.fight_asked and cooled)):
                self.trigger = (now, "notable")
                self.fight_asked = True
                if new_boss:
                    self.last_boss = boss

    def due(self, now: float, *, in_combat: bool) -> str | None:
        """Return why a force should be sent now, or None."""
        # A later force queues behind an unanswered one, which Neuro still answers late.
        if self.pending or self.trigger is None:
            return None
        spacing = now - max(self.last_force, self.last_action)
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
        elif reason == "barrage":
            self.last_barrage = now

    def succeeded(self, now: float):
        self.pending = False
        self.last_action = now
        self.trigger = None

    def reset_connection(self):
        self.pending = False
        self.trigger = None
