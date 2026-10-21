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
    settings = install.installed(game)
    assert settings["enable_pod_control"] and settings["enable_independent_aim"]
    assert settings["enable_programs"]
    # Shot interception is experimental and opt-in.
    assert settings["enable_intercept"] is False
    assert install.config(intercept=True)["enable_intercept"] is True
    assert install.config(intercept=True, aim=False)["enable_intercept"] is False
    assert settings["enable_speaker_hook"] is False
    assert install.config(speaker_hook=True)["enable_speaker_hook"] is True
    assert settings["enable_visibility_rays"] is False
    assert install.config(visibility_rays=True)["enable_visibility_rays"] is True
    catalog = json.loads((game / "neur-automata-catalog.json").read_text())
    assert catalog["em_ids"]["em0002"]["name"] == "Small Stubby"
    install.install(game, install.config(control=False), dll=dll)
    assert install.installed(game)["enable_programs"] is False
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


def test_doctor_summary_names_each_problem_and_its_fix():
    from neur_automata.install import doctor_text

    good = {"game_dir": "/g", "steam_build": "7020666", "supported_build": True,
            "launch_options": 'WINEDLLOVERRIDES="dinput8=n,b" %command%',
            "proxy_dlls": ["dinput8.dll"],
            "adapter": {"enable_pod_control": True, "enable_independent_aim": True,
                        "enable_programs": True, "override_key": 0x78}}
    text = doctor_text(good, windows=False)
    assert "F9 hands the Pod back" in text and text.endswith("Problems: none")
    bad = good | {"supported_build": False, "launch_options": None, "adapter": None,
                  "proxy_dlls": ["dinput8.dll", "dxgi.dll"]}
    text = doctor_text(bad, windows=False)
    assert "NOT the supported 7020666" in text and "Run `neur-automata install`." in text
    assert "WINEDLLOVERRIDES" in text and "dxgi.dll" in text
    assert "Launch:" not in doctor_text(good, windows=True)
    blocked = good | {"adapter": None, "foreign_files": ["dinput8.dll"],
                      "proxy_dlls": ["dinput8.dll"]}
    text = doctor_text(blocked, windows=True)
    assert "blocked by files neur-automata did not install: dinput8.dll" in text
    assert "remove that mod first" in text
    assert "Other proxy DLLs from other mods: dinput8.dll" in text
