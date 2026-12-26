"""The programs Neuro can fire without a Pod carrying them (off with `--no-program-kit`)."""

from .models import Snapshot
from .world import LASER, Slot, aims, offered, pod_ready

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
    """The programs of the kit that no Pod carries, or none without a Pod to fire them."""
    pods = snapshot.pods or ()
    if snapshot.mode != "world" or not any(offered(row, snapshot) for row in pods):
        return ()
    carried = {row.program for row in pods}
    return tuple(name for name in kit
                 if name not in carried and (name != LASER or snapshot.capabilities.laser))


def kit_slots(snapshot: Snapshot, kit: tuple[str, ...]) -> list[Slot]:
    """Each program of the kit on each Pod that can fire it. The adapter puts it in the
    place of the Pod's own program for the press, so a Pod without one cannot."""
    if not snapshot.capabilities.program:
        return []
    return [
        Slot(row.pod, name, pod_ready(row), row.cooldown_left, aims(name, snapshot), kit=True)
        for name in kit_programs(snapshot, kit) for row in snapshot.pods or () if row.program
    ]
