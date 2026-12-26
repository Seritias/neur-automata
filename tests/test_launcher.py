import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/play_randy.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("play_randy", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def process(proc_root, pid, argv, executable, start_time=100):
    directory = proc_root / str(pid)
    directory.mkdir()
    (directory / "cmdline").write_bytes(b"\0".join(arg.encode() for arg in argv) + b"\0")
    (directory / "exe").symlink_to(executable)
    (directory / "stat").write_text(
        f"{pid} (game) S " + "0 " * 18 + f"{start_time} " + "0 " * 5
    )


def test_only_actual_wine_game_argv0_counts(tmp_path):
    process(tmp_path, 1, ["python3", "proton", "run", "NieRAutomata.exe"], "/usr/bin/python3")
    process(
        tmp_path, 2, ["c:\\windows\\system32\\steam.exe", "NieRAutomata.exe"],
        "/proton/bin/wine64-preloader",
    )
    process(tmp_path, 3, ["steam", "-applaunch", "524220"], "/usr/bin/steam")
    process(
        tmp_path, 4, ["Z:\\games\\NieRAutomata.exe"], "/proton/bin/wine64-preloader", 456
    )
    process(tmp_path, 5, ["NieRAutomata.exe"], "/usr/bin/python3")

    assert launcher.find_game_processes(tmp_path) == {4: 456}


def test_steam_launch_env_removes_inherited_game_identity():
    env = {
        "PATH": "/usr/bin",
        "SteamAppId": "524220",
        "SteamGameId": "524220",
        "WINEPREFIX": "/wine",
        "WINEDLLOVERRIDES": "dinput8=n,b",
        "STEAM_COMPAT_DATA_PATH": "/bad-prefix",
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": "/bad-steam",
    }
    assert launcher.steam_launch_env(env) == {"PATH": "/usr/bin"}
