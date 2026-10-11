from .encounter import counts
from .models import Snapshot


class ForceScheduler:
    """One outstanding SDK force and one decision per aggressive encounter."""

    def __init__(self):
        self.scene: tuple[str, str] | None = None
        self.aggressive = False
        self.decided = False
        self.triggered = False
        self.calm_since: float | None = None
        self.pending = False
        self.last_force = float("-inf")
        self.last_action = float("-inf")

    def observe(self, snapshot: Snapshot | None, now: float, *, focus_expired: bool = False):
        if snapshot is None or snapshot.mode != "world" or snapshot.human_override:
            self.scene = None
            self.aggressive = False
            self.decided = False
            self.triggered = False
            self.calm_since = None
            return
        scene = (snapshot.session, snapshot.scene or snapshot.location)
        if scene != self.scene:
            self.scene = scene
            self.aggressive = False
            self.decided = False
            self.triggered = False
            self.calm_since = None
        aggressive = counts(snapshot).aggressive > 0
        if aggressive:
            if not self.aggressive and (
                not self.decided or self.calm_since is not None and now - self.calm_since >= 3
            ):
                self.triggered = True
                self.decided = False
            if focus_expired:
                self.triggered = True
                self.decided = False
            self.calm_since = None
        elif self.calm_since is None:
            self.calm_since = now
        elif now - self.calm_since >= 3:
            self.decided = False
            self.triggered = False
        self.aggressive = aggressive

    def due(self, now: float, interval: float | None) -> bool:
        if self.pending:
            return False
        if interval == 0:
            return False
        if interval is not None:
            return now - max(self.last_force, self.last_action) >= interval
        return (
            self.aggressive
            and self.triggered
            and not self.decided
            and now - max(self.last_force, self.last_action) >= 8
        )

    def sending(self, now: float):
        # Set before awaiting websocket send; receive may process a reply while it yields.
        self.pending = True
        self.last_force = now
        self.triggered = False

    def succeeded(self, now: float):
        self.pending = False
        self.last_action = now
        if self.aggressive:
            self.decided = True
        self.triggered = False

    def reset_connection(self):
        self.pending = False
        self.scene = None
        self.aggressive = False
        self.decided = False
        self.triggered = False
        self.calm_since = None
