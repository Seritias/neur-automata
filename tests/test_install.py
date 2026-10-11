import json

import pytest

from niero import install
from niero.steam import find_game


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
    catalog = json.loads((game / "niero-catalog.json").read_text())
    assert catalog["em_ids"]["em0002"]["name"] == "Small Stubby"
    install.install(game, install.config(control=False), dll=dll)
    assert install.installed(game)["enable_programs"] is False
    removed = {path.name for path in install.uninstall(game)}
    assert removed == {*install.FILES, install.MANIFEST}
    assert list(game.iterdir()) == [game / "NieRAutomata.exe"]


def test_refuses_to_replace_another_mods_dll(game, dll):
    (game / "dinput8.dll").write_bytes(b"someone else's mod")
    with pytest.raises(PermissionError, match="not installed by niero"):
        install.install(game, install.config(), dll=dll)
    with pytest.raises(PermissionError):
        install.uninstall(game)
    assert (game / "dinput8.dll").read_bytes() == b"someone else's mod"


def test_modified_installation_is_reported_as_missing(game, dll):
    install.install(game, install.config(), dll=dll)
    (game / "niero-native.json").write_text("{}")
    assert install.installed(game) is None


def test_missing_game_and_dll_are_clear_errors(tmp_path, game):
    with pytest.raises(FileNotFoundError, match="NieRAutomata.exe"):
        find_game(tmp_path)
    with pytest.raises(FileNotFoundError, match="build it first"):
        install.install(game, install.config(), dll=tmp_path / "missing.dll")
