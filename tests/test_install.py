import json

import pytest

from neur_automata import install
from neur_automata.steam import find_game


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "NieRAutomata"
    folder.mkdir()
    (folder / "NieRAutomata.exe").write_bytes(b"MZ")
    return folder


@pytest.fixture
def dll(tmp_path):
    path = tmp_path / "dinput8.dll"
    path.write_bytes(b"adapter")
    return path


def test_install_defaults_enable_verified_features_and_round_trip(game, dll):
    assert find_game(game) == game.resolve()
    install.install(game, install.config(), dll=dll)
    # Shot interception is experimental and the only opt-in feature.
    assert install.installed(game) == {
        "override_key": 0x77,
        "protocol": 4,
        "enable_intercept": False,
        "record_observations": True,
        "dump_loaded_text": False,
        "observe_ui_text": False,
        "dump_entity_state": False,
        "probe": False,
    }
    assert install.config(intercept=True)["enable_intercept"] is True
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
            "adapter": {"enable_intercept": False, "override_key": 0x78}}
    text = doctor_text(good, windows=False)
    assert "Adapter:  installed; F9 hands the Pod back" in text
    assert text.endswith("Problems: none")
    intercepting = good | {"adapter": {"enable_intercept": True, "override_key": 0x78}}
    assert "installed with shot interception; F9" in doctor_text(intercepting, windows=True)
    probing = good | {"adapter": {"enable_intercept": True, "probe": True, "override_key": 0x78}}
    assert "installed with shot interception and the probe; F9" in doctor_text(
        probing, windows=True)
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
