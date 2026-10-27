from collections.abc import Callable
from dataclasses import dataclass

from .models import STRATEGIES, Capabilities, Control, Enemy, Snapshot, Strategy
from .world import (
    Destroyed,
    FocusEnded,
    ShotsMissing,
    automatic_targets,
    display_name,
    hostile,
    hostiles,
    shootable,
)

# How long a focus survives its target leaving the snapshot without being destroyed.
FOCUS_GRACE_SECONDS = 2.0
RECENT_TARGET_SECONDS = 3.0
NO_HIT_SECONDS = 8.0
SKIP_UNREACHABLE_SECONDS = 20.0

DESCRIPTIONS = {
    "hold": "The Pod holds fire.",
    "assist": "The Pod shoots what {human} is locked onto, otherwise the nearest hostile.",
    "nearest": "The Pod shoots the nearest hostile.",
    "protect": "The Pod shoots hostiles attacking {player} first.",
    "weakest": "The Pod shoots the hostile with the least HP first.",
    "biggest": "The Pod shoots the boss or the toughest hostile first.",
    "revenge": "The Pod shoots whatever last hit {player}, otherwise the nearest hostile.",
}


@dataclass
class Outcome:
    success: bool
    message: str


def _label(enemy: Enemy) -> str:
    return display_name(enemy.name)


class Controller:
    """Neuro's standing order, an optional focus override and the program request.

    Orders persist for the whole bridge session. Pauses, menus, conversations,
    loading, the human's F8 override and Neuro disconnects suspend actuation
    without forgetting the order. In flight the same order runs the flight
    unit's guns, which fire where the human steers.
    """

    plans = False

    def __init__(
        self,
        *,
        provoke: bool = False,
        human: str = "the human",
        label: Callable[[Enemy], str] = _label,
    ):
        self.provoke = provoke
        self.human = human
        self.label = label
        self.strategy: Strategy = "hold"
        # owned: Neuro holds a control lease. ordered: she has given an order or
        # focus, so she also owns Pod fire (hold then means the Pod is silent).
        self.owned = False
        self.ordered = False
        self.focus: str | None = None
        self.focus_enemy: Enemy | None = None
        self.focus_provoke = False
        self.focus_missing_since: float | None = None
        self.revision = 0
        self.program_nonce = 0
        self.program_requested = False
        # Aimed programs (the Laser) are bound to the target they were requested for.
        self.program_target: str | None = None
        self.last_program_result: tuple[str, int] | None = None
        self.light: bool | None = None
        self.scope: tuple[str, str] | None = None
        self.world_caps = Capabilities()
        self.current_target: str | None = None
        # (target, its HP when the last hit landed, since when) and targets to skip until.
        self.shooting: tuple[str, int, float] | None = None
        self.intercept_seen = 0
        self.blocked: dict[str, float] = {}
        self.missed: set[str] = set()
        self.recent: dict[str, float] = {}
        # The hostile that last hit the android, for the revenge order.
        self.grudge: str | None = None

    # State -----------------------------------------------------------------

    def describe(self) -> str:
        text = self.strategy
        if self.focus_enemy is not None:
            text += f", focusing {self.label(self.focus_enemy)}"
        return text

    def awaiting_order(self) -> bool:
        """Whether Neuro has yet to give the first order that hands her Pod fire."""
        return not self.ordered

    @property
    def shoots_down_fire(self) -> bool:
        """Her orders send the Pod at enemy shots, where the adapter can intercept them.

        Protecting the android includes shooting down shots aimed at it, unless
        Neuro picked a focus target herself.
        """
        return self.strategy == "protect" and self.focus is None

    def neuro_targets(self, now: float) -> frozenset[str]:
        return frozenset(
            enemy_id for enemy_id, seen in self.recent.items()
            if now - seen <= RECENT_TARGET_SECONDS
        )

    def cancel_program(self):
        if self.program_requested:
            self.program_requested = False
            self.program_target = None
            self.revision += 1

    def _clear_focus(self):
        if self.focus is not None:
            self.focus = None
            self.focus_enemy = None
            self.focus_provoke = False
            self.focus_missing_since = None
            self.revision += 1

    def active(self, snapshot: Snapshot | None, connected: bool) -> bool:
        return bool(
            connected
            and self.owned
            and snapshot is not None
            and snapshot.mode in ("world", "flight")
            and not snapshot.human_override
            and snapshot.capabilities.fire
        )

    def observe(
        self, snapshot: Snapshot, now: float, destroyed: list[Destroyed] | None = None
    ) -> list[FocusEnded | ShotsMissing]:
        """Follow one new snapshot: drop stale focus targets and invalid program requests."""
        events: list[FocusEnded | ShotsMissing] = []
        scope = (snapshot.session, snapshot.scene or snapshot.location)
        if scope != self.scope:
            self.scope = scope
            self._clear_focus()
            self.cancel_program()
            self.recent.clear()
            self.blocked.clear()
            self.missed.clear()
            self.grudge = None
            self.shooting = None
        if snapshot.mode == "world" and snapshot.capabilities.fire:
            self.world_caps = snapshot.capabilities
        if self.focus is not None:
            killed = {event.enemy.id for event in destroyed or ()}
            row = next((e for e in snapshot.enemies if e.id == self.focus), None)
            reason = None
            if self.focus in killed or (row is not None and row.hp == 0):
                reason = "destroyed"
            elif row is None:
                if snapshot.player_hp is not None:
                    self.focus_missing_since = self.focus_missing_since or now
                    if now - self.focus_missing_since >= FOCUS_GRACE_SECONDS:
                        reason = "lost"
            else:
                self.focus_missing_since = None
                self.focus_enemy = row
                if not self.focus_provoke and row.hostile is False:
                    reason = "peaceful"
            if reason is not None:
                events.append(FocusEnded(self.focus_enemy, reason))
                self._clear_focus()
                self.cancel_program()
        if self.program_requested and (
            not snapshot.capabilities.program
            or not self.active(snapshot, True)
            or (self.program_target is not None
                and self.choose_target(snapshot) != self.program_target)
        ):
            self.cancel_program()
        for enemy_id, seen in list(self.recent.items()):
            if now - seen > RECENT_TARGET_SECONDS:
                del self.recent[enemy_id]
        events += self._reach(snapshot, now)
        return events

    def _reach(self, snapshot: Snapshot, now: float) -> list[ShotsMissing]:
        """Notice a target the Pod keeps firing at without ever hurting it.

        When the line-of-sight ray is unavailable, a machine on a lower level or
        behind a wall can soak up the whole fight.
        Standing orders skip it for a while.
        """
        for enemy_id, until in list(self.blocked.items()):
            if now >= until:
                del self.blocked[enemy_id]
        target = self.current_target
        row = next((e for e in snapshot.enemies if e.id == target), None) if target else None
        intercepted = snapshot.pod_feedback.intercept_shots != self.intercept_seen
        self.intercept_seen = snapshot.pod_feedback.intercept_shots
        if (row is None or snapshot.mode != "world" or not snapshot.pod_feedback.firing
                or intercepted or row.shielded):
            # Shots sent at enemy fire never reach the target either, and a
            # shielded target is in sight but takes no damage.
            self.shooting = None
            return []
        if self.shooting is None or self.shooting[0] != row.id or row.hp < self.shooting[1]:
            self.shooting = (row.id, row.hp, now)
            return []
        if now - self.shooting[2] < NO_HIT_SECONDS:
            return []
        self.shooting = None
        self.blocked[row.id] = now + SKIP_UNREACHABLE_SECONDS
        if row.id in self.missed:
            return []  # told once per scene; it keeps being skipped quietly
        self.missed.add(row.id)
        return [ShotsMissing(row, focus=row.id == self.focus)]

    # Actions ---------------------------------------------------------------

    def _suspension(self, snapshot: Snapshot) -> str | None:
        if snapshot.human_override:
            return f"{self.human} has manual control of the Pod right now"
        if snapshot.mode not in ("world", "flight"):
            return {
                "paused": "the game is paused",
                "menu": "a conversation or menu is open",
                "loading": "the game is loading",
                "cutscene": "a cutscene is playing",
                "hacking": "a hacking minigame is running",
                "dead": f"{snapshot.player or 'the player'} is down",
            }.get(snapshot.mode, f"the game is in {snapshot.mode} mode")
        if not snapshot.capabilities.fire:
            return "the Pod cannot fire right now"
        return None

    def program_refusal(self, snapshot: Snapshot) -> str | None:
        """Why pod_program would be refused right now, or None when Neuro can use it."""
        suspended = self._suspension(snapshot)
        if suspended:
            return f"Not now: {suspended}."
        if not snapshot.capabilities.program:
            return "The Pod has no usable program equipped right now."
        program = snapshot.program_name or "program"
        if not snapshot.program_ready or self.program_requested:
            return f"The {program} is cooling down."
        if not snapshot.program_aimed:
            return None
        if not snapshot.capabilities.independent_target:
            return f"The {program} needs a Pod that can aim independently."
        if self.choose_target(snapshot) is None:
            if self.ordered and self.strategy != "hold":
                advice = f"No hostile in range for the {program} right now. It stays ready. "
            else:
                advice = "No target. Give a standing order or use pod_focus first. "
            return advice + self._choices(snapshot, False)
        return None

    def execute(self, name: str, args: dict, snapshot: Snapshot) -> Outcome:
        player = snapshot.player or "the player"
        suspended = self._suspension(snapshot)
        if name == "pod_order":
            if set(args) != {"order"} or args["order"] not in STRATEGIES:
                return Outcome(False, "Use order " + ", ".join(STRATEGIES) + ".")
            strategy = args["order"]
            changed_target = self.focus is not None
            self.strategy = strategy
            self._clear_focus()
            self.program_requested = False
            self.program_target = None
            self.owned = self.ordered = True
            self.revision += 1
            message = f"Standing order: {strategy}. " + DESCRIPTIONS[strategy].format(
                human=self.human, player=player
            )
            if strategy == "protect" and self.world_caps.intercept:
                message += f" It also shoots down enemy shots heading at {player}."
            if changed_target:
                message += " Your previous focus target was dropped."
            if suspended:
                message += f" It starts when play resumes ({suspended})."
            elif strategy != "hold" and snapshot.mode == "flight":
                message += f" The flight unit fires where {self.human} steers it."
            elif strategy != "hold" and not self.world_caps.independent_target:
                message += f" This Pod can only fire where {self.human} aims."
            return Outcome(True, message)
        if name in ("pod_focus", "pod_engage"):
            engage = name == "pod_engage"
            if engage and not self.provoke:
                return Outcome(False, "Deliberate provocation is disabled.")
            if set(args) != {"target"} or not isinstance(args["target"], str):
                return Outcome(False, "Provide the target ID shown in brackets in the context.")
            if snapshot.human_override:
                return Outcome(False, f"Not now: {suspended}.")
            if snapshot.mode == "flight":
                return Outcome(
                    False,
                    f"The flight unit fires where {self.human} steers it, so you cannot "
                    "pick a target. Your standing order still decides when it fires.",
                )
            if not self.world_caps.independent_target:
                return Outcome(
                    False,
                    f"The selected Pod can only fire where {self.human} aims, so you cannot "
                    "pick a target. Standing orders still work.",
                )
            row = next((e for e in snapshot.enemies if e.id == args["target"]), None)
            if row is not None and row.ally:
                return Outcome(
                    False,
                    f"{self.label(row)} is fighting on your side. "
                    + self._choices(snapshot, engage),
                )
            if row is None or not shootable(row):
                choices = self._choices(snapshot, engage)
                return Outcome(False, f"That target is gone or out of reach. {choices}")
            if not engage and not self._focusable(row, snapshot):
                state = "peaceful" if row.hostile is False else "not hostile"
                hint = " Use pod_engage to attack it deliberately." if self.provoke else ""
                return Outcome(
                    False,
                    f"{self.label(row)} is {state}. The Pod only attacks hostiles.{hint} "
                    + self._choices(snapshot, False),
                )
            self.focus = row.id
            self.focus_enemy = row
            self.focus_provoke = engage
            self.focus_missing_since = None
            self.program_requested = False
            self.program_target = None
            self.owned = self.ordered = True
            self.revision += 1
            message = (
                f"Focusing {self.label(row)}. When it is gone the Pod returns to your "
                f"standing order ({self.strategy})."
            )
            if engage and not hostile(row):
                message += " Attacking it may start a fight."
            if suspended:
                message += f" Firing starts when play resumes ({suspended})."
            return Outcome(True, message)
        if name == "pod_program":
            if args:
                return Outcome(False, "pod_program takes no parameters.")
            refusal = self.program_refusal(snapshot)
            if refusal:
                return Outcome(False, refusal)
            program = snapshot.program_name or "program"
            # The game aims unaimed programs itself (lock-on target, area or the android).
            target = self.choose_target(snapshot) if snapshot.program_aimed else None
            self.program_nonce += 1
            self.program_requested = True
            self.program_target = target
            self.owned = True
            self.revision += 1
            row = next((e for e in snapshot.enemies if e.id == target), None)
            return Outcome(True, f"{program} queued" + (f" at {self.label(row)}." if row else "."))
        if name == "pod_light":
            if not snapshot.capabilities.light:
                return Outcome(False, "The Pod light is unavailable.")
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, "Provide on as true or false.")
            self.light = args["on"]
            self.owned = True
            self.revision += 1
            return Outcome(True, "Pod light " + ("on." if args["on"] else "off."))
        return Outcome(False, f"Unknown action {str(name)[:60]}.")

    @staticmethod
    def _focusable(enemy: Enemy, snapshot: Snapshot) -> bool:
        """What a standing order would shoot, plus the human's lock unless positively peaceful."""
        return hostile(enemy) or (enemy.id == snapshot.human_target and enemy.hostile is not False)

    def focus_targets(self, snapshot: Snapshot) -> list[Enemy]:
        return [e for e in snapshot.enemies if shootable(e) and self._focusable(e, snapshot)]

    def _choices(self, snapshot: Snapshot, engage: bool) -> str:
        if engage:
            rows = [e for e in snapshot.enemies if shootable(e)]
        else:
            rows = self.focus_targets(snapshot)
        rows.sort(key=lambda e: (not hostile(e), e.distance))
        if not rows:
            return "No valid targets right now."
        return "Valid targets: " + ", ".join(self.label(e) for e in rows[:6]) + "."

    # Actuation -------------------------------------------------------------

    def choose_target(self, snapshot: Snapshot) -> str | None:
        if self.focus is not None:
            row = next((e for e in snapshot.enemies if e.id == self.focus), None)
            if row is not None and shootable(row):
                return row.id
        available = [e for e in automatic_targets(snapshot) if e.id not in self.blocked]
        strategy = self.strategy
        if strategy == "hold":
            return None
        if strategy == "assist":
            lock = next((e for e in snapshot.enemies if e.id == snapshot.human_target), None)
            # The human chose this one; only positively peaceful creatures are refused.
            if (lock is not None and shootable(lock) and lock.hostile is not False
                    and lock.id not in self.blocked):
                return lock.id
        if not available:
            return None

        def key(enemy: Enemy):
            # Shots at a shielded enemy are wasted until the shield drops.
            priority = 0
            if strategy == "protect":
                priority = int(enemy.attacking_player is not True)
            elif strategy == "weakest":
                priority = enemy.hp
            elif strategy == "biggest":
                priority = (not enemy.boss) * 10_000_000 - (enemy.max_hp or enemy.hp)
            elif strategy == "revenge":
                priority = int(enemy.id != self.grudge)
            return enemy.shielded, priority, enemy.distance, enemy.id

        return min(available, key=key).id

    def control(self, snapshot: Snapshot, connected: bool, now: float = 0.0) -> Control:
        active = self.active(snapshot, connected)
        if not active and self.program_requested:
            self.cancel_program()
        target = None
        fire = False
        intercept = False
        if active and self.ordered:
            if snapshot.capabilities.independent_target:
                target = self.choose_target(snapshot)
                intercept = self.shoots_down_fire and snapshot.capabilities.intercept
                fire = target is not None or (
                    intercept and snapshot.incoming.interceptable > 0
                )
                if self.program_target is not None and target != self.program_target:
                    # A program is bound to the target it was requested for.
                    self.cancel_program()
            else:
                # Shared aim: the game points the Pod where the human aims.
                engaged = self.strategy != "hold" or self.focus is not None
                fire = engaged and bool(hostiles(snapshot))
        self.current_target = target if fire else None
        if self.current_target is not None:
            self.recent[self.current_target] = now
        return Control(
            session=snapshot.session,
            based_on_seq=snapshot.seq,
            revision=self.revision,
            takeover=active,
            fire=fire,
            target=target,
            program_nonce=self.program_nonce if active and self.program_requested else 0,
            light=self.light if active else None,
            claim_fire=self.ordered,
            intercept=intercept,
        )

    def program_observed(self, snapshot: Snapshot) -> str | None:
        feedback = snapshot.pod_feedback
        result = (snapshot.session, feedback.program_nonce)
        if (
            self.scope != (snapshot.session, snapshot.scene or snapshot.location)
            or feedback.program_nonce == 0
            or feedback.program_nonce != self.program_nonce
            or feedback.program_status not in ("activated", "rejected")
            or result == self.last_program_result
        ):
            return None
        self.last_program_result = result
        target = next((e for e in snapshot.enemies if e.id == self.program_target), None)
        self.cancel_program()
        name = snapshot.program_name or "Pod program"
        if feedback.program_status == "activated":
            return f"{name} fired at {self.label(target)}." if target else f"{name} activated."
        reason = {
            "target_lost": "the target was lost",
            "not_ready": "it was not ready",
            "order_changed": "the order changed",
            "ownership_lost": "the Pod was taken back or the game paused",
            "no_activation": "the game did not respond",
            "program_busy": "another program was still running",
            "invalid_target": "the target could not be aimed at",
            "input_unavailable": "Pod input was unavailable",
            "unavailable": "it was unavailable",
        }.get(feedback.program_reason, "")
        if not reason and feedback.program_reason:
            reason = " ".join(feedback.program_reason.split())[:80]
        return f"{name} did not fire" + (f": {reason}." if reason else ".")
