import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import start_hack  # noqa: E402
from test_end_hack import adapter  # noqa: E402

OK = {"ok": True}


def test_it_starts_a_board_by_its_number(capsys):
    port, requests = adapter(OK)
    assert start_hack.main(["a21", "--port", str(port)]) == 0
    assert requests == [{"cmd": "hack-start", "board": 0xA21}]


def test_it_records_until_enter(monkeypatch):
    port, requests = adapter(OK, OK, OK)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert start_hack.main(["a40", "--record", "--difficulty", "2", "--port", str(port)]) == 0
    assert requests == [{"cmd": "hack-record", "on": True},
                        {"cmd": "hack-start", "board": 0xA40, "difficulty": 2},
                        {"cmd": "hack-record", "on": False}]


def test_it_says_why_nothing_started(capsys):
    port, _ = adapter({"ok": False, "error": "a hacking minigame is running"})
    assert start_hack.main(["a21", "--port", str(port)]) == 1
    assert "is running" in capsys.readouterr().out
