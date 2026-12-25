"""Play Neuro in a live test pass: a scripted server for the bridge, and the rows of the pass.

    python scripts/live_pass.py serve --record-dir recordings
    neur-automata bridge --human Vedal --record           # in another shell, then the game
    python scripts/live_pass.py do send pod_program program="P Shield" charge=1
    python scripts/live_pass.py run D1 D3 L1              # `run` alone lists the rows

The server speaks the Neuro API on 127.0.0.1:8000 and does only what it is told. Every
message in both directions goes to a JSONL file and is printed as one line. `do` and `run`
hand their commands to the server that is running; without one, `run` starts its own for
as long as the rows take.

Commands, for `do` or one per line on the Unix socket that `serve` prints:
  send ACTION [KEY=VALUE ...]    use an action and print its result
  answer ACTION [KEY=VALUE ...]  from now on answer every force that offers ACTION with it
  mute                           leave forces open again, as at the start
  wait SECONDS
  drop [SECONDS]                 close the connection, and refuse a new one for that long
  note TEXT                      write a note into the log
  state                          print the newest snapshot
  run ROW ...                    run rows, then print their table
  done                           the hands have done what a row asked for
  quit                           stop the server

Rows read the game's state from the bridge's recording while it is written. --record-dir is
a recording folder or a folder of sessions, of which the newest is followed. The recorder
writes twice a second, so what a row sees is up to 0.7 s old. Bridge and script must run on
the same machine, because their times are compared.
"""

import argparse
import asyncio
import contextlib
import json
import os
import shlex
import sys
import tempfile
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

RESULT_SECONDS = 20.0


class Skip(Exception):
    """A row cannot be run here and now."""


# The recording ----------------------------------------------------------------


class Recording:
    """The snapshots and controls of the newest bridge session, read as they are written."""

    def __init__(self, folders: list[Path]):
        self.folders = folders
        self.folder: Path | None = None
        self.segment = 0
        self.file = None
        self.partial = b""
        self.looked_at = float("-inf")
        self.first = True
        # (time, data), 15 minutes of each. The time is the machine's monotonic clock.
        self.snapshots: deque[tuple[float, dict]] = deque(maxlen=9000)
        self.controls: deque[tuple[float, dict]] = deque(maxlen=9000)

    def newest(self) -> Path | None:
        files = [
            file for folder in self.folders
            for pattern in ("", "*/", "*/recording/", "recording/")
            for file in folder.glob(pattern + "events-*.jsonl")
        ]
        return max(files, key=lambda file: file.stat().st_mtime).parent if files else None

    def follow(self, folder: Path) -> None:
        """Start on a folder: at its end if it was there before this script, else at its start."""
        self.close()
        self.folder, self.segment, self.partial = folder, 0, b""
        segments = sorted(folder.glob("events-*.jsonl"))
        if self.first and segments:
            self.segment = len(segments)
            self.file = segments[-1].open("rb")
            self.file.seek(0, os.SEEK_END)
            self.partial = b"?"  # the rest of a line that is half written is no JSON

    def close(self) -> None:
        if self.file:
            self.file.close()
            self.file = None

    def poll(self) -> None:
        """Read what was written since the last call."""
        now = time.monotonic()
        if now - self.looked_at >= 1:
            self.looked_at = now
            newest = self.newest()
            if newest is not None and newest != self.folder:
                self.follow(newest)
            self.first = False
        if self.folder is None:
            return
        while True:
            following = self.folder / f"events-{self.segment + 1:06d}.jsonl"
            finished = following.is_file()
            if self.file:
                self.read()
            if not finished:
                return
            self.close()
            self.segment += 1
            self.file, self.partial = following.open("rb"), b""

    def read(self) -> None:
        *lines, self.partial = (self.partial + self.file.read()).split(b"\n")
        for line in lines:
            if b'"kind":"snapshot"' not in line[:200] and b'"kind":"control"' not in line[:200]:
                continue
            with contextlib.suppress(ValueError):
                row = json.loads(line)
                rows = self.snapshots if row["kind"] == "snapshot" else self.controls
                rows.append((row["t"], row["data"]))


# Neuro's side of the connection -----------------------------------------------


def value(text: str):
    """true, false and numbers as such, anything else as text."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def action_words(words: list[str]) -> tuple[str, dict | None]:
    """ACTION KEY=VALUE ... as the action's name and its data."""
    if not words or any("=" not in word for word in words[1:]):
        raise ValueError("needs ACTION [KEY=VALUE ...]")
    pairs = (word.split("=", 1) for word in words[1:])
    return words[0], {key: value(text) for key, text in pairs} or None


def compact(command: str, data: dict) -> str:
    """One line for a message from the game."""
    if command == "context":
        text = ("CTX  " if data.get("silent") else "LOUD ") + data["message"]
    elif command == "action/result":
        text = f"{'OK  ' if data['success'] else 'FAIL'} {data.get('message') or ''}"
    elif command == "actions/register":
        text = "REG  " + ", ".join(
            action["name"] + "".join(
                f" {key}={'|'.join(map(str, spec['enum']))}"
                for key, spec in (action.get("schema") or {}).get("properties", {}).items()
                if "enum" in spec
            ) for action in data["actions"]
        )
    elif command == "actions/unregister":
        text = "UNREG " + ", ".join(data["action_names"])
    elif command == "actions/force":
        text = f"FORCE [{data.get('priority')}] {data['query']} ({', '.join(data['action_names'])})"
    elif command == "speech/started":
        text = f"SAY  {data.get('speaker')}: {data.get('text')}"
    elif command == "speech/ended":
        return ""
    else:
        text = f"{command} {json.dumps(data, ensure_ascii=False) if data else ''}"
    return " | ".join(text.splitlines())


class Neuro:
    """A Neuro API server that acts only on command."""

    def __init__(self, port: int, log: Path, recording: Recording):
        self.port = port
        self.recording = recording
        log.parent.mkdir(parents=True, exist_ok=True)
        self.log = log.open("a", encoding="utf-8")
        self.started = time.monotonic()
        self.ws = None
        self.refuse_until = 0.0
        self.actions: dict[str, dict] = {}
        # (time, command, data) of everything the game sent.
        self.heard: deque[tuple[float, str, dict]] = deque(maxlen=5000)
        self.results: dict[str, asyncio.Future] = {}
        self.sent = 0
        self.answer: tuple[str, dict | None] | None = None
        self.hands_done = asyncio.Event()
        self.quit = asyncio.Event()
        self.running = asyncio.Lock()
        self.tasks: set[asyncio.Task] = set()
        # Where printed lines go besides the terminal: the shells whose command is running.
        self.listeners: set[asyncio.StreamWriter] = set()

    def say(self, text: str) -> None:
        line = f"{time.monotonic() - self.started:7.1f} {text}"
        with contextlib.suppress(BrokenPipeError):
            print(line, flush=True)
        for writer in self.listeners:
            if not writer.is_closing():
                writer.write((line + "\n").encode())

    def write(self, direction: str, message) -> None:
        self.log.write(json.dumps({
            "t": time.monotonic(), "wall_time": datetime.now(UTC).isoformat(),
            "direction": direction, "message": message,
        }, ensure_ascii=False) + "\n")
        self.log.flush()

    def note(self, text: str) -> None:
        self.write("note", text)
        self.say(f"## {text}")

    async def send(self, command: str, data: dict) -> None:
        message = {"command": command, "data": data}
        self.write("out", message)
        await self.ws.send(json.dumps(message, ensure_ascii=False))

    async def act(self, name: str, data: dict | None = None) -> dict:
        """Use an action and return its result."""
        if self.ws is None:
            raise Skip("the bridge is not connected")
        self.sent += 1
        identifier = f"pass-{os.getpid()}-{self.sent}"
        payload = {"id": identifier, "name": name}
        if data is not None:
            payload["data"] = json.dumps(data, ensure_ascii=False)
        self.say(f">> {name} {json.dumps(data, ensure_ascii=False) if data is not None else ''}")
        waiting = self.results[identifier] = asyncio.get_running_loop().create_future()
        try:
            await self.send("action", payload)
            return await asyncio.wait_for(waiting, RESULT_SECONDS)
        except TimeoutError:
            raise Skip(f"no result for {name} in {RESULT_SECONDS:.0f} s") from None
        except ConnectionClosed:
            raise Skip(f"the connection closed during {name}") from None
        finally:
            self.results.pop(identifier, None)

    def refusal(self, connection, request):
        """Refuse the handshake, so that the bridge never counts as connected."""
        if self.ws is not None or time.monotonic() < self.refuse_until:
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "not now\n")
        return None

    async def connection(self, ws) -> None:
        if self.ws is not None:
            await ws.close(1013, "another game is connected")
            return
        self.ws = ws
        self.write("note", "connected")
        self.say("== the bridge connected")
        try:
            async for raw in ws:
                try:
                    message = json.loads(raw)
                    self.write("in", message)
                    await self.handle(message["command"], message.get("data") or {})
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self.say(f"?? {error!r} in {str(raw)[:200]}")
        except ConnectionClosed:
            pass
        finally:
            self.ws = None
            self.actions.clear()
            for waiting in self.results.values():
                if not waiting.done():
                    waiting.set_exception(Skip("the connection closed"))
            self.write("note", "disconnected")
            self.say("== the bridge disconnected")

    async def handle(self, command: str, data: dict) -> None:
        self.heard.append((time.monotonic(), command, data))
        if text := compact(command, data):
            self.say(f"<< {text}")
        if command == "startup":
            self.actions.clear()
            await self.send("startup", {"session": {
                "sessionId": f"live-pass-{os.getpid()}", "characterId": "neuro",
                "displayName": "Live pass",
            }})
        elif command == "actions/register":
            self.actions |= {action["name"]: action for action in data["actions"]}
        elif command == "actions/unregister":
            for name in data["action_names"]:
                self.actions.pop(name, None)
        elif command == "action/result":
            waiting = self.results.get(data["id"])
            if waiting is not None and not waiting.done():
                waiting.set_result(data)
        elif command == "actions/force" and self.answer is not None:
            if self.answer[0] in data["action_names"]:
                task = asyncio.create_task(self.answer_force(*self.answer))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)
            else:
                self.say(f"   the force does not offer {self.answer[0]}, so it stays open")

    async def answer_force(self, name: str, data: dict | None) -> None:
        try:
            await self.act(name, data)
        except Skip as reason:
            self.say(f"   the force was not answered: {reason}")

    async def drop(self, seconds: float = 0.0) -> None:
        self.refuse_until = time.monotonic() + seconds
        if self.ws is not None:
            await self.ws.close()

    # Commands ---------------------------------------------------------------------

    async def command(self, line: str) -> bool:
        """Carry out one command line; False when it failed."""
        try:
            name, *words = shlex.split(line)
            if name == "send":
                action, data = action_words(words)
                return (await self.act(action, data))["success"]
            if name == "answer":
                self.answer = action_words(words)
            elif name == "mute":
                self.answer = None
            elif name == "wait":
                await asyncio.sleep(float(words[0]))
            elif name == "drop":
                await self.drop(float(words[0]) if words else 0.0)
            elif name == "note":
                self.note(" ".join(words))
            elif name == "state":
                self.recording.poll()
                rows = self.recording.snapshots
                self.say(f"{time.monotonic() - rows[-1][0]:.1f} s old: {brief(rows[-1][1])}"
                         if rows else "no snapshot read yet")
            elif name == "done":
                self.hands_done.set()
            elif name == "quit":
                self.quit.set()
            else:
                raise ValueError("unknown command")
        except Skip as reason:
            self.say(f"!! {reason}")
            return False
        except (ValueError, IndexError) as error:
            self.say(f"!! {line.strip()}: {error}")
            return False
        return True

    async def shell(self, reader, writer) -> None:
        """One client of the command socket. The last line tells it how its commands went."""
        self.listeners.add(writer)
        fine = True
        try:
            while line := (await reader.readline()).decode():
                if line.strip():
                    fine &= await self.command(line)
            writer.write(b"ok\n" if fine else b"failed\n")
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            self.listeners.discard(writer)
            writer.close()

    async def poll(self) -> None:
        while True:
            self.recording.poll()
            await asyncio.sleep(0.1)

    async def serve(self, work: Callable | None = None) -> bool:
        """Serve until `quit`, or until `work` is done; its result is returned."""
        path = socket_path(self.port)
        path.unlink(missing_ok=True)
        polling = asyncio.create_task(self.poll())
        try:
            async with (
                serve(self.connection, "127.0.0.1", self.port, process_request=self.refusal),
                await asyncio.start_unix_server(self.shell, path),
            ):
                self.say(f"Listening on ws://127.0.0.1:{self.port}, commands on {path}, "
                         f"log in {self.log.name}")
                if work is None:
                    await self.quit.wait()
                    await self.drop()
                    return True
                return await work()
        finally:
            polling.cancel()
            path.unlink(missing_ok=True)
            self.recording.close()
            self.log.close()


def brief(s: dict) -> str:
    """The part of a snapshot that the rows look at, on one line."""
    pods = ", ".join(
        f"{'*' if pod['pod'] == s['pod'] else ''}{pod['pod']} {pod['program'] or 'no program'} "
        f"{pod['cooldown_left']}" for pod in s.get("pods") or ()
    )
    near = sorted(hostiles(s), key=lambda enemy: enemy["distance"])
    return (f"{s['mode']}, {s['player']} {s['player_hp']}/{s['player_max_hp']} HP, Pods {pods}, "
            f"light {'on' if s['light_on'] else 'off'}, {len(near)} hostile"
            + (f", nearest {near[0]['name']} at {near[0]['distance']:.0f} m" if near else ""))


def hostiles(s: dict, within: float = 80) -> list[dict]:
    return [e for e in s["enemies"] if e["hostile"] and e["hp"] > 0 and not e["ally"]
            and e["targetable"] and e["distance"] <= within]


# Command line -----------------------------------------------------------------


def socket_path(port: int) -> Path:
    folder = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(folder) / f"neur-live-pass-{port}.sock"


async def forward(port: int, line: str) -> bool | None:
    """Hand a command to the server that is running; None when there is none."""
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path(port))
    except (FileNotFoundError, ConnectionRefusedError):
        return None
    writer.write((line + "\n").encode())
    writer.write_eof()
    last = ""
    while text := (await reader.readline()).decode():
        if last:
            print(last, end="", flush=True)
        last = text
    writer.close()
    return last == "ok\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8000, help="The bridge's --url port")
    commands = parser.add_subparsers(dest="mode", required=True)
    server = commands.add_parser("serve", help="Start the server and wait for commands")
    server.add_argument("--record-dir", type=Path, action="append",
                        help="Where the bridge records (default: ./artifacts and ./recordings)")
    server.add_argument("--log", type=Path, help="Default: artifacts/live-pass-TIME.jsonl")
    one = commands.add_parser("do", help="Hand one command to the running server")
    one.add_argument("words", nargs=argparse.REMAINDER, metavar="COMMAND")
    args = parser.parse_args()
    if args.mode == "do":
        fine = asyncio.run(forward(args.port, shlex.join(args.words)))
        if fine is None:
            parser.exit(2, f"No server on port {args.port}. Start it with `serve`.\n")
        raise SystemExit(0 if fine else 1)
    if asyncio.run(forward(args.port, "")) is not None:
        parser.exit(2, f"A server is already running on port {args.port}.\n")
    log = args.log or Path("artifacts") / f"live-pass-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    recording = Recording(args.record_dir or [Path("artifacts"), Path("recordings")])
    with contextlib.suppress(KeyboardInterrupt):
        raise SystemExit(0 if asyncio.run(Neuro(args.port, log, recording).serve()) else 1)


if __name__ == "__main__":
    sys.exit(main())
