import json

import pytest

from neur_automata import install
from neur_automata.steam import find_game

CURRENT = b"MZ neur-automata snapshot protocol 8\0"
PREVIOUS = b"MZ neur-automata snapshot protocol 5\0"
OLD = b"MZ an adapter from before protocol 5"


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
        "protocol": 8,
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


def test_refuses_to_replace_another_mods_dll(game, dll):
    (game / "dinput8.dll").write_bytes(b"someone else's mod")
    with pytest.raises(PermissionError, match="not installed by neur-automata"):
        install.install(game, install.config(), dll=dll)
    with pytest.raises(PermissionError):
        install.uninstall(game)
    assert (game / "dinput8.dll").read_bytes() == b"someone else's mod"


def test_modified_installation_is_reported_as_missing(game, dll):
    install.install(game, install.config(), dll=dll)
    (game / "neur-automata-native.json").write_text("{}")
    assert install.installed(game) is None


def test_missing_game_and_dll_are_clear_errors(tmp_path, game):
    with pytest.raises(FileNotFoundError, match="NieRAutomata.exe"):
        find_game(tmp_path)
    with pytest.raises(FileNotFoundError, match="build it first"):
        install.install(game, install.config(), dll=tmp_path / "missing.dll")


def test_launch_options_are_read_from_the_app_block(tmp_path):
    from neur_automata.steam import launch_options

    config = tmp_path / "userdata" / "1" / "config"
    config.mkdir(parents=True)
    (config / "localconfig.vdf").write_text(
        '"apps"\n{\n\t"524220"\n\t{\n\t\t"cloud"\n\t\t{\n\t\t\t"x"\t"y"\n\t\t}\n'
        '\t\t"LaunchOptions"\t\t"WINEDLLOVERRIDES=\\"dinput8=n,b\\" %command%"\n\t}\n'
        '\t"546560"\n\t{\n\t\t"LaunchOptions"\t\t"other"\n\t}\n}\n'
    )
    game = tmp_path / "steamapps" / "common" / "NieRAutomata"
    assert launch_options(game) == 'WINEDLLOVERRIDES="dinput8=n,b" %command%'


@pytest.mark.parametrize(
    ("digest", "build", "supported"),
    [
        ("09854c2d45d9a72e66357e72f50cee379bb2eafe35b3d64e5e88f4eddc8613fa", "26534214", True),
        # Not supported, so the build is the one Steam reports: NieRAutomataCompat.exe,
        # and NieRAutomata.exe of the older build 7020666.
        ("8a510d8d6f5691b69dceddc335508b2dc6cdff9274c236bd6cc80b14e548500c", "99", False),
        ("042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8", "99", False),
    ],
)
def test_the_executable_decides_the_build(tmp_path, monkeypatch, digest, build, supported):
    from neur_automata import steam

    game = tmp_path / "steamapps/common/NieRAutomata"
    game.mkdir(parents=True)
    (tmp_path / "steamapps/appmanifest_524220.acf").write_text('"buildid"  "99"')
    monkeypatch.setattr(steam, "sha256", lambda path: digest)
    monkeypatch.setattr(steam, "steam_roots", list)
    report = steam.inspect(game)
    assert (report["steam_build"], report["supported_build"]) == (build, supported)


@pytest.mark.parametrize("supported", [True, False])
def test_install_says_when_the_build_is_not_supported(
    game, dll, monkeypatch, capsys, supported
):
    from neur_automata import cli, steam

    if supported:
        digest = steam.sha256(game / "NieRAutomata.exe")
        monkeypatch.setattr(steam, "SUPPORTED_BUILDS", {digest: "1"})
    monkeypatch.setattr(
        "sys.argv", ["neur-automata", "install", "--game-dir", str(game), "--dll", str(dll)]
    )
    cli.main()
    assert ("This game build is not supported" in capsys.readouterr().out) is not supported


def test_doctor_lists_every_proxy_dll_name(tmp_path, monkeypatch):
    from neur_automata import steam

    game = tmp_path / "steamapps/common/NieRAutomata"
    game.mkdir(parents=True)
    for name in ("NieRAutomata.exe", "dinput8.dll", "XInput1_4.dll", "xinput1_3.dll", "data.cpk"):
        (game / name).write_bytes(b"x")
    monkeypatch.setattr(steam, "steam_roots", list)
    assert steam.inspect(game)["proxy_dlls"] == ["XInput1_4.dll", "dinput8.dll", "xinput1_3.dll"]


def test_doctor_summary_names_each_problem_and_its_fix():
    from neur_automata.install import doctor_text

    good = {"game_dir": "/g", "steam_build": "26534214", "supported_build": True,
            "launch_options": 'WINEDLLOVERRIDES="dinput8=n,b" %command%',
            "proxy_dlls": ["dinput8.dll"],
            "adapter": {"probe": False}}
    text = doctor_text(good, windows=False)
    assert "Adapter:  installed\n" in text
    assert text.endswith("Problems: none")
    probing = good | {"adapter": {"probe": True}}
    assert "installed with the probe\n" in doctor_text(probing, windows=True)
    bad = good | {"steam_build": "1", "supported_build": False, "launch_options": None,
                  "adapter": None, "proxy_dlls": ["dinput8.dll", "dxgi.dll"]}
    text = doctor_text(bad, windows=False)
    assert "(Steam build 1, NOT supported)" in text
    assert "It supports 26534214." in text and "Run `neur-automata install`." in text
    assert "WINEDLLOVERRIDES" in text and "dxgi.dll" in text
    assert "Launch:" not in doctor_text(good, windows=True)
    blocked = good | {"adapter": None, "foreign_files": ["dinput8.dll"],
                      "proxy_dlls": ["dinput8.dll"]}
    text = doctor_text(blocked, windows=True)
    assert "blocked by files neur-automata did not install: dinput8.dll" in text
    assert "remove that mod first" in text
    assert "Other proxy DLLs from other mods: dinput8.dll" in text


def run(monkeypatch, *args):
    from neur_automata import cli

    monkeypatch.setattr("sys.argv", ["neur-automata", *map(str, args)])
    cli.main()


def test_doctor_names_an_adapter_that_is_not_this_versions(
    game, dll, shipped, monkeypatch, capsys
):
    def problems():
        run(monkeypatch, "doctor", "--game-dir", game)
        return capsys.readouterr().out.split("Problems:")[1]

    dll.write_bytes(OLD)
    install.install(game, install.config(), dll=dll)
    text = problems()
    assert "speaks snapshot protocol 4 or older" in text and "speaks 8" in text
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


def test_doctor_says_to_build_when_the_local_build_is_old_too(game, shipped):
    shipped.write_bytes(OLD)
    install.install(game, install.config())
    assert "Run `python scripts/build_native.py`, quit the game" in install.stale_adapter(game)


def test_a_working_dll_is_not_stale_beside_an_old_local_build(game, dll, shipped):
    dll.write_bytes(CURRENT)
    shipped.write_bytes(OLD)
    install.install(game, install.config(), dll=dll)
    assert install.stale_adapter(game) is None


def test_doctor_json_has_the_installed_protocol(game, shipped, monkeypatch, capsys):
    install.install(game, install.config())
    run(monkeypatch, "doctor", "--json", "--game-dir", game)
    report = json.loads(capsys.readouterr().out)
    assert (report["adapter_protocol"], report["adapter_problem"]) == (8, None)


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


def test_the_bridge_warns_at_start_of_another_build_with_its_protocol(
    game, dll, shipped, monkeypatch, caplog
):
    from neur_automata import cli, steam

    digest = steam.sha256(game / "NieRAutomata.exe")
    monkeypatch.setattr(steam, "SUPPORTED_BUILDS", {digest: "1"})
    monkeypatch.setattr(steam, "installations", lambda: [game])
    install.install(game, install.config())
    cli.warn_of_installation()
    dll.write_bytes(OLD)  # the gateway reports this one when it connects
    install.install(game, install.config(), dll=dll)
    cli.warn_of_installation()
    assert not caplog.messages
    dll.write_bytes(CURRENT)
    install.install(game, install.config(), dll=dll)
    cli.warn_of_installation()
    assert len(caplog.messages) == 1 and "neur-automata install" in caplog.messages[0]


def test_the_bridge_warns_at_start_when_the_game_cannot_connect(
    game, shipped, monkeypatch, caplog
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


@pytest.mark.parametrize("url", ["127.0.0.1:8000", "http://a:1", "ws://<neuro-server>:<port>"])
def test_the_bridge_refuses_what_is_no_websocket_address(monkeypatch, capsys, url):
    with pytest.raises(SystemExit) as stopped:
        run(monkeypatch, "bridge", "--port", 0, "--url", url)
    assert stopped.value.code == 2
    assert "is not a Neuro address" in capsys.readouterr().err


def test_a_port_in_use_is_a_clear_error(monkeypatch, capsys):
    import socket

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        with pytest.raises(SystemExit) as stopped:
            run(monkeypatch, "bridge", "--port", port, "--url", "ws://127.0.0.1:1")
    assert stopped.value.code == 1
    assert f"Port {port} is in use" in capsys.readouterr().err
