"""Build the compact enemy label catalog from the installed game."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from niero.game_catalog import build_catalog, write_catalog  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "game_dir",
        nargs="?",
        type=Path,
        default=Path.home() / ".local/share/Steam/steamapps/common/NieRAutomata",
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=ROOT / "native/build/niero-catalog.json"
    )
    args = parser.parse_args()
    catalog = build_catalog(args.game_dir)
    write_catalog(args.output, catalog)
    print(f"Wrote {args.output} ({len(catalog['em_ids'])} enemy IDs)")


if __name__ == "__main__":
    main()
