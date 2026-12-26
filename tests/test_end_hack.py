import json
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import end_hack  # noqa: E402

EARLY = {"ok": False, "error": "no hacking minigame is running"}


def adapter(*replies):
    """The probe's port, answering each request with the next reply."""
    listener = socket.create_server(("127.0.0.1", 0))
    requests = []

    def serve():
        for reply in replies:
            link, _ = listener.accept()
            with link, link.makefile("rwb") as stream:
                requests.append(json.loads(stream.readline()))
                stream.write((json.dumps(reply) + "\n").encode())
        listener.close()

    threading.Thread(target=serve, daemon=True).start()
    return listener.getsockname()[1], requests


def test_it_waits_for_the_minigame_to_start():
    port, requests = adapter(EARLY, EARLY, {"ok": True, "won": True})
    assert end_hack.end(True, 60, port=port, sleep=lambda _: None) is None
    assert requests == [{"cmd": "hack-end", "won": True}] * 3


def test_it_says_why_nothing_ended(capsys):
    port, requests = adapter(EARLY)
    assert end_hack.main(["lose", "--port", str(port)]) == 1
    assert requests == [{"cmd": "hack-end", "won": False}]
    assert "no hacking minigame" in capsys.readouterr().out


def test_another_dll_is_named_at_once():
    port, _ = adapter({"ok": False, "error": "unknown command"})
    assert "--move" in end_hack.end(True, 60, port=port, sleep=lambda _: None)
