"""Install or remove the native adapter, refusing to touch files it did not write."""

import contextlib
import hashlib
import json
import re
from pathlib import Path

from .game_catalog import shipped_catalog
from .models import PROTOCOL
from .steam import PROTON_LOADS_DINPUT8, SUPPORTED_BUILDS, loads_dinput8, sha256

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
    return str(protocol) if protocol is not None else "4 or older"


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


def _manifest(game: Path) -> dict:
    """The hashes of what was installed; empty when there is no readable manifest."""
    try:
        manifest = json.loads((game / MANIFEST).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


def foreign_files(game: Path) -> list[str]:
    """Adapter file names present in the game folder that neur-automata did not write.

    Wine ignores case in file names, so another mod's DINPUT8.dll counts too."""
    manifest = _manifest(game)
    return sorted(
        path.name for path in game.iterdir()
        if path.name.lower() in FILES and manifest.get(path.name.lower()) != sha256(path)
    )


def foreign_problem(names: list[str]) -> str:
    """What to do about the files that keep `neur-automata install` from running."""
    dlls = [name for name in names if name.lower() == FILES[0]]
    others = [name for name in names if name not in dlls]
    parts = []
    if dlls:
        parts.append(
            f"{' and '.join(dlls)} was not put there by `neur-automata install`, and the game "
            "loads only one dinput8.dll. If it belongs to another mod, look up whether that mod "
            "also works under another file name, such as dxgi.dll, and rename it. If not, remove "
            "that mod. If it belongs to no mod, delete the file."
        )
    if others:
        parts.append(f"Delete {' and '.join(others)}: changed since the installation.")
    return " ".join([*parts, "Then run `neur-automata install`."])


def config(
    *,
    probe: bool = False,
    **diagnostics,
) -> dict:
    return {
        "protocol": PROTOCOL,
        "record_observations": True,
        "dump_loaded_text": diagnostics.get("dump_loaded_text", False),
        "observe_ui_text": diagnostics.get("observe_ui_text", False),
        "dump_entity_state": diagnostics.get("dump_entity_state", False),
        # Developer mode: samplers, write tests and the `poke` port (build 26534214 only).
        "probe": probe,
    }


def install(game: Path, settings: dict, *, dll: Path | None = None) -> list[Path]:
    if foreign := foreign_files(game):
        raise PermissionError(f"Nothing was installed in {game}. {foreign_problem(foreign)}")
    source = dll or default_dll()
    if not source.is_file():
        raise FileNotFoundError(
            f"{source} does not exist; build it first with python scripts/build_native.py"
        )
    contents = {
        FILES[0]: source.read_bytes(),
        FILES[1]: (json.dumps(settings, indent=2) + "\n").encode(),
        FILES[2]: (json.dumps(shipped_catalog(), ensure_ascii=False, indent=1) + "\n").encode(),
    }
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in contents.items()}
    contents[MANIFEST] = (json.dumps(hashes, indent=2) + "\n").encode()
    # Beside the old files first: on a full drive, half a dinput8.dll would look like another mod's.
    parts = {name: game / f"{name}.part" for name in contents}
    try:
        for name, part in parts.items():
            part.write_bytes(contents[name])
        for name, part in parts.items():
            part.replace(game / name)
    except OSError as error:
        error.filename = str(game)  # a write to a full drive names no file
        raise
    finally:
        for part in parts.values():
            with contextlib.suppress(OSError):
                part.unlink()
    return [game / name for name in FILES]


def uninstall(game: Path) -> list[Path]:
    """Remove the installed files. Those `foreign_files` names stay."""
    # The names as the folder has them: where it ignores case, `game / "dinput8.dll"` is
    # another mod's DINPUT8.dll as well.
    foreign = foreign_files(game)
    removed = [path for path in game.iterdir()
               if path.name == MANIFEST
               or path.name.lower() in FILES and path.name not in foreign]
    for path in removed:
        path.unlink()
    return sorted(removed)


def installed(game: Path) -> dict | None:
    """The installed adapter's settings, or None when it is missing or modified."""
    manifest = _manifest(game)
    for name in FILES:
        path = game / name
        if not path.exists() or manifest.get(name) != sha256(path):
            return None
    return json.loads((game / "neur-automata-native.json").read_text(encoding="utf-8"))


def unsupported_build() -> str:
    return (f"This version of neur-automata supports Steam build "
            f"{' and '.join(SUPPORTED_BUILDS.values())} only. On this one the adapter does "
            "nothing: the game runs without the mod, and Neuro gets no game state and no Pod. "
            "Update the game in Steam and neur-automata from "
            "https://github.com/Seritias/neur-automata/releases/latest, if either has a newer "
            "version.")


def proton_problem(proton: int | None, options: str | None) -> str | None:
    """Why the game will not load the adapter under Proton, or None."""
    if proton is None or proton >= PROTON_LOADS_DINPUT8 or loads_dinput8(options or ""):
        return None
    return (f"The game last ran with Proton {proton}, which does not load the adapter. In Steam, "
            "right-click NieR:Automata, choose Properties, then Compatibility, and pick Proton "
            f"{PROTON_LOADS_DINPUT8} or newer. This message goes away once the game has started "
            "with it.")


def doctor_text(report: dict, *, windows: bool) -> str:
    """A readable summary of `neur-automata doctor`, ending with what to fix."""
    build = report.get("steam_build") or "unknown"
    supported = "supported" if report["supported_build"] else "NOT supported"
    lines = [f"Game:     {report['game_dir']} (Steam build {build}, {supported})"]
    problems = []
    if not report["supported_build"]:
        problems.append(unsupported_build())
    adapter = report.get("adapter")
    foreign = report.get("foreign_files", [])
    if adapter is None and foreign:
        lines.append(
            f"Adapter:  blocked by files neur-automata did not install: {', '.join(foreign)}"
        )
        problems.append(foreign_problem(foreign))
    elif adapter is None:
        lines.append("Adapter:  not installed")
        problems.append("Run `neur-automata install`.")
    else:
        lines.append("Adapter:  installed" + (" with the probe" if adapter.get("probe") else ""))
        if report.get("adapter_problem"):
            problems.append(report["adapter_problem"])
        if foreign:
            problems.append(foreign_problem(foreign))
    if not windows:
        proton = report.get("proton")
        lines.append(f"Proton:   {proton or 'not used yet (the game was never started)'}")
        if problem := proton_problem(proton, report.get("launch_options")):
            problems.append(problem)
    others = [name for name in report.get("proxy_dlls", [])
              if name.lower() != "dinput8.dll" or name in foreign]
    if others:
        lines.append(f"Other proxy DLLs from other mods: {', '.join(others)}")
    lines.append("Problems: " + ("none" if not problems else ""))
    lines += [f"- {problem}" for problem in problems]
    return "\n".join(lines)
