"""The bundled enemy name table (scripts/build_catalog.py rebuilds labels from the game)."""

import json
from pathlib import Path

SHIPPED = Path(__file__).with_name("data") / "creatures.json"


def shipped_catalog() -> dict:
    """The bundled short-name table, in the native adapter's catalog schema."""
    return json.loads(SHIPPED.read_text(encoding="utf-8"))
