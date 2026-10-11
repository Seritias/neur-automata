"""Save a small screenshot of the running NieR window (Hyprland + grim) for test checks."""

import argparse
import json
import subprocess
from pathlib import Path


def window() -> dict:
    clients = json.loads(subprocess.check_output(["hyprctl", "clients", "-j"]))
    matches = [c for c in clients if c.get("class") == "steam_app_524220"]
    if len(matches) != 1:
        raise SystemExit(f"expected one NieR window, found {len(matches)}")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=Path("/tmp/nier.jpg"))
    parser.add_argument("--scale", type=float, default=0.4)
    parser.add_argument("--quality", type=int, default=70)
    args = parser.parse_args()
    target = window()
    (x, y), (w, h) = target["at"], target["size"]
    subprocess.run(
        [
            "grim", "-g", f"{x},{y} {w}x{h}", "-s", str(args.scale),
            "-t", "jpeg", "-q", str(args.quality), str(args.output),
        ],
        check=True,
    )
    print(args.output)


if __name__ == "__main__":
    main()
