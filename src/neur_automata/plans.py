"""Experimental fight plans: concrete choices, built from the fight, that Neuro can switch at will.

With standing orders Neuro names a targeting rule once and the Pod applies it
for the rest of the session, so her one choice is hard to see. Here a fight
offers her options built from what is actually there: the boss, whatever just
hit the android, a pack, the human's lock-on target. When something new comes
up mid-fight she hears that option too. Her pick takes effect at once and
holds until she picks another, so she can change tactics, stop shooting or
start again whenever she likes.
"""

from collections import Counter
from dataclasses import dataclass

from .controller import Controller, Outcome
from .models import Snapshot, Strategy
from .world import (
    Destroyed,
    FocusEnded,
    ShotsMissing,
    WorldTracker,
    display_name,
    kind_of,
    notable,
)

PLAN_KEYS = ("boss", "revenge", "swarm", "back_up", "guard", "closest", "hold")
# How the Pod picks targets under each plan once its first targets are gone.
STRATEGIES: dict[str, Strategy] = {
    "boss": "biggest",
    "revenge": "revenge",
    "swarm": "weakest",
    "back_up": "assist",
    "guard": "protect",
    "closest": "nearest",
    "hold": "hold",
}
# Options that are always there; only the others are news worth telling her.
EVERYDAY = frozenset({"closest", "hold", "guard"})
SWARM_SIZE = 3


def strategy_text(strategy: Strategy, human: str, player: str) -> str:
    return {
        "nearest": "shoot whatever is closest",
        "weakest": "pick off the weakest first",
        "biggest": "go for the boss or the toughest one first",
        "revenge": f"go after whatever last hit {player}",
        "assist": f"shoot what {human} is locked onto, otherwise whatever is closest",
        "protect": f"guard {player} and shoot down shots aimed at them",
        "hold": "hold fire",
    }[strategy]


@dataclass(frozen=True)
class Option:
    key: str
    text: str
    focus: str | None = None  # a native ID the Pod takes on first
    kind: str | None = None  # a kind_of() value the Pod clears first, weakest first


def options(snapshot: Snapshot, controller: "PlanController") -> list[Option]:
    """What Neuro's Pod could do right now, built from the fight."""
    if snapshot.mode != "world" or not snapshot.capabilities.independent_target:
        return []
    rows = controller.focus_targets(snapshot)
    if not rows:
        return []
    label, human = controller.label, controller.human
    player = snapshot.player or "the android"
    found: list[Option] = []
    big = [e for e in rows if e.boss or notable(e)]
    if big:
        boss = max(big, key=lambda e: (e.boss, e.max_hp or e.hp))
        found.append(Option("boss", f"Take on {label(boss)} first ({boss.hp} HP)", boss.id))
    grudge = next((e for e in rows if e.id == controller.grudge), None)
    if grudge is not None:
        found.append(Option("revenge", f"Get {label(grudge)}, which just hit {player}",
                            grudge.id))
    kinds = Counter(kind_of(e) for e in rows)
    pack, size = kinds.most_common(1)[0]
    if size >= SWARM_SIZE:
        name = display_name(next(e.name for e in rows if kind_of(e) == pack))
        found.append(Option("swarm", f"Clear out the {size} {name} units, weakest first",
                            kind=pack))
    lock = next((e for e in rows if e.id == snapshot.human_target), None)
    if lock is not None:
        found.append(Option("back_up", f"Back {human} up on {label(lock)}", lock.id))
    if snapshot.capabilities.intercept:
        found.append(Option("guard", f"Guard {player} and shoot down enemy shots"))
    found.append(Option("closest", "Shoot whatever is closest"))
    found.append(Option("hold", f"Stop shooting and leave it to {human} for now"))
    return found


def news(found: list[Option]) -> list[Option]:
    return [option for option in found if option.key not in EVERYDAY]


class PlanController(Controller):
    """Neuro's Pod fights on the plan she picked last, which she can change at any time."""

    plans = True

    def __init__(self, *, tracker: WorldTracker, provoke: bool = False,
                 human: str = "the human"):
        super().__init__(provoke=provoke, human=human, label=tracker.aliases.label)
        self.tracker = tracker
        # The Pod is hers from the start; until she picks, it shoots what is closest.
        self.plan = "closest"
        self.strategy = "nearest"
        self.owned = self.ordered = True
        self.kind_focus: tuple[str, str] | None = None  # (kind, display name)

    # State -----------------------------------------------------------------

    def awaiting_order(self) -> bool:
        return False

    def plan_text(self, player: str = "the android") -> str:
        return strategy_text(self.strategy, self.human, player)

    def describe(self) -> str:
        text = f"your Pod's plan: {self.plan_text()}"
        if self.focus_enemy is not None:
            text += f", taking on {self.label(self.focus_enemy)} first"
        elif self.kind_focus is not None:
            text += f", clearing out the {self.kind_focus[1]} units first"
        return text

    def observe(
        self, snapshot: Snapshot, now: float, destroyed: list[Destroyed] | None = None
    ) -> list[FocusEnded | ShotsMissing]:
        if not self.tracker.in_combat:
            self.kind_focus = None
        hit = self.tracker.hit_by
        if hit is not None and hit[0] is not None:
            self.grudge = hit[0].id
        return super().observe(snapshot, now, destroyed)

    # Actions ---------------------------------------------------------------

    def execute(self, name: str, args: dict, snapshot: Snapshot) -> Outcome:
        if name == "pod_plan":
            return self._plan(args, snapshot)
        if name == "pod_order":
            return Outcome(False, "Unknown action pod_order.")
        outcome = super().execute(name, args, snapshot)
        if name in ("pod_focus", "pod_engage") and outcome.success:
            self.kind_focus = None
            outcome.message = outcome.message.replace(
                f"your standing order ({self.strategy})", f"your plan: {self.plan_text()}"
            )
        return outcome

    def _plan(self, args: dict, snapshot: Snapshot) -> Outcome:
        key = args.get("plan")
        if set(args) != {"plan"} or key not in PLAN_KEYS:
            return Outcome(False, "Use plan " + ", ".join(PLAN_KEYS) + ".")
        if key == "guard" and not self.world_caps.intercept:
            return Outcome(False, "Your Pod can't shoot down enemy shots in this game.")
        player = snapshot.player or "the android"
        self._clear_focus()
        self.kind_focus = None
        self.cancel_program()
        self.plan, self.strategy = key, STRATEGIES[key]
        self.revision += 1
        if key == "hold":
            return Outcome(True, f"Your Pod stops shooting and leaves it to {self.human}. "
                           "Pick any other plan to start again.")
        option = next((o for o in options(snapshot, self) if o.key == key), None)
        then = f"your Pod's plan is to {self.plan_text(player)}, until you pick another"
        if option is None or (option.focus is None and option.kind is None):
            return Outcome(True, f"From now on {then}.")
        if option.focus is not None:
            row = next(e for e in snapshot.enemies if e.id == option.focus)
            self.focus, self.focus_enemy = row.id, row
            self.focus_provoke, self.focus_missing_since = False, None
        else:
            row = next(e for e in snapshot.enemies if kind_of(e) == option.kind)
            self.kind_focus = (option.kind, display_name(row.name))
        return Outcome(True, f"{option.text}. After that, {then}.")

    # Actuation -------------------------------------------------------------

    def choose_target(self, snapshot: Snapshot) -> str | None:
        if self.kind_focus is not None and not self._focus_shootable(snapshot):
            pack = [e for e in self.focus_targets(snapshot)
                    if kind_of(e) == self.kind_focus[0] and e.id not in self.blocked]
            if pack:
                return min(pack, key=lambda e: (e.shielded, e.hp, e.distance, e.id)).id
        return super().choose_target(snapshot)

    def _focus_shootable(self, snapshot: Snapshot) -> bool:
        return self.focus is not None and any(
            e.id == self.focus for e in self.focus_targets(snapshot)
        )
