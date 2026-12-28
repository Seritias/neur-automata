"""Find Steam's NieR:Automata installation on Linux or Windows."""

import hashlib
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
from pathlib import Path

APP_ID = "524220"
# PE timestamp and image size of the executable in each Steam build that native/addresses.hpp
# covers. The adapter goes by the same two, and checks the code it hooks: a mod may have
# changed other bytes of the file.
SUPPORTED_BUILDS = {(0x6AC89519, 0x18BE000): "26534214"}
# DLL names a mod puts beside the game to get loaded in place of the system's.
PROXY_DLLS = {"dinput8.dll", "dxgi.dll", "d3d11.dll", "xinput1_3.dll", "xinput1_4.dll"}
# From this major version on, Proton prefers a dinput8.dll beside the game to its own.
PROTON_LOADS_DINPUT8 = 10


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
        Path.home() / "snap/steam/common/.local/share/Steam",
    ]


def _libraries(root: Path) -> set[Path]:
    """A Steam installation's own library and those it lists on other drives."""
    config = root / "steamapps/libraryfolders.vdf"
    if not config.exists():
        return {root}
    text = config.read_text(encoding="utf-8", errors="replace")
    paths = re.findall(r'"path"\s+"([^"\n]+)"', text)
    return {root, *(Path(path.replace("\\\\", "\\")) for path in paths)}


def installations() -> list[Path]:
    libraries = {library for root in steam_roots() for library in _libraries(root)}
    result = set()
    for library in libraries:
        manifest = library / f"steamapps/appmanifest_{APP_ID}.acf"
        if not manifest.exists():
            continue
        text = manifest.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'"installdir"\s+"([^"\n]+)"', text)
        if match:
            game = library / "steamapps/common" / match[1]
            if (game / "NieRAutomata.exe").exists():
                result.add(game.resolve())
    return sorted(result)


def find_game(game_dir: Path | None = None) -> Path:
    if game_dir is not None:
        game = Path(game_dir).expanduser().resolve()
        if not (game / "NieRAutomata.exe").is_file():
            raise FileNotFoundError(
                f"NieRAutomata.exe is not in {game}. To see the right folder, right-click the game "
                "in Steam, choose Manage, then Browse local files."
            )
        return game
    games = installations()
    if not games:
        raise FileNotFoundError(
            "NieR:Automata was not found in a Steam library. Install it in Steam first. If it is "
            "installed, right-click it in Steam, choose Manage, then Browse local files, and add "
            "the folder that opens to every neur-automata command, for example:\n"
            '  neur-automata install --game-dir "FOLDER"'
        )
    if len(games) > 1:
        folders = "".join(f"\n  {game}" for game in games)
        raise FileNotFoundError(
            f"NieR:Automata is installed in several folders:{folders}\n"
            "Add the one you play from to every neur-automata command, for example:\n"
            f'  neur-automata install --game-dir "{games[0]}"'
        )
    return games[0]


def _user_configs(root: Path) -> list[Path]:
    """The settings of the Steam account used last, or of every account if that is not known."""
    configs = {path.parts[-3]: path for path in root.glob("userdata/*/config/localconfig.vdf")}
    users = root / "config/loginusers.vdf"
    if users.is_file():
        text = users.read_text(encoding="utf-8", errors="replace")
        for steam_id, block in re.findall(r'"(\d{17})"\s*\{([^}]*)\}', text):
            # A userdata folder is named with the lower 32 bits of the account's ID.
            account = str(int(steam_id) & 0xFFFFFFFF)
            if re.search(r'"MostRecent"\s+"1"', block, re.IGNORECASE) and account in configs:
                return [configs[account]]
    return sorted(configs.values())


def _owners(game: Path) -> list[Path]:
    """The Steam installations that have the game's library."""
    library = game.parent.parent.parent
    return [
        root for root in steam_roots()
        if library in {path.resolve() for path in _libraries(root)}
    ]


def launch_options(game: Path) -> str | None:
    """NieR's launch options in the Steam installation that has this library, if found."""
    for root in [game.parent.parent.parent, *(_owners(game) or steam_roots())]:
        for config in _user_configs(root):
            text = config.read_text(encoding="utf-8", errors="replace")
            for start in re.finditer(r'"' + APP_ID + r'"\s*\{', text):
                # Walk the app's block; LaunchOptions sits at its first level.
                depth, i = 1, start.end()
                while depth and i < len(text):
                    if text[i] == "{":
                        depth += 1
                    elif text[i] == "}":
                        depth -= 1
                    i += 1
                block = text[start.end() : i]
                match = re.search(r'"LaunchOptions"\s+"((?:[^"\\]|\\.)*)"', block)
                if match:
                    return match.group(1).replace('\\"', '"')
    return None


def loads_dinput8(options: str) -> bool:
    """Whether these launch options make Proton load the game folder's dinput8.dll."""
    before, command, _ = options.partition("%command%")
    try:
        words = [word.partition("=") for word in shlex.split(before)]
    except ValueError:  # a quote without its partner
        return False
    found = [value for name, _, value in words if name == "WINEDLLOVERRIDES"]
    if not command or not found:
        return False
    for entry in found[-1].split(";"):  # a later assignment replaces an earlier one
        names, _, order = entry.partition("=")
        dlls = {name.strip().lower().removesuffix(".dll") for name in names.split(",")}
        if "dinput8" in dlls and order.strip().lower().startswith("n"):
            return True
    return False


def proton_version(game: Path) -> int | None:
    """The major version of the Proton that ran the game last, None before its first start."""
    version = game.parent.parent / f"compatdata/{APP_ID}/version"
    try:
        match = re.search(r"\d+", version.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return None
    return int(match[0]) if match else None


def find_game_processes(proc_root: Path = Path("/proc")) -> dict[int, int]:
    games = {}
    for path in proc_root.glob("[0-9]*"):
        try:
            command = (path / "cmdline").read_bytes().split(b"\0", 1)[0]
            name = os.fsdecode(command).replace("\\", "/").rsplit("/", 1)[-1].lower()
            if name != "nierautomata.exe":
                continue
            executable = os.readlink(path / "exe")
            if not Path(executable).name.startswith(("wine-preloader", "wine64-preloader")):
                continue
            stat = (path / "stat").read_text()
            games[int(path.name)] = int(stat.rsplit(") ", 1)[1].split()[19])
        except (OSError, ValueError, IndexError):
            continue
    return games


def steam_launch_env(env: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in env.items()
        if key not in {"SteamAppId", "SteamGameId", "WINEPREFIX", "WINEDLLOVERRIDES"}
        and not key.startswith("STEAM_COMPAT_")
    }


def steam_command(game: Path) -> list[str]:
    """How to call the Steam that has the game."""
    root = next(iter(_owners(game)), game)
    if "com.valvesoftware.Steam" in root.parts:
        return ["flatpak", "run", "com.valvesoftware.Steam"]
    if "snap" in root.parts:
        return ["snap", "run", "steam"]
    return ["steam"]


def start_game(game: Path) -> None:
    """Ask Steam to start the game, which then outlives this process and its Ctrl+C."""
    command = steam_command(game)
    if not shutil.which(command[0]):
        raise FileNotFoundError(
            f"The command `{command[0]}` was not found, so the game cannot be started from here. "
            "Start it in Steam, then run `neur-automata` again."
        )
    subprocess.Popen(
        [*command, "-applaunch", APP_ID],
        env=steam_launch_env(dict(os.environ)),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def supported_build(exe: Path) -> str | None:
    """The Steam build of an executable the adapter works with, None for any other."""
    with exe.open("rb") as file:
        header = file.read(4096)
    try:
        pe, = struct.unpack_from("<I", header, 0x3C)
        timestamp, = struct.unpack_from("<I", header, pe + 8)
        image_size, = struct.unpack_from("<I", header, pe + 80)
    except struct.error:
        return None
    return SUPPORTED_BUILDS.get((timestamp, image_size))


def inspect(game: Path) -> dict:
    exe = game / "NieRAutomata.exe"
    supported = supported_build(exe)
    manifest = game.parent.parent / f"appmanifest_{APP_ID}.acf"
    build = None
    if manifest.exists():
        text = manifest.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'"buildid"\s+"(\d+)"', text)
        build = match[1] if match else None
    return {
        "game_dir": str(game),
        # The executable decides; Steam's manifest names builds the adapter does not know.
        "steam_build": supported or build,
        "exe_sha256": sha256(exe),
        "supported_build": supported is not None,
        "launch_options": launch_options(game) if sys.platform != "win32" else None,
        "proton": proton_version(game) if sys.platform != "win32" else None,
        "proxy_dlls": sorted(
            p.name
            for p in game.iterdir()
            if p.name.lower() in PROXY_DLLS
        ),
    }
