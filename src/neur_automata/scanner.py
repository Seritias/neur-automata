"""The Scanner: what a scan found, and the simulator's stand-in for the search.

The adapter holds the program button for the whole scan and reports what is hidden
around the android only while that scan runs.
"""

from .context import marker_text
from .models import Control, ObjectiveMarker, Scan, Snapshot
from .neuro_text import phrase, plural
from .world import ScanResult

SCAN_SECONDS = 20.0  # ScanHold::limit_ms in native/scanner.hpp


class ScanReport:
    """One event for each scan: a scan runs over many snapshots."""

    def __init__(self):
        self.told: tuple[str, int] | None = None  # session and request

    def observe(self, snapshot: Snapshot) -> list[ScanResult]:
        scan = snapshot.scan
        if scan is None or (snapshot.session, scan.nonce) == self.told:
            return []
        self.told = snapshot.session, scan.nonce
        if not scan.hidden_items:
            return [ScanResult(phrase("context.scan.none"), found=False)]
        where = marker_text(scan.nearest, snapshot.player or phrase("names.player"))
        count = scan.hidden_items
        line = plural("context.scan", count, count=count, where=where)
        return [ScanResult(line, found=True)]


class SimulatedScan:
    """The adapter's held button: a scan runs until its time is over, she asks for
    something else, or the gun gets a target."""

    def __init__(self):
        self.request: Control | None = None
        self.ends = 0.0
        self.gun = False

    def start(self, request: Control, gun: bool, now: float) -> None:
        self.request, self.ends, self.gun = request, now + SCAN_SECONDS, gun

    def runs_on(self, pod: str) -> bool:
        return self.request is not None and self.request.program_pod == pod

    def step(self, cmd: Control, active: bool, gun: bool, now: float) -> str:
        """The Pod whose scan has just ended, or an empty string."""
        request = self.request
        if request is None:
            return ""
        replaced = (cmd.program_nonce > request.program_nonce
                    or cmd.switch_nonce > request.switch_nonce)
        if active and not replaced and now < self.ends and (self.gun or not gun):
            self.gun = gun
            return ""
        self.request = None
        return request.program_pod

    def result(self, hidden: list[ObjectiveMarker]) -> Scan | None:
        if self.request is None:
            return None
        return Scan(nonce=self.request.program_nonce, hidden_items=len(hidden),
                    nearest=min(hidden, key=lambda item: item.distance, default=None))
