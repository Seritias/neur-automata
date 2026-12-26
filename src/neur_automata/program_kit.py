"""The programs that any Pod can fire, whichever Pod carries them (off with `--no-program-kit`)."""

from .models import Snapshot
from .world import LASER, SCANNER, Slot, aims, offered, pod_ready

KIT = ("Laser", "Hammer", "Blade", "Spear", "P Shield", "M Shield", "Decoy", "Slow", "Repair",
       "Bomb", "Gravity", "Volt", "Scanner")
# These move the android, so they are in it only with `--movement-programs`.
MOVEMENT = ("Mirage", "Wave", "Wire", "Missile")


def kit_names(program_kit: bool, movement_programs: bool) -> tuple[str, ...]:
    """The programs of the kit under these options."""
    if not program_kit:
        return ()
    return KIT + MOVEMENT if movement_programs else KIT


def kit_programs(snapshot: Snapshot, kit: tuple[str, ...]) -> tuple[str, ...]:
    """Every program she can fire with the kit: its own and the ones the Pods carry. None
    without the kit, or without a Pod to fire them."""
    carried = [row.program for row in snapshot.pods or () if offered(row, snapshot)]
    if not kit or snapshot.mode != "world" or not carried:
        return ()
    return tuple(name for name in dict.fromkeys([*kit, *carried])
                 if name != LASER or snapshot.capabilities.laser)


def kit_slots(snapshot: Snapshot, kit: tuple[str, ...]) -> list[Slot]:
    """Each of these programs on each Pod that does not carry it. The adapter puts it in the
    place of the Pod's own program for the press, so a Pod without one cannot fire it. No
    other Pod takes over a scan that runs, because that would end it."""
    if not snapshot.capabilities.program:
        return []
    return [
        Slot(row.pod, name, pod_ready(row) and not (name == SCANNER and snapshot.scan),
             row.cooldown_left, aims(name, snapshot), kit=True)
        for name in kit_programs(snapshot, kit) for row in snapshot.pods or ()
        if row.program and row.program != name
    ]
