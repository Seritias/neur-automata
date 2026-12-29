from dataclasses import dataclass

from .controller import Controller
from .models import Snapshot
from .neuro_text import phrase
from .world import PLAY_MODES, WorldTracker, hostiles

SPACING_SECONDS = 60.0
# The spacing of a critical moment once the HP has been out of danger since the last request.
CRITICAL_SPACING_SECONDS = 5.0
# A request without an answer for this long no longer holds back the next one. The SDK
# can neither withdraw a request nor report that it was dropped.
UNANSWERED_SECONDS = 300.0
CRITICAL_HP = 0.25
# How bad a critical moment is: one more hit like the hardest would kill, or under a quarter.
ONE_HIT, LOW = 1, 2
# The idle check: how long the fight has run, and play time without an action.
IDLE_FIGHT_SECONDS = 10.0
IDLE_SECONDS = 300.0
# Programs that protect or heal the android rather than attack.
SUPPORT_PROGRAMS = frozenset({"Repair", "P Shield", "M Shield"})


@dataclass(frozen=True)
class Force:
    kind: str
    query: str
    priority: str
    silent: bool
    options: tuple[str, ...]
    # In place of the status.
    state: str | None = None
    # Whether it holds back the next request.
    spaced: bool = True
    # Whether a critical moment may take its place while it is open.
    gives_way: bool = False
    # What a critical moment is about. Once she has answered, it does not come again in the
    # same fight until the HP has been out of that danger, unless her answer came to nothing.
    danger: int = 0
    # Whether she forgets the state and the query once she has answered.
    ephemeral: bool = True
    # Whether the query gives the android's HP, which the state then leaves out.
    tells_hp: bool = False


class ForceScheduler:
    """The three cases of a fight in which Neuro is asked for a decision, and the one open
    request, which can also be the dialogue choice's (choices.py). That one replaces a
    request that is still open, because the game waits for it.

    Every option on offer would be accepted at that moment. The SDK retries a force
    whose action failed, so the session answers an option that has stopped working
    since with an explanation instead of a failure.
    """

    def __init__(self, *, idle_check: bool = True):
        self.idle_check = idle_check
        # The options of the request she has not answered yet.
        self.offered: frozenset[str] = frozenset()
        self.offered_at = float("-inf")
        # The options of an unanswered request whose place this one took. The SDK cannot
        # withdraw it, so she may still answer both, in either order.
        self.replaced: frozenset[str] = frozenset()
        self.void = False  # nothing she could answer it with is left
        self.gives_way = False
        self.last_force = float("-inf")
        self.recovered = False  # whether the HP has been out of danger since then
        self.last_idle = float("-inf")
        self.last_action = 0.0  # play time
        # She chose to do nothing in the current fight.
        self.stood_by = False
        # Since when, in play time, nobody shoots unless she does.
        self.waiting_since: float | None = None
        # The danger that the latest request is about, and what it offers.
        self.asking = 0
        self.options: frozenset[str] = frozenset()
        # The danger that she has answered for, and with which action. It is any of these when
        # two requests were open.
        self.answered = 0
        self.settled_by: set[str] = set()

    def critical(
        self, snapshot: Snapshot, tracker: WorldTracker, controller: Controller,
        registered: set[str], now: float, news: str = "",
    ) -> Force | None:
        """The request of a critical moment, if it is due now. `news` that the android is hurt
        opens it."""
        self._follow(snapshot, tracker, controller)
        danger = self._danger(snapshot, tracker)
        spacing = CRITICAL_SPACING_SECONDS if self.recovered else SPACING_SECONDS
        if (
            not danger or danger <= self.answered or now - self.last_force < spacing
            or not registered or not self._fighting(snapshot, tracker)
            # Neuro handles one force at a time.
            or self.open(now) and not self.gives_way
        ):
            return None
        return self._critical(snapshot, tracker, controller, registered, danger, news)

    def due(
        self,
        snapshot: Snapshot,
        tracker: WorldTracker,
        controller: Controller,
        registered: set[str],
        now: float,
        *,
        speaking: bool = False,
    ) -> Force | None:
        """The request to send now, if any. The idle check has a low priority, so Neuro would
        answer it only after what she is `speaking` about. It is asked then, with the state of
        that moment, or not at all if she has acted or the fight is over."""
        critical = self.critical(snapshot, tracker, controller, registered, now)
        # One that another request replaced has been asked too.
        if (
            critical or speaking or self.open(now) or now - self.last_idle < IDLE_SECONDS
            # A critical moment has not asked her to shoot.
            or now - self.last_force < SPACING_SECONDS and self.waiting_since is None
            or not registered or not self._fighting(snapshot, tracker)
        ):
            return critical
        return self._idle(snapshot, tracker, controller, registered)

    def _follow(
        self, snapshot: Snapshot, tracker: WorldTracker, controller: Controller
    ) -> None:
        """Note what this snapshot changes. The same one again changes nothing more."""
        if snapshot.mode == "hacking":  # what comes after it is another moment
            self.last_force = float("-inf")
        if snapshot.mode in PLAY_MODES:
            if not self._waits_for_her(snapshot, controller):
                self.waiting_since = None
            elif self.waiting_since is None:
                self.waiting_since = tracker.played
        danger = self._danger(snapshot, tracker)
        if not tracker.in_combat:
            self.answered = 0
            self.stood_by = False
        elif danger is not None:
            self.answered = min(self.answered, danger)
        if danger == 0:
            self.recovered = True

    def asks_to_shoot(self, snapshot: Snapshot, controller: Controller, now: float) -> bool:
        """Whether news that a fight begins, or that the guns in it are hers, is a request."""
        return (self.idle_check and self._waits_for_her(snapshot, controller)
                and now - self.last_idle >= IDLE_SECONDS)

    def shoot(
        self, snapshot: Snapshot, tracker: WorldTracker, controller: Controller,
        registered: set[str], now: float, news: str, hurt: bool,
    ) -> Force | None:
        """The request in place of such `news`, or None when it has to go out as it is. That of
        a critical moment comes first. She is asked to shoot after that one, by the idle check.
        `hurt` says whether the news gives the HP."""
        if (self.critical(snapshot, tracker, controller, registered, now)
                or not self.asks_to_shoot(snapshot, controller, now) or self.open(now)
                or not self._fighting(snapshot, tracker)):
            return None
        options = self._options(snapshot, controller, registered)
        if not options:
            return None
        query = phrase("forces.start.query", news=news)
        # Remembered like the news whose place it takes.
        return Force("fight start", query, "low", False, options, spaced=False, gives_way=True,
                     ephemeral=False, tells_hp=hurt)

    @staticmethod
    def _fighting(snapshot: Snapshot, tracker: WorldTracker) -> bool:
        return (
            snapshot.mode in PLAY_MODES and tracker.fighting and bool(hostiles(snapshot))
            and snapshot.trial != "no_pod"  # every answer on offer would lose the fight
        )

    def _waits_for_her(self, snapshot: Snapshot, controller: Controller) -> bool:
        """Whether nobody shoots at all, because she has never set the gun and the human's
        button is hers, and she has not chosen that for this fight."""
        return snapshot.capabilities.fire and not (
            controller.gun_used or controller.gun_on or self.stood_by)

    @staticmethod
    def _danger(snapshot: Snapshot, tracker: WorldTracker) -> int | None:
        """How much danger the android's HP is in, None when that is unknown."""
        hp, maximum = snapshot.player_hp, snapshot.player_max_hp
        if hp is None or not maximum:
            return None
        if 0 < hp < CRITICAL_HP * maximum:
            return LOW
        return ONE_HIT if 0 < hp <= tracker.toll.hardest_hit else 0

    @staticmethod
    def _critical(
        snapshot: Snapshot, tracker: WorldTracker, controller: Controller,
        registered: set[str], danger: int, news: str = "",
    ) -> Force | None:
        hp, maximum = snapshot.player_hp, snapshot.player_max_hp
        # For ten seconds after a self-destruct the android lies on the ground and can use
        # no item, so a request now would leave out what heals it.
        if snapshot.player_action == "self_destruct_final":
            return None
        # Each action that can save the android now, with what the query calls it.
        ready = {}
        separator = phrase("forces.critical.separator")
        programs = [p for p in controller.ready_programs(snapshot) if p in SUPPORT_PROGRAMS]
        if programs:
            ready["pod_program"] = separator.join(programs)
        if controller.heal_refusal(snapshot) is None:
            sizes = controller.healing.sizes(snapshot)
            ready["pod_heal"] = phrase("forces.critical.items", sizes=separator.join(sizes))
        ready = {name: what for name, what in ready.items() if name in registered}
        if not ready:
            return None
        named = separator.join(ready.values())
        hit = (phrase("forces.critical.hit", damage=tracker.toll.hardest_hit)
               if hp <= tracker.toll.hardest_hit else "")
        query = phrase(
            "forces.critical.after_news", news=news, hit=hit, ready=named
        ) if news else phrase(
            "forces.critical.query",
            player=snapshot.player or phrase("forces.critical.unnamed_player"),
            hp=hp,
            max_hp=maximum,
            hit=hit,
            ready=named,
        )
        return Force("critical moment", query, "high", False, (*ready, "pod_stand_by"),
                     danger=danger, ephemeral=not news, tells_hp=True)

    def _idle(
        self,
        snapshot: Snapshot,
        tracker: WorldTracker,
        controller: Controller,
        registered: set[str],
    ) -> Force | None:
        idle = tracker.played - self.last_action
        early = self.waiting_since is not None and (
            min(idle, tracker.played - self.waiting_since) >= IDLE_FIGHT_SECONDS)
        if (not self.idle_check or tracker.fight_seconds < IDLE_FIGHT_SECONDS
                or idle < IDLE_SECONDS and not early):
            return None
        options = self._options(snapshot, controller, registered)
        if not options:
            return None
        query = phrase("forces.idle.query", seconds=round(tracker.fight_seconds))
        return Force("idle check", query, "low", True, options, spaced=False, gives_way=True)

    @staticmethod
    def _options(
        snapshot: Snapshot, controller: Controller, registered: set[str]
    ) -> tuple[str, ...]:
        """The actions of a fight that work right now and pod_stand_by, or nothing."""
        works = {
            "pod_target": snapshot.mode == "world" and snapshot.capabilities.independent_target,
            "pod_fire": snapshot.capabilities.fire,
            "pod_program": controller.program_refusal(snapshot) is None,
            "pod_taunt": controller.taunt_refusal(snapshot) is None,
        }
        options = [name for name, usable in works.items() if usable and name in registered]
        return (*options, "pod_stand_by") if options else ()

    def sending(self, force: Force, now: float) -> None:
        # Set before awaiting the websocket send; receive may process a reply while it yields.
        self.replaced = self.offered if self._answerable(now) else frozenset()
        self.offered = self.options = frozenset(force.options)
        self.offered_at = now
        self.void = False
        self.asking = force.danger
        self.gives_way = force.gives_way
        if force.gives_way:
            self.last_idle = now
        if force.spaced:
            self.last_force = now
            self.recovered = False

    def withdraw(self, *names: str) -> None:
        """A request that offered nothing but these actions has lost its subject."""
        if self.offered <= set(names):
            self.offered = frozenset()

    def unregistered(self, names: set[str]) -> None:
        """A request whose actions are all gone holds back no other. An answer that is
        already on its way still counts for it."""
        if self.offered and self.offered - {"pod_stand_by"} <= names:
            self.void = True

    def held(self, now: float) -> frozenset[str]:
        """The actions that must stay registered as they are for the open request."""
        return self.offered if self.open(now) else frozenset()

    def answers(self, name: str, now: float) -> bool:
        """Whether this action can still answer a request, one that was replaced included."""
        return name in self.held(now) or (
            name in self.replaced and now - self.offered_at < UNANSWERED_SECONDS
        )

    def open(self, now: float) -> bool:
        """Whether a request still waits for its answer and holds back the next."""
        return not self.void and self._answerable(now)

    def _answerable(self, now: float) -> bool:
        return bool(self.offered) and now - self.offered_at < UNANSWERED_SECONDS

    def acted(self, name: object, played: float, now: float) -> bool:
        """Note an action of hers; True when it answers the open request."""
        self.last_action = played
        self.stood_by |= name == "pod_stand_by"
        if not isinstance(name, str) or now - self.offered_at >= UNANSWERED_SECONDS:
            return False
        if name in self.offered:
            # With an option of both it can be the answer to either.
            self.replaced = self.replaced and self.replaced | self.offered
            self.offered = frozenset()
            if self.asking:
                self.answered, self.settled_by = max(self.answered, self.asking), {name}
            return True
        if name in self.replaced:
            self.replaced = frozenset()
            if self.asking and name in self.options:  # it can be the answer to that one too
                self.settled_by.add(name)
            return True
        return False

    def failed(self, name: str) -> None:
        """An action of hers did nothing. If it was her answer, the danger is not settled."""
        if name in self.settled_by:
            self.answered = 0

    def new_game(self) -> None:
        """The game has closed. The gun is as if never hers, so the next first fight asks."""
        self.stood_by = False
        self.last_idle = float("-inf")

    def reset_connection(self, played: float) -> None:
        if self.offered:  # the request that is still open ended with the connection
            self.last_force = self.last_idle = float("-inf")
        self.offered = self.replaced = frozenset()
        self.answered = 0
        self.last_action = played
