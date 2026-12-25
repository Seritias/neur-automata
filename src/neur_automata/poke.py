"""Send one probe command to the running game's adapter and return its answer.

The adapter serves the probe on its own loopback port, apart from the bridge's
socket, so a bridge session and pokes run side by side. It listens only when it
was installed with `neur-automata install --probe`.
"""

import json
import socket

PORT = 9878
COMMANDS = """\
commands:
  state                        what the probe last read, and its hold on the choice
  stop                         let go of the choice
  choice hold [k]|confirm|release
                               hold a dialogue choice on option k and confirm it
"""

# What a request raises when the probe does not answer it.
NO_ANSWER = (ConnectionError, TimeoutError, json.JSONDecodeError)


def send(command: str, args: list[str], *, port: int = PORT, timeout: float = 5.0) -> dict:
    """One request, one JSON line back."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as link:
        link.sendall((json.dumps({"cmd": command, "args": args}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            block = link.recv(65536)
            if not block:
                break
            data += block
    return json.loads(data)


def main(command: str, args: list[str], *, port: int = PORT) -> int:
    try:
        reply = send(command, args, port=port)
    except NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{port} ({error}). The game must be running "
              "with an adapter installed by `neur-automata install --probe`.")
        return 2
    print(json.dumps(reply, indent=2))
    return 0 if reply.get("ok") else 1
