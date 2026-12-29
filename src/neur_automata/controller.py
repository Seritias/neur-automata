from collections.abc import Callable, Iterable
from dataclasses import dataclass
from math import ceil, inf

from .fishing import Fishing
from .healing import Healing
from .models import (
    RULES,
    Capabilities,
    Control,
    Enemy,
    PodFeedback,
    PodState,
    Rule,
    Snapshot,
    Trial,
)
from .neuro_text import Phrase, phrase, phrases
from .outcome import Outcomes
from .partner import STANCE_MODES, PartnerStance
from .program_kit import kit_names, kit_slots
from .self_destruct import SelfDestruct
from .taunt import Taunt
from .waiting import (
    HELD_MODES,
    INTERRUPTIONS,
    TARGET_SECONDS,
    WAIT_GRACE_SECONDS,
    WAIT_SECONDS,
    Waiting,
    waiting,
)
from .world import (
    LASER,
    PLAY_MODES,
    SCANNER,
    Destroyed,
    FocusEnded,
    HumanHealed,
    ProgramFailed,
    SelfDestructStarted,
    ShotsMissing,
    ShotsMissingOver,
    Slot,
    StanceEnded,
    TauntEnded,
    TrialStarted,
    automatic_targets,
    display_name,
    dying,
    hostile,
    hostiles,
    lockable_first,
    locked_object,
    nearby,
    notable,
    shootable,
    slots,
)

# What following a snapshot can report.
Followed = (
    FocusEnded | ShotsMissing | ShotsMissingOver | ProgramFailed | SelfDestructStarted
    | StanceEnded | TauntEnded | HumanHealed | TrialStarted
)
# How long one enemy stays her target after leaving the snapshot without being destroyed.
FOCUS_GRACE_SECONDS = 2.0
RECENT_TARGET_SECONDS = 3.0
NO_HIT_SECONDS = 8.0
# She is told of it when the creature has lost no HP for this long.
UNHURT_SECONDS = 15.0
# A change of the selected Pod this long after her request still counts as hers.
SWITCH_GRACE_SECONDS = 1.0
# While there are others, the rules skip a target the shots did not hurt for this long, or
# until it loses HP.
SKIP_UNREACHABLE_SECONDS = 20.0
# The rules keep to the hostile that the Pod aims at until another is this much nearer.
NEARER_METERS = 2.0
# The Pod keeps its target for this long out of sight. A pillar or the ground hides a moving
# machine for moments.
SIGHT_SECONDS = 1.0

# The adapter answers for a request that was taken back within this time, because an order
# lasts at most a second.
ANSWER_SECONDS = 1.0

# The Pod whose gun can shoot enemy bullets down.
BULLET_POD = "A"

# Who is playing, in the text for Neuro, when the operator gives no name.
DEFAULT_HUMAN = phrase("names.human")


@dataclass
class Outcome:
    success: bool
    # What the action changed.
    message: str


def _name(enemy: Enemy) -> str:
    return display_name(enemy.name)


def pod_free(pod: PodState) -> bool:
    """Whether a Pod can join a charge: it is off cooldown and not busy with a program,
    such as a scan."""
    return pod.cooldown_left == 0 and pod.ready is not False


def _by_id(text: str, present: Iterable[str]) -> list[str]:
    return [text]


def _known(text: str) -> bool:
    return True


class Controller:
    """Neuro's gun setting, and her requests to fire a program or select another Pod.

    The setting is a targeting rule, one enemy picked on top of it (the focus)
    and whether the gun is on. It persists until the game closes.
    Pauses, menus, conversations, loading and Neuro disconnects suspend
    actuation without forgetting it. The Pod is hers alone whenever she is
    connected. The gun starts off. Setting a target switches it on, and pod_fire
    switches it either way. In flight the same switch runs the flight unit's guns,
    which fire where the human steers.
    """

    def __init__(
        self,
        *,
        provoke: bool = True,
        program_kit: bool = True,
        movement_programs: bool = False,
        human: str = DEFAULT_HUMAN,
        label: Callable[[Enemy], str] = _name,
        resolve: Callable[[str, Iterable[str]], list[str]] = _by_id,
        known: Callable[[str], bool] = _known,
    ):
        # Whether pod_target takes a creature that is not hostile, when she names it.
        self.provoke = provoke
        self.kit = kit_names(program_kit, movement_programs)
        self.human = human
        self.label = label
        # The native IDs that a target text fits, among the ones present for a bare name.
        self.resolve = resolve
        # Whether a target text names a creature that she has been shown, present or not.
        self.known = known
        self.rule: Rule = "locked"
        self.gun_on = False
        self.gun_used = False  # she has set the gun or its target once
        self.focus: str | None = None
        self.focus_enemy: Enemy | None = None
        self.focus_provoke = False
        self.focus_missing_since: float | None = None
        self.revision = 0
        self.program_nonce = 0
        self.program_requested = False
        # What a program that aims goes at. The Laser is bound to the target it was requested
        # for. The others follow her target until they launch, and need none (`program_follows`).
        self.program_target: str | None = None
        self.program_follows = False
        self.program_by_rule = False  # a rule chose that target, and it can choose another
        # The request is for this program on this Pod and nothing else.
        self.program_name = ""
        self.program_pod = ""
        self.program_charge = 0  # what the ready Pods allow of the charge she wants
        # The request as she made it. It is in `due` again once a hold has interrupted it.
        self.program_ask = waiting(0, 0.0)
        # Whether the adapter was given the request and has not said yet what became of it.
        self.program_sent = False
        # Why the bridge took the request back, "" if it waits in `due` again.
        self.program_dropped = ""
        self.answer_until = 0.0  # how long to wait for the answer about one taken back
        # The programs she asked for while they cooled down or play was held, by name.
        self.due: dict[str, Waiting] = {}
        self.now = 0.0
        self.playing = False
        self.due_seconds = 0.0  # of play since what waits was last looked at
        # The last snapshot of the flight that a hold interrupts.
        self.flight: Snapshot | None = None
        # The lines for requests that were dropped before the adapter had them.
        self.withdrawn: list[ProgramFailed] = []
        self.outcomes = Outcomes()
        self.switch_nonce = 0
        self.switch_requested = False
        self.switch_pod = ""
        self.switch_failed: Phrase | None = None  # the line for one that is not told yet
        # What the game was not asked for yet: the Pod that she wants once play goes on, or
        # the one that the rule `bullets` needs. The later choice clears the earlier one.
        self.pod_due = ""
        self.bullet_pod_due = False
        # The selected Pod, and whether a request of hers selected it. The game
        # selects another one by itself after some programs.
        self.pod = ""
        self.pod_by_neuro = False
        self.pods_asked: set[str] = set()  # until `asked_until`
        self.asked_until = 0.0
        self.self_destruct = SelfDestruct()
        self.fishing = Fishing(human)
        self.light: bool | None = None
        self.trial: Trial | None = None
        self.partner = PartnerStance(human)
        self.taunt = Taunt(provoke=provoke)
        self.healing = Healing()
        self.scope: tuple[str, str] | None = None
        self.player = ""
        self.world_caps = Capabilities()
        # Whether there was a program to fire when play last went on.
        self.has_programs = True
        # Where the gun and the Laser point, and the same while the gun is firing at it.
        self.aim: str | None = None
        self.current_target: str | None = None
        # (target, its HP when the last hit landed, since when), and until when to skip
        # which targets, with the HP they had.
        self.shooting: tuple[str, int, float] | None = None
        self.intercept_seen = 0
        self.blocked: dict[str, tuple[float, int]] = {}
        # The HP of each creature she was told her shots do not hurt, None once it lost some.
        self.missed: dict[str, int | None] = {}
        # Those her shots have not hurt so far: their HP, and when she is told if it stays so.
        self.unhurt: dict[str, tuple[int, float]] = {}
        # Whether the android has fallen and is not back yet.
        self.down = False
        # When each creature was last in sight, for those that were just now.
        self.sighted: dict[str, float] = {}
        self.recent: dict[str, float] = {}

    def new_game(self) -> None:
        """The game has closed, and what she had set goes with it. The next one can come a day
        later, and it starts as with a new bridge."""
        self.rule, self.gun_on, self.gun_used = "locked", False, False
        self.light, self.bullet_pod_due = None, False
        self.partner = PartnerStance(self.human)
        self.healing.forget()

    # State -----------------------------------------------------------------

    def describe_rule(self, snapshot: Snapshot) -> str:
        """What the gun shoots by her rule."""
        return phrases("status.gun.aim", human=self.human,
                       player=snapshot.player or phrase("names.player"))[self.rule]

    def rule_effect(self, snapshot: Snapshot) -> str:
        """What her rule does, as a sentence for when it is set or applies again."""
        return phrases("results.pod_target.effect", human=self.human,
                       player=snapshot.player or phrase("names.player"))[self.rule]

    def describe(self, snapshot: Snapshot) -> str:
        """What the gun shoots: by her rule, or the one enemy and then by the rule."""
        aim = self.describe_rule(snapshot)
        if self.focus_enemy is None:
            return aim
        target = self.name(self.focus_enemy, snapshot)
        return phrase("status.gun.enemy", target=target, aim=aim)

    def offered(self, snapshot: Snapshot) -> set[str]:
        """The creatures pod_target accepts right now."""
        return {e.id for e in self.named_targets(snapshot)}

    def name(self, enemy: Enemy, snapshot: Snapshot) -> str:
        """A creature in a line of text. Its ID is an offer to name it in an action,
        so the ID is there only while an action accepts it."""
        return self.label(enemy) if enemy.id in self.offered(snapshot) else _name(enemy)

    def aims_at_bullets(self, snapshot: Snapshot) -> bool:
        """Whether enemy bullets are the gun's only target: that is her rule, and there is
        no creature of her choice that it can hit."""
        return self.rule == "bullets" and self._picked(snapshot) is None

    def can_shoot_bullets(self, snapshot: Snapshot) -> bool:
        """Whether the selected Pod can, or the one that she has asked for."""
        return self._next_pod(snapshot) in ("", BULLET_POD)

    def _next_pod(self, snapshot: Snapshot) -> str:
        """The Pod that is selected once everything she asked for has happened."""
        if self.pod_due or self.bullet_pod_due:
            return self.pod_due or BULLET_POD
        if self.switch_requested:
            return self.switch_pod
        return self.program_pod if self.program_requested else snapshot.pod

    def intercepts(self, snapshot: Snapshot) -> bool:
        """Whether the gun shoots at enemy bullets right now, with or without a target."""
        return (self.gun_on and self.aims_at_bullets(snapshot)
                and snapshot.capabilities.intercept and snapshot.incoming.interceptable > 0)

    def neuro_targets(self, now: float) -> frozenset[str]:
        return frozenset(
            enemy_id for enemy_id, seen in self.recent.items()
            if now - seen <= RECENT_TARGET_SECONDS
        )

    def cancel_program(self, reason: str, interrupted: bool = False):
        """Take the requested program back. `reason` is a code of the adapter. One that a
        hold has interrupted waits like one that she asks for during the hold."""
        if self.program_requested:
            again = interrupted and self.program_ask.interrupted < INTERRUPTIONS
            if again:
                self.program_ask.interrupted += 1
                self.program_ask.patience = WAIT_GRACE_SECONDS
                # What she has asked for since then stays.
                self.due.setdefault(self.program_name, self.program_ask)
            elif not self.program_sent:
                # The adapter never saw it, so no rejection will come back.
                self.withdrawn.append(self._not_fired(reason))
            self.program_dropped = "" if again else reason
            self.answer_until = self.now + ANSWER_SECONDS
            self.program_requested = False
            self.program_target = None
            self.program_follows = False
            self.revision += 1

    def _setting_changed(self) -> None:
        """Count a new setting. A program that is still pending keeps its revision,
        because the adapter drops one whose revision has passed."""
        if not self.program_requested:
            self.revision += 1

    def _aim_changed(self, target: str | None, reason: str) -> None:
        """Drop a pending Laser that is aimed at another target. A charged one goes at the
        new target instead, or at where the old one was, and so does every other program.
        One whose target a rule had chosen is asked for again when that target is gone and
        the rule has another."""
        if self.program_follows:
            self.program_target = target or self.program_target
            return
        if self.program_target is None or target == self.program_target:
            return
        if self.program_charge and (target or self.program_sent):
            self.program_target = target or self.program_target
        else:
            again = reason == "target_lost" and self.program_by_rule and target is not None
            self.cancel_program(reason, interrupted=again)

    def _reason(self, reason: str) -> str:
        if reason == "ownership_lost" and self.down:
            reason = "went_down"
        reasons = phrases("context.program.reason", human=self.human,
                          player=self.player or phrase("names.player"))
        return reasons.get(reason) or " ".join(reason.split())[:80]

    def _not_fired(self, reason: str, program: str | None = None) -> ProgramFailed:
        name = program or self.program_name or phrase("context.program.unnamed")
        text = self._reason(reason)
        if text:
            return ProgramFailed(
                phrase("context.program.failed_because", program=name, reason=text),
                again=name if reason == "player_changed" else "",
            )
        return ProgramFailed(phrase("context.program.failed", program=name))

    def sending(self, control: Control) -> None:
        """Note what is about to go to the adapter."""
        if control.program_nonce:
            self.program_sent = True
        self.self_destruct.note_sent(control)
        self.healing.sending(control.heal_nonce, control.based_on_seq)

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
        self, snapshot: Snapshot, now: float, destroyed: list[Destroyed] | None = None,
        newest: bool = True,
    ) -> list[Followed]:
        """Follow one new snapshot: drop a stale single target and invalid program requests.
        What waits is only sent by the newest one, which says what works now."""
        playing = snapshot.mode in PLAY_MODES
        played = now - self.now if playing and self.playing else 0.0
        self.now, self.playing = now, playing
        scope = (snapshot.session, snapshot.scene or snapshot.location)
        if scope == self.scope and snapshot.player and snapshot.player != self.player:
            self._end_under_way("player_changed")
        events: list[Followed] = [*self.healing.observe(snapshot, now)]
        events += self.self_destruct.observe(snapshot, now)
        events += self._trial(snapshot)
        if scope != self.scope:
            reconnected = self.scope is not None and scope[0] != self.scope[0]
            self.scope = scope
            if self.focus_enemy is not None:
                # A reload, a respawn or a new area: its ID means nothing here.
                events.append(FocusEnded(self.focus_enemy, "left"))
            self._clear_focus()
            # The adapter that has the request is gone, and with it the answer.
            unknown = self.program_sent and reconnected and (
                self.program_requested or bool(self.program_dropped))
            self._end_under_way("ownership_lost")
            self.program_sent = self.program_sent and not reconnected
            if unknown:
                self.withdrawn.append(ProgramFailed(phrase(
                    "context.program.unknown",
                    program=self.program_name or phrase("context.program.unnamed"),
                )))
            self.pod, self.pod_by_neuro = snapshot.pod, False
            self.recent.clear()
        # Only now: what a load has ended was asked for as the android of before.
        self.player = snapshot.player or self.player
        self.sighted = {
            enemy_id: seen for enemy_id, seen in self.sighted.items()
            if now - seen < SIGHT_SECONDS
        } | {enemy.id: now for enemy in snapshot.enemies if enemy.visible is not False}
        if snapshot.mode == "world" and snapshot.capabilities.fire:
            self.world_caps = snapshot.capabilities
        if playing or snapshot.mode == "dead":
            self.down = not playing
        if playing:
            self.flight = snapshot if snapshot.mode == "flight" else None
            self.has_programs = snapshot.capabilities.program or any(
                row.program for row in snapshot.pods or ())
        self._new_bodies(snapshot)
        if self.focus is not None:
            killed = {event.enemy.id: event.enemy for event in destroyed or ()}
            row = next((e for e in snapshot.enemies if e.id == self.focus), None)
            reason = None
            if self.focus in killed or (row is not None and row.hp == 0):
                gone = killed.get(self.focus) or row
                reason = "defeated" if gone.training else "destroyed"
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
                if row.ally or not (self.focus_provoke or row.boss) and row.hostile is False:
                    reason = "peaceful"
            if reason is not None:
                events.append(FocusEnded(self.focus_enemy, reason))
                self._clear_focus()
        for event in destroyed or ():  # the game can give its ID to a new machine
            self.missed.pop(event.enemy.id, None)
            self.unhurt.pop(event.enemy.id, None)
            self.blocked.pop(event.enemy.id, None)
        feedback = snapshot.pod_feedback
        if self.program_requested and self._answered(feedback):
            pass  # program_observed takes the answer, whatever else this snapshot shows
        elif not self.active(snapshot, True):
            self.cancel_program("ownership_lost", interrupted=snapshot.mode in HELD_MODES)
        elif not snapshot.capabilities.program:
            self.cancel_program("input_unavailable")
        elif not any((slot.pod, slot.program) == (self.program_pod, self.program_name)
                     for slot in self._slots(snapshot)):
            # The menu gave the Pod another program, or the android boarded a flight unit.
            self.cancel_program("program_changed")
        else:
            self._aim_changed(self._pod_aim(snapshot), "target_lost")
        self.due_seconds += played
        if newest:
            self._fire_due(snapshot, self.due_seconds)
            self.healing.use_due(snapshot, self.due_seconds)
            self.due_seconds = 0.0
        on_foot = self.active(snapshot, True) and snapshot.mode != "flight"
        if self.switch_requested and snapshot.mode in HELD_MODES:
            self.switch_requested = False
            if not self.bullet_pod_due:
                self.pod_due = self.pod_due or self.switch_pod
        elif not on_foot:
            self._drop_switch("ownership_lost")
        elif self.switch_requested and feedback.switch_nonce == self.switch_nonce:
            if feedback.switch_status == "rejected":
                self._drop_switch(feedback.switch_reason)
            elif feedback.switch_status == "activated":
                self.switch_requested = False
        events += self.taunt.observe(snapshot, now, on_foot and snapshot.capabilities.light)
        self._selected(snapshot, now)
        if ended := self.partner.observe(snapshot, now):
            events += ended
            self._setting_changed()
        for enemy_id, seen in list(self.recent.items()):
            if now - seen > RECENT_TARGET_SECONDS:
                del self.recent[enemy_id]
        events += self._hurt_after_all(snapshot)
        self._reach(snapshot, now)
        return events + self._unhurt(snapshot, now)

    def _new_bodies(self, snapshot: Snapshot) -> None:
        """The HP of a boss can change with its body, which is no hit."""
        for enemy in snapshot.enemies:
            if enemy.new_body:
                self.shooting = None
                self.blocked.pop(enemy.id, None)
                self.unhurt.pop(enemy.id, None)
                if self.missed.get(enemy.id) is not None:
                    self.missed[enemy.id] = enemy.hp

    def _end_under_way(self, reason: str) -> None:
        """A load, or the human plays another android: end what was under way for the one
        before. Her target and her settings are not among it."""
        if self.rule == "bullets" and self.pod == BULLET_POD:
            self.bullet_pod_due = True  # another android has a selected Pod of its own
        self.cancel_program(reason)
        self.end_due("play_ended" if reason == "ownership_lost" else reason)
        self.flight = None
        self._drop_switch("ownership_lost")
        self.taunt.end("ownership_lost")
        self.healing.withdraw("ownership_lost")
        self.self_destruct.withdraw()
        self.blocked.clear()
        self.missed.clear()
        self.unhurt.clear()
        self.shooting = None

    def _trial(self, snapshot: Snapshot) -> list[Followed]:
        """The rule of an arena fight. What she switched on before she knew it goes off once."""
        before, self.trial = self.trial, snapshot.trial
        if self.trial in (before, None):
            return []
        off = False
        if self.trial == "no_pod":
            off, self.gun_on = self.gun_on, False
            self.cancel_program("input_unavailable")
            for program in list(self.due):
                self._drop_due(program, "input_unavailable")
        elif self.trial == "dark":
            off, self.light = snapshot.light_on or bool(self.light), False
        self._setting_changed()
        return [TrialStarted(self.trial, off)]

    def _drop_switch(self, reason: str) -> None:
        """Give up a Pod switch, and keep the line that says so."""
        if self.switch_requested:
            self.switch_requested = False
            self.pods_asked.discard(self.switch_pod)
            self._not_switched(self.switch_pod, reason)

    def _not_switched(self, pod: str, reason: str) -> None:
        self.switch_failed = phrase(
            "context.pod_not_switched", pod=pod, reason=self._reason(reason)
        )

    def _ask_for(self, pod: str) -> None:
        self.pods_asked.add(pod)
        self.asked_until = inf

    def _selected(self, snapshot: Snapshot, now: float) -> None:
        """Follow which Pod is selected, and whether that was her doing."""
        if self.switch_requested or self.program_requested or self.asked_until == inf:
            self.asked_until = now + SWITCH_GRACE_SECONDS
        elif now > self.asked_until:
            self.pods_asked.clear()
        if not snapshot.pod or snapshot.pod == self.pod:
            return
        self.pod = snapshot.pod
        self.pod_by_neuro = self.pod in self.pods_asked
        self.pods_asked.discard(self.pod)

    def _hurt_after_all(self, snapshot: Snapshot) -> list[ShotsMissingOver]:
        """Notice, once for each, that a creature loses HP that she was told her shots do
        not hurt."""
        over = []
        for enemy in snapshot.enemies if self.missed else ():
            before = self.missed.get(enemy.id)
            if before is not None and enemy.hp > 0:
                self.missed[enemy.id] = enemy.hp if enemy.hp >= before else None
                if enemy.hp < before:
                    over.append(ShotsMissingOver(enemy))
        return over

    def _reach(self, snapshot: Snapshot, now: float) -> None:
        """Notice a target the Pod keeps firing at without ever hurting it.

        Some bosses take no damage while they talk, and the game does not say so.
        When the line-of-sight ray is unavailable, a machine on a lower level or
        behind a wall can soak up the whole fight.
        The rules skip it for a while if there are others.
        """
        health = {enemy.id: enemy.hp for enemy in snapshot.enemies} if self.blocked else {}
        for enemy_id, (until, hp) in list(self.blocked.items()):
            if now >= until or health.get(enemy_id, hp) < hp:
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
            return
        if self.shooting is None or self.shooting[0] != row.id or row.hp < self.shooting[1]:
            self.shooting = (row.id, row.hp, now)
            return
        self.shooting = (row.id, row.hp, self.shooting[2])  # its HP may have risen
        if now - self.shooting[2] < NO_HIT_SECONDS:
            return
        self.shooting = None
        self.blocked[row.id] = (now + SKIP_UNREACHABLE_SECONDS, row.hp)
        if row.id not in self.missed and row.id not in self.unhurt:
            self.unhurt[row.id] = (row.hp, now + UNHURT_SECONDS - NO_HIT_SECONDS)

    def _unhurt(self, snapshot: Snapshot, now: float) -> list[ShotsMissing]:
        """The creatures that have lost no HP for long enough to say so. Many a boss can be hurt
        a few seconds into its fight. Told once per scene, and of a small creature only when she
        picked it: in a crowd the Pod often shoots at one behind another."""
        told = []
        rows = {enemy.id: enemy for enemy in snapshot.enemies} if self.unhurt else {}
        for enemy_id, (hp, due) in list(self.unhurt.items()):
            row = rows.get(enemy_id)
            if (snapshot.mode != "world" or row is None or not hostile(row) or row.shielded
                    or row.hp < hp):
                del self.unhurt[enemy_id]
            elif now >= due:
                del self.unhurt[enemy_id]
                if row.id == self.focus or notable(row):
                    self.missed[row.id] = row.hp
                    told.append(ShotsMissing(row, focus=row.id == self.focus))
            else:
                self.unhurt[enemy_id] = (row.hp, due)
        return told

    def others_can_be_hurt(self, enemy: Enemy, snapshot: Snapshot) -> bool:
        """Whether the gun leaves this one alone for now and has another that it can hurt."""
        return enemy.id in self.blocked and any(
            other.id not in self.blocked and self.missed.get(other.id) is None
            and not other.shielded for other in hostiles(snapshot) if other.id != enemy.id)

    # Actions ---------------------------------------------------------------

    def suspension(self, snapshot: Snapshot) -> str | None:
        """Why her setting does not act right now, or None while it does."""
        if snapshot.mode not in ("world", "flight"):
            return phrases(
                "results.suspended.mode", human=self.human,
                player=snapshot.player or phrase("names.player"),
            )[snapshot.mode]
        if not snapshot.capabilities.fire:
            return phrase("results.suspended.no_fire")
        return None

    def heal_refusal(self, snapshot: Snapshot) -> str | None:
        """Why pod_heal would be refused right now, or None when it would work."""
        suspended = self.suspension(snapshot)
        if suspended:
            return phrase("results.not_now", reason=suspended)
        return self.healing.refusal(snapshot)

    def program_refusal(self, snapshot: Snapshot, program: str | None = None) -> str | None:
        """Why pod_program would refuse this program right now, or None when she can use
        it. Without a program: None when she can use any of them."""
        suspended = self.suspension(snapshot)
        if suspended:
            return phrase("results.not_now", reason=suspended)
        equipped = self._slots(snapshot)
        if not equipped or snapshot.program_lock:
            return self._locked(snapshot) or phrase("results.pod_program.none_equipped")
        if program is None:
            refusals = [self._slot_refusal(snapshot, slot) for slot in equipped]
            return None if None in refusals else refusals[0]
        return self._slot_refusal(snapshot, self._slot(snapshot, program))

    def _locked(self, snapshot: Snapshot) -> str | None:
        """Why the game takes no program at all, if there is a line for it."""
        reasons = phrases("results.suspended.program", human=self.human,
                          player=snapshot.player or phrase("names.player"))
        reason = reasons.get(snapshot.program_lock)
        return phrase("results.not_now", reason=reason) if reason else None

    def ready_programs(self, snapshot: Snapshot) -> list[str]:
        """The programs pod_program accepts right now."""
        names = dict.fromkeys(slot.program for slot in self._slots(snapshot))
        return [name for name in names if self.program_refusal(snapshot, name) is None]

    def _slots(self, snapshot: Snapshot) -> list[Slot]:
        return slots(snapshot) + kit_slots(snapshot, self.kit)

    def _slot(self, snapshot: Snapshot, program: str) -> Slot:
        """The Pod to fire a program from: the selected one if it is ready, otherwise another
        that is, one that carries the program before one that does not. Without a ready one,
        a Pod that only cools down."""
        selected = self._next_pod(snapshot)
        return min(
            (slot for slot in self._slots(snapshot) if slot.program == program),
            key=lambda slot: (not slot.ready, slot.busy, slot.pod != selected, slot.kit),
        )

    def _slot_refusal(self, snapshot: Snapshot, slot: Slot) -> str | None:
        program = slot.program or phrase("names.program")
        if self.program_requested:
            if slot.program == self.program_name:
                return phrase("results.pod_program.already", program=program)
            return phrase("results.pod_program.pending",
                          program=self.program_name or phrase("names.program"))
        if not slot.ready:
            if slot.cooldown_left == 0 or snapshot.mode == "flight":
                return phrase("results.pod_program.busy", program=program)
            able = [other for other in self._slots(snapshot)
                    if other.program == slot.program and not other.busy]
            kit = any(other.kit for other in able)
            seconds = [other.cooldown_left for other in able] if kit else [slot.cooldown_left]
            left = phrase("results.pod_program.cooling_left",
                          seconds=ceil(min(seconds))) if all(seconds) else ""
            return phrase("results.pod_program.cooling_kit" if kit else
                          "results.pod_program.cooling", program=program, left=left)
        return None

    def _fire_program(self, args: dict, snapshot: Snapshot) -> Outcome:
        held = self.suspension(snapshot)
        waits_for_play = snapshot.mode in HELD_MODES
        if waits_for_play:
            snapshot = self._as_in_play(snapshot)
        equipped = {slot.program.lower(): slot.program for slot in self._slots(snapshot)}
        if not equipped:
            return Outcome(False, phrase("results.not_now", reason=held) if held
                           else self.program_refusal(snapshot))
        named, charge = args.get("program"), args.get("charge", 0)
        if named is None and len(equipped) == 1:
            named = next(iter(equipped))
        program = equipped.get(named.strip().lower()) if isinstance(named, str) else None
        if set(args) - {"program", "charge"} or program is None:
            choices = phrase("results.pod_program.separator").join(equipped.values())
            return Outcome(False, phrase("results.pod_program.invalid", programs=choices))
        if type(charge) is not int or not 0 <= charge <= 2:
            return Outcome(False, phrase("results.pod_program.invalid_charge"))
        if self.program_requested and program == self.program_name and not held:
            return Outcome(True, phrase("results.pod_program.already", program=program))
        refusal = self.program_refusal(snapshot, program)
        left = self._cooldown_left(snapshot, program) or 0.0
        if waits_for_play:
            if left > WAIT_SECONDS:
                return Outcome(False, refusal)
            self.due[program] = waiting(charge, left)
            return Outcome(True, phrase("results.pod_program.waits_for_play",
                                        program=program, reason=held))
        if refusal:
            if (held or self.program_requested or snapshot.program_lock
                    or not 0 < left <= WAIT_SECONDS):
                return Outcome(False, refusal)
            self.due[program] = waiting(charge, left)
            return Outcome(
                True, phrase("results.pod_program.waits", program=program, seconds=ceil(left))
            )
        self.due.pop(program, None)
        slot = self._slot(snapshot, program)
        target = self.choose_target(snapshot) if slot.aimed else None
        if slot.needs_target and target is None:
            self.due[program] = waiting(charge, 0.0)
            return Outcome(True, phrase("results.pod_program.waits_for_target",
                                        program=program or phrase("names.program"),
                                        seconds=round(TARGET_SECONDS)))
        row = next((e for e in snapshot.enemies if e.id == target), None)
        shown = program or phrase("names.program")
        asked = charge
        # The flight unit's burst belongs to no Pod.
        several = bool(slot.pod) and len(snapshot.pods or ()) > 1
        on = phrase("results.pod_program.on_pod", pod=slot.pod) if several else ""
        if row:
            message = [phrase("results.pod_program.queued_at", program=shown, pod=on,
                              target=self.name(row, snapshot))]
        else:
            message = [phrase("results.pod_program.queued", program=shown, pod=on)]
        if several and slot.pod != self._next_pod(snapshot):
            message.append(phrase("results.pod_program.selects", pod=slot.pod))
        if charge:
            ready = sum(pod_free(pod) for pod in snapshot.pods or () if pod.pod != slot.pod)
            charge = 0 if program == SCANNER else min(charge, ready)
            if charge:
                message.append(phrases("results.pod_program.charging")[str(charge)]
                               if charge == asked else phrase("results.pod_program.charging_less"))
            else:
                message.append(phrase("results.pod_program.uncharged_scanner"
                                      if program == SCANNER else "results.pod_program.uncharged"))
        if self.program_sent and not self.program_requested:
            # The answer about the one before would be lost with the next request.
            self.due[program] = waiting(asked, 0.0)
            return Outcome(True, " ".join(message))
        self.program_nonce += 1
        self.program_requested = True
        self.program_sent = False
        self.program_name = program
        self.program_pod = slot.pod
        self.program_charge = charge
        self.program_ask = waiting(asked, 0.0)
        self.program_target = target
        self.program_follows = slot.aimed and not slot.needs_target
        self.program_by_rule = target is not None and target != self._picked(snapshot)
        self.revision += 1
        if slot.pod and (slot.pod != snapshot.pod or self.switch_requested):
            self._ask_for(slot.pod)
        return Outcome(True, " ".join(message))

    def _cooldown_left(self, snapshot: Snapshot, program: str) -> float | None:
        """Seconds until a Pod can fire it, or None when that is unknown."""
        return min(
            (slot.cooldown_left for slot in self._slots(snapshot)
             if slot.program == program and not slot.busy and slot.cooldown_left is not None),
            default=None,
        )

    def ready_in(self, program: str, pod: str | None, snapshot: Snapshot) -> float | None:
        """Seconds until she can fire a program again that this Pod has fired: 0 while another
        Pod can fire it, None when this one has no cooldown."""
        own = next((row.cooldown_left for row in snapshot.pods or () if row.pod == pod), None)
        if not own:
            return None
        able = [slot for slot in self._slots(snapshot) if slot.program == program]
        if any(slot.ready for slot in able):
            return 0.0
        return min((slot.cooldown_left for slot in able if slot.cooldown_left), default=own)

    def _as_in_play(self, snapshot: Snapshot) -> Snapshot:
        """The snapshot of a hold, which leaves out what the Pods can do, as it would be if
        play went on now."""
        if self.flight is not None:
            return self.flight
        # Whether the game takes an item changes from one moment to the next.
        capabilities = self.world_caps.model_copy(update={"heal": True})
        return snapshot.model_copy(update={"mode": "world", "capabilities": capabilities})

    def _fire_due(self, snapshot: Snapshot, seconds: float) -> None:
        """Fire what she asked for during its cooldown, while play was held or with nothing to
        aim at, once that is over. `seconds` of play have passed since the snapshot before."""
        if snapshot.mode in HELD_MODES:
            # The adapter may answer only when play goes on.
            self.answer_until = self.now + ANSWER_SECONDS
            return
        if snapshot.mode not in PLAY_MODES:
            self.end_due()
        blocked = not (snapshot.capabilities.fire and snapshot.capabilities.program)
        unanswered = self.program_sent and not self.program_requested
        for program, request in list(self.due.items()):
            carried = [slot for slot in self._slots(snapshot) if slot.program == program]
            aimless = (not blocked and self.choose_target(snapshot) is None
                       and any(slot.ready and slot.needs_target for slot in carried))
            if aimless:
                request.target_patience -= seconds
            elif not self.program_requested:
                request.patience -= seconds
            if not blocked and not carried:
                self._drop_due(program, "program_changed")
            elif request.target_patience < 0:
                self._drop_due(program, "no_target")
            elif request.patience < 0:
                self._drop_due(program, "input_unavailable" if blocked else "not_ready")
            elif not unanswered and not aimless and self.program_refusal(snapshot, program) is None:
                self._fire_program({"program": program, "charge": request.what}, snapshot)
                self.program_ask = request

    def _drop_due(self, program: str, reason: str) -> None:
        del self.due[program]
        self.withdrawn.append(self._not_fired(reason, program))

    def end_due(self, reason: str = "play_ended") -> None:
        """Drop everything that waits because of a load, a death or another android, and keep
        the lines that say so."""
        for program in list(self.due):
            self._drop_due(program, reason)
        self.healing.end_due(self._reason(reason))
        # After a load the game selects Pod A by itself.
        if self.pod_due and not (self.pod_due == BULLET_POD
                                 and (self.rule == "bullets" or reason == "play_ended")):
            self._not_switched(self.pod_due, reason)
        self.forget_due()

    def forget_due(self) -> None:
        """Drop everything that waits, without a line."""
        self.due.clear()
        self.healing.due = None
        if self.pod_due == BULLET_POD and self.rule == "bullets":
            self.bullet_pod_due = True  # her setting, which stays, needs that Pod
        self.pod_due = ""

    def _ask_for_due_pod(self, snapshot: Snapshot) -> None:
        """Ask the game for the Pod that waited for play."""
        pod, self.pod_due = self.pod_due, ""
        if snapshot.mode == "flight":
            if pod:
                self._not_switched(pod, "program_changed")
            return
        wanted = pod or (BULLET_POD if self.bullet_pod_due else "")
        self.bullet_pod_due = False
        if not wanted or self._next_pod(snapshot) == wanted:
            return
        if self.switches(snapshot):
            self._request_switch(wanted)
        elif pod:
            self._not_switched(pod, "pod_not_owned")

    def switches(self, snapshot: Snapshot) -> bool:
        """Whether there is another Pod to select right now."""
        return snapshot.mode != "flight" and len(snapshot.pods or ()) > 1

    def _switch_pod(self, args: dict, snapshot: Snapshot) -> Outcome:
        suspended = self.suspension(snapshot)
        held = snapshot.mode in HELD_MODES
        if suspended and not held:
            return Outcome(False, phrase("results.not_now", reason=suspended))
        if held:
            snapshot = self._as_in_play(snapshot)
        # While the human fishes, the selected Pod is the lure.
        if snapshot.program_lock == "fishing" and not held:
            return Outcome(False, self._locked(snapshot))
        if not self.switches(snapshot):
            return Outcome(False, phrase("results.pod_switch.unavailable"))
        owned = [pod.pod for pod in snapshot.pods]
        wanted = args.get("pod")
        pod = wanted.strip().upper() if isinstance(wanted, str) else None
        if set(args) != {"pod"} or pod not in owned:
            choices = phrase("results.pod_switch.separator").join(owned)
            return Outcome(False, phrase("results.pod_switch.invalid", pods=choices))
        kind = phrases("status.pod_kind")[pod]
        self.pod_due, self.bullet_pod_due = "", False
        if pod == snapshot.pod and not self.switch_requested:
            return Outcome(True, phrase("results.pod_switch.already", pod=pod, kind=kind))
        if held:
            self.pod_due = pod
            return Outcome(True, phrase("results.pod_switch.waits_for_play", pod=pod, kind=kind,
                                        reason=suspended))
        self._request_switch(pod)
        return Outcome(True, phrase("results.pod_switch.queued", pod=pod, kind=kind))

    def _request_switch(self, pod: str) -> None:
        if self.switch_requested and pod == self.switch_pod:
            return
        self.switch_nonce += 1
        self.switch_requested = True
        self.switch_pod = pod
        self._ask_for(pod)

    def taunt_refusal(self, snapshot: Snapshot) -> str | None:
        """Why pod_taunt would be refused right now, or None when it would not."""
        suspended = self.suspension(snapshot)
        if suspended:
            return phrase("results.not_now", reason=suspended)
        return self.taunt.refusal(snapshot, lambda enemy: self.name(enemy, snapshot))

    def execute(self, name: str, args: dict, snapshot: Snapshot) -> Outcome:
        if name == "pod_target":
            return self._set_target(args, snapshot)
        if name == "pod_fire":
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, phrase("results.pod_fire.invalid"))
            changed, self.gun_on = self.gun_on != args["on"], args["on"]
            self.gun_used = True
            self._setting_changed()
            if self.gun_on:
                return Outcome(True, phrase("results.pod_fire.on" if changed
                                            else "results.pod_fire.already_on"))
            return Outcome(True, phrase("results.pod_fire.off" if changed
                                        else "results.pod_fire.already_off"))
        if name == "pod_program":
            return self._fire_program(args, snapshot)
        if name == "pod_switch":
            return self._switch_pod(args, snapshot)
        if name == self.self_destruct.action(snapshot):
            return Outcome(*self.self_destruct.start(snapshot, self.suspension(snapshot)))
        if name == "partner_stance":
            applies = snapshot.mode in (*STANCE_MODES, "flight")  # it has its own word on flight
            held = None if applies else self.suspension(snapshot)
            done, message = self.partner.set(args, snapshot, held)
            if done:
                self._setting_changed()
            return Outcome(done, message)
        if name == "pod_taunt":
            refusal = self.taunt_refusal(snapshot)
            return Outcome(False, refusal) if refusal else Outcome(True, self.taunt.request(
                snapshot, lambda enemy: self.name(enemy, snapshot), self.choose_target(snapshot)))
        if name == "pod_heal":
            held = self.suspension(snapshot)
            if held and snapshot.mode not in HELD_MODES:
                return Outcome(False, phrase("results.not_now", reason=held))
            if held:
                snapshot = self._as_in_play(snapshot)
            return Outcome(*self.healing.use(args, snapshot, held))
        if name == "pod_light":
            if not snapshot.capabilities.light:
                suspended = self.suspension(snapshot)
                return Outcome(False, phrase("results.not_now", reason=suspended) if suspended
                               else phrase("results.pod_light.unavailable"))
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, phrase("results.pod_light.invalid"))
            on = args["on"]
            # The flashes of a taunt say nothing about her setting.
            same = (snapshot.light_on == on and self.light in (None, on)
                    and not self.taunt.requested)
            self.light = on
            self._setting_changed()
            if on:
                return Outcome(True, phrase("results.pod_light.already_on" if same
                                            else "results.pod_light.on"))
            return Outcome(True, phrase("results.pod_light.already_off" if same
                                        else "results.pod_light.off"))
        return Outcome(False, phrase("results.unknown_action", action=str(name)[:60]))

    def _set_target(self, args: dict, snapshot: Snapshot) -> Outcome:
        if set(args) != {"target"} or not isinstance(args["target"], str):
            return Outcome(False, phrase("results.pod_target.invalid"))
        rule = args["target"].strip().lower().removeprefix("rule").strip(" :")
        if rule in ("nearest", "nearest hostile"):  # half of what the rule locked does
            rule = "locked"
        was_on = self.gun_on
        if rule in RULES:
            same = rule == self.rule and self.focus is None
            self.rule = rule
            self.bullet_pod_due = False
            self._clear_focus()
            self._retargeted(snapshot)
            message = [self.rule_effect(snapshot)] if not same else (
                [phrase("results.pod_target.already_rule")] if was_on else [])
            if rule == "bullets" and self._select_bullet_pod(snapshot):
                message.append(phrase("results.pod_program.selects", pod=BULLET_POD))
            if not was_on:
                message.append(phrase("results.pod_fire.on"))
            return Outcome(True, " ".join(message))
        if snapshot.mode == "flight":
            return Outcome(False, phrase("results.pod_target.enemy_in_flight", human=self.human))
        if not self.world_caps.independent_target:
            return Outcome(
                False, phrase("results.pod_target.enemy_on_shared_aim", human=self.human)
            )
        row, fitting = self._named(args["target"], snapshot)
        if row is None and not self.known(args["target"]):
            message = [phrase("results.pod_target.invalid")]
            if self.named_targets(snapshot):
                message.append(self._choices(snapshot))
            return Outcome(False, " ".join(message))
        if row is None and snapshot.mode not in ("world", "flight"):
            # A cutscene or a load shows no enemies; nothing is gone.
            return Outcome(False, phrase("results.not_now", reason=self.suspension(snapshot)))
        if row is not None and row.ally:
            return Outcome(
                False,
                phrase(
                    "results.pod_target.ally",
                    target=self.name(row, snapshot),
                    choices=self._choices(snapshot),
                ),
            )
        if row is None or not nearby(row):
            choices = self._choices(snapshot)
            return Outcome(False, phrase("results.pod_target.gone", choices=choices))
        fighting = self._focusable(row, snapshot)
        if not fighting and not self.provoke:
            return Outcome(
                False,
                phrase(
                    "results.pod_target.peaceful"
                    if row.hostile is False
                    else "results.pod_target.not_hostile",
                    target=self.name(row, snapshot),
                    choices=self._choices(snapshot),
                ),
            )
        same = self.focus == row.id
        self.focus = row.id
        self.focus_enemy = row
        self.focus_provoke = not fighting
        self.focus_missing_since = None
        self._retargeted(snapshot)
        name, several = self.name(row, snapshot), fitting > 1 and not same
        if not shootable(row):
            # Behind a wall or untargetable: listed with its ID all the same.
            aim = self.describe_rule(snapshot)
            message = [phrase("results.pod_target.nearest_of_later", target=name, count=fitting,
                              aim=aim) if several
                       else phrase("results.pod_target.later", target=name, aim=aim)]
        elif several:
            message = [phrase("results.pod_target.nearest_of", target=name, count=fitting)]
        else:
            message = [phrase("results.pod_target.already" if same else "results.pod_target.set",
                              target=name)]
        if not hostile(row) and not same:
            message.append(phrase("results.pod_target.may_start_fight"))
        if not was_on:
            message.append(phrase("results.pod_fire.on"))
        return Outcome(True, " ".join(message))

    def _select_bullet_pod(self, snapshot: Snapshot) -> bool:
        """Have `control` ask for the Pod that the rule `bullets` needs, as soon as the
        game takes a switch. Says whether that changes the selected Pod."""
        if self._next_pod(snapshot) == BULLET_POD:
            return False
        self.pod_due, self.bullet_pod_due = "", True
        return self.switches(snapshot)

    def _retargeted(self, snapshot: Snapshot) -> None:
        """Switch the gun on for a new target, and drop a pending program aimed at another."""
        self.gun_on = self.gun_used = True
        self._aim_changed(self.choose_target(snapshot), "order_changed")
        self._setting_changed()

    def _named(self, text: str, snapshot: Snapshot) -> tuple[Enemy | None, int]:
        """The enemy a target text names, and how many enemies fit it.

        An ID names one enemy. A name can fit several: the nearest hostile is taken,
        and the nearest of the others only when none of them is hostile.
        """
        ids = self.resolve(text, [e.id for e in snapshot.enemies if nearby(e) and not e.ally])
        rows = [e for e in snapshot.enemies if e.id in ids]
        if len(rows) > 1:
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
        """Every hostile pod_target accepts right now."""
        if not self.picks_one(snapshot):
            return []
        return [
            e for e in snapshot.enemies
            if nearby(e) and not e.ally and self._focusable(e, snapshot)
        ]

    def named_targets(self, snapshot: Snapshot) -> list[Enemy]:
        """Every creature pod_target accepts right now, the ones that are not hostile too."""
        if not self.provoke:
            return self.focus_targets(snapshot)
        if not self.picks_one(snapshot):
            return []
        return [e for e in snapshot.enemies if nearby(e) and not e.ally]

    def _choices(self, snapshot: Snapshot) -> str:
        rows = self.named_targets(snapshot)
        rows.sort(key=lambda e: (not hostile(e), not e.boss, e.distance))
        if not rows:
            return phrase("results.targets.none")
        targets = phrase("results.targets.separator").join(self.label(e) for e in rows[:6])
        return phrase("results.targets.valid", targets=targets)

    # Actuation -------------------------------------------------------------

    def _picked(self, snapshot: Snapshot) -> str | None:
        """The one creature she picked, while the Pod can hit it."""
        row = next((e for e in snapshot.enemies if e.id == self.focus), None)
        return row.id if row is not None and self._in_aim(row) else None

    def _in_aim(self, enemy: Enemy) -> bool:
        """Whether the Pod can hit it, or could a moment ago while it aimed at it."""
        return shootable(enemy) or (
            enemy.id == self.aim and self.now - self.sighted.get(enemy.id, -inf) < SIGHT_SECONDS
            and shootable(enemy.model_copy(update={"visible": None}))
        )

    def choose_target(self, snapshot: Snapshot) -> str | None:
        """The creature the Laser goes at, and the gun too unless it aims at bullets."""
        if picked := self._picked(snapshot):
            return picked
        targets = lockable_first(automatic_targets(snapshot, self._in_aim))
        # The game drops every hit on one that is too far outside the picture.
        targets = [e for e in targets if e.in_picture] or targets
        unblocked = [e for e in targets if e.id not in self.blocked]
        # With nothing else to aim at, a skipped target is still worth the shots.
        available = unblocked or targets
        if self.rule == "locked":
            lock = next((e for e in snapshot.enemies if e.id == snapshot.human_target), None)
            # The human chose this one; only positively peaceful creatures are refused.
            if (lock is not None and self._in_aim(lock) and lock.hostile is not False
                    and (lock.id not in self.blocked or not unblocked)):
                return lock.id
        if not available:
            return None
        # Shots at a shielded enemy are wasted until the shield drops, and those at one that
        # is about to fall are wasted for good. One whose fight pauses can wait.
        def rank(enemy: Enemy) -> tuple[bool, bool, bool]:
            return dying(enemy), enemy.shielded, enemy.paused

        best = min(available, key=lambda e: (*rank(e), e.distance, e.id))
        for enemy in available:
            if (enemy.id == self.aim and enemy.distance - best.distance < NEARER_METERS
                    and rank(enemy) == rank(best)):
                return enemy.id
        return best.id

    def _pod_aim(self, snapshot: Snapshot) -> str | None:
        """The target the adapter is given, if this Pod or a program on its way can aim at one."""
        program = (self.program_requested
                   and (self.program_follows or self.program_target is not None
                        and snapshot.capabilities.laser)
                   and snapshot.mode != "flight")
        if not (snapshot.capabilities.independent_target or program):
            return None
        if self.aims_at_bullets(snapshot) and not program:
            return None
        target = self.choose_target(snapshot)
        if program and not self.program_follows and not self.program_charge and any(
            enemy.id == self.program_target and nearby(enemy)
            and enemy.targetable and not enemy.ally
            and not (self.program_by_rule and dying(enemy) and target)
            for enemy in snapshot.enemies
        ):
            # The adapter may wait a few seconds for the game to take the Laser. Meanwhile a
            # rule can prefer another creature, or this one can step behind something.
            return self.program_target
        return target

    def control(self, snapshot: Snapshot, connected: bool, now: float = 0.0) -> Control:
        active = self.active(snapshot, connected)
        if not active:
            self.cancel_program(
                "ownership_lost", interrupted=connected and snapshot.mode in HELD_MODES)
            self._drop_switch("ownership_lost")
            self.taunt.end("ownership_lost")
            self.healing.withdraw("ownership_lost")
        target = None
        fire = False
        intercept = False
        if active:
            self._ask_for_due_pod(snapshot)
            target = self._pod_aim(snapshot)
            thing = locked_object(snapshot) if self.rule == "locked" else None
            if snapshot.capabilities.independent_target and self.aims_at_bullets(snapshot):
                intercept = self.gun_on and snapshot.capabilities.intercept
                fire = self.intercepts(snapshot)
            elif (snapshot.capabilities.independent_target and thing
                    and not self._picked(snapshot) and not self.program_requested):
                target, fire = thing, self.gun_on
            elif snapshot.capabilities.independent_target:
                fire = self.gun_on and any(
                    enemy.id == target and self._in_aim(enemy) for enemy in snapshot.enemies
                )
            else:
                # Shared aim: the game points the Pod where the human aims. A flight unit's guns
                # have no target at all, and what shoots at it can be out of the snapshot's reach.
                fire = self.gun_on and bool(
                    snapshot.mode == "flight" or thing or hostiles(snapshot))
            fire = fire and not self.taunt.requested
            self._aim_changed(target, "target_lost")
        self.aim = target
        self.current_target = target if fire and not intercept else None
        if self.current_target is not None:
            self.recent[self.current_target] = now
        requested = active and self.program_requested
        return Control(
            session=snapshot.session,
            based_on_seq=snapshot.seq,
            revision=self.revision,
            takeover=active,
            fire=fire,
            target=target,
            program_nonce=self.program_nonce if requested else 0,
            program_pod=self.program_pod or None if requested else None,
            program=self.program_name if requested else "",
            program_charge=self.program_charge if requested else 0,
            program_kit=requested and bool(self.kit and self.program_pod),
            switch_nonce=self.switch_nonce if self.switch_requested else 0,
            switch_pod=self.switch_pod if self.switch_requested else None,
            self_destruct_nonce=self.self_destruct.request(active and snapshot.mode != "flight"),
            taunt_nonce=self.taunt.nonce if self.taunt.requested else 0,
            taunt_target=self.taunt.target if self.taunt.requested else None,
            **self.healing.fields(),
            light=self.light if active else None,
            partner_stance=self.partner.stance
            if connected and snapshot.mode in STANCE_MODES else None,
            intercept=intercept,
        )

    def _answered(self, feedback: PodFeedback) -> bool:
        """Whether the adapter says what became of the last request for a program."""
        return (feedback.program_nonce == self.program_nonce
                and feedback.program_status in ("activated", "rejected"))

    def program_observed(
        self, snapshot: Snapshot, now: float | None = None
    ) -> ProgramFailed | None:
        """The line for a requested program that the game did not fire. Each call returns
        the next one, and None after the last."""
        if self.withdrawn:
            return self.withdrawn.pop(0)
        if self.scope != (snapshot.session, snapshot.scene or snapshot.location) or not (
            self.program_sent or self.program_requested
        ):
            return None
        feedback = snapshot.pod_feedback
        if not self._answered(feedback):
            if self.program_requested or self.now < self.answer_until:
                return None
            # The adapter never looked at it: it was taken back too soon.
            self.program_sent = False
            return self._not_fired(self.program_dropped) if self.program_dropped else None
        reason = feedback.program_reason
        target, charge = self.program_target, self.program_charge
        self.program_sent = True  # the adapter has just answered for it
        # The adapter can notice a hold or the end of a target before a snapshot shows it. It
        # also loses a machine that changes to its other body, though that is still there.
        aim = self.choose_target(snapshot)
        self.cancel_program(reason, interrupted=reason == "ownership_lost" or (
            reason == "target_lost" and aim is not None
            and (self.program_by_rule or aim == target)))
        self.program_sent = False
        if feedback.program_status == "activated":
            if self.due.get(self.program_name) is self.program_ask:
                del self.due[self.program_name]  # it went off just before the hold
            if now is not None and any(e.id == target for e in snapshot.enemies):
                # What a program was fired at is her target, with the gun off too.
                self.recent[target] = now
            self.outcomes.launched(snapshot, self.program_name, self.program_pod,
                                   target if self.program_name == LASER else None,
                                   feedback.program_charge if charge else None)
            return None
        if not self.program_dropped:
            return None
        # All that the adapter knows of a request that was taken back is `order_changed`, and of
        # another android `program_changed`, because other Pods are there.
        if reason == "order_changed" or self.program_dropped == "player_changed":
            reason = self.program_dropped
        return self._not_fired(reason)

    def switch_observed(self) -> Phrase | None:
        """The line for a Pod she asked for that the game did not select."""
        line, self.switch_failed = self.switch_failed, None
        return line
