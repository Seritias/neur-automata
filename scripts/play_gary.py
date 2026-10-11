#!/usr/bin/env python3
"""Use the shared game/bridge launcher with an already running Gary v1 server."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from gary_backend import DEFAULT_GARY_URL, launcher_command, require_gary_listener

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "play_randy.py"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("GARY_URL", DEFAULT_GARY_URL))
    parser.add_argument("--check", action="store_true", help="Only verify that Gary is listening")
    args, launcher_args = parser.parse_known_args()
    try:
        require_gary_listener(args.url)
        if args.check:
            print(f"Gary listener is available at {args.url}")
            return 0
        command = launcher_command(sys.executable, str(LAUNCHER), args.url, launcher_args)
    except (RuntimeError, ValueError) as error:
        parser.exit(1, f"Cannot connect bridge to Gary: {error}\n")
    return subprocess.run(command).returncode


if __name__ == "__main__":
    raise SystemExit(main())
