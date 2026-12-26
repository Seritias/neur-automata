"""`neur-automata` without a command, and the script that installs it."""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from neur_automata import cli, install, steam

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CURRENT = f"MZ neur-automata snapshot protocol {install.PROTOCOL}\0".encode()


@pytest.fixture
def game(tmp_path, monkeypatch):
    """A game in Steam that does not run, and a DLL that this version ships."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("NEURO_SDK_WS_URL", raising=False)
    library = tmp_path / ".local/share/Steam/steamapps"
    folder = library / "common/NieRAutomata"
    folder.mkdir(parents=True)
    (folder / "NieRAutomata.exe").write_bytes(b"MZ")
    (library / "appmanifest_524220.acf").write_text('"installdir" "NieRAutomata"')
    shipped = tmp_path / "shipped.dll"
    shipped.write_bytes(CURRENT)
    monkeypatch.setattr(install, "default_dll", lambda: shipped)
    monkeypatch.setattr(steam, "find_game_processes", dict)
    return folder


@pytest.fixture
def bridged(monkeypatch):
    """The arguments of each bridge that would have run, with the game it was to start."""
    calls = []

    async def bridge(args):
        calls.append((args, args.start))

    monkeypatch.setattr(cli, "bridge", bridge)
    return calls


def run(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["neur-automata", *map(str, args)])
    cli.main()


def test_without_a_command_the_adapter_is_installed_and_the_game_started(
    game, monkeypatch, bridged
):
    run(monkeypatch)
    [(args, started)] = bridged
    assert args.url == "ws://127.0.0.1:8000" and started == game
    assert install.installed(game)


def test_the_options_of_the_bridge_work_without_a_command(game, monkeypatch, bridged):
    monkeypatch.setenv("NEURO_SDK_WS_URL", "ws://192.168.1.20:8000")
    run(monkeypatch, "--human", "Vedal", "--no-provoke")
    run(monkeypatch, "bridge", "--human", "Vedal", "--no-provoke")
    (played, started), (served, not_started) = bridged
    assert (started, not_started) == (game, None)
    assert played.url == "ws://192.168.1.20:8000" and played.provoke is False
    ignored = {"command", "game_dir", "start"}
    assert {k: v for k, v in vars(played).items() if k not in ignored} == {
        k: v for k, v in vars(served).items() if k not in ignored
    }


def test_another_versions_adapter_is_replaced_and_keeps_its_settings(
    game, tmp_path, monkeypatch, bridged
):
    old = tmp_path / "old.dll"
    old.write_bytes(b"MZ neur-automata snapshot protocol 5\0")
    install.install(game, install.config(probe=True), dll=old)
    run(monkeypatch)
    assert (game / "dinput8.dll").read_bytes() == CURRENT
    assert install.installed(game) == install.config(probe=True)


def test_a_running_game_is_neither_started_nor_changed(game, monkeypatch, bridged, capsys):
    monkeypatch.setattr(steam, "find_game_processes", lambda: {1: 1})
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch)
    assert stopped.value.code == 1 and not bridged
    assert "Quit the game, then run `neur-automata` again" in capsys.readouterr().err
    assert not (game / "dinput8.dll").exists()
    install.install(game, install.config())
    run(monkeypatch)
    assert bridged[0][1] is None


def test_the_game_is_not_started_when_the_bridge_cannot_run(game, monkeypatch, capsys):
    import socket

    started = []
    monkeypatch.setattr(steam, "start_game", started.append)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        with pytest.raises(SystemExit):
            run(monkeypatch, "--port", other.getsockname()[1])
    assert "is in use" in capsys.readouterr().err and not started


@pytest.mark.parametrize(
    ("home", "command"),
    [
        (".local/share/Steam", ["steam"]),
        (".var/app/com.valvesoftware.Steam/.local/share/Steam",
         ["flatpak", "run", "com.valvesoftware.Steam"]),
        ("snap/steam/common/.local/share/Steam", ["snap", "run", "steam"]),
    ],
)
def test_the_steam_that_has_the_game_starts_it(tmp_path, monkeypatch, home, command):
    monkeypatch.setenv("HOME", str(tmp_path))
    root, drive = tmp_path / home / "steamapps", tmp_path / "drive"
    root.mkdir(parents=True)
    (root / "libraryfolders.vdf").write_text(f'"path"  "{drive}"')
    game = drive / "steamapps/common/NieRAutomata"
    game.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(steam.shutil, "which", lambda name: name)
    monkeypatch.setattr(steam.subprocess, "Popen", lambda args, **kw: calls.append((args, kw)))
    steam.start_game(game)
    [(args, options)] = calls
    assert args == [*command, "-applaunch", "524220"]
    assert options["start_new_session"]  # else Ctrl+C would reach Steam and the game


@pytest.fixture
def script(tmp_path):
    spec = importlib.util.spec_from_file_location("ris", SCRIPTS / "release_install_script.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path / "install.sh"
    path.write_text(module.install_script("a/b", "v1.2.3", "neur_automata-1.2.3-py3-none-any.whl"))
    return path


def stub(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def sh(script, tmp_path, path=None):
    env = {"HOME": str(tmp_path / "home"), "PATH": path or f"{tmp_path / 'bin'}:/usr/bin:/bin"}
    return subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="for Linux users")
def test_the_script_installs_its_own_releases_wheel_and_sets_up_the_game(script, tmp_path):
    log = tmp_path / "log"
    tools = tmp_path / "tools"
    stub(tmp_path / "bin/uv", f'echo "uv $*" >>"{log}"; [ "$2" != dir ] || echo "{tools}"')
    stub(tools / "neur-automata", f'echo "neur-automata $*" >>"{log}"')
    result = sh(script, tmp_path)
    assert result.returncode == 0, result.stderr
    url = "https://github.com/a/b/releases/download/v1.2.3/neur_automata-1.2.3-py3-none-any.whl"
    lines = log.read_text().splitlines()
    installed = lines.index(f"uv tool install --force {url}")
    assert lines[installed + 1 :] == ["neur-automata install"]
    stub(tools / "neur-automata", "exit 1")
    result = sh(script, tmp_path)
    assert result.returncode == 1 and "To play" not in result.stdout


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="for Linux users")
@pytest.mark.parametrize(
    ("folders", "found"),
    [
        (["home/.local/bin"], True),
        ([], False),  # uv was missing, so its folder is new to this terminal
        (["venv/bin", "home/.local/bin"], False),  # an active environment with an old version
    ],
)
def test_the_script_names_a_command_that_this_terminal_finds(script, tmp_path, folders, found):
    share = tmp_path / "home/.local/share"
    share.mkdir(parents=True)
    tools = share / "../bin"  # as uv names it when XDG_DATA_HOME is set
    stub(tools / "uv", f'[ "$2" != dir ] || echo "{tools}"')
    stub(tools / "neur-automata", "")
    stub(tmp_path / "venv/bin/neur-automata", "exit 2")
    stub(tmp_path / "bin/id", "echo 1000")
    path = ":".join(str(tmp_path / folder) for folder in [*folders, "bin"])
    result = sh(script, tmp_path, path)
    assert result.returncode == 0, result.stderr
    here = f" in a new terminal, or here: {tools}/neur-automata"
    assert result.stdout == f"To play, run neur-automata{'' if found else here}\n"
