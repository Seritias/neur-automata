"""Find Steam's NieR:Automata installation on Linux or Windows."""

import hashlib
import os
import re
import sys
from pathlib import Path

APP_ID = "524220"
# The Steam release this adapter's offsets were researched on.
SUPPORTED_EXE_SHA256 = "042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8"


def _windows_steam() -> list[Path]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive, key, value in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as handle:
                found.append(Path(winreg.QueryValueEx(handle, value)[0]))
        except OSError:
            continue
    return found


def steam_roots() -> list[Path]:
    return [
        *_windows_steam(),
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam",
        Path.home() / ".local/share/Steam",
        Path.home() / ".steam/steam",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]


def installations() -> list[Path]:
    libraries = set(steam_roots())
    for root in list(libraries):
        config = root / "steamapps/libraryfolders.vdf"
        if config.exists():
            text = config.read_text(encoding="utf-8", errors="replace")
            paths = re.findall(r'"path"\s+"([^"\n]+)"', text)
            libraries.update(Path(path.replace("\\\\", "\\")) for path in paths)
    result = set()
    for library in libraries:
        manifest = library / f"steamapps/appmanifest_{APP_ID}.acf"
        if not manifest.exists():
            continue
        match = re.search(r'"installdir"\s+"([^"\n]+)"', manifest.read_text(errors="replace"))
        if match:
            game = library / "steamapps/common" / match[1]
            if (game / "NieRAutomata.exe").exists():
                result.add(game.resolve())
    return sorted(result)


def find_game(game_dir: Path | None = None) -> Path:
    if game_dir is not None:
        game = Path(game_dir).expanduser().resolve()
        if not (game / "NieRAutomata.exe").is_file():
            raise FileNotFoundError(f"NieRAutomata.exe is not in {game}")
        return game
    games = installations()
    if len(games) != 1:
        found = ", ".join(map(str, games)) or "none"
        raise FileNotFoundError(
            f"Could not pick a NieR:Automata installation (found: {found}); pass --game-dir"
        )
    return games[0]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(game: Path) -> dict:
    exe = game / "NieRAutomata.exe"
    digest = sha256(exe)
    manifest = game.parent.parent / f"appmanifest_{APP_ID}.acf"
    build = None
    if manifest.exists():
        match = re.search(r'"buildid"\s+"(\d+)"', manifest.read_text(errors="replace"))
        build = match[1] if match else None
    return {
        "game_dir": str(game),
        "steam_build": build,
        "exe_sha256": digest,
        "supported_build": digest == SUPPORTED_EXE_SHA256,
        "proxy_dlls": sorted(
            p.name
            for p in game.iterdir()
            if p.name.lower() in {"dinput8.dll", "dxgi.dll", "d3d11.dll", "xinput1_3.dll"}
        ),
    }
