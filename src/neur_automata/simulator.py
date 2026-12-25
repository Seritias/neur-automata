import asyncio
import json
import time
import uuid
from pathlib import Path

from .controller import SCANNER
from .models import (
    Capabilities,
    Control,
    Dialogue,
    Enemy,
    Kill,
    LostPresses,
    Partner,
    PodFeedback,
    PodState,
    RecoveryItems,
    Snapshot,
)
from .program_kit import KIT
from .scanner import SimulatedScan
from .scenes import LOADOUT, SCENES, TICK, Scene
from .taunt import in_reach
from .world import LASER

COOLDOWN_SECONDS = 8.0
CHARGE_SECONDS = 2.0  # a level
PROGRAM_DAMAGE = 120
HEAL_HP = 300
FLASHES_SECONDS = 2.3  # six flashes of the light, and the turn of the Pod before them
TAUNT_SECONDS = 15.0
TAUNT_MULTIPLIER = 1.5
# The part of the maximum HP that a recovery item restores.
RESTORES = {"small": 0.25, "medium": 0.5, "large": 0.75, "full": 1.0}
# Programs that hurt nobody, and those after which the game selects another Pod.
PROTECTING = frozenset({"P Shield", "M Shield", "Decoy", "Slow"})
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
        self.last_taunt = self.last_heal = 0
        self.last_screen = 0
        # The lines the human was shown.
        self.screen: list[str] = []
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
        self.scan = SimulatedScan()
        self.flashing_since: float | None = None
        # Seconds left of the taunts that Neuro caused.
        self.taunted: dict[str, float] = {}
        # The human's presses of the program and the fire button that did nothing.
        self.lost_presses = LostPresses(program=0, fire=0)
        # As in the game while the human holds lock-on.
        self.refuses_switches = False
        self.player = dict(
            player_hp=720,
            player_max_hp=1000,
            recovery_items=5,
            recovery_by_size=RecoveryItems(small=3, medium=1, large=1, full=0),
        )
        self.last_revision = 0
        self.light = False
        self.partner = Partner(name="9S", hp=900, max_hp=900, stance_setting="Balanced")
        # How the partner fights: Neuro's stance under a lease, otherwise the setting.
        self.stance = self.partner.stance_setting
        self.damage = 0.0
        self.damage_remainder: dict[str, float] = {}
        self.programs = 0
        # What Neuro's Pod destroyed. A scene keeps its own record.
        self.kills: list[Kill] = []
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
        return (bool(self.loadout.get(pod)) and now >= self.ready_at[pod]
                and not self.scan.runs_on(pod))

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

    def press(self, button: str, times: int = 1) -> None:
        """The human presses the "program" or the "fire" button. Without a lease the button
        works, which the adapter does not report, and here it then has no effect."""
        if self.command is not None and self.command.takeover and self.mode == "world":
            count = getattr(self.lost_presses, button) + times
            self.lost_presses = self.lost_presses.model_copy(update={button: count})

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
            partner=self.partner,
            player_action="",
            difficulty="normal",
            self_destruct_enabled=True,
            human_target="machine-1",
            lost_presses=self.lost_presses,
            capabilities=Capabilities(
                fire=True,
                independent_target=True,
                intercept=True,
                program=True,
                light=True,
                dialogue=True,
                self_destruct=True,
                heal=True,
            ),
            enemies=self.enemies,
            dialogue=self.dialogue,
            program_name=self.loadout[self.pod],
            program_ready=self.ready(self.pod, time.monotonic()) and self.charging is None,
            program_aimed=self.loadout[self.pod] == LASER,
            pod=self.pod,
            pods=self.pods(),
            light_on=self.light,
            scan=self.scan.result(self.scene.hidden if self.scene else []),
            pod_feedback=self.feedback,
            kills=self.kills,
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
            self.taunted.clear()
            self.light = False

    def advance_scene(self):
        self.scene.advance()
        self.mode = self.scene.fields["mode"]
        self.equip(self.scene.loadout)
        for button in self.scene.pressed:
            self.press(button)

    def apply(self, control: Control) -> bool:
        if control.session != self.session or control.based_on_seq > self.seq:
            return False
        if control.based_on_seq < self.seq - 10 or control.revision < self.last_revision:
            return False
        self.command = control
        self.last_revision = control.revision
        self.received_at = time.monotonic()
        if self.scene:
            self.scene.control(control)
        return True

    def step(self, dt: float, now: float):
        cmd = self.command
        for enemy in self.enemies:
            enemy.program_hit = ""  # the record of a hit lasts one tick here
        active = (
            cmd is not None
            and cmd.takeover
            and self.mode == "world"
            and now - self.received_at < cmd.lease_ms / 1000
        )
        target = next((enemy for enemy in self.enemies if cmd and enemy.id == cmd.target), None)
        target_valid = target is not None and target.targetable and target.hp > 0
        gun = cmd is not None and cmd.fire and target_valid
        self.run_down_taunts(dt)
        if cmd is not None:
            self.scan.step(cmd, active, gun, now)
            self.answer_switch(cmd, active)
            if self.scene:
                self.feedback = self.feedback.model_copy(
                    update=self.scene.reel(cmd.reel_nonce if active else 0)
                )
            self.answer_taunt(cmd, active, now)
            self.answer_program(cmd, active, target if target_valid else None, now)
            self.answer_heal(cmd, active)
            self.answer_self_destruct(cmd, active, now)
        if self.exploded is not None and now - self.exploded >= EXPLODING_SECONDS:
            self.exploded = None
        partner = self.scene.fields.get("partner") if self.scene else self.partner
        setting = partner.stance_setting if partner else None
        self.stance = (active and partner and cmd.partner_stance) or setting
        if not active:
            self.command = None
            return
        if cmd.screen_nonce > self.last_screen:
            self.last_screen = cmd.screen_nonce
            self.screen.append(cmd.screen_text)
        if cmd.light is not None:
            self.light = cmd.light
        if gun and self.scan.request is None:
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
                self.scene.bury("neuro", "self-destruct")
            self.self_destruct_status("activated")

    def self_destruct_status(self, status: str, reason: str = "") -> None:
        self.feedback = self.feedback.model_copy(update=dict(
            self_destruct_nonce=self.last_destruct, self_destruct_status=status,
            self_destruct_reason=reason,
        ))

    def answer_taunt(self, cmd: Control, active: bool, now: float) -> None:
        if cmd.taunt_nonce > self.last_taunt:
            self.last_taunt, self.flashing_since = cmd.taunt_nonce, now
        if self.flashing_since is None:
            return
        reason = (
            "ownership_lost" if not active else
            "order_changed" if cmd.taunt_nonce != self.last_taunt else ""
        )
        flashing = not reason and now - self.flashing_since < FLASHES_SECONDS
        if not flashing:
            self.flashing_since = None
            if not reason:
                self.taunt()
        self.feedback = self.feedback.model_copy(update=dict(
            taunt_nonce=self.last_taunt,
            taunt_status="queued" if flashing else "rejected" if reason else "activated",
            taunt_reason=reason,
        ))

    def taunt(self) -> None:
        """Every creature in reach turns hostile. As in the snapshot of the game, the
        taunt itself shows on machines only, and one that runs is not renewed."""
        for enemy in self.enemies:
            if not in_reach(enemy) or enemy.taunt_left:
                continue
            enemy.hostile = True
            if enemy.kind == "machine":
                self.taunted[enemy.id] = enemy.taunt_left = TAUNT_SECONDS
                enemy.taunt_multiplier = TAUNT_MULTIPLIER

    def run_down_taunts(self, dt: float) -> None:
        for enemy in self.enemies:
            if enemy.id in self.taunted:
                left = self.taunted[enemy.id] = max(0.0, self.taunted[enemy.id] - dt)
                enemy.taunt_left = round(left, 1)
                if not enemy.taunt_left:
                    enemy.taunt_multiplier = None
                    del self.taunted[enemy.id]

    def answer_heal(self, cmd: Control, active: bool) -> None:
        if cmd.heal_nonce <= self.last_heal or not active:
            return
        self.last_heal = cmd.heal_nonce
        state = self.scene.fields if self.scene else self.player
        stock, size = state["recovery_by_size"], cmd.heal_item
        before, most = state["player_hp"], state["player_max_hp"]
        left = getattr(stock, size or "", 0)
        reason = "out_of_stock" if not left else "full_hp" if before == most else ""
        if not reason:
            left -= 1
            state["recovery_by_size"] = stock.model_copy(update={size: left})
            state["recovery_items"] -= 1
            self.heal(int(most * RESTORES[size]))
        self.feedback = self.feedback.model_copy(update=dict(
            heal_nonce=cmd.heal_nonce,
            heal_status="rejected" if reason else "activated",
            heal_reason=reason,
            heal_hp_before=before,
            heal_hp_after=state["player_hp"],
            heal_left=left,
        ))

    def answer_program(
        self, cmd: Control, active: bool, target: Enemy | None, now: float
    ) -> None:
        if self.charging and (not active or cmd.program_nonce != self.charging[0].program_nonce):
            nonce, self.charging = self.charging[0].program_nonce, None
            self.program_status(
                nonce, "rejected", "order_changed" if active else "ownership_lost")
            return
        if cmd.program_nonce > self.last_program:
            self.last_program = cmd.program_nonce
            pod = cmd.program_pod
            reason = (
                "unavailable" if not active else
                "program_changed" if not self.fires(cmd) else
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
        if level >= min(request.program_charge, len(self.joining(request.program_pod, now))):
            self.launch(request, level, target, now)

    def fires(self, cmd: Control) -> bool:
        """Whether the Pod carries the program, or may be lent it from the kit."""
        carried = self.loadout.get(cmd.program_pod, "")
        return carried == cmd.program or (
            bool(carried) and cmd.program_kit and cmd.program in KIT
        )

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
        if program == SCANNER:
            # It searches while the button is held, and has no cooldown.
            self.ready_at[pod] = now
            self.scan.start(request, request.fire and target is not None, now)
            return
        if program == "Repair":
            self.heal(HEAL_HP * (level + 1))
        elif program not in PROTECTING:
            locked = self.scene.fields["human_target"] if self.scene else "machine-1"
            struck = target if program == LASER else next(
                (enemy for enemy in self.enemies if enemy.id == locked), None
            )
            if struck is not None:
                before = struck.hp
                self.hit(struck, PROGRAM_DAMAGE * (level + 1), program)
                if struck.hp < before:
                    struck.program_hit = program
        if program in SWITCHING and level < 2:
            # The game puts out the next Pod that is ready, by itself.
            others = [other for other in self.loadout if self.ready(other, now)]
            self.pod = next((other for other in others if other > pod), (others or [pod])[0])

    def heal(self, hp: int) -> None:
        state = self.scene.fields if self.scene else self.player
        state["player_hp"] = min(state["player_max_hp"], state["player_hp"] + hp)

    def hit(self, enemy: Enemy, damage: float, program: str = "") -> None:
        """Damage of Neuro's Pod."""
        damage *= enemy.taunt_multiplier or 1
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
        if applied and enemy.hp == 0:
            self.kills.append(Kill(id=enemy.id, by="neuro", program=program))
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
                "partner_stance": self.stance,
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
                self.last_taunt = 0
                self.last_heal = 0
                self.feedback = PodFeedback()
                self.charging = self.flashing_since = None
                self.scan = SimulatedScan()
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
