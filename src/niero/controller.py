from dataclasses import dataclass

from .models import Control, Enemy, PodOrder, Snapshot


def targets(snapshot: Snapshot, *, provoke: bool = False) -> list[Enemy]:
    return [
        enemy
        for enemy in snapshot.enemies
        if (enemy.hostile is True or provoke)
        and enemy.visible is not False
        and enemy.targetable
        and enemy.hp > 0
        and enemy.distance <= 80
    ]


@dataclass
class Outcome:
    success: bool
    message: str


class Controller:
    def __init__(self, extras: frozenset[str] = frozenset()):
        self.extras = extras
        self.order = PodOrder()
        self.owned = False
        self.revision = 0
        self.program_nonce = 0
        self.program_target: str | None = None
        self.last_program_result: tuple[str, int] | None = None
        self.light: bool | None = None
        self.scene: tuple[str, str] | None = None

    @property
    def program_pending(self) -> bool:
        return self.program_target is not None

    def cancel_program(self):
        if self.program_pending:
            self.program_target = None
            self.revision += 1

    def release(self):
        changed = self.owned or self.order.strategy != "hold" or self.program_pending
        changed = changed or self.light is not None
        self.order = PodOrder()
        self.owned = False
        self.program_target = None
        self.light = None
        if changed:
            self.revision += 1

    def observe(self, snapshot: Snapshot) -> bool:
        """Update the order; report when an active focus becomes unavailable."""
        scene = (snapshot.session, snapshot.scene or snapshot.location)
        if self.scene != scene or snapshot.mode != "world" or snapshot.human_override:
            self.release()
        self.scene = scene
        if (
            self.order.strategy not in ("hold", "human")
            and not snapshot.capabilities.independent_target
        ):
            self.release()
        if self.order.strategy == "focus" and not any(
            enemy.id == self.order.focus
            for enemy in targets(snapshot, provoke=self.order.provoke)
        ):
            self.order = PodOrder()
            self.cancel_program()
            self.revision += 1
            return True
        if self.program_pending and (
            not snapshot.capabilities.program
            or self.choose_target(snapshot) != self.program_target
        ):
            self.cancel_program()
        return False

    def execute(self, name: str, args: dict, snapshot: Snapshot) -> Outcome:
        if snapshot.mode != "world" or snapshot.human_override:
            return Outcome(False, "Pod control is unavailable now. Wait for normal gameplay.")
        cap = snapshot.capabilities
        if name == "pod_order":
            if not cap.fire:
                return Outcome(False, "This adapter cannot control Pod fire.")
            if set(args) != {"order"} or args["order"] not in (
                "hold",
                "nearest",
                "protect",
                "weakest",
                "human",
            ):
                return Outcome(False, "Use order hold, nearest, protect, weakest, or human.")
            strategy = args["order"]
            if strategy not in ("hold", "human") and not cap.independent_target:
                return Outcome(False, "Independent aiming is unavailable. Use human or hold.")
            self.order = PodOrder(strategy=strategy)
            self.program_target = None
            self.owned = True
            message = (
                "Holding fire until you give another order."
                if strategy == "hold"
                else f"Standing order accepted: {strategy}."
            )
        elif name in ("pod_focus", "pod_engage"):
            engage = name == "pod_engage"
            if engage and "provoke" not in self.extras:
                return Outcome(False, "Deliberate provocation is disabled.")
            if not cap.fire or not cap.independent_target:
                return Outcome(False, "Independent Pod targeting is unavailable.")
            valid = {enemy.id for enemy in targets(snapshot, provoke=engage)}
            if set(args) != {"target"} or not isinstance(args["target"], str):
                return Outcome(False, "Provide the target ID shown in combat context.")
            if args["target"] not in valid:
                choices = ", ".join(sorted(valid)[:5]) or "none"
                return Outcome(
                    False, f"That target is gone or unavailable. Current IDs: {choices}."
                )
            self.order = PodOrder(strategy="focus", focus=args["target"], provoke=engage)
            self.program_target = None
            self.owned = True
            message = f"Focusing {args['target']} until it is gone or you change the order."
            if engage:
                message += " Deliberate provocation can start a fight."
        elif name == "pod_program":
            if args:
                return Outcome(False, "pod_program takes no parameters.")
            if not cap.program or not snapshot.program_ready or self.program_pending:
                return Outcome(False, "The equipped Pod program is unavailable or cooling down.")
            if self.order.strategy == "human":
                return Outcome(False, "Choose an independent Pod target before using the program.")
            target = self.choose_target(snapshot)
            if not cap.independent_target or target is None:
                return Outcome(False, "Select a valid Pod target before using the program.")
            self.program_nonce += 1
            self.program_target = target
            self.owned = True
            message = f"Queued equipped program {snapshot.program_name}."
        elif name == "pod_light":
            if "light" not in self.extras or not cap.light:
                return Outcome(False, "The optional flashlight feature is disabled or unavailable.")
            if set(args) != {"on"} or type(args["on"]) is not bool:
                return Outcome(False, "Provide on as true or false.")
            self.light = args["on"]
            self.owned = True
            message = "Pod flashlight order accepted."
        else:
            return Outcome(False, f"Unknown action {name[:60]}.")
        self.revision += 1
        return Outcome(True, message)

    def choose_target(self, snapshot: Snapshot) -> str | None:
        available = targets(snapshot, provoke=self.order.provoke)
        strategy = self.order.strategy
        if strategy == "hold":
            return None
        if strategy in ("focus", "human"):
            wanted = self.order.focus if strategy == "focus" else snapshot.human_target
            return next((e.id for e in available if e.id == wanted), None)
        if not available:
            return None

        def key(enemy):
            priority = 0
            if strategy == "protect":
                priority = int(enemy.attacking_player is not True)
            elif strategy == "weakest":
                priority = enemy.hp
            return priority, enemy.distance, enemy.id

        return min(available, key=key).id

    def control(self, snapshot: Snapshot, connected: bool) -> Control:
        if not connected:
            self.release()
        self.observe(snapshot)
        active = (
            connected and self.owned and snapshot.mode == "world" and not snapshot.human_override
        )
        target = self.choose_target(snapshot) if active else None
        shared_fire = self.order.strategy == "human"
        fire = active and snapshot.capabilities.fire and (target is not None or shared_fire)
        return Control(
            session=snapshot.session,
            based_on_seq=snapshot.seq,
            revision=self.revision,
            takeover=active,
            fire=fire,
            target=target if snapshot.capabilities.independent_target and not shared_fire else None,
            program_nonce=self.program_nonce if active and self.program_pending else 0,
            light=self.light if active else None,
        )

    def program_observed(self, snapshot: Snapshot) -> str | None:
        feedback = snapshot.pod_feedback
        result = (snapshot.session, feedback.program_nonce)
        if (
            self.scene != (snapshot.session, snapshot.scene or snapshot.location)
            or feedback.program_nonce == 0
            or feedback.program_nonce != self.program_nonce
            or feedback.program_status not in ("activated", "rejected")
            or result == self.last_program_result
        ):
            return None
        self.last_program_result = result
        self.cancel_program()
        if feedback.program_status == "activated":
            return f"{snapshot.program_name or 'Pod program'} activated."
        reason = " ".join(feedback.program_reason.split())[:80]
        return "Pod program did not activate" + (f": {reason}." if reason else ".")
