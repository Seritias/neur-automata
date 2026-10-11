"""Append a timestamped, spreadsheet-safe row to the implementation decision trail."""

import argparse
import csv
from datetime import UTC, datetime
from pathlib import Path


def cell(value: str) -> str:
    value = " ".join(value.split())
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("phase", "decision", "why", "evidence", "result"):
        parser.add_argument(name)
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "decisions.tsv"
    with path.open("a", newline="") as stream:
        csv.writer(stream, delimiter="\t", lineterminator="\n").writerow(
            [
                datetime.now(UTC).isoformat(timespec="seconds"),
                *(cell(value) for value in vars(args).values()),
            ]
        )
