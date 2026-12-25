"""Test helper: steer the player toward a creature or point with WASD, reading positions
from game memory (Linux /proc). The camera direction is inferred from observed motion."""

import argparse
import math
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from play_randy import find_game_processes  # noqa: E402
from probe_behavior import Memory  # noqa: E402

HERE = Path(__file__).resolve().parent
# Camera-relative unit directions (forward, right) for each key combination.
KEYS = {
    ("w",): (1, 0), ("w", "d"): (0.7071, 0.7071), ("d",): (0, 1), ("s", "d"): (-0.7071, 0.7071),
    ("s",): (-1, 0), ("s", "a"): (-0.7071, -0.7071), ("a",): (0, -1), ("w", "a"): (0.7071, -0.7071),
}


def position(memory, actor):
    behavior = int(actor["behavior"], 16)
    return [memory.value(behavior + 0x50 + 4 * i, "f32") for i in range(3)]


def creatures(memory):
    actors = memory.actors()
    player = next(a for a in actors if a["name"] == "Player")
    found = []
    for actor in actors:
        cls = memory.rtti(int(actor["behavior"], 16))
        object_id = int(actor.get("object_id", "0"), 16)
        if not (cls.startswith(".?AVEm") or (object_id & 0xFFFF0) in (0x2A000, 0x2A010)):
            continue
        if memory.value(int(actor["behavior"], 16) + 0x858, "i32") <= 0:
            continue
        found.append({**actor, "class": cls})
    return player, found


def press(keys, seconds):
    subprocess.run(
        [sys.executable, str(HERE / "game_input.py"), *keys, "--seconds", str(seconds)],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", type=float, default=25, help="Stop within this distance (m)")
    parser.add_argument("--machines", action="store_true", help="Only walk toward machines")
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument("--point", type=float, nargs=2, metavar=("X", "Z"),
                        help="Walk to a world point instead of the nearest creature")
    parser.add_argument("--route", type=float, nargs="+", metavar="X Z",
                        help="Walk through world waypoints x1 z1 x2 z2 ...")
    args = parser.parse_args()
    if args.route:
        if len(args.route) % 2:
            parser.error("--route needs x z pairs")
        for x, z in zip(args.route[::2], args.route[1::2], strict=True):
            args.point, args.stop = (x, z), 10
            if walk(args) != 0:
                return 1
        print("route complete")
        return 0
    return walk(args)


def walk(args) -> int:
    memory = Memory(next(iter(find_game_processes())))
    forward = None  # world xz unit vector of camera forward
    detour = 0.0  # radians added to the direct heading while going around something
    stuck = 0
    best = float("inf")
    for step in range(args.steps):
        player, found = creatures(memory)
        if args.machines:
            found = [a for a in found if a.get("class", "").startswith(".?AVEm")]
        here = position(memory, player)
        if args.point:
            there = [args.point[0], here[1], args.point[1]]
            label = "point"
        elif not found:
            print("no creatures loaded")
            return 1
        else:
            target = min(found, key=lambda a: math.dist(position(memory, a), here))
            there = position(memory, target)
            label = target.get("class")
        distance = math.hypot(there[0] - here[0], there[2] - here[2])
        print(f"step {step}: {distance:.0f} m to {label} at {[round(v) for v in there]}"
              f" detour {math.degrees(detour):.0f}")
        if distance <= args.stop:
            return 0
        if distance < best - 1 or distance < 12:
            best, stuck = min(best, distance), 0
            detour *= 0.5  # drift back toward the direct line
        else:
            stuck += 1
            if stuck >= 2:
                # Sweep around the obstacle: alternate sides, widening.
                options = [math.radians(a) for a in (70, -70, 110, -110, 150, -150, 35, -35)]
                detour = options[(stuck - 2) % len(options)]
        heading = math.atan2(there[2] - here[2], there[0] - here[0]) + detour
        want = (math.cos(heading), math.sin(heading))
        if forward is None:
            keys = ("w",)
        else:
            right = (-forward[1], forward[0])  # measured: D moves along (-Fz, Fx)
            a = want[0] * forward[0] + want[1] * forward[1]
            b = want[0] * right[0] + want[1] * right[1]
            keys = max(KEYS, key=lambda k: KEYS[k][0] * a + KEYS[k][1] * b)
        before = position(memory, player)
        # About 7 m/s running: shorter presses near the goal avoid overshooting it.
        press(keys + (("space",) if stuck >= 3 else ()), min(1.0, max(0.2, distance / 9)))
        time.sleep(0.15)
        after = position(memory, player)
        moved = (after[0] - before[0], after[2] - before[2])
        length = math.hypot(*moved)
        if length < 0.5:
            continue
        moved = (moved[0] / length, moved[1] / length)
        f, r = KEYS[keys]
        # moved = f*F + r*(-Fz, Fx); invert that rotation to recover F.
        forward = (f * moved[0] + r * moved[1], -r * moved[0] + f * moved[1])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
