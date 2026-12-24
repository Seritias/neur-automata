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


def test_a_toggle_is_one_request_and_one_answer(probe):
    port, requests, replies = probe
    replies.append({"ok": True, "toggles": {"mask_program": True}})
    assert poke.send("mask", ["program", "on"], port=port)["toggles"] == {"mask_program": True}
    assert requests == [{"cmd": "mask", "args": ["program", "on"]}]


def test_a_test_is_followed_until_it_ends():
    sent = []
    answers = [
        {"ok": True, "id": 7, "state": "running"},
        {"ok": True, "id": 7, "state": "running"},
        {"ok": True, "id": 7, "state": "done", "result": {"ok": False, "blocked": ["cooldown"]}},
    ]

    def send(command, args):
        sent.append((command, args))
        return answers.pop(0)

    reply = poke.run("charge", ["2"], send=send, sleep=lambda seconds: None)
    assert sent == [("charge", ["2"]), ("status", ["7"]), ("status", ["7"])]
    # The command went through; the test's own verdict decides the exit code.
    assert reply["result"]["blocked"] == ["cooldown"] and not poke.succeeded(reply)
    assert poke.succeeded({"ok": True, "state": "done", "result": {"ok": True}})
    assert poke.succeeded({"ok": True, "toggles": {}}) and not poke.succeeded({"ok": False})


def test_status_is_not_followed():
    running = {"ok": True, "id": 3, "state": "running"}
    assert poke.run("status", [], send=lambda command, args: running) == running


def test_a_test_that_outlives_the_wait_is_stopped():
    sent = []
    now = iter(range(100))

    def send(command, args):
        sent.append(command)
        return {"ok": True, "id": 1, "state": "running"}

    reply = poke.run("taunt", [], wait=3, send=send, sleep=lambda seconds: None,
                     clock=lambda: next(now))
    assert sent[-1] == "stop" and not reply["ok"] and "sent stop" in reply["error"]


def test_ctrl_c_stops_the_test():
    sent = []

    def send(command, args):
        sent.append(command)
        return {"ok": True, "id": 1, "state": "running"}

    def interrupt(seconds):
        raise KeyboardInterrupt

    reply = poke.run("self-destruct", [], send=send, sleep=interrupt)
    assert sent == ["self-destruct", "stop"] and "interrupted" in reply["error"]


def test_the_command_line_prints_the_answer_and_exits_by_it(probe, monkeypatch, capsys):
    port, requests, replies = probe
    replies.append({"ok": False, "error": "expected on or off"})
    monkeypatch.setattr(sys, "argv", ["neur-automata", "poke", "--port", str(port),
                                      "choice", "hold", "1"])
    with pytest.raises(SystemExit) as exit:
        cli.main()
    assert exit.value.code == 1
    assert requests == [{"cmd": "choice", "args": ["hold", "1"]}]
    assert json.loads(capsys.readouterr().out)["error"] == "expected on or off"


def test_a_connection_lost_during_a_test_names_the_test(monkeypatch, capsys):
    def send(command, args, *, port):
        if command == "status":
            raise ConnectionRefusedError("refused")
        return {"ok": True, "id": 7, "name": "taunt", "state": "running"}

    monkeypatch.setattr(poke, "send", send)
    assert poke.main("taunt", []) == 2
    out = capsys.readouterr().out
    assert "test 7 (taunt)" in out and "poke status 7" in out and "poke stop" in out
    assert "install --probe" not in out


def test_a_connection_lost_at_the_stop_names_the_test():
    def send(command, args):
        if command == "stop":
            raise ConnectionResetError("reset")
        return {"ok": True, "id": 2, "name": "swap 15", "state": "running"}

    def interrupt(seconds):
        raise KeyboardInterrupt

    with pytest.raises(poke.Unfollowed) as lost:
        poke.run("swap", ["15"], send=send, sleep=interrupt)
    assert lost.value.test["id"] == 2


def test_no_listener_says_how_to_get_one(capsys):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    assert poke.main("state", [], port=port) == 2
    assert "install --probe" in capsys.readouterr().out
