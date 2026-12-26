"""Start any board of 9S's hacking minigame in the running game, for tests.

  python scripts/start_hack.py a21
  python scripts/start_hack.py a21 --record       record it frame by frame until Enter is pressed
  python scripts/start_hack.py a21 --difficulty 2  on Hard; 0 is Easy, 3 Very Hard

A board is named by its number in the game's files, without the q: a00 to a0f are the easy
ones, a20 to a2f the normal ones, a40 to a4f the hard ones. The adapter calls the function
that starts the hacks of the story, so no machine is hacked and nothing comes of a win. The
player must stand in play. The difficulty stays, and the game saves it with everything else.
A recording is neur-automata-hack.jsonl in the game's folder, one
line a frame. It needs the developers' DLL:
  python scripts/build_native.py --move
  neur-automata install --probe --dll native/build/dinput8-move.dll
"""

import argparse
import sys

from neur_automata import poke

NO_CHEAT = ("this DLL cannot start the minigame; build it with "
            "`python scripts/build_native.py --move`")


def start(board: int, difficulty: int | None = None, *, port: int = poke.PORT) -> str | None:
    """Why the board was not started, or None when it was."""
    extra = {} if difficulty is None else {"difficulty": difficulty}
    reply = poke.send("hack-start", port=port, board=board, **extra)
    if reply.get("ok"):
        return None
    why = reply.get("error", "no reason given")
    return NO_CHEAT if why == "unknown command" else why


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("board", type=lambda text: int(text, 16), help="Its number, like a21")
    parser.add_argument("--record", action="store_true", help="Write its frames to a file")
    parser.add_argument("--difficulty", type=int, choices=range(4), help="Set it first")
    parser.add_argument("--port", type=int, default=poke.PORT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.record:
            poke.send("hack-record", port=args.port, on=True)
        why = start(args.board, args.difficulty, port=args.port)
        if args.record:
            if not why:
                input("Recording. Press Enter to stop.")
            poke.send("hack-record", port=args.port, on=False)
    except poke.NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{args.port} ({error}). Install the developers' "
              "DLL with --probe; see --help.")
        return 2
    print(f"Not started: {why}." if why else f"Board {args.board:x} started.")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
