import json
import socket
import sys
import threading

import pytest

from neur_automata import cli, poke


@pytest.fixture
def probe():
    """A loopback server that answers each request line from a list of replies."""
    listener = socket.create_server(("127.0.0.1", 0))
    requests, replies = [], []

    def serve():
        while True:
            try:
                link, _ = listener.accept()
            except OSError:
                return
            with link, link.makefile("rwb") as stream:
                requests.append(json.loads(stream.readline()))
                stream.write((json.dumps(replies.pop(0)) + "\n").encode())
                stream.flush()

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1], requests, replies
    listener.close()


def test_a_command_is_one_request_and_one_answer(probe):
    port, requests, replies = probe
    replies.append({"ok": True, "toggles": {"choice_hold": True}})
    assert poke.send("choice", ["hold", "1"], port=port)["toggles"] == {"choice_hold": True}
    assert requests == [{"cmd": "choice", "args": ["hold", "1"]}]


def test_the_command_line_prints_the_answer_and_exits_by_it(probe, monkeypatch, capsys):
    port, requests, replies = probe
    replies.append({"ok": False, "error": "no choice is open"})
    monkeypatch.setattr(sys, "argv", ["neur-automata", "poke", "--port", str(port),
                                      "choice", "hold", "1"])
    with pytest.raises(SystemExit) as exit:
        cli.main()
    assert exit.value.code == 1
    assert requests == [{"cmd": "choice", "args": ["hold", "1"]}]
    assert json.loads(capsys.readouterr().out)["error"] == "no choice is open"


def test_no_listener_says_how_to_get_one(capsys):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    assert poke.main("state", [], port=port) == 2
    assert "install --probe" in capsys.readouterr().out
