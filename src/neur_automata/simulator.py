import asyncio
import json
import time
import uuid
from pathlib import Path

from .models import (
    Capabilities,
    Control,
    Dialogue,
    Enemy,
    PodFeedback,
    PodState,
    RecoveryItems,
    Snapshot,
)
from .scenes import LOADOUT, SCENES, TICK, Scene
from .world import LASER

COOLDOWN_SECONDS = 8.0
CHARGE_SECONDS = 2.0  # a level
PROGRAM_DAMAGE = 120
HEAL_HP = 300
# Programs that hurt nobody, and those after which the game selects another Pod.
PROTECTING = frozenset({"P Shield", "M Shield", "Decoy", "Slow", "Scanner"})
SWITCHING = frozenset({"Blade", "P Shield", "M Shield", "Decoy", "Repair"})
COUNTDOWN_SECONDS = 2.0
EXPLOSION_DAMAGE = 1000
EXPLOSION_METERS = 10
EXPLODING_SECONDS = 1.0  # how long the android stays in the explosion's animation


class Trace:
    def __init__(self, path: Path | None):
        self.file = None
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.file = path.open("w", encoding="utf-8")

    def write(self, kind: str, data):
        if self.file:
            self.file.write(json.dumps({"t": time.monotonic(), "kind": kind, "data": data}) + "\n")
            self.file.flush()

    def close(self):
        if self.file:
            self.file.close()


class Simulator:
    def __init__(self, port: int = 9877, trace: Path | None = None, scene: str | None = None):
        self.port = port
        self.scene_name = scene
        self.scene: Scene | None = None
        self.session = "sim-" + uuid.uuid4().hex[:8]
        self.seq = 0
        self.mode = "world"
        self.enemies = [
            Enemy(
                id="machine-1", name="Small biped", kind="machine", distance=6.0,
                hp=1000, max_hp=1000, hostile=True, visible=True, attacking_player=False,
                level=12,
            ),
            Enemy(
                id="machine-2",
                name="Ranged machine",
                kind="machine",
                distance=14.0,
                hp=1000,
                max_hp=1000,
                attacking_player=True,
                hostile=True,
                visible=True,
            ),
            Enemy(
                id="machine-3", name="Large biped", kind="machine", distance=23.0,
                hp=1000, max_hp=1000, hostile=True, visible=True, attacking_player=False,
                level=20, boss=True,
            ),
            Enemy(
                id="friendly-1", name="Non-hostile machine", kind="machine", distance=4.0,
                hp=1000, max_hp=1000, hostile=False, visible=True, attacking_player=False,
            ),
            Enemy(
                id="wildlife-1", name="Moose", kind="wildlife", distance=20.0,
                hp=50, max_hp=50, hostile=None, visible=True,
            ),
        ]
        self.command: Control | None = None
        self.received_at = 0.0
        self.last_program = self.last_switch = self.last_destruct = 0
        self.feedback = PodFeedback()
        self.pod = "A"
        self.loadout: dict[str, str] = {}
        self.ready_at: dict[str, float] = {}
        self.equip(LOADOUT)
        # The program that is charging, and since when.
        self.charging: tuple[Control, float] | None = None
        # Neuro's self-destruct: since when it counts down, and when it went off.
        self.countdown: float | None = None
        self.exploded: float | None = None
        # As in the game while the human holds lock-on.
        self.refuses_switches = False
        self.player = dict(player_hp=720, player_max_hp=1000)
        self.last_revision = 0
        self.light = False
        self.damage = 0.0
        self.damage_remainder: dict[str, float] = {}
        self.programs = 0
        self.trace = Trace(trace)
        self.started = time.monotonic()
        self.dialogue = [Dialogue(id="demo-1", speaker="9S", text="Let's check the route ahead.")]

    def pods(self) -> list[PodState]:
        """The Pods of the loadout, each with its own cooldown."""
        now = time.monotonic()
        level = self.charge_level(now)
        return [
            PodState(
                pod=pod,
                program=program,
                cooldown_left=round(max(0.0, self.ready_at[pod] - now), 1),
                ready=self.ready(pod, now) and self.charging is None,
                charge=level if self.charging and pod == self.charging[0].program_pod else 0,
            )
            for pod, program in self.loadout.items()
        ]

    def ready(self, pod: str, now: float) -> bool:
        return bool(self.loadout.get(pod)) and now >= self.ready_at[pod]

    def joining(self, pod: str, now: float) -> list[str]:
        """The other Pods that can take part in a charge."""
        return [other for other in self.loadout if other != pod and now >= self.ready_at[other]]

    def charge_level(self, now: float) -> int:
        if self.charging is None:
            return 0
        command, since = self.charging
        joining = len(self.joining(command.program_pod, now))
        return min(command.program_charge, joining, int((now - since) / CHARGE_SECONDS + 1e-6))

    def equip(self, loadout: dict[str, str]) -> None:
        """Take over the loadout. A Pod keeps its cooldown when its program changes."""
        self.loadout = dict(loadout)
        for pod in loadout:
            self.ready_at.setdefault(pod, 0.0)
        if self.pod not in loadout:
            self.pod = next(iter(loadout))

    def snapshot(self) -> Snapshot:
        self.seq += 1
        fields = dict(
            session=self.session,
            seq=self.seq,
            source="simulator",
            mode=self.mode,
            location="Training simulation, not live game",
            player="2B",
            **self.player,
            player_level=28,
            recovery_items=5,
            recovery_by_size=RecoveryItems(small=3, medium=1, large=1, full=0),
            player_action="",
            difficulty="normal",
            self_destruct_enabled=True,
            human_target="machine-1",
            capabilities=Capabilities(
                fire=True,
                independent_target=True,
                program=True,
                light=True,
                dialogue=True,
                self_destruct=True,
            ),
            enemies=self.enemies,
            dialogue=self.dialogue,
            program_name=self.loadout[self.pod],
            program_ready=self.ready(self.pod, time.monotonic()) and self.charging is None,
            program_aimed=self.loadout[self.pod] == LASER,
            pod=self.pod,
            pods=self.pods(),
            light_on=self.light,
            pod_feedback=self.feedback,
        )
        if self.scene:
            fields.update(self.scene.fields, kills=self.scene.kills)
        if self.countdown is not None:
            fields["player_action"] = "self_destruct"
        elif self.exploded is not None:
            fields["player_action"] = "self_destruct_final"
        return Snapshot(**fields)

    def start_scene(self):
        if self.scene_name:
            self.scene = SCENES[self.scene_name]()
            self.enemies, self.dialogue = self.scene.enemies, self.scene.dialogue
            self.ready_at.clear()
            self.equip(self.scene.loadout)
            self.pod = "A"
            self.damage_remainder.clear()
            self.light = False

    def advance_scene(self):
        self.scene.advance()
        self.mode = self.scene.fields["mode"]
        self.equip(self.scene.loadout)

    def apply(self, control: Control) -> bool:
        if control.session != self.session or control.based_on_seq > self.seq:
            return False
        if control.based_on_seq < self.seq - 10 or control.revision < self.last_revision:
            return False
        self.command = control
        self.last_revision = control.revision
        self.received_at = time.monotonic()
        return True

    def step(self, dt: float, now: float):
        cmd = self.command
        active = (
            cmd is not None
            and cmd.takeover
            and self.mode == "world"
            and now - self.received_at < cmd.lease_ms / 1000
        )
        target = next((enemy for enemy in self.enemies if cmd and enemy.id == cmd.target), None)
        target_valid = target is not None and target.targetable and target.hp > 0
        if cmd is not None:
            self.answer_switch(cmd, active)
            self.answer_program(cmd, active, target if target_valid else None, now)
            self.answer_self_destruct(cmd, active, now)
        if self.exploded is not None and now - self.exploded >= EXPLODING_SECONDS:
            self.exploded = None
        if not active:
            self.command = None
            return
        if cmd.light is not None:
            self.light = cmd.light
        if target_valid and cmd.fire:
            self.hit(target, 15.0 * dt)

    def answer_switch(self, cmd: Control, active: bool) -> None:
        if cmd.switch_nonce <= self.last_switch:
            return
        self.last_switch = cmd.switch_nonce
        reason = (
            "ownership_lost" if not active else
            "pod_not_owned" if cmd.switch_pod not in self.loadout else
            "switch_failed" if self.refuses_switches or self.charging else ""
        )
        if not reason:
            self.pod = cmd.switch_pod
        self.feedback = self.feedback.model_copy(update=dict(
            switch_nonce=cmd.switch_nonce,
            switch_status="rejected" if reason else "activated",
            switch_reason=reason,
        ))

    def answer_self_destruct(self, cmd: Control, active: bool, now: float) -> None:
        state = self.scene.fields if self.scene else self.player
        if cmd.self_destruct_nonce > self.last_destruct:
            self.last_destruct = cmd.self_destruct_nonce
            running = self.exploded is not None or state.get("player_action")
            reason = (
                "ownership_lost" if not active else
                "already_running" if running else
                "one_hp" if state["player_hp"] <= 1 else ""
            )
            self.self_destruct_status("rejected" if reason else "countdown", reason)
            if not reason:
                self.countdown = now
        if self.countdown is None:
            return
        if not active or cmd.self_destruct_nonce != self.last_destruct:
            # The sticks are let go of, and the game cancels the countdown.
            self.countdown = None
            self.self_destruct_status("rejected", "ownership_lost")
        elif now - self.countdown >= COUNTDOWN_SECONDS:
            self.countdown, self.exploded = None, now
            state["player_hp"] = 1
            for enemy in self.enemies:
                if enemy.distance <= EXPLOSION_METERS and not enemy.shielded:
                    enemy.hp = max(0, enemy.hp - EXPLOSION_DAMAGE)
            if self.scene:
                # The game's record names the android for them.
                self.scene.bury("human")
            self.self_destruct_status("activated")

    def self_destruct_status(self, status: str, reason: str = "") -> None:
        self.feedback = self.feedback.model_copy(update=dict(
            self_destruct_nonce=self.last_destruct, self_destruct_status=status,
            self_destruct_reason=reason,
        ))

    def answer_program(
        self, cmd: Control, active: bool, target: Enemy | None, now: float
    ) -> None:
        if cmd.program_nonce > self.last_program:
            self.last_program = cmd.program_nonce
            pod = cmd.program_pod
            reason = (
                "unavailable" if not active else
                "program_busy" if self.charging else
                "program_changed" if self.loadout.get(pod, "") != cmd.program else
                "target_lost" if cmd.program == LASER and target is None else
                "not_ready" if not self.ready(pod, now) else
                "switch_failed" if pod != self.pod and self.refuses_switches else ""
            )
            if reason:
                self.program_status(cmd.program_nonce, "rejected", reason)
                return
            self.pod = pod
            self.charging = cmd, now
            self.program_status(cmd.program_nonce, "charging")
        if self.charging is None:
            return
        request, _ = self.charging
        level = self.charge_level(now)
        if not active:
            self.charging = None
            self.program_status(request.program_nonce, "rejected", "ownership_lost")
        elif level >= min(request.program_charge, len(self.joining(request.program_pod, now))):
            self.launch(request, level, target, now)

    def program_status(self, nonce: int, status: str, reason: str = "", charge: int = 0) -> None:
        self.feedback = self.feedback.model_copy(update=dict(
            program_nonce=nonce, program_status=status, program_reason=reason,
            program_charge=charge,
        ))

    def launch(self, request: Control, level: int, target: Enemy | None, now: float) -> None:
        """The program goes off: its effect, and the cooldown of every Pod that took part."""
        program, pod = request.program, request.program_pod
        used = [pod, *self.joining(pod, now)[:level]]
        self.charging = None
        for one in used:
            self.ready_at[one] = now + COOLDOWN_SECONDS * (1, 1.5, 2)[level]
        self.programs += 1
        self.program_status(request.program_nonce, "activated", charge=level)
        if program == "Repair":
            self.heal(HEAL_HP * (level + 1))
        elif program not in PROTECTING:
            locked = self.scene.fields["human_target"] if self.scene else "machine-1"
            struck = target if program == LASER else next(
                (enemy for enemy in self.enemies if enemy.id == locked), None
            )
            if struck is not None:
                self.hit(struck, PROGRAM_DAMAGE * (level + 1))
        if program in SWITCHING and level < 2:
            # The game puts out the next Pod that is ready, by itself.
            others = [other for other in self.loadout if self.ready(other, now)]
            self.pod = next((other for other in others if other > pod), (others or [pod])[0])

    def heal(self, hp: int) -> None:
        state = self.scene.fields if self.scene else self.player
        state["player_hp"] = min(state["player_max_hp"], state["player_hp"] + hp)

    def hit(self, enemy: Enemy, damage: float) -> None:
        """Damage of Neuro's Pod."""
        if enemy.shielded:
            damage = 0.0
        damage += self.damage_remainder.get(enemy.id, 0.0)
        whole_damage = int(damage + 1e-9)
        applied = min(enemy.hp, whole_damage)
        if applied and enemy.hostile is not True:
            # Synthetic encounter only: deliberate fire provokes this training creature.
            enemy.hostile = True
            enemy.attacking_player = True
        enemy.hp -= applied
        self.damage_remainder[enemy.id] = (
            0.0 if enemy.hp == 0 else max(0.0, damage - whole_damage)
        )
        self.damage += applied
        self.trace.write(
            "effect",
            {
                "pod_target": enemy.id,
                "human_target": (
                    self.scene.fields["human_target"] if self.scene else "machine-1"
                ),
                "damage": applied,
                "total_damage": self.damage,
                "programs": self.programs,
                "light": self.light,
            },
        )

    async def run(self):
        """Serve snapshots until cancelled, or until the chosen scene has played out."""
        try:
            while True:
                try:
                    reader, writer = await asyncio.open_connection(
                        "127.0.0.1", self.port, limit=65536
                    )
                except OSError:
                    await asyncio.sleep(0.3)
                    continue
                # An IPC connection defines a fresh actuation session, including program nonces.
                self.session = "sim-" + uuid.uuid4().hex[:8]
                self.seq = self.last_program = self.last_switch = self.last_revision = 0
                self.last_destruct = 0
                self.countdown = self.exploded = None
                self.feedback = PodFeedback()
                self.charging = None
                self.command = None
                self.start_scene()
                receiver = asyncio.create_task(self.receive(reader))
                try:
                    while not receiver.done():
                        self.step(TICK, time.monotonic())
                        if self.scene:
                            self.advance_scene()
                        elif time.monotonic() - self.started > 4 and len(self.dialogue) == 1:
                            self.dialogue.append(
                                Dialogue(
                                    id="demo-2",
                                    speaker="Pod 042",
                                    text="Hostile machines detected.",
                                )
                            )
                        writer.write((self.snapshot().model_dump_json() + "\n").encode())
                        await writer.drain()
                        if self.scene and self.scene.done:
                            return
                        await asyncio.sleep(TICK)
                    receiver.result()
                except (OSError, ValueError):
                    pass
                finally:
                    self.command = None
                    self.trace.write("released", {"damage": self.damage})
                    receiver.cancel()
                    await asyncio.gather(receiver, return_exceptions=True)
                    writer.close()
                    await writer.wait_closed()
        finally:
            self.trace.close()

    async def receive(self, reader: asyncio.StreamReader):
        while line := await reader.readline():
            control = Control.model_validate(json.loads(line))
            self.trace.write("command", {"accepted": self.apply(control), **control.model_dump()})
