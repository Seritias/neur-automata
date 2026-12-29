"""`neur-automata` without a command, and the script that installs it."""

import importlib.util
import io
import os
import subprocess
import traceback
from pathlib import Path

import pytest

from neur_automata import cli, install, steam
from neur_automata.shown import Shown, host_of, only_hosts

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


def test_the_steam_that_has_the_game_starts_it(tmp_path, monkeypatch):
    home = "snap/steam/common/.local/share/Steam"
    command = ["snap", "run", "steam"]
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


def test_a_folder_that_cannot_hold_a_recording_is_named(game, tmp_path, monkeypatch, capsys):
    (tmp_path / "file").write_text("")
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, "--record-dir", tmp_path / "file/session")
    assert stopped.value.code == 1
    assert "Cannot record into ~/file/session: " in capsys.readouterr().err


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


def test_no_message_names_the_home_folder(game, tmp_path, monkeypatch, capsys):
    for command in ("install", "doctor", "uninstall"):
        run(monkeypatch, command)
    with pytest.raises(SystemExit):
        run(monkeypatch, "install", "--game-dir", tmp_path)
    shown = "".join(capsys.readouterr())
    assert str(tmp_path) not in shown
    assert shown.count(" ~/.local/share/Steam/steamapps/common/NieRAutomata") == 3
    assert "NieRAutomata.exe is not in ~." in shown


def test_a_traceback_does_not_name_the_home_folder(tmp_path, monkeypatch):
    # The other name of a home folder behind a link, as on Fedora Atomic.
    (tmp_path / "home").symlink_to(tmp_path / "var")
    (tmp_path / "var/me").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "home/me"))
    try:
        exec(compile("1 / 0", tmp_path / "var/me/lib/bridge.py", "exec"))
    except ZeroDivisionError:
        traceback.print_exc(file=Shown(shown := io.StringIO()))
    assert 'File "~/lib/bridge.py"' in shown.getvalue()


@pytest.mark.parametrize(("url", "shown"), [
    ("ws://192.168.1.20:8000", "ws://192.168.1.20:8000"),
    ("wss://user:secret@neuro.example/secret?token=secret", "wss://neuro.example"),
    ("neuro.example:8000?token=secret", "neuro.example:8000"),
    ("ws://user:sec/ret@neuro.example", "…"),
])
def test_the_address_is_shown_without_what_can_be_secret(url, shown):
    assert host_of(url) == shown


def test_a_wrong_address_is_refused_with_the_reason(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run(monkeypatch, "--url", "ws://127.0.0.1:8000/#secret")
    said = capsys.readouterr().err
    assert "(the rest is not shown) is not a Neuro address: fragment" in said
    assert "secret" not in said
    redirect = "https://neuro.example/login?token=secret isn't a valid URI"
    assert only_hosts(redirect) == "https://neuro.example isn't a valid URI"
