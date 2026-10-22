"""Install or remove the native adapter, refusing to touch files it did not write."""

import json
import shutil
from pathlib import Path

from .game_catalog import shipped_catalog
from .steam import sha256

FILES = ("dinput8.dll", "neur-automata-native.json", "neur-automata-catalog.json")
MANIFEST = "neur-automata-install.json"
PROTOCOL = 4


def default_dll() -> Path:
    """A fresh local build wins; release wheels carry the DLL as package data."""
    built = Path(__file__).resolve().parents[2] / "native" / "build" / "dinput8.dll"
    bundled = Path(__file__).with_name("data") / "dinput8.dll"
    return built if built.is_file() or not bundled.is_file() else bundled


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
    control: bool = True,
    aim: bool = True,
    laser: bool = True,
    intercept: bool = False,
    speaker_hook: bool = False,
    visibility_rays: bool = False,
    override_key: str = "F8",
    **diagnostics,
) -> dict:
    return {
        "override_key": KEYS[override_key.upper()],
        "protocol": PROTOCOL,
        "enable_pod_control": control,
        "enable_independent_aim": control and aim,
        "enable_programs": control and laser,
        "enable_intercept": control and aim and intercept,
        "enable_speaker_hook": speaker_hook,
        "enable_visibility_rays": control and visibility_rays,
        "record_observations": True,
        "dump_loaded_text": diagnostics.get("dump_loaded_text", False),
        "observe_input_hook": diagnostics.get("observe_input_hook", False),
        "observe_ui_text": diagnostics.get("observe_ui_text", False),
        "dump_entity_state": diagnostics.get("dump_entity_state", False),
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
    supported = "supported" if report["supported_build"] else "NOT the supported 7020666"
    lines = [f"Game:     {report['game_dir']} (Steam build {build}, {supported})"]
    problems = []
    if not report["supported_build"]:
        problems.append("This game build is not the one the adapter supports (7020666); "
                        "the adapter will disable itself.")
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
        features = [label for key, label in (
            ("enable_pod_control", "Pod control"),
            ("enable_independent_aim", "independent aim"),
            ("enable_programs", "Pod programs"),
            ("enable_intercept", "shot interception"),
            ("enable_speaker_hook", "game speaker names"),
            ("enable_visibility_rays", "line of sight"),
        ) if adapter.get(key)]
        code = adapter.get("override_key")
        key = next((name for name, value in KEYS.items() if value == code), f"0x{code or 0:x}")
        lines.append(f"Adapter:  installed ({', '.join(features) or 'observe only'}); "
                     f"{key} hands the Pod back to the human")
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
