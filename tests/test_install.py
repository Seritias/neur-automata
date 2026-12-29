import json
import shlex

import pytest

from neur_automata import install
from neur_automata import steam as steam_module
from neur_automata.steam import find_game

CURRENT = b"MZ neur-automata snapshot protocol 11\0"
PREVIOUS = b"MZ neur-automata snapshot protocol 5\0"
OLD = b"MZ an adapter from before protocol 5"


@pytest.fixture(autouse=True)
def no_game_runs(monkeypatch):
    """Whatever this computer runs while the tests do."""
    monkeypatch.setattr(steam_module, "find_game_processes", dict)


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "NieRAutomata"
    folder.mkdir()
    (folder / "NieRAutomata.exe").write_bytes(b"MZ")
    return folder


@pytest.fixture
def dll(tmp_path):
    path = tmp_path / "dinput8.dll"
    path.write_bytes(CURRENT)
    return path


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """The DLL this version ships, in place of a local build."""
    path = tmp_path / "shipped.dll"
    path.write_bytes(CURRENT + b"shipped")
    monkeypatch.setattr(install, "default_dll", lambda: path)
    return path


def test_install_defaults_enable_verified_features_and_round_trip(game, dll):
    assert find_game(game) == game.resolve()
    install.install(game, install.config(), dll=dll)
    assert install.installed(game) == {
        "protocol": 11,
        "record_observations": True,
        "dump_loaded_text": False,
        "observe_ui_text": False,
        "dump_entity_state": False,
        "probe": False,
    }
    assert install.config(probe=True)["probe"] is True
    catalog = json.loads((game / "neur-automata-catalog.json").read_text())
    assert catalog["em_ids"]["em0002"]["name"] == "Small Stubby"
    removed = {path.name for path in install.uninstall(game)}
    assert removed == {*install.FILES, install.MANIFEST}
    assert list(game.iterdir()) == [game / "NieRAutomata.exe"]


def test_a_drive_that_is_full_keeps_the_old_installation(game, dll, monkeypatch, capsys):
    resource = pytest.importorskip("resource")
    install.install(game, install.config(), dll=dll)
    before = {path.name: path.read_bytes() for path in game.iterdir()}
    dll.write_bytes(CURRENT + bytes(5000))
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1000, limits[1]))  # in place of a full drive
    try:
        with pytest.raises(SystemExit):
            run(monkeypatch, "install", "--game-dir", game, "--dll", dll)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert f"Cannot access {game}: " in capsys.readouterr().err
    assert {path.name: path.read_bytes() for path in game.iterdir()} == before


def test_refuses_to_replace_another_mods_dll(game, dll):
    (game / "dinput8.dll").write_bytes(b"someone else's mod")
    with pytest.raises(PermissionError, match="remove that mod"):
        install.install(game, install.config(), dll=dll)
    assert install.uninstall(game) == []
    assert (game / "dinput8.dll").read_bytes() == b"someone else's mod"


def test_another_mods_dll_counts_in_any_case(game, dll):
    # Linux keeps DINPUT8.dll and dinput8.dll apart; Wine loads only one of them.
    (game / "DINPUT8.dll").write_bytes(b"someone else's mod")
    assert install.foreign_files(game) == ["DINPUT8.dll"]
    with pytest.raises(PermissionError, match="DINPUT8.dll"):
        install.install(game, install.config(), dll=dll)
    assert not (game / "dinput8.dll").exists()


def test_uninstall_goes_by_the_names_in_the_folder(game, dll, monkeypatch):
    install.install(game, install.config(), dll=dll)
    (game / "dinput8.dll").unlink()
    (game / "DINPUT8.dll").write_bytes(b"someone else's mod")
    # A folder that ignores case, as on Windows: every spelling opens the same file.
    unlink, tried = type(game).unlink, []
    monkeypatch.setattr(type(game), "exists", lambda path: True)
    monkeypatch.setattr(type(game), "unlink", lambda path: (tried.append(path.name), unlink(path)))
    install.uninstall(game)
    assert sorted(tried) == [
        "neur-automata-catalog.json", "neur-automata-install.json", "neur-automata-native.json"]


@pytest.mark.parametrize("content", ["{", "[]"])
def test_a_damaged_manifest_is_no_crash(game, dll, content):
    install.install(game, install.config(), dll=dll)
    (game / install.MANIFEST).write_text(content)
    assert install.installed(game) is None
    with pytest.raises(PermissionError, match="neur-automata-native.json"):
        install.install(game, install.config(), dll=dll)
    for name in install.foreign_files(game):  # what the message says to do
        (game / name).unlink()
    install.install(game, install.config(), dll=dll)
    assert install.installed(game)


def test_an_edited_settings_file_is_named_without_blaming_a_mod(game, dll, monkeypatch, capsys):
    install.install(game, install.config(), dll=dll)
    (game / "neur-automata-native.json").write_text("{}")
    with pytest.raises(PermissionError) as error:
        install.install(game, install.config(), dll=dll)
    assert "Delete neur-automata-native.json" in str(error.value)
    assert "another mod" not in str(error.value)
    run(monkeypatch, "uninstall", "--game-dir", game)
    assert "Left neur-automata-native.json there" in capsys.readouterr().out
    assert {path.name for path in game.iterdir()} == {
        "NieRAutomata.exe", "neur-automata-native.json"
    }


STEAM_HOMES = [
    ".local/share/Steam",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    "snap/steam/common/.local/share/Steam",
]
OVERRIDE = r'WINEDLLOVERRIDES=\"dinput8=n,b\" %command%'


def steam(root, library, options=""):
    """A Steam installation at root with the game in library."""
    game = library / "steamapps/common/NieRAutomata"
    config = root / "userdata/1/config"
    for folder in (game, config, root / "steamapps"):
        folder.mkdir(parents=True, exist_ok=True)
    (game / "NieRAutomata.exe").write_bytes(b"MZ")
    (library / "steamapps/appmanifest_524220.acf").write_text('"installdir" "NieRAutomata"')
    (root / "steamapps/libraryfolders.vdf").write_text(f'"path"  "{library}"')
    (config / "localconfig.vdf").write_text(
        '"524220"\n{\n"LaunchOptions" "' + options + '"\n}\n'
    )
    return game.resolve()


@pytest.mark.parametrize(("recent", "options"), [("1", None), ("2", "of account 2")])
def test_the_launch_options_are_those_of_the_account_used_last(
    tmp_path, monkeypatch, recent, options
):
    from neur_automata.steam import launch_options

    monkeypatch.setenv("HOME", str(tmp_path))
    apps = {"1": '"LastPlayed" "1"', "2": '"LaunchOptions" "of account 2"'}
    for account, content in apps.items():
        config = tmp_path / "userdata" / account / "config" / "localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text('"apps"\n{\n"524220"\n{\n' + content + "\n}\n}\n")
    (tmp_path / "config").mkdir()
    users = "".join(
        f'"{76561197960265728 + int(account)}"\n{{\n"MostRecent" "{int(account == recent)}"\n}}\n'
        for account in apps
    )
    (tmp_path / "config/loginusers.vdf").write_text('"users"\n{\n' + users + "}\n")
    assert launch_options(tmp_path / "steamapps" / "common" / "NieRAutomata") == options


@pytest.mark.parametrize(("options", "loads"), [
    ('WINEDLLOVERRIDES="dinput8=n,b" %command%', True),
    ('%command% WINEDLLOVERRIDES="dinput8=n,b"', False),
    ('WINEDLLOVERRIDES="dinput8=n,b %command%', False),
])
def test_which_launch_options_load_the_adapter(options, loads):
    from neur_automata.steam import loads_dinput8

    assert loads_dinput8(options) is loads


@pytest.mark.parametrize(("options", "loads"), [("", False), (OVERRIDE, True)])
def test_proton_9_loads_the_adapter_only_with_the_launch_options(
    tmp_path, monkeypatch, capsys, options, loads
):
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / STEAM_HOMES[0]
    steam(root, root, options)
    prefix = root / "steamapps/compatdata/524220"
    prefix.mkdir(parents=True)
    (prefix / "version").write_text("9.0-203\n")
    run(monkeypatch, "doctor")
    assert ("does not load the adapter" not in capsys.readouterr().out) is loads


@pytest.mark.parametrize(("timestamp", "build", "supported"), [
    (0x6AC89519, "26534214", True),
    # Of another executable. The build is the one Steam reports.
    (0x6AC89518, "99", False),
])
def test_the_executable_decides_the_build(tmp_path, monkeypatch, timestamp, build, supported):
    from neur_automata import steam

    game = tmp_path / "steamapps/common/NieRAutomata"
    game.mkdir(parents=True)
    (tmp_path / "steamapps/appmanifest_524220.acf").write_text('"buildid"  "99"')
    header = bytearray(0x200)
    for offset, value in ((0x3C, 0x100), (0x108, timestamp), (0x150, 0x18BE000)):
        header[offset:offset + 4] = value.to_bytes(4, "little")
    (game / "NieRAutomata.exe").write_bytes(header + b"changed by a mod")
    monkeypatch.setattr(steam, "steam_roots", list)
    report = steam.inspect(game)
    assert (report["steam_build"], report["supported_build"]) == (build, supported)


def test_install_says_when_the_build_is_not_supported(game, dll, monkeypatch, capsys):
    from neur_automata import cli

    monkeypatch.setattr(
        "sys.argv", ["neur-automata", "install", "--game-dir", str(game), "--dll", str(dll)]
    )
    cli.main()
    assert "On this one the adapter does nothing" in capsys.readouterr().out


def test_doctor_summary_names_each_problem_and_its_fix():
    from neur_automata.install import doctor_text

    good = {"game_dir": "/g", "steam_build": "26534214", "supported_build": True,
            "launch_options": None, "proton": 11,
            "proxy_dlls": ["dinput8.dll"],
            "adapter": {"probe": False}}
    text = doctor_text(good, windows=False)
    assert "Adapter:  installed\n" in text
    assert text.endswith("Problems: none")
    probing = good | {"adapter": {"probe": True}}
    assert "installed with the probe\n" in doctor_text(probing, windows=True)
    bad = good | {"steam_build": "1", "supported_build": False, "proton": 9,
                  "adapter": None, "proxy_dlls": ["dinput8.dll", "dxgi.dll"]}
    text = doctor_text(bad, windows=False)
    assert "(Steam build 1, NOT supported)" in text
    assert "supports Steam build 26534214 only" in text and "Run `neur-automata install`." in text
    assert "pick Proton 10 or newer" in text and "dxgi.dll" in text
    assert "Proton:" not in doctor_text(good, windows=True)
    blocked = good | {"adapter": None, "foreign_files": ["dinput8.dll"],
                      "proxy_dlls": ["dinput8.dll"]}
    text = doctor_text(blocked, windows=True)
    assert "blocked by files neur-automata did not install: dinput8.dll" in text
    assert "remove that mod" in text
    assert "Other proxy DLLs from other mods: dinput8.dll" in text


def run(monkeypatch, *args):
    from neur_automata import cli

    monkeypatch.setattr("sys.argv", ["neur-automata", *map(str, args)])
    cli.main()


def test_the_command_named_for_a_game_in_two_folders_works(tmp_path, monkeypatch, shipped, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    for home in STEAM_HOMES[:2]:
        steam(tmp_path / home, tmp_path / home / "Second Drive")
    with pytest.raises(SystemExit):
        run(monkeypatch, "install")
    command = capsys.readouterr().err.splitlines()[-1]
    run(monkeypatch, *shlex.split(command)[1:])
    assert "Installed the NeuR:Automata adapter" in capsys.readouterr().out


def test_doctor_names_an_adapter_that_is_not_this_versions(
    game, dll, shipped, monkeypatch, capsys
):
    def problems():
        run(monkeypatch, "doctor", "--game-dir", game)
        return capsys.readouterr().out.split("Problems:")[1]

    dll.write_bytes(OLD)
    install.install(game, install.config(), dll=dll)
    text = problems()
    assert "speaks snapshot protocol 4 or older" in text and "speaks 11" in text
    assert "Quit the game and run `neur-automata install`." in text
    dll.write_bytes(PREVIOUS)
    install.install(game, install.config(), dll=dll)
    assert "speaks snapshot protocol 5 and this version" in problems()
    # The same protocol, but another build.
    dll.write_bytes(CURRENT)
    install.install(game, install.config(), dll=dll)
    assert "is not the one this version of neur-automata ships" in problems()
    install.install(game, install.config())
    assert "adapter DLL" not in problems()
    # Without a shipped DLL (a checkout that was never built) there is nothing to compare.
    install.install(game, install.config(), dll=dll)
    shipped.unlink()
    assert install.stale_adapter(game) is None
    # A second dinput8.dll beside a good one.
    (game / "DINPUT8.dll").write_bytes(b"someone else's mod")
    assert "the game loads only one dinput8.dll" in problems()


def test_install_says_what_it_replaced_and_what_it_installed(
    game, dll, shipped, monkeypatch, capsys
):
    def output(*args):
        run(monkeypatch, "install", "--game-dir", game, *args)
        return capsys.readouterr().out

    assert "replaces" not in output()
    assert "replaces" not in output()  # the same DLL again
    dll.write_bytes(OLD)
    text = output("--dll", dll)
    assert "replaces a different version" in text and "protocol 4 or older" in text
    assert "scripts/build_native.py" in text
    text = output()
    assert "replaces a different version" in text and "protocol" not in text
    dll.write_bytes(CURRENT)
    assert "not the DLL that this version of neur-automata ships" in output("--dll", dll)


def test_the_bridge_warns_at_start_when_the_game_cannot_connect(
    game, dll, shipped, monkeypatch, caplog
):
    from neur_automata import cli, steam

    monkeypatch.setattr(steam, "installations", list)  # a game folder it cannot find
    cli.warn_of_installation()
    assert not caplog.messages
    monkeypatch.setattr(steam, "installations", lambda: [game])
    cli.warn_of_installation()
    assert "adapter is not installed" in caplog.messages[0]
    caplog.clear()
    install.install(game, install.config())
    cli.warn_of_installation()
    assert len(caplog.messages) == 1
    assert "does not support the installed build" in caplog.messages[0]
    caplog.clear()
    dll.write_bytes(OLD)  # only the command was updated
    install.install(game, install.config(), dll=dll)
    cli.warn_of_installation()
    assert "Quit the game and run `neur-automata install`" in caplog.messages[1]


@pytest.mark.parametrize("command", ["install", "uninstall"])
def test_the_adapter_of_a_running_game_stays(game, dll, shipped, monkeypatch, capsys, command):
    install.install(game, install.config(), dll=dll)
    monkeypatch.setattr(steam_module, "find_game_processes", lambda: {1: 1})
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, command, "--game-dir", game)
    assert stopped.value.code == 1
    assert "The game is running. Quit it" in capsys.readouterr().err
    assert (game / "dinput8.dll").read_bytes() == dll.read_bytes()
