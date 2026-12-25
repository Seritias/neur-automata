"""Send one probe command to the running game's adapter and return its answer.

The adapter serves the probe on its own loopback port, apart from the bridge's
socket, so a bridge session and pokes run side by side. It listens only when it
was installed with `neur-automata install --probe`.
"""

import json
import socket
import time

PORT = 9878
COMMANDS = """\
commands:
  state                        what the probe last read, its toggles and its test
  status [id]                  the running or last test
  stop                         end the running test and turn every toggle off
  pod next|previous|<0-2>      press the Pod switch until the active Pod matches
  mask program|switch|light|all on|off
                               clear the human's own input
  charge <1-2>                 hold the program input to that charge level, release
  swap <id>                    run a program the Pod has not equipped, then restore
  item <0-3>                   use a recovery item: small, medium, large, full
  auto-use-skip on|off         skip the Auto-Use Item chip
  lock-on-hard on|off          keep the lock-on on Hard and above
  taunt                        flash the Pod light until an enemy is taunted
  self-destruct [start|abort]  hold the self-destruct input; abort lets go
  choice hold [k]|confirm|release
                               hold a dialogue choice on option k and confirm it
  text <line>                  show one line in the radio-subtitle window
  cadence on|off               fire held 150 frames, released 90
"""

# What a request raises when the probe does not answer it.
NO_ANSWER = (ConnectionError, TimeoutError, json.JSONDecodeError)


class Unfollowed(Exception):
    """The probe stopped answering after it had started a test."""

    def __init__(self, test: dict, error: Exception):
        super().__init__(str(error))
        self.test = test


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


def run(command: str, args: list[str], *, wait: float = 60.0, send=send,
        sleep=time.sleep, clock=time.monotonic) -> dict:
    """Send a command; if it started a test, follow it until it ends.

    A test still running after `wait` seconds, or at Ctrl-C, is stopped. A
    probe that stops answering meanwhile raises Unfollowed with the test.
    """
    reply = started = send(command, args)
    if command == "status" or reply.get("state") != "running":
        return reply
    deadline = clock() + wait
    try:
        try:
            while reply.get("state") == "running":
                if clock() >= deadline:
                    send("stop", [])
                    return {"ok": False, "id": reply.get("id"),
                            "error": f"still running after {wait:g} s; sent stop"}
                sleep(0.1)
                reply = send("status", [str(reply["id"])])
        except KeyboardInterrupt:
            send("stop", [])
            return {"ok": False, "id": reply.get("id"), "error": "interrupted; sent stop"}
    except NO_ANSWER as error:
        raise Unfollowed(started, error) from error
    return reply


def succeeded(reply: dict) -> bool:
    """A finished test carries its own verdict in `result`."""
    return bool(reply.get("result", reply).get("ok"))


def main(command: str, args: list[str], *, port: int = PORT, wait: float = 60.0) -> int:
    try:
        reply = run(command, args, wait=wait,
                    send=lambda c, a: send(c, a, port=port))
    except Unfollowed as lost:
        test = f"test {lost.test.get('id')} ({lost.test.get('name', command)})"
        print(f"The probe started {test} and then stopped answering ({lost}). The test may "
              f"still be running: `neur-automata poke status {lost.test.get('id')}` shows it, "
              "`neur-automata poke stop` ends it.")
        return 2
    except NO_ANSWER as error:
        print(f"No probe answered on 127.0.0.1:{port} ({error}). The game must be running "
              "with an adapter installed by `neur-automata install --probe`.")
        return 2
    print(json.dumps(reply, indent=2))
    return 0 if succeeded(reply) else 1
