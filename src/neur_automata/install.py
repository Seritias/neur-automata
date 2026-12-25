"""Install or remove the native adapter, refusing to touch files it did not write."""

import json
import re
import shutil
from pathlib import Path

from .game_catalog import shipped_catalog
from .models import PROTOCOL
from .steam import SUPPORTED_BUILDS, sha256

FILES = ("dinput8.dll", "neur-automata-native.json", "neur-automata-catalog.json")
MANIFEST = "neur-automata-install.json"
# What native/protocol.hpp puts into the DLL; adapters before protocol 5 have no such text.
PROTOCOL_MARKER = re.compile(rb"neur-automata snapshot protocol (\d+)")


def default_dll() -> Path:
    """A fresh local build wins; release wheels carry the DLL as package data."""
    built = Path(__file__).resolve().parents[2] / "native" / "build" / "dinput8.dll"
    bundled = Path(__file__).with_name("data") / "dinput8.dll"
    return built if built.is_file() or not bundled.is_file() else bundled


def dll_protocol(dll: Path) -> int | None:
    """The snapshot protocol an adapter DLL speaks, or None if it does not say."""
    match = PROTOCOL_MARKER.search(dll.read_bytes())
    return int(match[1]) if match else None


def _spoken(protocol: int | None) -> str:
    return str(protocol) if protocol is not None else f"{PROTOCOL - 1} or older"


def protocol_problem(dll: Path) -> str | None:
    """Why this version's bridge cannot use an adapter DLL, or None."""
    protocol = dll_protocol(dll)
    if protocol == PROTOCOL:
        return None
    return (f"The adapter DLL {dll} speaks snapshot protocol {_spoken(protocol)} and this version "
            f"of neur-automata speaks {PROTOCOL}, so the bridge gets no game state from it.")


def stale_adapter(game: Path) -> str | None:
    """What is wrong with the DLL in the game folder and how to fix it, or None."""
    dll, shipped = game / FILES[0], default_dll()
    if not dll.is_file():
        return None
    if problem := protocol_problem(dll):
        if shipped.is_file() and dll_protocol(shipped) != PROTOCOL:
            return (f"{problem} The one `neur-automata install` would copy, {shipped}, is out of "
                    "date too. Run `python scripts/build_native.py`, quit the game, then run "
                    "`neur-automata install`.")
        return f"{problem} Quit the game and run `neur-automata install`."
    # An old local build is no replacement for a DLL that works.
    if (shipped.is_file() and dll_protocol(shipped) == PROTOCOL
            and sha256(dll) != sha256(shipped)):
        return ("The installed adapter DLL is not the one this version of neur-automata ships. "
                "Unless you chose it with --dll, quit the game and run `neur-automata install`.")
    return None


def foreign_files(game: Path) -> list[str]:
    """Adapter file names present in the game folder that neur-automata did not write."""
    manifest_path = game / MANIFEST
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    )
    return [
        name for name in FILES
        if (game / name).exists() and manifest.get(name) != sha256(game / name)
    ]


def _check_ownership(game: Path) -> None:
    for name in foreign_files(game):
        raise PermissionError(
            f"Refusing to replace or delete {game / name}: it was not installed by neur-automata "
            "(another mod may use dinput8.dll)"
        )


# Windows virtual-key codes for the override hotkey.
KEYS = {f"F{n}": 0x6F + n for n in range(1, 13)} | {
    "PAUSE": 0x13, "SCROLLLOCK": 0x91, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
}


def config(
    *,
    intercept: bool = False,
    override_key: str = "F8",
    probe: bool = False,
    **diagnostics,
) -> dict:
    return {
        "override_key": KEYS[override_key.upper()],
        "protocol": PROTOCOL,
        "enable_intercept": intercept,
        "record_observations": True,
        "dump_loaded_text": diagnostics.get("dump_loaded_text", False),
        "observe_ui_text": diagnostics.get("observe_ui_text", False),
        "dump_entity_state": diagnostics.get("dump_entity_state", False),
        # Developer mode: samplers, write tests and the `poke` port (build 26534214 only).
        "probe": probe,
    }


def install(game: Path, settings: dict, *, dll: Path | None = None) -> list[Path]:
    _check_ownership(game)
    source = dll or default_dll()
    if not source.is_file():
        raise FileNotFoundError(
            f"{source} does not exist; build it first with python scripts/build_native.py"
        )
    # Prepare everything before changing the installation.
    labels = shipped_catalog()
    written = [game / name for name in FILES]
    shutil.copy2(source, written[0])
    written[1].write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    written[2].write_text(
        json.dumps(labels, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (game / MANIFEST).write_text(
        json.dumps({path.name: sha256(path) for path in written}, indent=2) + "\n",
        encoding="utf-8",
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
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name in FILES:
        path = game / name
        if not path.exists() or manifest.get(name) != sha256(path):
            return None
    return json.loads((game / "neur-automata-native.json").read_text(encoding="utf-8"))


def doctor_text(report: dict, *, windows: bool) -> str:
    """A readable summary of `neur-automata doctor`, ending with what to fix."""
    build = report.get("steam_build") or "unknown"
    supported = "supported" if report["supported_build"] else "NOT supported"
    lines = [f"Game:     {report['game_dir']} (Steam build {build}, {supported})"]
    problems = []
    if not report["supported_build"]:
        problems.append("The adapter disables itself on this game build. It supports "
                        f"{' and '.join(SUPPORTED_BUILDS.values())}.")
    adapter = report.get("adapter")
    foreign = report.get("foreign_files", [])
    if adapter is None and foreign:
        lines.append(
            f"Adapter:  blocked by files neur-automata did not install: {', '.join(foreign)}"
        )
        problems.append("If another mod owns dinput8.dll, remove that mod first. If you "
                        "edited neur-automata-native.json, delete it. "
                        "Then run `neur-automata install`.")
    elif adapter is None:
        lines.append("Adapter:  not installed")
        problems.append("Run `neur-automata install`.")
    else:
        extras = [name for key, name in (("enable_intercept", "shot interception"),
                                         ("probe", "the probe")) if adapter.get(key)]
        extra = " with " + " and ".join(extras) if extras else ""
        code = adapter.get("override_key")
        key = next((name for name, value in KEYS.items() if value == code), f"0x{code or 0:x}")
        lines.append(f"Adapter:  installed{extra}; {key} hands the Pod back to the human")
        if report.get("adapter_problem"):
            problems.append(report["adapter_problem"])
    if not windows:
        options = report.get("launch_options")
        lines.append(f"Launch:   {options or '(no Steam launch options found)'}")
        if "dinput8=n" not in (options or ""):
            problems.append('Set the Steam launch options to WINEDLLOVERRIDES="dinput8=n,b" '
                            "%command%, or Proton will not load the adapter.")
    others = [name for name in report.get("proxy_dlls", [])
              if name.lower() != "dinput8.dll" or name in foreign]
    if others:
        lines.append(f"Other proxy DLLs from other mods: {', '.join(others)}")
    lines.append("Problems: " + ("none" if not problems else ""))
    lines += [f"- {problem}" for problem in problems]
    return "\n".join(lines)
