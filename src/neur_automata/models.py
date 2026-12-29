from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


# The adapter's number is in native/protocol.hpp.
PROTOCOL = 11

# controlling: 9S steers a hacked machine by remote control.
Mode = Literal[
    "world", "menu", "paused", "cutscene", "loading", "hacking", "controlling", "flight", "dead"
]
# The targeting rules. One enemy picked with pod_target is a temporary override on top of one.
Rule = Literal["locked", "bullets"]
RULES: tuple[str, ...] = get_args(Rule)
# How the partner android fights, as the game's settings menu calls each value of
# "Partner NPC Combat Style", in the menu's order.
Stance = Literal["Balanced", "Close-range", "Long-range", "Aggressive", "Cautious", "Passive"]
STANCES: tuple[str, ...] = get_args(Stance)
# The arena fights with a rule of their own, by what the rule asks for.
Trial = Literal["no_pod", "no_dodge", "in_time", "dark", "off_ground", "unhurt", "count"]


class Capabilities(Model):
    fire: bool = False
    independent_target: bool = False
    program: bool = False
    light: bool = False
    dialogue: bool = False
    # Pod gun shots can be sent at enemy shots near the android.
    intercept: bool = False
    # The Laser program can be sent at her target.
    laser: bool = True
    # So can the other programs that aim. Older recordings do not say so, and in them the
    # game aimed those programs.
    program_aim: bool = False
    # The adapter can hold the two sticks that start the android's self-destruct.
    self_destruct: bool = False
    # A recovery item can be used on the android.
    heal: bool = False


class Enemy(Model):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["machine", "wildlife", "other", "unknown"] = "unknown"
    distance: float = Field(ge=0, le=100000)
    hp: int = Field(ge=0, le=10_000_000)
    max_hp: int | None = Field(ge=1, le=10_000_000)
    attacking_player: bool | None = None
    targetable: bool = True
    # Current measured aggression, never inferred from species or targetability.
    hostile: bool | None = None
    # Hostile, but not fighting right now. The bridge fills it in, not the adapter.
    paused: bool = Field(default=False, exclude=True)
    # A boss in its first snapshot with another body, whose HP can differ. Also the bridge's.
    new_body: bool = Field(default=False, exclude=True)
    visible: bool | None = None
    # The game shows its big boss health bar for this enemy.
    boss: bool = False
    # As the game shows it, which is above 99 in the last rank of an arena.
    level: int | None = Field(default=None, ge=1, le=140)
    # The game currently ignores damage to it (a barrier or a scripted phase).
    shielded: bool = False
    # False while the game lets nobody lock on to it, as with scenery that counts as a machine.
    lockable: bool = True
    # False while the game drops all hits on it, because it is too far outside the picture. Only
    # with a camera that is fixed to the side or looks down.
    in_picture: bool = True
    # A machine fighting for the player (hacked by 9S, or allied by the story).
    ally: bool = False
    # In a training fight: at 0 HP the game knocks it out, and it goes on talking.
    training: bool = False
    # It holds a shield, which stops the shots that land on it. False again once that is gone.
    carries_shield: bool = False
    # Seconds left of a taunt: 0 for none, None when unknown (animals always are).
    taunt_left: float | None = Field(default=0.0, ge=0, le=60)
    # The factor on the damage a taunted enemy deals and takes.
    taunt_multiplier: float | None = Field(default=None, ge=1, le=10)
    # Neuro's program, when that landed the last hit on it.
    program_hit: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def valid_max_hp(self):
        if self.max_hp is not None and self.hp > self.max_hp:
            raise ValueError("hp cannot exceed max_hp")
        return self


# What the enemies of a hacking minigame are called. An order names one of HACK_TARGETS.
HackTarget = Literal[
    "core", "infantry", "armoured", "turret", "missile-turret", "mine", "bomb", "block",
    "eve",
]
HACK_TARGETS: tuple[str, ...] = get_args(HackTarget)
# The names in the credits shooter of ending E, which an order names there instead.
CreditTarget = Literal["headline", "job", "staff"]
CREDIT_TARGETS: tuple[str, ...] = get_args(CreditTarget)
# How the ship attacks: close to the target, from further off, or from behind it.
Tactic = Literal["close", "far", "flank"]
TACTICS: tuple[str, ...] = get_args(Tactic)
# A name has no back.
CREDIT_TACTICS = ("close", "far")
# The parts of the arena, with north up the screen.
Place = Literal[
    "north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest", "center"
]
PLACES: tuple[str, ...] = get_args(Place)


class Point(Model):
    """Metres on a hacking board from its middle: x to the east, z to the north."""

    x: float
    z: float


class HackEnemy(Model):
    id: int = Field(ge=0)
    kind: HackTarget | CreditTarget | Literal["missile", "other"]
    x: float
    z: float
    # Else x and z are where the picture showed it last.
    in_sight: bool = True
    # False while a shield keeps every shot off, and while a name of the credits flies in.
    open: bool
    life: int = Field(default=1, ge=0)
    # A wall stands between it and the ship.
    wall_between: bool = False
    # In its place when only blocks that the ship can shoot away do.
    blocks_between: bool = False
    # What it does: the entries under forces.hack_orders.trait in neuro_text.toml.
    traits: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list, max_length=8
    )


class HackBullets(Model):
    # Red ones can be shot down, black ones cannot.
    red: int = Field(default=0, ge=0)
    black: int = Field(default=0, ge=0)


class HackWay(Model):
    """A way that leads on from here, or from the fork ahead."""

    id: int = Field(ge=0)
    side: Place
    # blocked: something stands across it.
    state: Literal["new", "flown", "dead-end", "blocked"] = "new"
    # Flown, and it leads back to a place from which a new one leads.
    leads_on: bool = False
    # Blocked by nothing but blocks that the ship can shoot away.
    can_open: bool = False
    # Once the picture has shown all of it: how far the ship flies to its end, whether that is a
    # fork, and the ID of a node that waits there where no other way leads off.
    metres: float | None = Field(default=None, ge=0)
    fork: bool = False
    node: int | None = Field(default=None, ge=0)

    @property
    def free(self) -> bool:
        return self.state != "blocked" or self.can_open


class HackNode(Model):
    """Something that the ship can open. The picture has shown it, and it still waits."""

    id: int = Field(ge=0)
    x: float
    z: float
    in_sight: bool = True
    # False while blocks shut the ship in somewhere else.
    in_reach: bool = True
    # To fly, when the picture has shown a whole way there.
    metres: float | None = Field(default=None, ge=0)


class HackWalk(Model):
    """The space of a hack that is larger than one arena."""

    ways: list[HackWay] = Field(default_factory=list, max_length=8)
    # The place that the ways lead from. None when that is where the ship is.
    fork: Point | None = None
    # As for a node.
    to_fork: float | None = Field(default=None, ge=0)
    nodes: list[HackNode] = Field(default_factory=list, max_length=64)
    # One of them is in the place that the ship is at, which can be an arm of a hall.
    node_here: bool = False
    opened: int = Field(default=0, ge=0)
    # Those that the picture shows. Touching one costs a life.
    red_blocks: list[Point] = Field(default_factory=list, max_length=64)
    # Every way out of the place that the ship is at is blocked, and there are enemies in it.
    shut: bool = False
    arena: bool = False
    # The hack is won when every core is destroyed.
    cores: bool = False
    # The ship has just got to a room where a fight may start in a moment.
    arriving: bool = False
    # Her last order ended because blocks shut its way.
    cut_short: bool = False
    # The human closes the game's text windows. The ship stands meanwhile.
    text_open: bool = False


ENDING_E = "ending-e"


class HackBoard(Model):
    """The hacking minigame that is played right now, or the credits shooter of ending E."""

    # Counts the boards, over a game process. A board that starts again has a new number.
    number: int = Field(ge=0)
    # ENDING_E in the credits shooter.
    stage: str = Field(default="", max_length=40)
    ship: Point
    lives: int = Field(ge=0, le=99)
    # None without a time limit.
    time_left: float | None = Field(default=None, ge=0)
    # Half the width and half the depth of the arena.
    size: Point | None = None
    enemies: list[HackEnemy] = Field(default_factory=list, max_length=256)
    bullets: HackBullets = Field(default_factory=HackBullets)
    walls: int = Field(default=0, ge=0)
    # Touching one costs a life.
    deadly_walls: int = Field(default=0, ge=0)
    flown_by: Literal["neuro", "human"] = "human"
    # The human took the ship with F8, and has it until they press the key again.
    taken: bool = False
    # Something here can be attacked. The human flies the scenes in which nothing can.
    flyable: bool = True
    # Only in a space with ways that the adapter knows.
    walk: HackWalk | None = None
    # HackOrders.orders of the list in force, and which of its entries is under way: None
    # while none of them is on the board.
    orders: int | None = Field(default=None, ge=0)
    entry: int | None = Field(default=None, ge=0)
    # Seconds in which the ship has shot at the target of that list without doing damage.
    no_damage_for: float | None = Field(default=None, ge=0)
    # Only in the credits shooter: the part between two checkpoints, the tries lost so far,
    # the ships of other players that fly along, without those that are going down, and the
    # player whose ship was lost last.
    part: int | None = Field(default=None, ge=1, le=9)
    deaths: int | None = Field(default=None, ge=0)
    helpers: int | None = Field(default=None, ge=0, le=99)
    helper_lost: str = Field(default="", max_length=80)
    # The last name is destroyed.
    cleared: bool = False


class HackedMachine(Model):
    """A machine that 9S hacked."""

    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    level: int | None = Field(default=None, ge=1, le=99)
    # 0 for the two seconds in which 9S still steers it after it was destroyed.
    hp: int = Field(ge=0, le=10_000_000)
    max_hp: int | None = Field(default=None, ge=1, le=10_000_000)


class Hack(Model):
    """What came of a machine that 9S hacked."""

    # Counts them, over a game process.
    id: int = Field(ge=1)
    machine: str = Field(min_length=1, max_length=80)
    # succeeded: the game did something of its own, as with some bosses.
    outcome: Literal["failed", "detonated", "subjugated", "controlled", "succeeded"]
    destroyed: bool = False
    # Right after the hack. The row in the same snapshot can be from before it.
    hp: int | None = Field(default=None, ge=0)


# A line without a letter or digit and with more different characters than this is noise.
SYMBOLS = 8


class Dialogue(Model):
    id: str = Field(min_length=1, max_length=96)
    speaker: str = Field(max_length=80)
    text: str = Field(min_length=1, max_length=2000)
    # The option the player confirmed in a dialogue choice; speaker is empty.
    choice: bool = False
    # Which menu that option belongs to, as DialogueChoice counts them.
    menu: int | None = Field(default=None, ge=0)
    # The game holds another page of the same call or conversation, which follows this one.
    more: bool = False


class Notice(Model):
    """A game notice line: a pickup ("Iron Ore obtained.") or a quest ("\"X\" accepted.")."""

    id: str = Field(min_length=1, max_length=96)
    text: str = Field(min_length=1, max_length=200)
    # The quest has failed, for which the game's own notice is '"X" updated!'.
    failed: bool = False


class Document(Model):
    """A document of the game that has just opened on the screen."""

    id: str = Field(min_length=1, max_length=96)
    title: str = Field(max_length=200)
    text: str = Field(min_length=1, max_length=6000)


class Ending(Model):
    """An ending that the game has just reached."""

    id: str = Field(min_length=1, max_length=96)
    letter: str = Field(pattern=r"^[A-Z]$")
    # As the game writes it; empty when the adapter could not read it.
    title: str = Field(default="", max_length=200)


class PodState(Model):
    """A Pod the player owns."""

    pod: Literal["A", "B", "C"]
    # The equipped program: "" for none, None when unknown.
    program: str | None = Field(max_length=80)
    # Seconds until its program can fire again: 0 when it can, None when unknown.
    cooldown_left: float | None = Field(ge=0, le=600)
    # Whether the game would take its program now. None from an older adapter.
    ready: bool | None = None
    # The charge level its program has reached while the button is held.
    charge: int | None = Field(default=0, ge=0, le=2)


class RecoveryItems(Model):
    small: int = Field(ge=0, le=999)
    medium: int = Field(ge=0, le=999)
    large: int = Field(ge=0, le=999)
    full: int = Field(ge=0, le=999)


class DialogueChoice(Model):
    """The choice on screen: a dialogue's, what becomes of a machine that 9S hacked, or a
    question around the credits shooter of ending E."""

    kind: Literal["dialogue", "hack", "ending-e"] = "dialogue"
    # Which question of ending E: whether to give up after a death, to go online, to take the
    # help of other players, or one of the two before the first try. Empty for any other.
    about: Literal["give-up", "connect", "help", "pods", ""] = ""
    # The hacked machine, unless the adapter cannot find it.
    machine: HackedMachine | None = None
    # Counts the menus seen, so the same question asked again has a new number.
    menu: int = Field(ge=0)
    # The text above the options; empty when the adapter does not know it.
    question: str = Field(default="", max_length=2000)
    # Empty when the adapter does not know the texts.
    options: list[Annotated[str, Field(min_length=1, max_length=240)]] = Field(max_length=9)
    # Index of the option under the cursor; None until the human first moves it.
    cursor: int | None = Field(ge=0, le=8)
    # Seconds until the game accepts a confirm.
    confirm_delay: float | None = Field(ge=0, le=10)
    # Seconds until it closes by itself with the option under the cursor; None without a limit.
    closes_in: float | None = Field(default=None, ge=0, le=3600)
    # Whose it is: the adapter cannot hold it, it could, it holds back the human's
    # confirm for Neuro, or the human took it with F8.
    hold: Literal["unavailable", "free", "held", "taken"] = "unavailable"


class FishingLine(Model):
    """The line while the android sits and fishes, with the Pod as the lure."""

    # seated: no line in the water. bite: a press lands the catch. spent: a bite has
    # passed and nothing more bites. hooked: the catch is coming in. landed: the
    # android has just been given it. returning: the line is coming in without one.
    phase: Literal["seated", "out", "bite", "spent", "hooked", "landed", "returning"]
    # What hangs on it, once it can be seen.
    catch: Literal["fish", "pod_b", "iron_pipe"] | None = None


class Kill(Model):
    """Whose blow finished a machine, from the game's own last-hit record."""

    id: str = Field(min_length=1, max_length=80)
    by: Literal["neuro", "human", "partner", "other"]
    # Neuro's program, when the blow was its.
    program: str = Field(default="", max_length=80)


class Partner(Model):
    """The android fighting alongside the player."""

    name: Literal["2B", "9S", "A2"]
    hp: int = Field(ge=0, le=10_000_000)
    max_hp: int | None = Field(default=None, ge=1, le=10_000_000)
    # The human's setting, also while Neuro's stance is in force. None when the
    # adapter cannot give the partner another one.
    stance_setting: Stance | None = None


class PodFeedback(Model):
    controlled: bool = False
    firing: bool = False
    fire_frames: int = Field(default=0, ge=0)
    aim_frames: int = Field(default=0, ge=0)
    redirected_bullets: int = Field(default=0, ge=0)
    intercept_shots: int = Field(default=0, ge=0)
    native_fire_held: bool = False
    program_nonce: int = Field(default=0, ge=0)
    program_status: Literal["idle", "queued", "charging", "sent", "activated", "rejected"] = "idle"
    program_reason: str = Field(default="", max_length=80)
    # The charge level it was launched at, which can be below the one asked for.
    program_charge: int = Field(default=0, ge=0, le=2)
    # What became of her last Wire: "" until it is known, and for an older adapter.
    program_wire: Literal["", "pulled", "missed"] = ""
    switch_nonce: int = Field(default=0, ge=0)
    switch_status: Literal["idle", "queued", "activated", "rejected"] = "idle"
    switch_reason: str = Field(default="", max_length=80)
    # `countdown` can still be cancelled, `committed` cannot. `activated` is the
    # explosion, or the start of A2's berserk mode.
    self_destruct_nonce: int = Field(default=0, ge=0)
    self_destruct_status: Literal[
        "idle", "queued", "countdown", "committed", "activated", "rejected"
    ] = "idle"
    self_destruct_reason: str = Field(default="", max_length=80)
    # activated once the last flash is over, whether or not an enemy was taunted.
    taunt_nonce: int = Field(default=0, ge=0)
    taunt_status: Literal["idle", "queued", "activated", "rejected"] = "idle"
    taunt_reason: str = Field(default="", max_length=80)
    heal_nonce: int = Field(default=0, ge=0)
    # "sent" while the game is using the item.
    heal_status: Literal["idle", "sent", "activated", "rejected"] = "idle"
    heal_reason: str = Field(default="", max_length=80)
    # The android's HP around the use, and how many items of that size are left.
    heal_hp_before: int = Field(default=0, ge=0)
    heal_hp_after: int = Field(default=0, ge=0)
    heal_left: int = Field(default=0, ge=0)


class Incoming(Model):
    """Enemy shots within 15 m of the android."""

    interceptable: int = Field(default=0, ge=0, le=65536)
    # Purple shots, which Pod fire cannot destroy.
    unstoppable: int = Field(default=0, ge=0, le=65536)
    # The enemy ID of the machine that fired most of those heading at the android, when
    # the adapter knows it.
    shooter: str | None = Field(default=None, min_length=1, max_length=80)


class ObjectiveMarker(Model):
    """The nearest "Current Destination" marker, relative to the player."""

    distance: float = Field(ge=0, le=100000)  # horizontal metres
    up: float = Field(ge=-100000, le=100000)
    radius: float = Field(default=0, ge=0, le=100000)  # > 0 for an area goal
    # Along and across the human's camera view; unknown when the camera can't be read.
    ahead: float | None = Field(default=None, ge=-100000, le=100000)
    right: float | None = Field(default=None, ge=-100000, le=100000)


class Scan(Model):
    """What a Scanner that runs for her finds from where the player stands."""

    nonce: int = Field(ge=1)  # the program request that started it
    hidden_items: int = Field(ge=0, le=1024)
    nearest: ObjectiveMarker | None = None


class LastHit(Model):
    """The game's count of hits on the player (mod 8) and who landed the last one."""

    seq: int = Field(ge=0, le=7)
    by: str | None = Field(default=None, max_length=80)


class Snapshot(Model):
    type: Literal["snapshot"] = "snapshot"
    protocol: Literal[11] = PROTOCOL
    session: str = Field(min_length=1, max_length=96)
    seq: int = Field(ge=0)
    source: Literal["simulator", "native"]
    scene: str = Field(default="", max_length=96)
    mode: Mode
    location: str = Field(max_length=120)
    # The game's current area code (native only); see world.AREAS.
    area: int | None = Field(default=None, ge=-1, le=4096)
    # The game's room id for where the player is (native only); see world.ROOMS.
    room: int | None = Field(default=None, ge=0, le=0xFFF)
    # The access point id ("ft_RC") while a fast travel loads; see world.ACCESS_POINTS.
    fast_travel: str = Field(default="", max_length=32)
    # The game's UI_namePV scene flag; None when unread. See world.shown_place.
    pascal_named: bool | None = None
    objective: str = Field(default="", max_length=240)
    player: str = Field(max_length=40)
    player_level: int | None = Field(default=None, ge=1, le=99)
    partner: Partner | None = None
    objective_marker: ObjectiveMarker | None = None
    # The nearest shown access point (save and fast-travel terminal). The bridge does not use it.
    access_point: ObjectiveMarker | None = None
    # Only while a scan of hers runs.
    scan: Scan | None = None
    # The game process's count of the human's perfect dodges so far.
    perfect_dodges: int = Field(default=0, ge=0)
    # Its count of the times the player got the chips of an earlier body back.
    bodies_recovered: int = Field(default=0, ge=0)
    last_hit: LastHit | None = None
    # Small, Medium, Large and Full Recovery items combined.
    recovery_items: int | None = Field(default=None, ge=0, le=4000)
    recovery_by_size: RecoveryItems | None = None
    # What the android is doing, if it is one of these; "" for anything else.
    # self_destruct can still be cancelled, self_destruct_final cannot.
    # pat and berserk come from reading the code and were never seen in the game.
    player_action: (
        Literal["", "pat", "self_destruct", "self_destruct_final", "berserk"] | None
    ) = None
    difficulty: Literal["easy", "normal", "hard", "very_hard"] | None = None
    # The game's own setting. It binds 2B and 9S; A2 can always start berserk mode.
    self_destruct_enabled: bool | None = None
    # A2's berserk mode is on, which drains her HP.
    berserk: bool | None = None
    player_hp: int | None = Field(ge=0, le=10_000_000)
    player_max_hp: int | None = Field(ge=1, le=10_000_000)
    # The android lies on the ground and the human steers the Pod itself.
    pod_steered: bool = False
    # The machine that 9S steers while the mode is controlling, unless the adapter cannot
    # find it. It takes the damage, not 9S.
    controlled: HackedMachine | None = None
    # For the first seconds after it is over.
    hack: Hack | None = None
    # Only while a hacking minigame is played. An older adapter never has it.
    hack_board: HackBoard | None = None
    human_target: str | None = Field(default=None, max_length=80)
    capabilities: Capabilities = Field(default_factory=Capabilities)
    enemies: list[Enemy] = Field(default_factory=list, max_length=128)
    incoming: Incoming = Field(default_factory=Incoming)
    dialogue: list[Dialogue] = Field(default_factory=list, max_length=32)
    pickups: list[Notice] = Field(default_factory=list, max_length=16)
    quests: list[Notice] = Field(default_factory=list, max_length=8)
    # For the first seconds after it has opened.
    document: Document | None = None
    # For the first seconds after its title came up or its credits began.
    ending: Ending | None = None
    # The rule of the arena fight that runs or is about to begin.
    trial: Trial | None = None
    kills: list[Kill] = Field(default_factory=list, max_length=16)
    # Selected Pod: A (gatling), B (laser), C (missiles); empty when unknown.
    pod: Literal["", "A", "B", "C"] = ""
    # Every Pod the player owns; None when unknown.
    pods: list[PodState] | None = Field(default=None, max_length=3)
    choice: DialogueChoice | None = None
    fishing: FishingLine | None = None
    program_name: str = Field(default="", max_length=80)
    program_ready: bool = False
    # Why the game takes no program at all right now, whatever the cooldowns. `person`: one
    # that is no enemy is right beside the android. `other`: the story, or some other lock.
    program_lock: Literal["riding", "fishing", "person", "other"] | None = None
    # True when the equipped program goes at Neuro's target if she has one.
    program_aimed: bool = False
    light_on: bool = False
    pod_feedback: PodFeedback = Field(default_factory=PodFeedback)

    @field_validator("dialogue")
    @classmethod
    def readable(cls, lines: list[Dialogue]) -> list[Dialogue]:
        """Without the pages of random symbols that the Pods' talk shows for a while, three a
        second. "......" and the few symbols that a broken machine says stay."""
        return [line for line in lines
                if len(set(line.text)) <= SYMBOLS or any(map(str.isalnum, line.text))]

    @model_validator(mode="after")
    def unique_enemies(self):
        if len({enemy.id for enemy in self.enemies}) != len(self.enemies):
            raise ValueError("enemy IDs must be unique")
        if self.player_hp is None and self.player_max_hp is not None:
            raise ValueError("player_max_hp cannot be known when player_hp is unknown")
        if (
            self.player_hp is not None
            and self.player_max_hp is not None
            and self.player_hp > self.player_max_hp
        ):
            raise ValueError("player_hp cannot exceed player_max_hp")
        return self


class HackAttack(Model):
    do: Literal["attack"] = "attack"
    target: HackTarget | CreditTarget
    tactic: Tactic


class HackMove(Model):
    do: Literal["move"] = "move"
    target: Place


class HackGo(Model):
    do: Literal["go"] = "go"
    way: int = Field(ge=0)  # HackWay.id


class HackOpen(Model):
    do: Literal["open"] = "open"
    node: int = Field(ge=0)  # HackNode.id


HackEntry = HackAttack | HackMove | HackGo | HackOpen
HackList = list[HackEntry]


class HackOrders(Model):
    """Neuro flies the ship of the hacking minigame while messages with this arrive."""

    # HackBoard.number.
    number: int = Field(ge=0)
    # Counts her orders: the adapter takes the list when this changes.
    orders: int = Field(ge=0)
    # The adapter knows an order of priority; she gives one order at a time. Empty before the
    # first one: the ship then only dodges.
    list: HackList = Field(default_factory=list, max_length=8)


class Control(Model):
    type: Literal["control"] = "control"
    protocol: Literal[11] = PROTOCOL
    session: str
    based_on_seq: int = Field(ge=0)
    revision: int = Field(ge=0)
    lease_ms: int = Field(default=1000, ge=0, le=1000)
    # The Pod is Neuro's: the human's fire, program, Pod-switch and light buttons do
    # nothing until the lease ends.
    takeover: bool = False
    fire: bool = False
    target: str | None = None
    # Requests are numbered. The adapter carries out each number once and answers
    # with it in the feedback; 0 asks for nothing. A program goes off only if the
    # named Pod still carries it, or if program_kit is set. No Pod means the flight
    # unit's missile burst.
    program_nonce: int = Field(default=0, ge=0)
    program_pod: Literal["A", "B", "C"] | None = None
    program: str = Field(default="", max_length=80)
    program_charge: int = Field(default=0, ge=0, le=2)
    # The Pod need not carry the program. If it does not, the adapter lends the program the
    # Pod's place for the press and then puts the human's program back.
    program_kit: bool = False
    switch_nonce: int = Field(default=0, ge=0)
    switch_pod: Literal["A", "B", "C"] | None = None
    # Hold both sticks for the android until its self-destruct can no longer be cancelled.
    self_destruct_nonce: int = Field(default=0, ge=0)
    # A taunt, which is six flashes of the light. The bridge sends no fire with it,
    # because the gun would point the Pod, and with it the light, at its own target.
    taunt_nonce: int = Field(default=0, ge=0)
    # Whom the light points at. None leaves that to the game: the human's lock-on target or
    # where the camera looks.
    taunt_target: str | None = None
    heal_nonce: int = Field(default=0, ge=0)
    heal_item: Literal["small", "medium", "large", "full"] | None = None
    # The human cannot use an item that restores HP until the lease ends, not in the pause
    # menu either.
    keep_items: bool = False
    light: bool | None = None
    # The partner fights this way until the lease ends; None leaves it to the setting.
    partner_stance: Stance | None = None
    # Send Pod gun shots at enemy shots near the android, and fire at nothing else.
    intercept: bool = False
    # The dialogue choice that is Neuro's, by DialogueChoice.menu; 0 for none. The human
    # cannot confirm it until the lease ends. This holds in every game mode.
    choice_menu: int = Field(default=0, ge=0)
    # Her answer, counted from the first option. The adapter confirms it once per menu.
    choice_option: int | None = Field(default=None, ge=0, le=8)
    # The human flies the ship while this is None, and once the lease has ended.
    hack: HackOrders | None = None
