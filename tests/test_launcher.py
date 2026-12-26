import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from neur_automata.install import config as native_config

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


def test_game_scan_tolerates_disappearing_process(tmp_path):
    (tmp_path / "42").mkdir()
    assert launcher.find_game_processes(tmp_path) == {}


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


@pytest.mark.parametrize(
    ("seen", "alive", "native", "expired", "request_code", "expected"),
    [
        (False, False, False, False, 0, None),
        (False, False, False, False, 7, "Steam launch request exited with code 7"),
        (False, False, False, True, 0, "timed out before NieRAutomata.exe appeared"),
        (True, False, False, False, 0, "Game exited before a native snapshot"),
        (True, True, False, True, 0, "no native snapshot arrived"),
        (True, True, True, True, 0, None),
        (True, False, True, False, 0, None),
    ],
)
def test_startup_decisions(seen, alive, native, expired, request_code, expected):
    result = launcher.startup_failure(seen, alive, native, expired, request_code)
    if expected is None:
        assert result is None
    else:
        assert expected in result


def test_direct_proton_option_is_rejected_before_launch():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--proton", "/tmp/proton"], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "choose a Proton version in Steam" in result.stderr


def test_native_installation_problems_point_at_neur_automata_install(tmp_path):
    (tmp_path / "NieRAutomata.exe").write_bytes(b"game")
    with pytest.raises(RuntimeError, match="missing; run neur-automata install$"):
        launcher.require_native(tmp_path)
    dll = tmp_path / "dinput8.dll"
    dll.write_bytes(b"adapter without a protocol")
    catalog = tmp_path / "neur-automata-catalog.json"
    catalog.write_text('{"schema":1,"em_ids":{}}')
    config = tmp_path / "neur-automata-native.json"

    def install(settings):
        config.write_text(json.dumps(settings))
        files = (dll, config, catalog)
        manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        (tmp_path / "neur-automata-install.json").write_text(json.dumps(manifest))

    install({"enable_pod_control": True})
    with pytest.raises(
        RuntimeError, match="old telemetry format; rebuild .* neur-automata install$"
    ):
        launcher.require_native(tmp_path)
    install(native_config())
    with pytest.raises(RuntimeError, match="old telemetry format"):
        launcher.require_native(tmp_path)  # the DLL itself is older than its settings
    dll.write_bytes(b"neur-automata snapshot protocol 10")
    install(native_config())
    assert launcher.require_native(tmp_path)["protocol"] == 10


def test_a_pending_steam_prompt_is_named_in_the_launch_failure():
    log = (
        '[2026-10-11 16:15:09] GameAction [AppID 524220, ActionID 48] : LaunchApp changed task '
        'to SynchronizingControllerConfig with ""\n'
        '[2026-10-11 16:15:10] GameAction [AppID 524220, ActionID 48] : LaunchApp waiting for '
        'user response to KickingOtherSession "CONTROL Resonant"\n'
    )
    assert launcher.steam_prompt(log) == "KickingOtherSession (CONTROL Resonant)"
    answered = log + "[2026-10-11 16:16:00] AppID 524220 state changed : Fully Installed,\n"
    assert launcher.steam_prompt(answered) is None
    assert launcher.steam_prompt("") is None
