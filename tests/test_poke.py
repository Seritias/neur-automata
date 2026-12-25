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
    replies.append({"ok": True, "frame": 7})
    assert poke.send("state", port=port)["frame"] == 7
    assert requests == [{"cmd": "state"}]


def test_the_command_line_prints_the_answer_and_exits_by_it(probe, monkeypatch, capsys):
    port, requests, replies = probe
    replies.append({"ok": False, "error": "the probe is off"})
    monkeypatch.setattr(sys, "argv", ["neur-automata", "poke", "--port", str(port),
                                      "state"])
    with pytest.raises(SystemExit) as exit:
        cli.main()
    assert exit.value.code == 1
    assert requests == [{"cmd": "state"}]
    assert json.loads(capsys.readouterr().out)["error"] == "the probe is off"


def test_no_listener_says_how_to_get_one(capsys):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    assert poke.main("state", port=port) == 2
    assert "install --probe" in capsys.readouterr().out
