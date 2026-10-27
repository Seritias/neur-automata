"""Experimental fight plans: one vivid choice per fight shapes how Neuro's Pod fights.

With standing orders Neuro names a targeting rule once and the Pod applies it
for the rest of the session, so her one choice is hard to see. Here each fight
offers her a few options built from what is actually there: the boss, whatever
just hit the android, a swarm, the human's lock-on target, or sitting the fight
out. Her pick goes first for the rest of that fight and then becomes the Pod's
habit. Her replies often take longer than a whole fight, so a late pick still
shapes the fights after it.
"""

from collections import Counter
from dataclasses import dataclass

from .controller import Controller, Outcome
from .models import Control, Snapshot, Strategy
from .world import (
    Destroyed,
    FocusEnded,
    ShotsMissing,
    WorldTracker,
    display_name,
    kind_of,
    notable,
)

PLAN_KEYS = ("boss", "revenge", "swarm", "back_up", "guard", "closest", "sit_out")
# The habit each pick leaves behind once its own targets are gone.
HABITS: dict[str, Strategy] = {
    "boss": "biggest",
    "revenge": "revenge",
    "swarm": "weakest",
    "back_up": "assist",
    "guard": "protect",
    "closest": "nearest",
}
# Options that always exist; a fight is worth asking about only when it has others.
EVERYDAY = frozenset({"closest", "sit_out", "guard"})
SWARM_SIZE = 3


def habit_text(strategy: Strategy, human: str, player: str) -> str:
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
    """What Neuro's Pod could do in this fight, built from what is in it."""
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
    found.append(Option("closest", "Just shoot whatever is closest"))
    found.append(Option("sit_out", f"Sit this one out and leave it to {human}"))
    return found


def worth_asking(found: list[Option]) -> bool:
    return any(option.key not in EVERYDAY for option in found)


class PlanController(Controller):
    """Neuro's Pod fights on a habit she shapes with one pick per fight."""

    plans = True

    def __init__(self, *, tracker: WorldTracker, provoke: bool = False,
                 human: str = "the human"):
        super().__init__(provoke=provoke, human=human, label=tracker.aliases.label)
        self.tracker = tracker
        # The Pod is hers from the start; until she picks, it shoots what is closest.
        self.strategy = "nearest"
        self.owned = self.ordered = True
        self.fight = 0
        self.in_fight = False
        self.sit_out_fight: int | None = None
        self.kind_focus: tuple[str, str] | None = None  # (kind, display name)

    # State -----------------------------------------------------------------

    def awaiting_order(self) -> bool:
        return False

    def sitting_out(self) -> bool:
        return self.in_fight and self.sit_out_fight == self.fight

    @property
    def shoots_down_fire(self) -> bool:
        return super().shoots_down_fire and not self.sitting_out()

    def habit(self, player: str = "the android") -> str:
        return habit_text(self.strategy, self.human, player)

    def describe(self) -> str:
        if self.sitting_out():
            return f"your Pod is sitting this fight out and leaving it to {self.human}"
        text = f"your Pod's habit is to {self.habit()}"
        if self.focus_enemy is not None:
            text += f", taking on {self.label(self.focus_enemy)} first"
        elif self.kind_focus is not None:
            text += f", clearing out the {self.kind_focus[1]} units first"
        if self.sit_out_fight == self.fight + 1:
            text += ", and it will sit the next fight out"
        return text

    def observe(
        self, snapshot: Snapshot, now: float, destroyed: list[Destroyed] | None = None
    ) -> list[FocusEnded | ShotsMissing]:
        in_fight = self.tracker.in_combat
        if in_fight and not self.in_fight:
            self.fight += 1
        elif self.in_fight and not in_fight:
            self.kind_focus = None
        self.in_fight = in_fight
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
                f"your standing order ({self.strategy})", f"its habit: {self.habit()}"
            )
        return outcome

    def _plan(self, args: dict, snapshot: Snapshot) -> Outcome:
        key = args.get("plan")
        if set(args) != {"plan"} or key not in PLAN_KEYS:
            return Outcome(False, "Use plan " + ", ".join(PLAN_KEYS) + ".")
        player = snapshot.player or "the android"
        self._clear_focus()
        self.kind_focus = None
        self.cancel_program()
        self.revision += 1
        if key == "sit_out":
            self.sit_out_fight = self.fight if self.in_fight else self.fight + 1
            which = "this fight" if self.in_fight else "the next fight"
            return Outcome(True, f"Your Pod sits {which} out and leaves it to {self.human}. "
                           f"After that it goes back to its habit: {self.habit(player)}.")
        if key == "guard" and not self.world_caps.intercept:
            return Outcome(False, "Your Pod can't shoot down enemy shots in this game.")
        self.strategy = HABITS[key]
        self.sit_out_fight = None
        offered = {option.key: option for option in options(snapshot, self)}
        option = offered.get(key) if self.in_fight else None
        habit = f"your Pod's habit is to {self.habit(player)}"
        if option is None:
            lead = "That fight is over" if not self.in_fight else f"There is no {key} target now"
            return Outcome(True, f"{lead}. From now on {habit}.")
        if option.focus is not None:
            row = next(e for e in snapshot.enemies if e.id == option.focus)
            self.focus, self.focus_enemy = row.id, row
            self.focus_provoke, self.focus_missing_since = False, None
        elif option.kind is not None:
            row = next(e for e in snapshot.enemies if kind_of(e) == option.kind)
            self.kind_focus = (option.kind, display_name(row.name))
        return Outcome(True, f"{option.text}. After that, {habit}.")

    # Actuation -------------------------------------------------------------

    def choose_target(self, snapshot: Snapshot) -> str | None:
        if self.sitting_out():
            return None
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

    def control(self, snapshot: Snapshot, connected: bool, now: float = 0.0) -> Control:
        control = super().control(snapshot, connected, now)
        if self.sitting_out():
            # Shared aim fires at whatever is near; sitting out means not at all.
            return control.model_copy(update={"fire": False, "intercept": False})
        return control
