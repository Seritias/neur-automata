"""Put the android somewhere else in the running game, for tests.

  python scripts/teleport.py where            where she is, the objective and the nearest hostile
  python scripts/teleport.py to marker        8 m before the nearest objective marker
  python scripts/teleport.py to enemy         10 m before the nearest machine that is not peaceful
  python scripts/teleport.py to X Y Z         on the ground at these coordinates

--stop M changes the distance to stop short. It counts from the edge of an objective that is
an area. Nothing between here and there is touched, so a quest trigger on the way does not fire:
stop short of the marker and walk the rest.

`to` asks the adapter to call the game's own placement function. It needs the developers' DLL:
  python scripts/build_native.py --move
  neur-automata install --probe --dll native/build/dinput8-move.dll

--way write is the second way: it writes her position into the game's memory from outside, with
any DLL or none. It finds no ground and no free place, so give it a point in the open.
"""

import argparse
import math
import os
import struct
import sys
import time

from play_randy import find_game_processes
from probe_behavior import Memory
from probe_findings import GOALS, markers

from neur_automata import poke

STOP = {"marker": 8.0, "enemy": 10.0, "point": 0.0}
LOAD_SECONDS = 90
# Pl0000's copies of its position: the matrix row, the position, last frame's, the two collision
# sweeps' last points, and the last ground, to which the game returns the player after a fall.
COPIES = (0x40, 0x50, 0x10680, 0x1870, 0x1890, 0x19A0, 0x19C0, 0x17890, 0x178A0)


class Refused(Exception):
    """Nothing was moved, or the game would not take it."""


def player(memory) -> dict:
    found = next((a for a in memory.actors() if a["name"] == "Player"), None)
    if found is None:
        raise Refused("there is no player in the game now")
    return found


def objective(memory, here) -> dict:
    """The nearest objective marker that the minimap shows."""
    found = markers(memory, here, GOALS)
    shown = [goal for goal in found.get("goals", []) if goal["shown"]]
    if not shown:
        raise Refused("the game shows no objective marker now")
    return min(shown, key=lambda goal: goal["distance"])


def hostile(memory, here) -> dict:
    """The nearest living machine that is neither peaceful nor an ally."""
    found = []
    for actor in memory.actors():
        behavior = int(actor["behavior"], 16)
        if not memory.rtti(behavior).startswith(".?AVEm"):
            continue
        try:
            flags, mode = memory.value(behavior + 0x598, "u32"), memory.value(
                behavior + 0x5F40, "u32")
            ally = (memory.value(behavior + 0x28228, "u32")
                    or memory.value(behavior + 0x2AD18, "i32") >= 0
                    or memory.value(behavior + 0x28254, "u32"))
        except (OSError, ValueError):
            continue
        # The adapter's rules, native/combat_state.hpp.
        if ally or flags & 0x80000 or (mode == 0 and flags & 0x800):
            continue
        found.append(actor | {"distance": math.dist(here, actor["position"])})
    if not found:
        raise Refused("no hostile machine is loaded here; go to the marker first")
    return min(found, key=lambda actor: actor["distance"])


def target(memory, words: list[str], stop: float | None, here) -> tuple[tuple, float, str]:
    """The point to go to, how far to stay away from it, and its name."""
    if words == ["marker"]:
        goal = objective(memory, here)
        # The marker of an area stands at its centre; walking into it is what counts.
        away = max(goal["radius"], 0) + (STOP["marker"] if stop is None else stop)
        return goal["position"], away, "the objective marker"
    if words == ["enemy"]:
        actor = hostile(memory, here)
        return actor["position"], STOP["enemy"] if stop is None else stop, actor["name"]
    return (tuple(float(word) for word in words),
            STOP["point"] if stop is None else stop, "the point")


def verdict(start, spot, now) -> tuple[bool, str]:
    """What became of a placement a moment later."""
    if math.dist(start, spot) > 5 and math.dist(start, now) < 2:
        return False, "put back: the game returned her to where she started"
    if now[1] < spot[1] - 5:
        return False, "fell: there is no ground under that place"
    if math.hypot(now[0] - spot[0], now[2] - spot[2]) > 5:
        return False, "moved away: something carried or pushed her off"
    return True, "arrived"


def by_call(point, stop: float, *, port: int, sleep=time.sleep, clock=time.monotonic) -> tuple:
    """The game's own function, through the adapter. Returns where it put her."""
    reply = poke.send("move", port=port, to=list(point), stop=stop)
    if not reply.get("ok"):
        why = reply.get("error", "no reason given")
        if why == "unknown command":
            why = ("this DLL cannot move the player; build it with "
                   "`python scripts/build_native.py --move`")
        raise Refused(why)
    until = clock() + LOAD_SECONDS
    while clock() < until:
        state = poke.send("move-state", port=port)
        if state.get("id") != reply["id"]:
            raise Refused("another move replaced this one")
        if state["phase"] == "placed":
            print(f"placed after {state['places']} placement(s)"
                  + ("" if state["clear_way"] else "; something solid stands before the target"))
            return tuple(state["spot"])
        if state["phase"] == "failed":
            raise Refused(state.get("reason", "the move failed"))
        sleep(0.1)
    raise Refused(f"not done after {LOAD_SECONDS} s: the world is not running (a menu, a "
                  "cutscene) or its ground does not load. Look at the screen")


def by_write(memory, write, behavior: int, start, point, stop: float, *, hold: float = 0.5,
             sleep=time.sleep, clock=time.monotonic) -> tuple:
    """The position fields, written from outside until the game has kept them for a while."""
    dx, dz = start[0] - point[0], start[2] - point[2]
    away = math.hypot(dx, dz) or 1
    spot = (point[0] + dx / away * stop, point[1] + 0.5, point[2] + dz / away * stop)
    fields = []
    for offset in COPIES:
        old = struct.unpack("<3f", memory.read(behavior + offset, 12))
        # The sweeps start at a height of their own above the feet.
        if math.dist(old, start) > 5:
            old = start
        fields.append((offset, struct.pack(
            "<3f", *(was + to - at for was, to, at in zip(old, spot, start, strict=True)))))
    limit = clock() + LOAD_SECONDS
    until = clock() + hold
    while clock() < until:
        if clock() > limit:
            raise Refused(f"the ground there did not load in {LOAD_SECONDS} s")
        for offset, data in fields:
            write(behavior + offset, data)
        # The world stands still while the ground there loads; hold her until it runs again.
        if memory.value(memory.at.ground_missing, "u32"):
            until = clock() + hold
        sleep(0.002)
    return spot


def show(point) -> str:
    return " ".join(f"{value:.1f}" for value in point)


def where(memory) -> None:
    here = player(memory)["position"]
    print(f"android    {show(here)}")
    for name, find in (("objective", objective), ("hostile", hostile)):
        try:
            found = find(memory, here)
        except Refused as error:
            print(f"{name:<10} {error}")
            continue
        extra = f", area of {found['radius']:.0f} m" if found.get("radius", 0) > 0 else ""
        print(f"{name:<10} {show(found['position'])}  {found['distance']:.0f} m away{extra}")


def options(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("where", help="Print positions and move nothing")
    to = commands.add_parser("to", help="Move the android")
    to.add_argument("target", nargs="+", metavar="marker | enemy | X Y Z")
    to.add_argument("--stop", type=float, metavar="M", help="Metres to stop short of the target")
    to.add_argument("--way", choices=("call", "write"), default="call",
                    help="call the game's function (default), or write her position from outside")
    to.add_argument("--port", type=int, default=poke.PORT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.command == "to":
        if args.target not in (["marker"], ["enemy"]):
            try:
                point = [float(word) for word in args.target]
            except ValueError:
                point = []
            if len(point) != 3 or not all(map(math.isfinite, point)):
                parser.error("the target is marker, enemy or three numbers X Y Z")
        if args.stop is not None and not 0 <= args.stop <= 1000:
            parser.error("--stop must be between 0 and 1000")
    return args


def move(memory, pid: int, args) -> int:
    actor = player(memory)
    start = actor["position"]
    point, stop, name = target(memory, args.target, args.stop, start)
    print(f"from {show(start)} to {name} at {show(point)}, stopping {stop:.0f} m short")
    if args.way == "call":
        spot = by_call(point, stop, port=args.port)
    else:
        fd = os.open(f"/proc/{pid}/mem", os.O_WRONLY)
        try:
            spot = by_write(memory, lambda address, data: os.pwrite(fd, data, address),
                            int(actor["behavior"], 16), start, point, stop)
        finally:
            os.close(fd)
    time.sleep(1.5)
    now = player(memory)["position"]
    good, what = verdict(start, spot, now)
    print(f"{what}. Put at {show(spot)}, now at {show(now)}, "
          f"{math.hypot(now[0] - point[0], now[2] - point[2]):.0f} m from {name}")
    return 0 if good else 1


def main() -> int:
    args = options()
    games = find_game_processes()
    if len(games) != 1:
        print("Exactly one running NieR process is required.")
        return 2
    pid = next(iter(games))
    memory = Memory(pid)
    try:
        if args.command == "where":
            where(memory)
            return 0
        return move(memory, pid, args)
    except Refused as error:
        print(f"Not moved: {error}.")
        return 1
    except poke.NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{args.port} ({error}). Install the developers' "
              "DLL with --probe; see --help.")
        return 2
    finally:
        memory.close()


if __name__ == "__main__":
    sys.exit(main())
