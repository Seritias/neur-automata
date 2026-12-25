"""The programs Neuro can fire without a Pod carrying them (off with `--no-program-kit`)."""

from .models import Snapshot
from .world import LASER, Slot, offered, pod_ready

# The adapter's list is in_kit() in native/program_kit.hpp, with the reason for each
# program that is missing here.
KIT = ("Laser", "Hammer", "Blade", "P Shield", "M Shield", "Decoy", "Slow", "Repair", "Bomb",
       "Gravity", "Volt")


def kit_programs(snapshot: Snapshot) -> tuple[str, ...]:
    """The programs of the kit that no Pod carries, or none without a Pod to fire them."""
    pods = snapshot.pods or ()
    if snapshot.mode != "world" or not any(offered(row, snapshot) for row in pods):
        return ()
    carried = {row.program for row in pods}
    return tuple(name for name in KIT
                 if name not in carried and (name != LASER or snapshot.capabilities.laser))


def kit_slots(snapshot: Snapshot) -> list[Slot]:
    """Each program of the kit on each Pod that can fire it. The adapter puts it in the
    place of the Pod's own program for the press, so a Pod without one cannot."""
    if not snapshot.capabilities.program:
        return []
    return [
        Slot(row.pod, name, pod_ready(row), row.cooldown_left, name == LASER, kit=True)
        for name in kit_programs(snapshot) for row in snapshot.pods or () if row.program
    ]
