import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ending_e  # noqa: E402
from test_end_hack import adapter  # noqa: E402

OK = {"ok": True}
OFFLINE = {"ok": True, "network": {"blocked": True, "online": 0}}


def test_it_starts_a_part():
    port, requests = adapter(OFFLINE, OK)
    assert ending_e.main(["--port", str(port), "start", "--part", "3", "--deaths", "4"]) == 0
    assert requests == [{"cmd": "state"},
                        {"cmd": "credits-start", "part": 3, "deaths": 4, "pods": False}]


@pytest.mark.parametrize("network", [
    {"blocked": False, "online": 0}, {"blocked": True, "online": 1},
    {"blocked": True, "online": -1}, None])
@pytest.mark.parametrize("command", [["check"], ["start"], ["helpers", "on"], ["record"]])
def test_nothing_starts_unless_the_game_is_offline(network, command):
    port, requests = adapter({"ok": True, **({"network": network} if network else {})})
    assert ending_e.main(["--port", str(port), *command]) == 1
    assert requests == [{"cmd": "state"}]


def test_it_records_until_enter(monkeypatch):
    port, requests = adapter(OFFLINE, OK, OK)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert ending_e.main(["--port", str(port), "record"]) == 0
    assert requests[1:] == [{"cmd": "credits-record", "on": True},
                            {"cmd": "credits-record", "on": False}]
