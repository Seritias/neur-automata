"""Shared, dependency-free helpers for the externally run Gary backend."""

from __future__ import annotations

import socket
from urllib.parse import urlparse

DEFAULT_GARY_URL = "ws://127.0.0.1:8000"
NATIVE_ADAPTER_PORT = 9877
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def validate_gary_url(value: str) -> str:
    """Validate the current Gary v1 server endpoint without contacting it."""
    parsed = urlparse(value)
    if parsed.scheme not in {"ws", "wss"} or not parsed.hostname:
        raise ValueError("Gary URL must be a ws:// or wss:// endpoint with a host")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Gary URL must not contain credentials, a query, or a fragment")
    if parsed.path not in {"", "/"}:
        raise ValueError("Gary v1 listens at the root WebSocket path (/)")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("Gary URL contains an invalid port") from error
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Gary URL port must be in 1..65535")
    if parsed.hostname in LOCAL_HOSTS and port == NATIVE_ADAPTER_PORT:
        raise ValueError(
            "Gary cannot use local port 9877; it is reserved for the native adapter"
        )
    return value


def gary_endpoint(url: str) -> tuple[str, int]:
    """Return the TCP endpoint for a non-invasive availability check."""
    parsed = urlparse(validate_gary_url(url))
    return parsed.hostname or "", parsed.port or (443 if parsed.scheme == "wss" else 80)


def require_gary_listener(url: str, *, timeout: float = 1.0) -> None:
    """Confirm that a listener exists; do not open a WebSocket/Gary session."""
    host, port = gary_endpoint(url)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as error:
        raise RuntimeError(
            f"Gary is not listening at {url}: {error}. "
            "Start its server in the Gary UI and check its Server port."
        ) from error


def launcher_command(python: str, launcher: str, url: str, arguments: list[str]) -> list[str]:
    """Build the shared-launcher command; Gary never receives Randy-only options."""
    validate_gary_url(url)
    has_backend = any(
        argument == "--backend" or argument.startswith("--backend=") for argument in arguments
    )
    has_url = any(argument == "--url" or argument.startswith("--url=") for argument in arguments)
    if has_backend or has_url:
        raise ValueError(
            "pass backend and URL to play_gary.py, not through extra launcher arguments"
        )
    return [python, launcher, "--backend", "gary", "--url", url, *arguments]
