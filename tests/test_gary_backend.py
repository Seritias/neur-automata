import re
import socket
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import gary_backend  # noqa: E402


@pytest.mark.parametrize(
    "url",
    ["ws://127.0.0.1:8000", "wss://example.test", "ws://[::1]:8123/"],
)
def test_accepts_root_websocket_urls(url):
    assert gary_backend.validate_gary_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000",
        "ws://",
        "ws://host/v2",
        "ws://host/?x=1",
        "ws://host:0",
        "ws://127.0.0.1:9877",
    ],
)
def test_rejects_non_gary_v1_urls(url):
    with pytest.raises(ValueError):
        gary_backend.validate_gary_url(url)


def test_launcher_command_selects_gary_without_randy_flag():
    command = gary_backend.launcher_command(
        "python",
        "scripts/play_randy.py",
        "ws://127.0.0.1:8000",
        ["--no-game", "--artifacts", "run"],
    )
    assert command == [
        "python",
        "scripts/play_randy.py",
        "--backend",
        "gary",
        "--url",
        "ws://127.0.0.1:8000",
        "--no-game",
        "--artifacts",
        "run",
    ]


def test_launcher_command_rejects_a_second_backend_or_url():
    with pytest.raises(ValueError):
        gary_backend.launcher_command(
            "python", "launcher", "ws://127.0.0.1:8000", ["--backend", "randy"]
        )
    with pytest.raises(ValueError):
        gary_backend.launcher_command(
            "python", "launcher", "ws://127.0.0.1:8000", ["--url=ws://127.0.0.1:8000"]
        )


def test_listener_check_accepts_bare_tcp_listener_and_rejects_closed_port():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    try:
        gary_backend.require_gary_listener(f"ws://127.0.0.1:{port}")
    finally:
        listener.close()

    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    closed_port = closed.getsockname()[1]
    closed.close()
    url = f"ws://127.0.0.1:{closed_port}"
    with pytest.raises(RuntimeError, match="^" + re.escape(f"Gary is not listening at {url}: ")):
        gary_backend.require_gary_listener(url)
