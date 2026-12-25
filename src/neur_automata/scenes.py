"""Scripted scenes for the simulator, advanced in fixed ticks of scene time.

Every scene is deterministic: the same Pod commands on the same ticks give the same
snapshots. The scripted human fights alone, so a scene also finishes without Neuro.
"""

from .models import (
    Capabilities,
    Control,
    Dialogue,
    DialogueChoice,
    Enemy,
    FishingLine,
    Incoming,
    Kill,
    LastHit,
    Notice,
    ObjectiveMarker,
    Partner,
    RecoveryItems,
)

TICK = 0.1
# What the Pods carry in every scene that does not say otherwise.
LOADOUT = {"A": "Laser", "B": "P Shield", "C": "Bomb"}
MAX_HP = 1663
CONTROLS = Capabilities(
    fire=True, independent_target=True, program=True, light=True, dialogue=True,
    heal=True, self_destruct=True, intercept=True,
)


def machine(identifier: str, name: str, hp: int, distance: float, level: int, **fields) -> Enemy:
    return Enemy(
        id=identifier, name=name, kind="machine", hp=hp, max_hp=hp, distance=distance,
        level=level, hostile=False, visible=True, attacking_player=False, **fields,
    )


class Scene:
    """Snapshot fields that change over time. Subclasses script them in `play`."""

    def __init__(self):
        self.ticks = 0
        self.done = False
        self.enemies: list[Enemy] = []
        self.dialogue: list[Dialogue] = []
        self.kills: list[Kill] = []
        self.hits = 0
        self.pressed: list[str] = []  # the Pod buttons the human presses in this tick
        self.loadout = dict(LOADOUT)
        self.hidden: list[ObjectiveMarker] = []  # what a scan finds
        self.fields = dict(
            scene="scripted",
            mode="world",
            location="City Ruins",
            objective="",
            player="2B",
            player_hp=MAX_HP,
            player_max_hp=MAX_HP,
            player_level=28,
            recovery_items=5,
            recovery_by_size=RecoveryItems(small=3, medium=1, large=1, full=0),
            player_action="",
            difficulty="normal",
            self_destruct_enabled=True,
            human_target=None,
            capabilities=CONTROLS,
            last_hit=LastHit(seq=0),
        )

    @property
    def t(self) -> float:
        return round(self.ticks * TICK, 3)

    def at(self, seconds: float) -> bool:
        return self.ticks == round(seconds / TICK)

    def advance(self) -> None:
        self.ticks += 1
        self.pressed = []
        self.bury("neuro")  # what the Pod finished since the last tick
        self.play()
        self.bury("human")

    def play(self) -> None:
        raise NotImplementedError

    def control(self, control: Control) -> None:
        """The newest control message, for what is not the simulator's own part."""

    def reel(self, nonce: int) -> dict:
        """Answer her request to reel in, as fields of the feedback."""
        return {}

    def bury(self, by: str, program: str | None = None) -> None:
        self.kills += [
            Kill(id=enemy.id, by=by, program=program if program is not None
                 else enemy.program_hit if by == "neuro" else "")
            for enemy in self.enemies if enemy.hp == 0
        ]
        self.enemies[:] = [enemy for enemy in self.enemies if enemy.hp > 0]

    def attack(self, enemy: Enemy, damage: int) -> None:
        """The human's own damage in one tick."""
        self.fields["human_target"] = enemy.id
        enemy.hp = max(0, enemy.hp - int(damage * (enemy.taunt_multiplier or 1)))

    def hurt(self, hp: int, by: Enemy) -> None:
        """A hit that leaves the android on this many HP, or on fewer from a taunted enemy."""
        if by.taunt_multiplier:
            lost = max(0, self.fields["player_hp"] - hp)
            hp = max(1, self.fields["player_hp"] - int(lost * by.taunt_multiplier))
        self.hits = (self.hits + 1) % 8
        # A self-destruct can leave the android with less HP than the script expects.
        hp = max(1, min(hp, self.fields["player_hp"]))
        self.fields.update(player_hp=hp, last_hit=LastHit(seq=self.hits, by=by.id))

    def use_item(self, size: str) -> None:
        stock = self.fields["recovery_by_size"]
        if not getattr(stock, size):
            return  # Neuro was faster
        left = stock.model_copy(update={size: getattr(stock, size) - 1})
        self.fields.update(
            recovery_by_size=left, recovery_items=sum(left.model_dump().values())
        )

    def say(self, speaker: str, text: str, menu: int | None = None) -> None:
        """A line of dialogue, or with `menu` the option picked in that choice."""
        self.dialogue.append(
            Dialogue(id=f"line-{len(self.dialogue) + 1}", speaker=speaker, text=text,
                     choice=menu is not None, menu=menu)
        )


class Mob(Scene):
    """Four small machines attack at 3 s; the fight lasts about 20 s."""

    def __init__(self):
        super().__init__()
        self.enemies = [
            machine("mob-1", "Small Stubby", 560, 9.0, 12),
            machine("mob-2", "Small Stubby", 560, 12.0, 12),
            machine("mob-3", "Small Biped", 560, 15.0, 13),
            machine("mob-4", "Small Flyer", 560, 19.0, 13),
        ]
        self.over: float | None = None

    def play(self):
        if self.t < 3:
            return
        if not self.enemies:
            self.fields["human_target"] = None
            self.over = self.over or self.t
            self.done = self.t >= self.over + 6
            return
        front = self.enemies[0]
        for enemy in self.enemies:
            enemy.hostile = True
            enemy.attacking_player = enemy is front
        self.attack(front, 10)
        if self.ticks % 50 == 0:
            self.hurt(self.fields["player_hp"] - 90, front)


class Boss(Scene):
    """A boss arrives at 4 s: three phases with a barrier between them, about 150 s.

    The human is caught out in the second phase, drops under 25% HP once and uses a
    recovery item eight seconds later. Every 12 s the boss fires bullets for 5 s, some of
    them purple in the last phase.
    """

    PHASE_HP = 10_000
    BARRIER_SECONDS = 5
    # Seconds into each phase: the android's HP after a hit.
    HITS = (
        {8: 1480, 20: 1290, 32: 1100},
        {8: 830, 16: 560, 24: 390},
        {10: 1010, 24: 790},
    )
    HEAL = (1, 32, 1220)

    def __init__(self):
        super().__init__()
        self.fields["objective"] = "Destroy the hostile machine"
        self.fields["partner"] = Partner(
            name="9S", hp=1540, max_hp=1540, stance_setting="Balanced"
        )
        self.boss = machine("boss-1", "Goliath Biped", 3 * self.PHASE_HP, 22.0, 30, boss=True)
        self.phase = 0
        self.since = 0  # ticks into the phase; negative while the barrier is up
        self.over: float | None = None

    def play(self):
        if self.t < 4:
            return
        if self.at(4):
            self.enemies.append(self.boss)
        if not self.enemies:
            self.fields.update(human_target=None, objective="", incoming=Incoming())
            self.over = self.over or self.t
            self.done = self.t >= self.over + 6
            return
        boss = self.boss
        boss.hostile = boss.attacking_player = True
        self.since += 1
        boss.shielded = self.since < 0
        if boss.shielded:
            return
        wave = 0 <= self.since * TICK % 12 - 5 < 5
        self.fields["incoming"] = Incoming(
            interceptable=6 if wave else 0, unstoppable=2 if wave and self.phase == 2 else 0
        )
        self.attack(boss, 19)
        for second, hp in self.HITS[self.phase].items():
            if self.since == round(second / TICK):
                self.hurt(hp, boss)
        phase, second, hp = self.HEAL
        if self.phase == phase and self.since == round(second / TICK):
            self.fields["player_hp"] = hp
            self.use_item("medium")
        if self.phase < 2 and boss.hp <= (2 - self.phase) * self.PHASE_HP:
            self.phase += 1
            self.since = -round(self.BARRIER_SECONDS / TICK)
            boss.shielded = True


class Walk(Scene):
    """Two quiet minutes: a few lines, a new area at 45 s, a new objective at 75 s.

    The human pats the Pod from 30 s to 33 s. Pod C carries the Scanner, and two items
    are hidden nearby.
    """

    LINES = {
        8: ("Pod 042", "Proposal: continue to the marked destination."),
        12: ("2B", "Understood."),
        50: ("9S", "There's sand everywhere out here."),
        55: ("2B", "Keep moving, 9S."),
        95: ("Pod 042", "The destination is close."),
    }

    def __init__(self):
        super().__init__()
        self.fields["objective"] = "Travel to the desert"
        self.loadout = {**LOADOUT, "C": "Scanner"}
        self.hidden = [
            ObjectiveMarker(distance=140.0, up=0.0, ahead=-140.0, right=0.0),
            ObjectiveMarker(distance=30.0, up=-12.0, ahead=21.0, right=21.0),
        ]

    def play(self):
        for second, (speaker, text) in self.LINES.items():
            if self.at(second):
                self.say(speaker, text)
        self.fields["player_action"] = "pat" if 30 <= self.t < 33 else ""
        if self.at(45):
            self.fields["location"] = "Desert Zone"
        if self.at(75):
            self.fields["objective"] = "Look for the machines in the desert"
        goal = 45 if self.t < 45 else 75 if self.t < 75 else 120
        left = round((goal - self.t) * 4.0, 1)
        self.fields["objective_marker"] = ObjectiveMarker(
            distance=left, up=0.0, ahead=left, right=0.0
        )
        walked = round(self.t * 4.0, 1)
        self.fields["access_point"] = ObjectiveMarker(
            distance=walked, up=0.0, ahead=-walked, right=0.0
        )
        self.done = self.t >= 120


class Choice(Scene):
    """A conversation with a choice of three options at 8 s, then "Are you sure?".

    A no to the second question brings the first one back. The scene plays the adapter's
    part too: while the bridge holds the choice, the human's confirm does nothing, and
    Neuro's answer moves the cursor and is confirmed a second later. Without that the
    human picks: the first choice after ten seconds, with cursor moves after four and
    six. A choice that is held for 45 s without an answer the human takes with F8.
    """

    QUESTION = "Will you help us find them?"
    OPTIONS = ("I'll look for them.", "Tell me more first.", "I don't have time.")
    REPLIES = (
        "Thank you. They were headed for the old factory, east of here.",
        "They were headed for the old factory, east of here.",
        "Then we will have to manage on our own.",
    )
    SURE = "Are you sure?"
    PICKED = 1
    CONFIRM_DELAY = 0.5
    SHOWN_SECONDS = 1.0
    F8_SECONDS = 45.0

    def __init__(self):
        super().__init__()
        self.menu = 0
        self.asked_at = 0.0
        # The choice the bridge holds, her answer to it, and until when.
        self.lease: tuple[int, int | None, float] = (0, None, 0.0)
        self.taken = False
        self.shown_at: float | None = None
        self.human_ticks = 0
        self.picked = 0
        # What comes next, and when: "ask", "sure" or "reply".
        self.following: tuple[str, float] | None = ("ask", 8.0)
        self.ends_at: float | None = None

    def control(self, control: Control) -> None:
        self.lease = (
            control.choice_menu, control.choice_option, self.t + control.lease_ms / 1000
        )

    def press_f8(self) -> None:
        """The human's key. It takes the choice that is open."""
        self.taken = self.fields.get("choice") is not None

    def play(self):
        if self.at(3):
            # A conversation is mode "menu" and takes the Pod controls away.
            self.fields.update(mode="menu", capabilities=Capabilities(dialogue=True))
            self.say("Trader", "Two of our people went out for parts and never came back.")
        if self.fields.get("choice") is not None:
            self.run_choice(self.fields["choice"])
        elif self.following is not None and self.t >= self.following[1]:
            kind, _ = self.following
            self.following = None
            if kind == "ask":
                self.ask(self.QUESTION, self.OPTIONS)
            elif kind == "sure":
                self.ask(self.SURE, ("Yes", "No"))
            else:
                self.say("Trader", self.REPLIES[self.picked])
                self.ends_at = self.t + 5
        if self.ends_at is not None and self.t >= self.ends_at:
            self.fields.update(mode="world", capabilities=CONTROLS)
            self.done = self.t >= self.ends_at + 8

    def ask(self, question: str, options: tuple[str, ...]) -> None:
        self.say("Trader", question)
        self.menu += 1
        self.asked_at, self.shown_at, self.human_ticks, self.taken = self.t, None, 0, False
        self.fields["choice"] = DialogueChoice(
            menu=self.menu, question=question, options=list(options), cursor=None,
            confirm_delay=self.CONFIRM_DELAY, hold="free",
        )

    def run_choice(self, choice: DialogueChoice) -> None:
        first = choice.question == self.QUESTION
        menu, answer, until = self.lease
        held = menu == self.menu and self.t < until and not self.taken
        if held and answer is None and self.t - self.asked_at >= self.F8_SECONDS:
            self.press_f8()
            held = False
        cursor, confirmed = choice.cursor, False
        if held:
            if answer is not None:
                cursor = answer
                if self.shown_at is None:
                    self.shown_at = self.t
                confirmed = round(self.t - self.shown_at, 3) >= self.SHOWN_SECONDS
        else:
            self.shown_at = None
            self.human_ticks += 1
            waited = self.human_ticks * TICK
            moves, confirm = ({4.0: 0, 6.0: self.PICKED}, 10.0) if first else ({1.0: 0}, 3.0)
            cursor = moves.get(round(waited, 1), cursor)
            confirmed = round(waited, 1) >= confirm
        self.fields["choice"] = choice.model_copy(update={
            "cursor": cursor,
            "confirm_delay": round(
                max(0.0, self.asked_at + self.CONFIRM_DELAY - self.t), 1
            ),
            "hold": "taken" if self.taken else "held" if held else "free",
        })
        if confirmed:
            self.fields["choice"] = None
            self.say("", choice.options[cursor], menu=self.menu)
            if first:
                self.picked = cursor
            self.following = ("sure" if first else "reply" if cursor == 0 else "ask", self.t + 1)


class Taunt(Scene):
    """Three machines attack at 3 s, the human taunts them, then self-destructs.

    The taunt at 6 s lasts 15 s and adds half to the damage both ways. The countdown
    of the self-destruct starts at 24 s and the explosion at 26 s leaves the human on 1 HP.
    """

    MULTIPLIER = 1.5

    def __init__(self):
        super().__init__()
        self.enemies = [
            machine("taunt-1", "Medium Biped", 4000, 6.0, 20),
            machine("taunt-2", "Small Stubby", 3000, 6.4, 18),
            machine("taunt-3", "Small Stubby", 3000, 7.6, 18),
        ]

    def play(self):
        if self.t < 3:
            return
        # Outside the human's taunt the rows are left to one of Neuro's.
        left = round(21 - self.t, 1) if 6 <= self.t <= 21 else None
        for enemy in self.enemies:
            enemy.hostile = True
            enemy.attacking_player = enemy is self.enemies[0]
            if left is not None:
                enemy.taunt_left = left
                enemy.taunt_multiplier = self.MULTIPLIER if left else None
        if self.enemies and self.t < 24:
            front = self.enemies[0]
            self.attack(front, 12)
            if self.ticks % 40 == 0:
                self.hurt(self.fields["player_hp"] - 80, front)
        self.fields["player_action"] = (
            "self_destruct" if 24 <= self.t < 26
            else "self_destruct_final" if 26 <= self.t < 28 else ""
        )
        if self.at(26):
            for enemy in self.enemies:
                enemy.hp = 0
            self.fields.update(player_hp=1, human_target=None)
        self.done = self.t >= 34


class Pods(Scene):
    """A fight with Laser, Repair and Bomb on the three Pods.

    Two machines attack at 3 s. The human drops under 25% HP at 16 s. The fight ends
    at 40 s, and from 46 s to 48 s the human puts Slow on Pod C in the menu.
    """

    def __init__(self):
        super().__init__()
        self.loadout = {"A": "Laser", "B": "Repair", "C": "Bomb"}
        self.enemies = [
            machine("pods-1", "Medium Biped", 6000, 8.0, 22),
            machine("pods-2", "Small Flyer", 6000, 14.0, 20),
        ]

    def play(self):
        if 3 <= self.t < 40 and self.enemies:
            front = self.enemies[0]
            for enemy in self.enemies:
                enemy.hostile = True
                enemy.attacking_player = enemy is front
            self.attack(front, 8)
            if self.at(10):
                self.hurt(900, front)
            if self.at(16):
                self.hurt(380, front)
        if self.at(40):
            for enemy in self.enemies:
                enemy.hp = 0
            self.fields["human_target"] = None
        if self.at(46):
            self.fields.update(mode="menu", capabilities=Capabilities(dialogue=True))
        if self.at(47):
            self.loadout["C"] = "Slow"
        if self.at(48):
            self.fields.update(mode="world", capabilities=CONTROLS)
        self.done = self.t >= 56


class Buttons(Scene):
    """The human presses the Pod's program and fire buttons, which are Neuro's.

    The program button once at 4 s. A machine attacks at 10 s and the human presses fire
    every second, hammers the program button from 40 s to 42 s, and wins at 60 s.
    """

    def __init__(self):
        super().__init__()
        self.enemies = [machine("buttons-1", "Medium Biped", 9000, 8.0, 22)]

    def play(self):
        if self.at(4) or (40 <= self.t < 42 and self.ticks % 4 == 0):
            self.pressed.append("program")
        if 10 <= self.t < 60 and self.enemies:
            front = self.enemies[0]
            front.hostile = front.attacking_player = True
            self.attack(front, 8)
            if self.ticks % 10 == 0:
                self.pressed.append("fire")
        if self.at(60):
            for enemy in self.enemies:
                enemy.hp = 0
            self.fields["human_target"] = None
        self.done = self.t >= 66


class Fishing(Scene):
    """The human sits down at 3 s and casts three times.

    Something bites 8 s into each line, for a second. The human reels in at the second
    bite and misses the others. Without Neuro the scene lasts about 60 s.
    """

    LAST_CAST = 3

    def __init__(self):
        super().__init__()
        self.phase = ""
        self.until = 3.0
        self.casts = self.answered = self.waiting = 0
        self.by_neuro = False
        self.fields["pickups"] = []

    def reel(self, nonce):
        fields = {}
        if nonce > max(self.answered, self.waiting) and self.phase:
            self.waiting = nonce
            fields = dict(reel_nonce=nonce, reel_status="queued", reel_reason="")
        if not self.waiting:
            return fields
        status, reason = "", ""
        if self.phase in ("bite", "spent"):
            status, self.by_neuro = "activated", True
            self.go("hooked" if self.phase == "bite" else "returning", 5 if
                    self.phase == "bite" else 1.5)
        elif self.phase == "hooked" and not self.by_neuro:
            status, reason = "rejected", "human_reeled"
        elif not self.phase:
            status, reason = "rejected", "not_fishing"
        if status:
            self.answered, self.waiting = self.waiting, 0
            fields = dict(reel_nonce=self.answered, reel_status=status, reel_reason=reason)
        return fields

    def go(self, phase: str, seconds: float) -> None:
        self.phase, self.until = phase, self.t + seconds
        self.fields["fishing"] = FishingLine(
            phase=phase, catch="fish" if phase in ("hooked", "landed") else None) if phase else None

    def play(self):
        if self.t < self.until or self.done:
            return
        if self.phase == "out":
            self.go("bite", 1)
        elif self.phase == "bite" and self.casts == 2:
            self.by_neuro = False
            self.go("hooked", 5)
        elif self.phase == "bite":
            self.go("spent", 5)
        elif self.phase == "hooked":
            self.go("landed", 1.5)
            self.fields["pickups"] = [
                Notice(id=f"fish-{self.casts}", text="Killifish obtained.")]
        elif self.phase == "spent":
            self.go("returning", 1.5)
        elif self.phase == "seated" and self.casts < self.LAST_CAST:
            self.casts += 1
            self.go("out", 8)
        elif self.phase == "seated":
            self.go("", 2)
        elif self.casts == self.LAST_CAST and not self.phase:
            self.done = True
        else:
            self.by_neuro = False
            self.go("seated", 3)


SCENES: dict[str, type[Scene]] = {
    "mob": Mob, "boss": Boss, "walk": Walk, "choice": Choice, "taunt": Taunt,
    "pods": Pods, "buttons": Buttons, "fishing": Fishing,
}
