"""Start and record the shooter in the credits of ending E, for tests.

  python scripts/ending_e.py check                 is the game's network off?
  python scripts/ending_e.py start --part 2        the second part; 1 to 9
  python scripts/ending_e.py start --pods          begin with the Pods' questions
  python scripts/ending_e.py start --part 2 --deaths 4
  python scripts/ending_e.py helpers on            invented ships fly along
  python scripts/ending_e.py record                every frame until Enter is pressed

The player must stand in play. No command but check does anything while the game is online or
could go online: a test must never use the help of real players. A recording is
neur-automata-ending-e.jsonl in the game's folder, one line a frame.

After the last name the game asks for a message to other players, and then whether to delete
all saves. Answer no question after it with Yes. It needs the developers' DLL:
  python scripts/build_native.py --move
  neur-automata install --probe --dll native/build/dinput8-move.dll
"""

import argparse
import sys

from neur_automata import poke

NO_CHEAT = "this DLL cannot do that; build it with `python scripts/build_native.py --move`"


def online(port: int = poke.PORT) -> str | None:
    """Why the game is or could be online, or None when it is offline for certain."""
    network = poke.send("state", port=port).get("network")
    if network is None:
        return NO_CHEAT
    if not network["blocked"]:
        return "the adapter could not block the game's network"
    if network["online"] != 0:
        return "the game is online"
    return None


def ask(command: str, port: int, **fields) -> str | None:
    """Why the adapter refused, or None when it did as told."""
    if why := online(port):
        return why
    reply = poke.send(command, port=port, **fields)
    return None if reply.get("ok") else reply.get("error", "no reason given")


def run(args) -> str | None:
    if args.command == "check":
        return online(args.port)
    if args.command == "start":
        return ask("credits-start", args.port, part=args.part, deaths=args.deaths, pods=args.pods)
    if args.command == "helpers":
        return ask("credits-helpers", args.port, on=args.switch == "on")
    if why := ask("credits-record", args.port, on=True):
        return why
    try:
        input("Recording. Press Enter to stop.")
    finally:
        poke.send("credits-record", port=args.port, on=False)
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=poke.PORT, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Is the game's network off?")
    start = commands.add_parser("start", help="Start the shooter")
    start.add_argument("--part", type=int, choices=range(1, 10), default=1)
    start.add_argument("--deaths", type=int, default=0, help="Tries lost before this one")
    start.add_argument("--pods", action="store_true",
                       help="Begin with the Pods' questions, at part 1")
    helpers = commands.add_parser("helpers", help="Invented ships that fly along")
    helpers.add_argument("switch", choices=("on", "off"))
    commands.add_parser("record", help="Write the frames to a file until Enter")
    args = parser.parse_args(argv)
    try:
        why = run(args)
    except poke.NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{args.port} ({error}). Install the developers' "
              "DLL with --probe; see --help.")
        return 2
    if why:
        print(f"Not done: {why}.")
        return 1
    print("The game's network is off." if args.command == "check" else "Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
