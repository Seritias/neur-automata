from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .models import RULES, Capabilities, Control, Enemy, Rule, Snapshot
from .neuro_text import Phrase, phrase, phrases
from .world import (
    PLAY_MODES,
    Destroyed,
    FocusEnded,
    ShotsMissing,
    automatic_targets,
    display_name,
    hostile,
    hostiles,
    nearby,
    shootable,
)

# How long one enemy stays her target after leaving the snapshot without being destroyed.
FOCUS_GRACE_SECONDS = 2.0
RECENT_TARGET_SECONDS = 3.0
NO_HIT_SECONDS = 8.0
SKIP_UNREACHABLE_SECONDS = 20.0

# Who is playing, in the text for Neuro, when the operator gives no name.
DEFAULT_HUMAN = phrase("names.human")


@dataclass
class Outcome:
    success: bool
    # What the action did. The session adds what is true now, so it can be empty.
    message: str


def _name(enemy: Enemy) -> str:
    return display_name(enemy.name)


def _by_id(text: str, present: Iterable[str]) -> list[str]:
    return [text]


class Controller:
    """Neuro's gun setting and the program request.

    The setting is a targeting rule, one enemy picked on top of it (the focus)
    and whether the gun is on. It persists for the whole bridge session.
    Pauses, menus, conversations, loading and Neuro disconnects suspend
    actuation without forgetting it. The Pod is hers alone whenever she is
    connected. The gun starts off. Setting a target switches it on, and pod_fire
    switches it either way. In flight the same switch runs the flight unit's guns,
    which fire where the human steers.
    """

    def __init__(
        self,
        *,
        provoke: bool = False,
        human: str = DEFAULT_HUMAN,
        label: Callable[[Enemy], str] = _name,
        resolve: Callable[[str, Iterable[str]], list[str]] = _by_id,
    ):
        self.provoke = provoke
        self.human = human
        self.label = label
        # The native IDs that a target text fits, among the ones present for a bare name.
        self.resolve = resolve
        self.rule: Rule = "nearest"
        self.gun_on = False
        self.focus: str | None = None
        self.focus_enemy: Enemy | None = None
        self.focus_provoke = False
        self.focus_missing_since: float | None = None
        self.revision = 0
        self.program_nonce = 0
        self.program_requested = False
        # Aimed programs (the Laser) are bound to the target they were requested for.
        self.program_target: str | None = None
        self.program_name = ""
        # Whether the adapter was given the request. It answers for it from then on.
        self.program_sent = False
        # The line for a request that was dropped before that.
        self.withdrawn: Phrase | None = None
        self.last_program_result: tuple[str, int] | None = None
        self.light: bool | None = None
        self.scope: tuple[str, str] | None = None
        self.world_caps = Capabilities()
        # Where the gun and the Laser point, and the same while the gun is firing at it.
        self.aim: str | None = None
        self.current_target: str | None = None
        # (target, its HP when the last hit landed, since when) and targets to skip until.
        self.shooting: tuple[str, int, float] | None = None
        self.intercept_seen = 0
        self.blocked: dict[str, float] = {}
        self.missed: set[str] = set()
        self.recent: dict[str, float] = {}

    # State -----------------------------------------------------------------

    def describe(self, snapshot: Snapshot) -> str:
        """Her target setting: the rule, or the one enemy and the rule after it."""
        if self.focus_enemy is None:
            return phrase("status.gun.rule", rule=self.rule)
        target = self.name(self.focus_enemy, snapshot)
        return phrase("status.gun.enemy", target=target, rule=self.rule)

    def offered(self, snapshot: Snapshot) -> set[str]:
        """The creatures pod_target or pod_engage accepts right now."""
        return {e.id for e in self.focus_targets(snapshot) + self.engage_targets(snapshot)}

    def name(self, enemy: Enemy, snapshot: Snapshot) -> str:
        """A creature in a line of text. Its ID is an offer to name it in an action,
        so the ID is there only while an action accepts it."""
        return self.label(enemy) if enemy.id in self.offered(snapshot) else _name(enemy)

    @property
    def shoots_down_fire(self) -> bool:
        """Her setting sends the Pod at enemy shots, where the adapter can intercept them.

        Shooting at what attacks the android includes the shots aimed at it,
        unless Neuro picked one enemy herself.
        """
        return self.gun_on and self.rule == "attackers" and self.focus is None

    def neuro_targets(self, now: float) -> frozenset[str]:
        return frozenset(
            enemy_id for enemy_id, seen in self.recent.items()
            if now - seen <= RECENT_TARGET_SECONDS
        )

    def cancel_program(self, reason: str):
        """Drop the requested program. `reason` is a code of the adapter."""
        if self.program_requested:
            if not self.program_sent:
                # The adapter never saw it, so no rejection will come back.
                self.withdrawn = self._not_fired(reason)
            self.program_requested = False
            self.program_target = None
            self.revision += 1

    def _setting_changed(self) -> None:
        """Count a new setting. A program that is still pending keeps its revision,
        because the adapter drops one whose revision has passed."""
        if not self.program_requested:
            self.revision += 1

    def _not_fired(self, reason: str) -> Phrase:
        name = self.program_name or phrase("context.program.unnamed")
        text = phrases("context.program.reason").get(reason) or " ".join(reason.split())[:80]
        if text:
            return phrase("context.program.failed_because", program=name, reason=text)
        return phrase("context.program.failed", program=name)

    def sending(self, control: Control) -> None:
        """Note what is about to go to the adapter."""
        if control.program_nonce:
            self.program_sent = True

    def _clear_focus(self):
        if self.focus is not None:
            self.focus = None
            self.focus_enemy = None
            self.focus_provoke = False
            self.focus_missing_since = None
            self._setting_changed()

    def active(self, snapshot: Snapshot | None, connected: bool) -> bool:
        return bool(
            connected
            and snapshot is not None
            and snapshot.mode in ("world", "flight")
            and snapshot.capabilities.fire
        )

    def observe(
        self, snapshot: Snapshot, now: float, destroyed: list[Destroyed] | None = None
    ) -> list[FocusEnded | ShotsMissing]:
        """Follow one new snapshot: drop a stale single target and invalid program requests."""
        events: list[FocusEnded | ShotsMissing] = []
        scope = (snapshot.session, snapshot.scene or snapshot.location)
        if scope != self.scope:
            self.scope = scope
            if self.focus_enemy is not None:
                # A reload, a respawn or a new area: its ID means nothing here.
                events.append(FocusEnded(self.focus_enemy, "left"))
            self._clear_focus()
            self.cancel_program("ownership_lost")
            self.recent.clear()
            self.blocked.clear()
            self.missed.clear()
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
                if snapshot.mode not in PLAY_MODES:
                    # A pause, a cutscene or hacking can leave out creatures that are still there.
                    self.focus_missing_since = None
                elif self.focus_missing_since is None:
                    self.focus_missing_since = now
                elif now - self.focus_missing_since >= FOCUS_GRACE_SECONDS:
                    reason = "lost"
            else:
                self.focus_missing_since = None
                self.focus_enemy = row
                if not self.focus_provoke and row.hostile is False and not row.boss:
                    reason = "peaceful"
            if reason is not None:
                events.append(FocusEnded(self.focus_enemy, reason))
                self._clear_focus()
        if not self.active(snapshot, True):
            self.cancel_program("ownership_lost")
        elif not snapshot.capabilities.program:
            self.cancel_program("input_unavailable")
        elif (self.program_target is not None
                and self._pod_aim(snapshot) != self.program_target):
            self.cancel_program("target_lost")
        for enemy_id, seen in list(self.recent.items()):
            if now - seen > RECENT_TARGET_SECONDS:
                del self.recent[enemy_id]
        events += self._reach(snapshot, now)
        return events

    def _reach(self, snapshot: Snapshot, now: float) -> list[ShotsMissing]:
        """Notice a target the Pod keeps firing at without ever hurting it.

        When the line-of-sight ray is unavailable, a machine on a lower level or
        behind a wall can soak up the whole fight.
        The rules skip it for a while.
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

    def suspension(self, snapshot: Snapshot) -> str | None:
        """Why her setting does not act right now, or None while it does."""
        if snapshot.mode not in ("world", "flight"):
            modes = phrases(
                "results.suspended.mode", player=snapshot.player or phrase("names.player")
            )
            if snapshot.mode in modes:
                return modes[snapshot.mode]
            return phrase("results.suspended.other_mode", mode=snapshot.mode)
        if not snapshot.capabilities.fire:
            return phrase("results.suspended.no_fire")
        return None

    def program_refusal(self, snapshot: Snapshot) -> str | None:
        """Why pod_program would be refused right now, or None when Neuro can use it."""
        suspended = self.suspension(snapshot)
        if suspended:
            return phrase("results.not_now", reason=suspended)
        if not snapshot.capabilities.program:
            return phrase("results.pod_program.none_equipped")
        program = snapshot.program_name or phrase("names.program")
        if not snapshot.program_ready or self.program_requested:
            return phrase("results.pod_program.cooling", program=program)
        if not snapshot.program_aimed:
            return None
        if not snapshot.capabilities.independent_target:
            return phrase("results.pod_program.shared_aim", program=program)
        if self.choose_target(snapshot) is None:
            return phrase("results.pod_program.out_of_range", program=program)
        return None

    def execute(self, name: str, args: dict, snapshot: Snapshot) -> Outcome:
        if name in ("pod_target", "pod_engage"):
            return self._set_target(args, snapshot, engage=name == "pod_engage")
        if name == "pod_fire":
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, phrase("results.pod_fire.invalid"))
            self.gun_on = args["on"]
            self._setting_changed()
            return Outcome(True, "")
        if name == "pod_program":
            if args:
                return Outcome(False, phrase("results.pod_program.parameters"))
            refusal = self.program_refusal(snapshot)
            if refusal:
                return Outcome(False, refusal)
            program = snapshot.program_name or phrase("names.program")
            # The game aims unaimed programs itself (lock-on target, area or the android).
            target = self.choose_target(snapshot) if snapshot.program_aimed else None
            self.program_nonce += 1
            self.program_requested = True
            self.program_sent = False
            self.program_name = snapshot.program_name
            self.program_target = target
            self.revision += 1
            row = next((e for e in snapshot.enemies if e.id == target), None)
            if row:
                queued = phrase(
                    "results.pod_program.queued_at",
                    program=program,
                    target=self.name(row, snapshot),
                )
            else:
                queued = phrase("results.pod_program.queued", program=program)
            return Outcome(True, queued)
        if name == "pod_light":
            if not snapshot.capabilities.light:
                return Outcome(False, phrase("results.pod_light.unavailable"))
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, phrase("results.pod_light.invalid"))
            self.light = args["on"]
            self._setting_changed()
            return Outcome(
                True, phrase("results.pod_light.on" if args["on"] else "results.pod_light.off")
            )
        return Outcome(False, phrase("results.unknown_action", action=str(name)[:60]))

    def _set_target(self, args: dict, snapshot: Snapshot, *, engage: bool) -> Outcome:
        player = snapshot.player or phrase("names.player")
        if engage and not self.provoke:
            return Outcome(False, phrase("results.pod_target.engage_disabled"))
        if set(args) != {"target"} or not isinstance(args["target"], str):
            return Outcome(False, phrase("results.pod_target.invalid"))
        rule = args["target"].strip().lower()
        if not engage and rule in RULES:
            self.rule = rule
            self._clear_focus()
            self._retargeted(snapshot)
            effects = phrases("results.pod_target.effect", human=self.human, player=player)
            message = [effects[rule]]
            if rule == "attackers" and self.world_caps.intercept:
                message.append(phrase("results.pod_target.intercepts", player=player))
            return Outcome(True, " ".join(message))
        if snapshot.mode == "flight":
            return Outcome(False, phrase("results.pod_target.enemy_in_flight", human=self.human))
        if not self.world_caps.independent_target:
            return Outcome(
                False, phrase("results.pod_target.enemy_on_shared_aim", human=self.human)
            )
        row, fitting = self._named(args["target"], snapshot, engage)
        if row is None and snapshot.mode not in ("world", "flight"):
            # A cutscene or a load shows no enemies; nothing is gone.
            return Outcome(False, phrase("results.not_now", reason=self.suspension(snapshot)))
        if row is not None and row.ally:
            return Outcome(
                False,
                phrase(
                    "results.pod_target.ally",
                    target=self.name(row, snapshot),
                    choices=self._choices(snapshot, engage),
                ),
            )
        if row is None or not nearby(row):
            choices = self._choices(snapshot, engage)
            return Outcome(False, phrase("results.pod_target.gone", choices=choices))
        if not engage and not self._focusable(row, snapshot):
            return Outcome(
                False,
                phrase(
                    "results.pod_target.peaceful"
                    if row.hostile is False
                    else "results.pod_target.not_hostile",
                    target=self.name(row, snapshot),
                    engage_hint=phrase("results.pod_target.engage_hint") if self.provoke else "",
                    choices=self._choices(snapshot, False),
                ),
            )
        self.focus = row.id
        self.focus_enemy = row
        self.focus_provoke = engage
        self.focus_missing_since = None
        self._retargeted(snapshot)
        message = []
        if fitting > 1:
            message.append(
                phrase("results.pod_target.nearest_of", target=self.label(row), count=fitting)
            )
        if engage and not hostile(row):
            message.append(phrase("results.pod_target.may_start_fight"))
        if not shootable(row):
            # Behind a wall or untargetable: listed with its ID all the same.
            message.append(phrase("results.pod_target.cannot_hit"))
        return Outcome(True, " ".join(message))

    def _retargeted(self, snapshot: Snapshot) -> None:
        """Switch the gun on for a new target, and drop a pending program aimed at another."""
        self.gun_on = True
        if (self.program_target is not None
                and self.choose_target(snapshot) != self.program_target):
            self.cancel_program("order_changed")
        self._setting_changed()

    def _named(self, text: str, snapshot: Snapshot, engage: bool) -> tuple[Enemy | None, int]:
        """The enemy a target text names, and how many enemies fit it.

        An ID names one enemy. A name can fit several: the nearest one she may
        pick is taken.
        """
        ids = self.resolve(text, [e.id for e in snapshot.enemies if nearby(e) and not e.ally])
        rows = [e for e in snapshot.enemies if e.id in ids]
        if len(rows) > 1 and not engage:
            rows = [e for e in rows if self._focusable(e, snapshot)] or rows
        return min(rows, key=lambda e: e.distance, default=None), len(rows)

    @staticmethod
    def _focusable(enemy: Enemy, snapshot: Snapshot) -> bool:
        """What a rule would shoot, plus the human's lock unless positively peaceful."""
        return hostile(enemy) or (enemy.id == snapshot.human_target and enemy.hostile is not False)

    def picks_one(self, snapshot: Snapshot) -> bool:
        """Whether one enemy can be her target at all right now."""
        return snapshot.mode != "flight" and self.world_caps.independent_target

    def focus_targets(self, snapshot: Snapshot) -> list[Enemy]:
        """Every enemy pod_target accepts right now."""
        if not self.picks_one(snapshot):
            return []
        return [
            e for e in snapshot.enemies
            if nearby(e) and not e.ally and self._focusable(e, snapshot)
        ]

    def engage_targets(self, snapshot: Snapshot) -> list[Enemy]:
        """Every creature pod_engage accepts right now."""
        if not self.provoke or not self.picks_one(snapshot):
            return []
        return [e for e in snapshot.enemies if nearby(e) and not e.ally]

    def _choices(self, snapshot: Snapshot, engage: bool) -> str:
        rows = self.engage_targets(snapshot) if engage else self.focus_targets(snapshot)
        rows.sort(key=lambda e: (not hostile(e), e.distance))
        if not rows:
            return phrase("results.targets.none")
        targets = phrase("results.targets.separator").join(self.label(e) for e in rows[:6])
        return phrase("results.targets.valid", targets=targets)

    # Actuation -------------------------------------------------------------

    def choose_target(self, snapshot: Snapshot) -> str | None:
        if self.focus is not None:
            row = next((e for e in snapshot.enemies if e.id == self.focus), None)
            if row is not None and shootable(row):
                return row.id
        available = [e for e in automatic_targets(snapshot) if e.id not in self.blocked]
        rule = self.rule
        if rule == "locked":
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
            if rule == "attackers":
                priority = int(enemy.attacking_player is not True)
            elif rule == "weakest":
                priority = enemy.hp
            return enemy.shielded, priority, enemy.distance, enemy.id

        return min(available, key=key).id

    def _pod_aim(self, snapshot: Snapshot) -> str | None:
        """The target the adapter is given, if this Pod can aim at one."""
        if not snapshot.capabilities.independent_target:
            return None
        return self.choose_target(snapshot)

    def control(self, snapshot: Snapshot, connected: bool, now: float = 0.0) -> Control:
        active = self.active(snapshot, connected)
        if not active:
            self.cancel_program("ownership_lost")
        target = None
        fire = False
        intercept = False
        if active:
            target = self._pod_aim(snapshot)
            if snapshot.capabilities.independent_target:
                intercept = self.shoots_down_fire and snapshot.capabilities.intercept
                fire = self.gun_on and (
                    target is not None or (intercept and snapshot.incoming.interceptable > 0)
                )
            else:
                # Shared aim: the game points the Pod where the human aims.
                fire = self.gun_on and bool(hostiles(snapshot))
            if self.program_target is not None and target != self.program_target:
                # A program is bound to the target it was requested for.
                self.cancel_program("target_lost")
        self.aim = target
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
            intercept=intercept,
        )

    def program_observed(self, snapshot: Snapshot, now: float | None = None) -> Phrase | None:
        """The line for a requested program that the game did not fire."""
        if self.withdrawn is not None:
            line, self.withdrawn = self.withdrawn, None
            return line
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
        target = self.program_target
        self.program_sent = True  # the adapter has just answered for it
        self.cancel_program(feedback.program_reason)
        if feedback.program_status == "activated":
            if now is not None and any(e.id == target for e in snapshot.enemies):
                # What the Laser was fired at is her target, with the gun off too.
                self.recent[target] = now
            return None  # as the result of the action said
        return self._not_fired(feedback.program_reason)
