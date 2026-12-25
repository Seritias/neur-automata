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
from .scenes import SCENES, TICK, Scene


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
        self.program_until = 0.0
        self.last_program = 0
        self.program_feedback = PodFeedback()
        self.last_revision = 0
        self.light = False
        self.damage = 0.0
        self.damage_remainder: dict[str, float] = {}
        self.programs = 0
        self.trace = Trace(trace)
        self.started = time.monotonic()
        self.dialogue = [Dialogue(id="demo-1", speaker="9S", text="Let's check the route ahead.")]

    def pods(self) -> list[PodState]:
        """Three Pods, of which A is active and fires the program."""
        left = round(max(0.0, self.program_until - time.monotonic()), 1)
        return [
            PodState(pod="A", program="Laser", cooldown_left=left),
            PodState(pod="B", program="P Shield", cooldown_left=0.0),
            PodState(pod="C", program="Bomb", cooldown_left=0.0),
        ]

    def snapshot(self) -> Snapshot:
        self.seq += 1
        fields = dict(
            session=self.session,
            seq=self.seq,
            source="simulator",
            mode=self.mode,
            location="Training simulation, not live game",
            player="2B",
            player_hp=720,
            player_max_hp=1000,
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
            ),
            enemies=self.enemies,
            dialogue=self.dialogue,
            program_name="Laser",
            program_ready=time.monotonic() >= self.program_until,
            program_aimed=True,
            pod="A",
            pods=self.pods(),
            light_on=self.light,
            pod_feedback=self.program_feedback,
        )
        if self.scene:
            fields.update(self.scene.fields, kills=self.scene.kills)
        return Snapshot(**fields)

    def start_scene(self):
        if self.scene_name:
            self.scene = SCENES[self.scene_name]()
            self.enemies, self.dialogue = self.scene.enemies, self.scene.dialogue
            self.program_until = 0.0
            self.damage_remainder.clear()
            self.light = False

    def advance_scene(self):
        self.scene.advance()
        self.mode = self.scene.fields["mode"]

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
        program_damage = 0
        if cmd is not None and cmd.program_nonce > self.last_program:
            self.last_program = cmd.program_nonce
            reason = (
                "unavailable" if not active else
                "target_lost" if not target_valid else
                "not_ready" if now < self.program_until else ""
            )
            self.program_feedback = PodFeedback(
                program_nonce=cmd.program_nonce,
                program_status="rejected" if reason else "activated",
                program_reason=reason,
            )
            if not reason:
                self.program_until = now + 8
                self.programs += 1
                program_damage = 120
        if not active:
            self.command = None
            return
        if cmd.light is not None:
            self.light = cmd.light
        if not target_valid:
            return
        damage = (15.0 * dt if cmd.fire else 0) + program_damage
        if target.shielded:
            damage = 0.0
        damage += self.damage_remainder.get(target.id, 0.0)
        whole_damage = int(damage + 1e-9)
        applied = min(target.hp, whole_damage)
        if applied and target.hostile is not True:
            # Synthetic encounter only: deliberate fire provokes this training creature.
            target.hostile = True
            target.attacking_player = True
        target.hp -= applied
        self.damage_remainder[target.id] = (
            0.0 if target.hp == 0 else max(0.0, damage - whole_damage)
        )
        self.damage += applied
        self.trace.write(
            "effect",
            {
                "pod_target": target.id,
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
                self.seq = self.last_program = self.last_revision = 0
                self.program_feedback = PodFeedback()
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
