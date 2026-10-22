from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Mode = Literal["world", "menu", "paused", "cutscene", "loading", "hacking", "flight", "dead"]
# Standing orders. A focus target is a separate, temporary override on top of one of these.
Strategy = Literal["hold", "assist", "nearest", "protect", "weakest"]
STRATEGIES: tuple[str, ...] = get_args(Strategy)


class Capabilities(Model):
    fire: bool = False
    independent_target: bool = False
    program: bool = False
    light: bool = False
    dialogue: bool = False
    # Pod gun shots can be sent at enemy shots heading at the android.
    intercept: bool = False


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
    visible: bool | None = None
    # The game shows its big boss health bar for this enemy.
    boss: bool = False
    level: int | None = Field(default=None, ge=1, le=99)
    # The game currently ignores damage to it (a barrier or a scripted phase).
    shielded: bool = False
    # A machine fighting for the player (hacked by 9S, or allied by the story).
    ally: bool = False

    @model_validator(mode="after")
    def valid_max_hp(self):
        if self.max_hp is not None and self.hp > self.max_hp:
            raise ValueError("hp cannot exceed max_hp")
        return self


class Dialogue(Model):
    id: str = Field(min_length=1, max_length=96)
    speaker: str = Field(max_length=80)
    text: str = Field(min_length=1, max_length=2000)


class Notice(Model):
    """A game notice line: a pickup ("Iron Ore obtained.") or a quest ("\"X\" accepted.")."""

    id: str = Field(min_length=1, max_length=96)
    text: str = Field(min_length=1, max_length=200)


class Kill(Model):
    """Whose blow finished a machine, from the game's own last-hit record."""

    id: str = Field(min_length=1, max_length=80)
    by: Literal["neuro", "human", "other"]


class Partner(Model):
    """The android fighting alongside the player."""

    name: Literal["2B", "9S", "A2"]
    hp: int = Field(ge=0, le=10_000_000)
    max_hp: int | None = Field(default=None, ge=1, le=10_000_000)


class PodFeedback(Model):
    controlled: bool = False
    firing: bool = False
    fire_frames: int = Field(default=0, ge=0)
    aim_frames: int = Field(default=0, ge=0)
    redirected_bullets: int = Field(default=0, ge=0)
    intercept_shots: int = Field(default=0, ge=0)
    native_fire_held: bool = False
    program_nonce: int = Field(default=0, ge=0)
    program_status: Literal["idle", "queued", "sent", "activated", "rejected"] = "idle"
    program_reason: str = Field(default="", max_length=80)


class Incoming(Model):
    """Enemy shots heading at the android."""

    interceptable: int = Field(default=0, ge=0, le=65536)
    # Purple shots, which Pod fire cannot destroy.
    unstoppable: int = Field(default=0, ge=0, le=65536)


class ObjectiveMarker(Model):
    """The nearest "Current Destination" marker, relative to the player."""

    distance: float = Field(ge=0, le=100000)  # horizontal metres
    up: float = Field(ge=-100000, le=100000)
    radius: float = Field(default=0, ge=0, le=100000)  # > 0 for an area goal
    # Along and across the human's camera view; unknown when the camera can't be read.
    ahead: float | None = Field(default=None, ge=-100000, le=100000)
    right: float | None = Field(default=None, ge=-100000, le=100000)


class LastHit(Model):
    """The game's count of hits on the player (mod 8) and who landed the last one."""

    seq: int = Field(ge=0, le=7)
    by: str | None = Field(default=None, max_length=80)


class CreatureCounts(Model):
    aggressive: int = Field(ge=0, le=65536)
    passive: int = Field(ge=0, le=65536)
    unknown: int = Field(ge=0, le=65536)


class Snapshot(Model):
    type: Literal["snapshot"] = "snapshot"
    protocol: Literal[4] = 4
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
    objective: str = Field(default="", max_length=240)
    player: str = Field(max_length=40)
    player_level: int | None = Field(default=None, ge=1, le=99)
    partner: Partner | None = None
    objective_marker: ObjectiveMarker | None = None
    # The nearest shown access point (save and fast-travel terminal).
    access_point: ObjectiveMarker | None = None
    # The game process's count of the human's perfect dodges so far.
    perfect_dodges: int = Field(default=0, ge=0)
    last_hit: LastHit | None = None
    # Small, Medium, Large and Full Recovery items combined.
    recovery_items: int | None = Field(default=None, ge=0, le=4000)
    player_hp: int | None = Field(ge=0, le=10_000_000)
    player_max_hp: int | None = Field(ge=1, le=10_000_000)
    human_target: str | None = Field(default=None, max_length=80)
    capabilities: Capabilities = Field(default_factory=Capabilities)
    enemies: list[Enemy] = Field(default_factory=list, max_length=128)
    # Counts over all living creatures within 80 m, before the native row cap.
    nearby_counts: CreatureCounts | None = None
    incoming: Incoming = Field(default_factory=Incoming)
    dialogue: list[Dialogue] = Field(default_factory=list, max_length=32)
    pickups: list[Notice] = Field(default_factory=list, max_length=16)
    quests: list[Notice] = Field(default_factory=list, max_length=8)
    kills: list[Kill] = Field(default_factory=list, max_length=16)
    # Selected Pod: A (gatling), B (laser), C (missiles); empty when unknown.
    pod: Literal["", "A", "B", "C"] = ""
    program_name: str = Field(default="", max_length=80)
    program_ready: bool = False
    # True when the equipped program is aimed at Neuro's target (the Laser);
    # other programs use the game's own targeting.
    program_aimed: bool = False
    light_on: bool = False
    human_override: bool = False
    pod_feedback: PodFeedback = Field(default_factory=PodFeedback)

    @model_validator(mode="after")
    def unique_enemies(self):
        if len({enemy.id for enemy in self.enemies}) != len(self.enemies):
            raise ValueError("enemy IDs must be unique")
        if self.nearby_counts is not None:
            counts = {True: 0, False: 0, None: 0}
            for enemy in self.enemies:
                if enemy.hp > 0 and enemy.distance <= 80:
                    counts[enemy.hostile] += 1
            for state, field in ((True, "aggressive"), (False, "passive"), (None, "unknown")):
                if getattr(self.nearby_counts, field) < counts[state]:
                    raise ValueError("nearby_counts cannot be smaller than the supplied rows")
        if self.player_hp is None and self.player_max_hp is not None:
            raise ValueError("player_max_hp cannot be known when player_hp is unknown")
        if (
            self.player_hp is not None
            and self.player_max_hp is not None
            and self.player_hp > self.player_max_hp
        ):
            raise ValueError("player_hp cannot exceed player_max_hp")
        return self


class Control(Model):
    type: Literal["control"] = "control"
    protocol: Literal[4] = 4
    session: str
    based_on_seq: int = Field(ge=0)
    revision: int = Field(ge=0)
    lease_ms: int = Field(default=1000, ge=0, le=1000)
    takeover: bool = False
    fire: bool = False
    target: str | None = None
    program_nonce: int = Field(default=0, ge=0)
    light: bool | None = None
    # Whether Neuro owns Pod fire. Without an order or focus she may still use
    # the light or a program while the human keeps shooting.
    claim_fire: bool = True
    # Send Pod gun shots at enemy shots heading at the android first.
    intercept: bool = False
