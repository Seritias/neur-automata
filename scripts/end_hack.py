"""End 9S's hacking minigame in the running game as won or lost, for tests.

  python scripts/end_hack.py win
  python scripts/end_hack.py lose --wait 20   wait up to 20 s for the minigame to start

The adapter calls the function with which the game ends its minigame, with the arguments of a
real win or loss. What follows, such as the menu after a win, is the game's own. Hacks of the
story are left alone. It needs the developers' DLL:
  python scripts/build_native.py --move
  neur-automata install --probe --dll native/build/dinput8-move.dll
"""

import argparse
import sys
import time

from neur_automata import poke

NO_CHEAT = ("this DLL cannot end the minigame; build it with "
            "`python scripts/build_native.py --move`")


def end(won: bool, wait: float = 0, *, port: int = poke.PORT, sleep=time.sleep,
        clock=time.monotonic) -> str | None:
    """Why the minigame was not ended, or None when it was."""
    until = clock() + wait
    while True:
        reply = poke.send("hack-end", port=port, won=won)
        if reply.get("ok"):
            return None
        why = reply.get("error", "no reason given")
        if why == "unknown command":
            return NO_CHEAT
        if clock() >= until:
            return why
        sleep(0.25)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("result", choices=("win", "lose"))
    parser.add_argument("--wait", type=float, default=0, metavar="S",
                        help="Seconds to wait for the minigame to start")
    parser.add_argument("--port", type=int, default=poke.PORT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        why = end(args.result == "win", args.wait, port=args.port)
    except poke.NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{args.port} ({error}). Install the developers' "
              "DLL with --probe; see --help.")
        return 2
    print(f"Not ended: {why}." if why else
          f"The minigame ended as {'won' if args.result == 'win' else 'lost'}.")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
