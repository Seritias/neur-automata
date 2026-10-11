"""Install or remove the native adapter, refusing to touch files it did not write."""

import json
import shutil
from pathlib import Path

from .game_catalog import build_catalog, shipped_catalog
from .steam import sha256

FILES = ("dinput8.dll", "niero-native.json", "niero-catalog.json")
MANIFEST = "niero-install.json"
PROTOCOL = 4


def default_dll() -> Path:
    """A fresh local build wins; release wheels carry the DLL as package data."""
    built = Path(__file__).resolve().parents[2] / "native" / "build" / "dinput8.dll"
    bundled = Path(__file__).with_name("data") / "dinput8.dll"
    return built if built.is_file() or not bundled.is_file() else bundled


def _check_ownership(game: Path) -> dict:
    manifest_path = game / MANIFEST
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    for name in FILES:
        path = game / name
        if path.exists() and manifest.get(name) != sha256(path):
            raise PermissionError(
                f"Refusing to replace or delete {path}: it was not installed by niero "
                "(another mod may use dinput8.dll)"
            )
    return manifest


# Windows virtual-key codes for the override hotkey.
KEYS = {f"F{n}": 0x6F + n for n in range(1, 13)} | {
    "PAUSE": 0x13, "SCROLLLOCK": 0x91, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
}


def config(
    *,
    control: bool = True,
    aim: bool = True,
    laser: bool = True,
    override_key: str = "F8",
    **diagnostics,
) -> dict:
    return {
        "override_key": KEYS[override_key.upper()],
        "protocol": PROTOCOL,
        "enable_pod_control": control,
        "enable_independent_aim": control and aim,
        "enable_programs": control and laser,
        "record_observations": True,
        "dump_loaded_text": diagnostics.get("dump_loaded_text", False),
        "observe_input_hook": diagnostics.get("observe_input_hook", False),
        "observe_ui_text": diagnostics.get("observe_ui_text", False),
        "dump_entity_state": diagnostics.get("dump_entity_state", False),
    }


def install(
    game: Path, settings: dict, *, dll: Path | None = None, extract_names: bool = False
) -> list[Path]:
    _check_ownership(game)
    source = dll or default_dll()
    if not source.is_file():
        raise FileNotFoundError(
            f"{source} does not exist; build it first with python scripts/build_native.py"
        )
    # Prepare everything before changing the installation.
    labels = build_catalog(game) if extract_names else shipped_catalog()
    written = [game / name for name in FILES]
    shutil.copy2(source, written[0])
    written[1].write_text(json.dumps(settings, indent=2) + "\n")
    written[2].write_text(json.dumps(labels, ensure_ascii=False, indent=1) + "\n")
    (game / MANIFEST).write_text(
        json.dumps({path.name: sha256(path) for path in written}, indent=2) + "\n"
    )
    return written


def uninstall(game: Path) -> list[Path]:
    _check_ownership(game)
    removed = []
    for name in (*FILES, MANIFEST):
        path = game / name
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed


def installed(game: Path) -> dict | None:
    """The installed adapter's settings, or None when it is missing or modified."""
    manifest_path = game / MANIFEST
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text())
    for name in FILES:
        path = game / name
        if not path.exists() or manifest.get(name) != sha256(path):
            return None
    return json.loads((game / "niero-native.json").read_text())
