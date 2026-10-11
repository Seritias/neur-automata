"""Find Steam's NieR installation and report its state without changing it."""

import argparse
import json
from pathlib import Path

from niero.install import installed
from niero.steam import inspect, installations

__all__ = ["installations", "inspect"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path)
    args = parser.parse_args()
    games = [args.game_dir] if args.game_dir else installations()
    if not games:
        parser.exit(1, "NieR:Automata not found. Supply --game-dir.\n")
    print(json.dumps([{**inspect(g), "adapter": installed(g)} for g in games], indent=2))
