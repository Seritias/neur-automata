"""Play Neuro in a live test pass: a scripted server for the bridge, and the rows of the pass.

    python scripts/live_pass.py serve --record-dir recordings
    neur-automata bridge --human Vedal --record --keep-save-data  # in another shell, then the game
    python scripts/live_pass.py do send pod_program program="P Shield" charge=1
    python scripts/live_pass.py run D1 D3 L1              # `run` alone lists rows and groups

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
  run [limit=SECONDS] ROW ...    run rows or groups of rows, then print their table; a row
                                 waits 60 s for its condition unless limit says otherwise;
                                 `auto` is every row that needs no hands on the pad
  hands ROW COMMAND              run a shell command at the next `do:` line of that row; a
                                 second one is for the row's second `do:` line, and so on;
                                 what the row did not use is dropped when it ends
  done                           the hands have done what a row asked for
  skip                           give up what a row is waiting for
  quit                           stop the server

Rows read the game's state from the bridge's recording while it is written. --record-dir is
a recording folder or a folder of sessions, of which the newest is followed. The recorder
writes twice a second, so what a row sees is up to 0.7 s old. Bridge and script must run on
the same machine, because their times are compared.
"""

import argparse
import asyncio
import contextlib
import itertools
import json
import os
import re
import shlex
import struct
import tempfile
import time
from collections import Counter, defaultdict, deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from string import Formatter

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from neur_automata.models import STANCES
from neur_automata.neuro_text import TEXT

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


class NativeLog:
    """The adapter's log. Its lines have no time, so each gets the time it was read."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.size = 0
        self.partial = b""
        # What was there before this script counts as older than everything else.
        self.first = True
        self.lines: list[tuple[float, str]] = []

    def poll(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        with self.path.open("rb") as file:
            if self.path.stat().st_size < self.size:  # the game has started again
                self.size, self.partial = 0, b""
                self.lines.clear()
            file.seek(self.size)
            data = file.read()
        self.size += len(data)
        *lines, self.partial = (self.partial + data).split(b"\n")
        t = float("-inf") if self.first else time.monotonic()
        self.lines += [(t, line.decode(errors="replace").rstrip("\r")) for line in lines]
        self.first = False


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

    def __init__(
        self, port: int, log: Path, recording: Recording, probe_log: Path | None = None,
        native_log: Path | None = None, slot_file: Path | None = None,
    ):
        self.port = port
        self.recording = recording
        self.probe_log = probe_log
        self.native = NativeLog(native_log)
        self.slot_file = slot_file
        # Shell commands for the `do:` lines of each row.
        self.hands: defaultdict[str, deque[str]] = defaultdict(deque)
        # Seconds by program, from every row that fired one without a charge.
        self.cooldowns: dict[str, float] = {}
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
        self.skip_wait = asyncio.Event()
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

    def probe_presses(self, since: float) -> list[dict] | None:
        """The human's program and Pod-switch presses in the probe log since then."""
        if self.probe_log is None:
            return None
        start = datetime.fromtimestamp(time.time() - time.monotonic() + since, UTC)
        found = []
        with self.probe_log.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if '"human_press"' in line:
                    with contextlib.suppress(ValueError):
                        row = json.loads(line)
                        if datetime.fromisoformat(row["utc"]) >= start:
                            found.append(row)
        return found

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
            elif name == "run":
                return await run_rows(self, words)
            elif name == "hands":
                if len(words) < 2 or words[0].upper() not in ROWS:
                    raise ValueError("needs ROW COMMAND")
                self.hands[words[0].upper()].append(" ".join(words[1:]))
            elif name == "done":
                self.hands_done.set()
            elif name == "skip":
                self.skip_wait.set()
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
            self.native.poll()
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
                path.chmod(0o600)  # `hands` runs what it is sent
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


# Rows -------------------------------------------------------------------------

LIMIT = 60.0  # seconds a row waits for its condition
HANDS = 15.0  # seconds for hands whose work no snapshot shows; `done` ends them sooner
NO_GAME = "no snapshot for 5 s: is the game running, and is --record-dir right?"
LASER, SCANNER = "Laser", "Scanner"
# After these the game may select another Pod by itself.
SWITCHING = ("Blade", "P Shield", "M Shield", "Decoy", "Repair")
MOVING = ("Mirage", "Wave", "Wire", "Missile")
PROGRAM_BUTTON, SWITCH_BUTTONS = 0x10, 0x600


def pod_row(s: dict, pod: str) -> dict:
    return next((row for row in s.get("pods") or () if row["pod"] == pod), {})


def cooled(s: dict) -> bool:
    return s["mode"] == "world" and bool(s["pods"]) and all(
        row["cooldown_left"] == 0 and row["ready"] is not False
        for row in s["pods"] if row["program"]
    )


def rises(rows: list[tuple[float, dict]]) -> list[tuple[float, str, float]]:
    """(time, Pod, seconds) for every cooldown that started: each is a program that fired."""
    found, last = [], {}
    for t, s in rows:
        for row in s.get("pods") or ():
            left = row["cooldown_left"]
            if left is None:
                continue
            if left > last.get(row["pod"], left) + 0.5:
                found.append((t, row["pod"], left))
            last[row["pod"]] = left
    return found


def fire_gaps(rows: list[tuple[float, dict]]) -> list[float]:
    """How long the trigger was let go, for each time while the gun stayed on."""
    gaps, since, frames, waiting = [], None, None, False
    for t, s in rows:
        feedback = s["pod_feedback"]
        if not feedback["firing"]:
            since = frames = None
            continue
        if feedback["fire_frames"] != frames:
            if since is not None and t - since > 0.5 and waiting:
                gaps.append(t - since)
            # A gap counts only after the gun has fired.
            waiting = frames is not None
            since, frames = t, feedback["fire_frames"]
    return gaps


def aimed_by_locked(control: dict, s: dict) -> bool:
    """Whether the control's target is the human's lock-on target, otherwise the nearest of
    the hostiles that the gun can hit."""
    open_to_fire = [e for e in hostiles(s) if e["visible"] is not False and not e["shielded"]]
    if any(e["id"] == s["human_target"] for e in open_to_fire):
        return control["target"] == s["human_target"]
    target = next((e for e in open_to_fire if e["id"] == control["target"]), None)
    return target is not None and target["distance"] <= min(e["distance"] for e in open_to_fire)


def matching(key: str, text: str) -> bool:
    """Whether a message contains this entry of neuro_text.toml, whatever is filled in."""
    pattern = "".join(
        re.escape(literal) + (".*?" if name is not None else "")
        for literal, name, _, _ in Formatter().parse(TEXT[key])
    )
    return re.search(pattern, text) is not None


@dataclass
class Shot:
    """A program of hers that went off at `t`."""

    t: float
    pod: str
    level: int
    before: dict
    cooldowns: dict[str, float]


class Play:
    """What a row can do and wait for, and what it found."""

    def __init__(self, neuro: Neuro, limit: float = LIMIT, name: str = ""):
        self.neuro = neuro
        self.name = name
        self.limit = limit
        self.failed: list[str] = []
        self.seen: list[str] = []
        self.looks: list[str] = []
        self.missed: list[str] = []
        self.checks = 0
        self.gun = False

    # Findings

    def saw(self, text: str) -> None:
        self.neuro.say(f"   {text}")
        self.seen.append(text)

    def check(self, ok: bool, claim: str, evidence: str = "") -> bool:
        self.checks += 1
        text = claim + (f" ({evidence})" if evidence else "")
        self.neuro.say(f"   {'ok ' if ok else 'NOT'} {text}")
        (self.seen if ok else self.failed).append(text)
        return ok

    def look(self, text: str) -> None:
        self.neuro.say(f"   look at the screen: {text}")
        self.looks.append(text)

    async def part(self, name: str, work) -> None:
        """A part of a row that can be skipped alone."""
        try:
            await work
        except Skip as reason:
            self.neuro.say(f"   {name} not run: {reason}")
            self.missed.append(f"{name}: {reason}")

    @property
    def result(self) -> str:
        if self.failed:
            return "Fail"
        if not self.checks and not self.looks:
            return "Skipped"
        return "Look" if self.looks else "Part" if self.missed else "Pass"

    @property
    def text(self) -> str:
        parts = [f"Failed: {text}" for text in self.failed] + self.seen
        parts += [f"Look at the screen: {text}" for text in self.looks]
        parts += [f"Not run: {text}" for text in self.missed]
        return " ".join(part if part[-1] in ".?!" else part + "." for part in parts)

    # The game

    def rows(self, since: float, until: float = float("inf")) -> list[tuple[float, dict]]:
        return [(t, s) for t, s in self.neuro.recording.snapshots if since <= t <= until]

    def controls(self, since: float) -> list[tuple[float, dict]]:
        return [(t, c) for t, c in self.neuro.recording.controls if t >= since]

    def log(self, since: float) -> list[str]:
        """The lines the adapter has logged since then."""
        self.neuro.native.poll()
        return [line for t, line in self.neuro.native.lines if t >= since]

    def logged(self, start: str, since: float, claim: str) -> None:
        """Check that the adapter has logged a line that starts so."""
        if self.neuro.native.path is None:
            self.missed.append(f"{claim}: needs --native-log")
            return
        found = [line for line in self.log(since) if line.startswith(start)]
        self.check(bool(found), claim, found[-1] if found else f"no line \"{start} …\"")

    async def back(self) -> dict:
        """Wait until the Pod is Neuro's in play."""
        return (await self.until("Neuro's Pod in play", lambda s: s["mode"] == "world"
                                 and s["pod_feedback"]["controlled"]))[1]

    async def now(self) -> dict:
        """The game as it is now, which takes the recorder up to 0.7 s to write."""
        asked = time.monotonic()
        while time.monotonic() < asked + 5:
            newest = self.neuro.recording.snapshots
            if newest and newest[-1][0] >= asked:
                return newest[-1][1]
            await asyncio.sleep(0.05)
        raise Skip(NO_GAME)

    async def until(
        self, what: str, test: Callable[[dict], object], seconds: float | None = None,
        *, since: float | None = None, must: bool = True,
    ) -> tuple[float, dict] | None:
        """The first snapshot from `since` (now) on that passes. Without one the row is
        skipped, or with must=False gets None."""
        seconds = self.limit if seconds is None else seconds
        if since is None:
            await self.now()
            since = self.neuro.recording.snapshots[-1][0]
        # The recorder's delay does not count against the time limit.
        end, passed, told = time.monotonic() + seconds + 0.7, since, False
        self.neuro.skip_wait.clear()
        while True:
            for t, s in self.rows(passed):
                if test(s):
                    return t, s
                passed = t
            if self.neuro.skip_wait.is_set():
                raise Skip(f"{what}: skipped by hand")
            if time.monotonic() >= end:
                break
            if must and not told and time.monotonic() > end - seconds + 1:
                self.neuro.say(f"   waiting for: {what}")
                told = True
            await asyncio.sleep(0.05)
        if not self.rows(since):
            raise Skip(NO_GAME)
        if must:
            raise Skip(f"{what} did not come within {seconds:.0f} s")
        return None

    async def near(self, within: float = 80) -> dict:
        return (await self.until(
            f"a hostile within {within:.0f} m",
            lambda s: s["mode"] == "world"
            and any(e["visible"] is not False for e in hostiles(s, within)),
        ))[1]

    async def ready(self, program: str) -> dict:
        """Wait until this program can fire, with something to aim at for the Laser."""
        if all(row["program"] != program for row in (await self.now())["pods"] or ()):
            raise Skip(f"{program} is not equipped")
        _, s = await self.until(f"{program} ready", lambda s: s["mode"] == "world" and any(
            row["program"] == program and row["ready"] for row in s["pods"] or ()
        ))
        return await self.near() if program == LASER else s

    # Her actions and what she hears

    async def act(self, name: str, **data) -> tuple[float, bool, str]:
        """(time, success, message)"""
        at = time.monotonic()
        if name == "pod_target" or data == {"on": True} and name == "pod_fire":
            self.gun = True
        result = await self.neuro.act(name, data or None)
        return at, result["success"], result.get("message") or ""

    async def charge(self, program: str) -> tuple[float, int]:
        """Start a charge to level 2; returns when, and the last program's number before it."""
        nonce = (await self.now())["pod_feedback"]["program_nonce"]
        at, accepted, message = await self.act("pod_program", program=program, charge=2)
        if not accepted:
            raise Skip(message)
        return at, nonce

    def heard(self, key: str, since: float) -> list[str]:
        """The context messages since then that hold this entry of neuro_text.toml."""
        return [data["message"] for t, command, data in self.neuro.heard
                if t >= since and command == "context" and matching(key, data["message"])]

    async def fire(self, program: str = "", charge: int = 0) -> Shot | None:
        """Fire a program with pod_program; None when it did not go off, which is a failure."""
        name = program or "the missile burst"
        before = await self.now()
        nonce = before["pod_feedback"]["program_nonce"]
        data = ({"program": program} if program else {}) | ({"charge": charge} if charge else {})
        at, accepted, message = await self.act("pod_program", **data)
        if not accepted:
            self.check(False, f"{name} was accepted", message)
            return None
        answered = await self.until(
            f"the answer for {name}",
            lambda s: s["pod_feedback"]["program_nonce"] != nonce
            and s["pod_feedback"]["program_status"] in ("activated", "rejected"),
            15, since=at, must=False,
        )
        if answered is None:
            self.check(False, f"{name} fired", "no answer from the adapter in 15 s")
            return None
        feedback = answered[1]["pod_feedback"]
        if feedback["program_status"] == "rejected":
            self.check(False, f"{name} fired", feedback["program_reason"])
            return None
        asked = next((c for t, c in self.controls(at) if c["program_nonce"]), {})
        await asyncio.sleep(1.5)
        await self.now()
        cooldowns = {pod: left for _, pod, left in rises(self.rows(at - 1))}
        shot = Shot(answered[0], asked.get("program_pod") or "", feedback["program_charge"], before,
                    cooldowns)
        self.checks += 1
        self.saw(f"{name}{f' on Pod {shot.pod}' if shot.pod else ''} fired at level {shot.level}"
                 + "".join(f", Pod {p} {left:.1f} s cooldown" for p, left in cooldowns.items()))
        if program and shot.level == 0 and shot.pod in cooldowns:
            self.neuro.cooldowns[program] = cooldowns[shot.pod]
        return shot

    async def select(self, pod: str) -> tuple[float, str]:
        """Select a Pod; returns when she asked and the result's text."""
        at, accepted, message = await self.act("pod_switch", pod=pod)
        came = await self.until(
            f"Pod {pod}", lambda s: s["pod"] == pod, 4, since=at, must=False
        ) if accepted else None
        self.check(came is not None, f"Pod {pod} came out",
                   f"{max(0.0, came[0] - at):.1f} s" if came else message)
        return at, message

    # The human

    async def tell(self, instruction: str) -> asyncio.subprocess.Process | None:
        """Print what the hands are to do, and start the command that does it, if one was given."""
        self.neuro.note(f"do: {instruction}")
        commands = self.neuro.hands[self.name]
        if not commands:
            return None
        command = commands.popleft()
        self.neuro.say(f"   $ {command}")
        return await asyncio.create_subprocess_shell(command)

    async def do(
        self, instruction: str, seconds: float = HANDS,
        shows: Callable[[dict], object] | None = None,
    ) -> tuple[float, dict]:
        """Tell the hands what to do, and wait until the game shows it or the time is over."""
        self.neuro.hands_done.clear()
        at = time.monotonic()
        command = await self.tell(instruction)
        if shows is not None:
            return await self.until(f"the hands ({instruction})", shows, since=at)
        with contextlib.suppress(TimeoutError):
            if command is not None:
                await asyncio.wait_for(command.wait(), self.limit)
            else:
                await asyncio.wait_for(self.neuro.hands_done.wait(), seconds)
        await self.now()
        return at, self.neuro.recording.snapshots[-1][1]

    def presses(self, since: float) -> None:
        """Check from the probe log that no program or switch press reached the game."""
        found = self.neuro.probe_presses(since)
        if found is None:
            self.look("the buttons were really pressed (no --probe-log to show it)")
            return
        pressed = [int(row["pressed"], 16) for row in found]
        for button, name in ((PROGRAM_BUTTON, "program"), (SWITCH_BUTTONS, "Pod-switch")):
            if not any(word & button for word in pressed):
                self.missed.append(f"the probe log has no {name} press")
        if pressed:
            through = [row for row in found if int(row["reached"], 16)]
            self.check(not through, "no program or switch press reached the game",
                       f"{len(pressed)} presses in the probe log")


@dataclass
class Row:
    title: str
    run: Callable[[Play], Awaitable[None]]
    hands: bool


ROWS: dict[str, Row] = {}


def row(name: str, title: str, *, hands: bool = False):
    def add(run):
        ROWS[name] = Row(title, run, hands)
        return run
    return add


def by_ease(program: str) -> tuple:
    """Programs that change the least come first, for rows that take any."""
    return program in SWITCHING, program in MOVING, program == LASER


def equipped(s: dict) -> list[str]:
    return sorted({p["program"] for p in s["pods"] or () if p["program"]}, key=by_ease)


@row("D1", "pod_switch to each Pod, and to the one that is out")
async def switch_pods(play: Play) -> None:
    _, s = await play.until("play with several Pods",
                            lambda s: s["mode"] == "world" and len(s["pods"] or ()) > 1)
    owned = [p["pod"] for p in s["pods"]]
    at = owned.index(s["pod"])
    start = time.monotonic()
    for pod in owned[at + 1:] + owned[:at + 1]:
        await play.select(pod)
        await asyncio.sleep(0.5)
    out = owned[at]
    _, accepted, message = await play.act("pod_switch", pod=out)
    play.check(accepted and matching("results.pod_switch.already", message),
               f"The result for Pod {out}, which is out, says so", message.split(".")[0])
    await asyncio.sleep(2.5)
    more = play.heard("context.pod_switched", start) + play.heard("context.pod_not_switched", start)
    play.check(not more, "She heard nothing more about the switches", " / ".join(more))


@row("D2", "pod_switch while the human holds lock-on", hands=True)
async def switch_locked(play: Play) -> None:
    s = await play.near()
    if len(s["pods"] or ()) < 2:
        raise Skip("only one Pod")

    async def hold(seconds: int, switches: bool) -> None:
        await play.until("no lock-on", lambda s: not s["human_target"])
        _, s = await play.do(f"hold lock-on on a hostile for {seconds} s, once",
                             shows=lambda s: s["human_target"])
        pod = next(p["pod"] for p in s["pods"] if p["pod"] != s["pod"])
        at, _, message = await play.act("pod_switch", pod=pod)
        await asyncio.sleep(seconds + 3)
        await play.now()
        switched = next((t for t, s in play.rows(at) if s["pod"] == pod), None)
        let_go = next((t for t, s in play.rows(at) if not s["human_target"]), None)
        told = play.heard("context.pod_not_switched", at)
        times = (f"lock-on until {let_go - at:.1f} s" if let_go else "lock-on never let go") + (
            f", switch at {switched - at:.1f} s" if switched else ", no switch")
        if switches:
            play.check(bool(switched and let_go and switched >= let_go - 0.2) and not told,
                       "Held briefly, the switch came after the release", times)
        else:
            play.check(switched is None and len(told) == 1,
                       "Held on, no switch came and she was told once", "; ".join([times, *told]))

    await play.part("a short hold", hold(2, True))
    await play.part("a long hold", hold(5, False))


@row("D3", "pod_program on a Pod that is not out")
async def program_elsewhere(play: Play) -> None:
    def candidates(s: dict) -> list[str]:
        out = pod_row(s, s["pod"]).get("program")
        return sorted((p["program"] for p in s["pods"] or () if p["program"] and p["ready"]
                       and p["program"] != out and (p["program"] != LASER or hostiles(s))),
                      key=by_ease)

    _, s = await play.until("a ready program on a Pod that is not out",
                            lambda s: s["mode"] == "world" and candidates(s))
    out = s["pod"]
    program = candidates(s)[0]
    shot = await play.fire(program)
    if shot is None:
        return
    play.check(any(s["pod"] == shot.pod for _, s in play.rows(shot.t - 2)) and shot.pod != out,
               f"Pod {shot.pod} came out", f"it was Pod {out}")
    play.check(set(shot.cooldowns) == {shot.pod}, "Nothing else fired",
               f"cooldowns started: {', '.join(shot.cooldowns) or 'none'}")


@row("D4", "The same program on two Pods, one cooling down")
async def program_twice(play: Play) -> None:
    s = await play.now()
    carried = Counter(p["program"] for p in s["pods"] or () if p["program"])
    program = next((name for name, count in carried.items() if count > 1), None)
    if program is None:
        raise Skip("no program is on two Pods; equip one twice")
    await play.until("both ready", cooled)
    if program == LASER:
        await play.near()
    first = await play.fire(program)
    if first is None:
        return
    await play.until(f"{program} ready on the other Pod", lambda s: any(
        p["program"] == program and p["ready"] and p["pod"] != first.pod for p in s["pods"]
    ), 10)
    left = pod_row(await play.now(), first.pod)["cooldown_left"]
    second = await play.fire(program)
    if second is not None:
        play.check(second.pod != first.pod and set(second.cooldowns) == {second.pod},
                   f"The ready Pod {second.pod} fired", f"Pod {first.pod} had {left} s left")


@row("D5", "pod_program with charge 1, with 2, and with 2 while a Pod cools down")
async def charge_programs(play: Play) -> None:
    s = await play.now()
    names = [name for name in equipped(s) if name != SCANNER]
    if len(s["pods"] or ()) < 2 or not names:
        raise Skip("needs two Pods and a program that can be charged")
    # The Laser answers the most, if there is something to aim it at.
    program = names[0]
    if LASER in names and (len(names) == 1 or hostiles(s)):
        program = LASER

    async def charged(charge: int, cool: bool = False) -> None:
        await play.until("every Pod ready", cooled)
        if cool:
            other = next((n for n in equipped(await play.now())
                          if n != program and (n != LASER or hostiles(s))), None)
            if other is None or await play.fire(other) is None:
                raise Skip("no other program to put a Pod on cooldown with")
        await play.ready(program)
        shot = await play.fire(program, charge)
        if shot is None:
            return
        free = sum(p["cooldown_left"] == 0 and p["ready"] is not False
                   for p in shot.before["pods"] if p["pod"] != shot.pod)
        level = min(charge, free)
        play.check(shot.level == level,
                   f"Charge {charge} with {free} other Pods ready reached level {level}",
                   f"level {shot.level}")
        play.check(len(shot.cooldowns) == level + 1, f"{level + 1} Pods took part",
                   ", ".join(f"{pod} {left:.1f} s" for pod, left in shot.cooldowns.items()))

    await play.part("charge 1", charged(1))
    await play.part("charge 2", charged(2))
    await play.part("charge 2 with a Pod on cooldown", charged(2, cool=True))
    if program == LASER and play.checks:
        play.look("whether every beam of the charged Laser went to her target, also one that is "
                  "not in front of the android")


@row("D6", "Another target while the Laser charges, and a pause while a program charges",
     hands=True)
async def charge_disturbed(play: Play) -> None:
    async def retarget() -> None:
        await play.ready(LASER)
        await play.until("every Pod ready", cooled)
        await play.until("two hostiles", lambda s: len(hostiles(s)) > 1)
        _, _, status = await play.act("pod_status")
        listed = status.partition(TEXT["status.hostiles"])[2].partition(TEXT["status.not_hostile"])
        names = re.findall(r"^- .*?\[([^]]+)\]", listed[0], re.M)
        if len(names) < 2:
            raise Skip("pod_status lists fewer than two hostiles with IDs")
        await play.act("pod_target", target=names[0])
        shot = asyncio.create_task(play.fire(LASER, 2))
        await asyncio.sleep(2)
        at, _, _ = await play.act("pod_target", target=names[1])
        await play.act("pod_fire", on=False)
        if await shot is not None:
            targets = [c["target"] for t, c in play.controls(at - 1.5) if c["program_nonce"]]
            play.check(bool(targets) and len(set(targets)) == 2,
                       f"The Laser's target changed from {names[0]} to {names[1]} while it charged")
            play.look(f"whether the charged Laser hit {names[1]}")

    async def pause() -> None:
        _, s = await play.until("every Pod ready", cooled)
        name = next((n for n in equipped(s) if n not in (LASER, SCANNER)), None)
        if name is None:
            raise Skip("no program besides the Laser and the Scanner")
        at, nonce = await play.charge(name)
        await play.do("open the pause menu within 3 s and close it again",
                      shows=lambda s: s["mode"] != "world")
        await play.until("play after the pause", lambda s: s["mode"] == "world")
        await asyncio.sleep(4)
        feedback = (await play.now())["pod_feedback"]
        fired = feedback["program_nonce"] != nonce and feedback["program_status"] == "activated"
        told = play.heard("context.program.failed_because", at)
        play.check(fired != bool(told),
                   f"{name} {'fired and she heard nothing' if fired else 'failed and she was told'}"
                   " after the pause", "; ".join([f"level {feedback['program_charge']}", *told]))

    await play.part("another target", retarget())
    await play.part("a pause", pause())


async def fire_each(play: Play, programs: Iterable[str], then=None) -> None:
    carried = equipped(await play.now())
    for program in programs:
        if program not in carried:
            play.missed.append(f"{program}: not equipped")
            continue

        async def one(program=program) -> None:
            await play.ready(program)
            shot = await play.fire(program)
            if shot is not None and then is not None:
                await then(program, shot)

        await play.part(program, one())


@row("D7", "Whether the game selects another Pod after Blade, a shield, Decoy or Repair")
async def own_switch(play: Play) -> None:
    async def then(program: str, shot: Shot) -> None:
        # A fight update waits up to 5 s for the next message.
        await asyncio.sleep(6)
        await play.now()
        if not any(s["pod"] == shot.pod for _, s in play.rows(shot.t - 2)):
            raise Skip(f"no snapshot shows Pod {shot.pod} out")
        # The shot itself selected its Pod, so any other one is the game's doing.
        after = next((s["pod"] for _, s in play.rows(shot.t) if s["pod"] not in ("", shot.pod)),
                     None)
        switched = after is not None
        told = play.heard("context.pod_switched", shot.t)
        play.check(len(told) == int(switched),
                   f"After {program} the game " + (f"selected Pod {after} and she was told once"
                                                   if switched else "kept the Pod"),
                   f"{len(told)} messages")

    await fire_each(play, SWITCHING, then)


@row("D8", "Mirage, Wave, Wire, Missile and Scanner")
async def moving_programs(play: Play) -> None:
    await fire_each(play, (*MOVING, SCANNER))
    if play.checks:
        play.look("each program went off, and Mirage, Wave, Wire and Missile moved the android")


@row("D9", "A program changed in the menu before pod_program fires it", hands=True)
async def changed_in_menu(play: Play) -> None:
    _, s = await play.until("every Pod ready", cooled)
    name = next((n for n in equipped(s) if n not in (LASER, SCANNER)), None)
    if name is None:
        raise Skip("no program besides the Laser and the Scanner")
    programs = {p["pod"]: p["program"] for p in s["pods"]}
    at, nonce = await play.charge(name)
    await play.do(f"open the menu within 3 s and put another program in place of {name}, "
                  "then close the menu", shows=lambda s: s["mode"] != "world")
    changed, s = await play.until(
        "another program and the menu closed", lambda s: s["mode"] == "world"
        and {p["pod"]: p["program"] for p in s["pods"] or ()} != programs, 120)
    await asyncio.sleep(4)
    feedback = (await play.now())["pod_feedback"]
    fired = rises(play.rows(changed))
    play.check(not fired and not (feedback["program_nonce"] != nonce
                                  and feedback["program_status"] == "activated"),
               "Nothing fired after the menu closed", f"programs fired: {len(fired)}")
    told = play.heard("context.program.failed_because", at)
    play.check(len(told) == 1, "She was told once that it did not fire", "; ".join(told))
    play.missed.append("the same while boarding a flight unit")


@row("D10", "pod_program is registered again after a change in the menu", hands=True)
async def registered_again(play: Play) -> None:
    before = equipped(await play.now())
    at = time.monotonic()
    await play.do("give a Pod a program that no Pod has now, in the menu, and close the menu",
                  shows=lambda s: s["mode"] == "world" and set(equipped(s)) - set(before))
    await asyncio.sleep(3)
    new = set(equipped(await play.now())) - set(before)
    offered = [
        action["schema"]["properties"]["program"]["enum"]
        for t, command, data in play.neuro.heard if t >= at and command == "actions/register"
        for action in data["actions"] if action["name"] == "pod_program"
    ]
    play.check(bool(offered) and new <= set(offered[-1]),
               f"pod_program was registered again with {', '.join(new)}",
               ", ".join(offered[-1]) if offered else "not registered")


@row("D11", "Gun on for 15 s with each Pod")
async def cadence(play: Play) -> None:
    fired = []

    async def hold(pod: str) -> None:
        if (await play.now())["pod"] != pod:
            await play.select(pod)
        await play.near()
        at, _, _ = await play.act("pod_target", target="locked")
        await asyncio.sleep(15)
        await play.act("pod_fire", on=False)
        s = await play.now()
        rows = play.rows(at)
        gaps = fire_gaps(rows)
        frames = s["pod_feedback"]["fire_frames"] - rows[0][1]["pod_feedback"]["fire_frames"]
        if sum(s["pod_feedback"]["firing"] for _, s in rows) < len(rows) / 2:
            raise Skip(f"the gun had a target for less than half of the time ({frames} frames)")
        fired.append(pod)
        play.check(len([gap for gap in gaps if 1.2 <= gap <= 1.9]) >= 2,
                   f"With Pod {pod}, fire stopped at intervals for about 1.5 s",
                   f"{frames} frames of fire, stops of "
                   + (", ".join(f"{gap:.1f}" for gap in gaps) or "none") + " s")

    for pod in [p["pod"] for p in (await play.now())["pods"] or ()]:
        await play.part(f"Pod {pod}", hold(pod))
    if fired:
        play.look("whether the large shot left after each stop and went to her target; without "
                  "stops, whether that Pod is at level 3 or 4")


@row("D12", "M Shield under machine shots, then P Shield under melee hits")
async def shields(play: Play) -> None:
    async def under(program: str, what: str, test: Callable[[dict], object]) -> None:
        await play.ready(program)
        await play.until(what, test)
        shot = await play.fire(program)
        if shot is None:
            return
        await asyncio.sleep(8)
        await play.now()
        rows = play.rows(shot.t)
        hits = []
        for (_, old), (t, new) in itertools.pairwise(rows):
            if (new.get("last_hit") or {}).get("seq") != (old.get("last_hit") or {}).get("seq"):
                by = next((e for e in new["enemies"] if e["id"] == new["last_hit"]["by"]), None)
                hits.append(f"{t - shot.t:.1f} s by "
                            + (f"{by['name']} at {by['distance']:.0f} m" if by else "unknown")
                            + f", {old['player_hp']} to {new['player_hp']} HP")
        orbs = max(s["incoming"]["interceptable"] + s["incoming"]["unstoppable"] for _, s in rows)
        play.saw(f"{program} under {what}: up to {orbs} shots in the air, hits in 9 s: "
                 + ("; ".join(hits) or "none"))
        play.look("M Shield stops shots and lets melee hits through" if program == "M Shield"
                  else "P Shield stops melee hits and lets shots through")

    await play.part("M Shield", under("M Shield", "machine shots in the air", lambda s: (
        s["incoming"]["interceptable"] + s["incoming"]["unstoppable"] > 0)))
    await play.part("P Shield", under("P Shield", "a hostile attacking within 5 m", lambda s: any(
        e["attacking_player"] for e in hostiles(s, 5))))


@row("B1", "The rule bullets while enemy bullets are in the air")
async def bullets(play: Play) -> None:
    at, _, message = await play.act("pod_target", target="bullets")
    play.saw(message)
    first, _ = await play.until("a bullet the gun can shoot down",
                                lambda s: s["incoming"]["interceptable"], since=at)
    await asyncio.sleep(40)
    last = await play.now()
    rows = play.rows(first)
    near = [s["incoming"]["interceptable"] for _, s in rows]
    shot = last["pod_feedback"]["intercept_shots"] - rows[0][1]["pod_feedback"]["intercept_shots"]
    play.check(shot > 0, "The gun shot at the bullets", f"{shot} shots, up to {max(near)} at once")
    # The gun stops a few snapshots after the last bullet has gone.
    stray = [t for i, (t, s) in enumerate(rows) if s["pod_feedback"]["firing"]
             and not any(near[max(0, i - 5):i + 1])]
    play.check(not stray, "It was silent without bullets", f"{len(stray)} snapshots with fire")
    hits = sum((new.get("last_hit") or {}).get("seq") != (old.get("last_hit") or {}).get("seq")
               for (_, old), (_, new) in itertools.pairwise(rows))
    play.saw(f"{hits} hits on the android, {rows[0][1]['player_hp']} to {last['player_hp']} HP; "
             f"purple bullets: up to {max(s['incoming']['unstoppable'] for _, s in rows)}")


@row("D13", "Every equipped program once, for its cooldown")
async def cooldowns(play: Play) -> None:
    known = play.neuro.cooldowns
    carried = equipped(await play.now())
    await fire_each(play, [name for name in carried if name not in known])
    for name in carried:
        if name in known:
            play.check(known[name] > 1, f"{name} has {known[name]:.1f} s")


# The lease


def silent(play: Play, since: float, until: float = float("inf")) -> None:
    held = [t for t, s in play.rows(since, until) if s["pod_feedback"]["native_fire_held"]]
    play.check(not held, "The game read no fire",
               f"held in {len(held)} of {len(play.rows(since, until))} snapshots")


@row("L1", "The human's five buttons while Neuro is connected", hands=True)
async def masked(play: Play) -> None:
    await play.act("pod_fire", on=False)
    await play.until("the gun off", lambda s: s["mode"] == "world"
                     and not s["pod_feedback"]["native_fire_held"])
    before = await play.now()
    at, after = await play.do("press fire, the program button, both Pod-switch inputs and the "
                              "light, one after the other, 1 s each")
    silent(play, at)
    rows = play.rows(at)
    play.check(all(s["pod"] == before["pod"] for _, s in rows), "The Pod stayed the same",
               "seen: " + ", ".join(sorted({s["pod"] for _, s in rows})))
    play.check(not rises(rows), "No program fired", f"programs fired: {len(rises(rows))}")
    changed = sum(s["light_on"] != before["light_on"] for _, s in rows)
    play.check(after["light_on"] == before["light_on"], "The light ended as it was",
               f"different in {changed} of {len(rows)} snapshots")
    play.presses(at)
    play.look("how long the light flickered")


@row("L2", "The human's light button after Neuro's pod_light", hands=True)
async def light_lock(play: Play) -> None:
    for on in (True, False):
        word = "on" if on else "off"
        at, _, _ = await play.act("pod_light", on=on)
        lit = await play.until(f"the light {word}", lambda s, on=on: s["light_on"] == on, 5,
                               since=at, must=False)
        if not play.check(lit is not None, f"Her pod_light switched the light {word}"):
            continue
        at, after = await play.do("press the light button three times, 1 s apart", 10)
        rows = play.rows(at)
        changed = sum(s["light_on"] != on for _, s in rows)
        play.check(after["light_on"] == on and changed <= len(rows) / 10, f"It stayed {word}",
                   f"different in {changed} of {len(rows)} snapshots")
    play.look("the light flickered when the button was pressed, which shows that it was")


@row("L3", "pod_program while the human presses the program button or fire", hands=True)
async def one_shot(play: Play) -> None:
    await play.act("pod_fire", on=False)

    async def during(program: str, button: str) -> None:
        await play.ready(program)
        await play.until("every Pod ready", cooled)
        start, _ = await play.do(f"press {button} twice a second until you are told to stop", 5)
        try:
            if await play.fire(program) is None:
                return
            # The human's presses can keep a Pod cooling down for good, which is a failure.
            await play.until("the end of the cooldown", cooled, 30, must=False)
            await asyncio.sleep(3)
            await play.now()
            fired = rises(play.rows(start))
            play.check(len(fired) == 1, f"{program} fired once while the human pressed {button}, "
                       "also after the cooldown", f"programs fired: {len(fired)}")
        finally:
            await play.tell("stop pressing")
            await asyncio.sleep(2)

    async def menu() -> None:
        await play.until("every Pod ready", cooled)
        await play.do("open a menu or a conversation, and press the program button in the last "
                      "moment before it closes", shows=lambda s: s["mode"] in ("menu", "paused"))
        closed, _ = await play.until("play again", lambda s: s["mode"] == "world")
        await asyncio.sleep(3)
        await play.now()
        play.check(not rises(play.rows(closed - 1)), "The press before the menu closed fired none")

    for program in ("P Shield", LASER):
        await play.part(f"{program}, program button", during(program, "the program button"))
        await play.part(f"{program}, fire", during(program, "fire"))
    await play.part("a closing menu", menu())
    if play.checks:
        play.look("the buttons were pressed all the time")


@row("L4", "pod_fire while the human holds and releases fire", hands=True)
async def fire_held(play: Play) -> None:
    await play.near()
    at, _, _ = await play.act("pod_target", target="locked")
    await play.do("hold fire for 3 s, let go for 2 s, then hold it until you are told", 10)
    rows = play.rows(at + 1)
    asked = {c["based_on_seq"] for t, c in play.controls(at) if c["fire"]}
    due = [s for _, s in rows if s["seq"] in asked]
    firing = sum(s["pod_feedback"]["firing"] for s in due)
    play.check(bool(due) and firing >= 0.9 * len(due), "The gun kept firing at her targets",
               f"{firing} of {len(due)} snapshots")
    off, _, _ = await play.act("pod_fire", on=False)
    await asyncio.sleep(3)
    await play.now()
    silent(play, off + 0.5)
    await play.tell("let go of fire")
    play.look("fire was held when the gun stopped")


@row("L5", "The human's buttons after Neuro or the bridge is gone", hands=True)
async def released(play: Play) -> None:
    await play.until("Neuro's Pod in play", lambda s: s["pod_feedback"]["controlled"])
    at = time.monotonic()
    await play.neuro.drop(float("inf"))
    try:
        free = await play.until("the lease over", lambda s: not s["pod_feedback"]["controlled"],
                                5, since=at + 0.2, must=False)
        play.check(free is not None and free[0] - at < 1.3, "The lease ended within a second",
                   f"{free[0] - at:.1f} s" if free else "")
        before = await play.now()
        start, _ = await play.do("press fire, the program button, both Pod-switch inputs and the "
                                 "light, one after the other, 1 s each")
        rows = play.rows(start)
        play.check(any(s["pod_feedback"]["native_fire_held"] for _, s in rows), "Fire works")
        play.check(bool(rises(rows)), "The program button works")
        play.check(any(s["pod"] != before["pod"] for _, s in rows), "The Pod switch works")
        play.check(any(s["light_on"] != before["light_on"] for _, s in rows),
                   "The light button works")
    finally:
        play.neuro.refuse_until = 0.0
    await play.back()
    await play.do("suspend the bridge with kill -STOP, press the five buttons, then kill -CONT")
    play.look("all five buttons worked within a second of the kill -STOP")


def lost_targets(play: Play, since: float) -> list[tuple[float, str | None]]:
    """(time, next target) each time the enemy she aimed at was gone."""
    rows = {s["seq"]: s for _, s in play.rows(since - 2)}
    found = []
    for (_, old), (t, new) in itertools.pairwise(play.controls(since)):
        s = rows.get(new["based_on_seq"])
        if s and old["target"] and old["target"] != new["target"] and not any(
            e["id"] == old["target"] and e["hp"] > 0 for e in s["enemies"]
        ):
            found.append((t, new["target"]))
    return found


@row("L6", "The human holds fire while Neuro's target dies", hands=True)
async def target_dies(play: Play) -> None:
    await play.near()
    await play.act("pod_target", target="locked")
    await play.act("pod_fire", on=False)
    await play.now()
    start = time.monotonic()
    await play.tell("hold fire until you are told, and kill the nearest machines with the "
                    "sword")
    await play.until("two targets destroyed", lambda s: len(lost_targets(play, start)) >= 2, 120)
    await play.now()
    silent(play, start + 0.5)
    on, _, _ = await play.act("pod_fire", on=True)
    await play.until("a target destroyed with the gun on, and another one left",
                     lambda s: any(new for _, new in lost_targets(play, on)), 120)
    play.check(True, "With the gun on it went to the next target",
               f"{len(lost_targets(play, start))} targets were lost in all")
    await play.tell("let go of fire")
    play.look("fire was held all the time and no shot of the human left")


@row("L7", "The flight unit's guns and missile burst", hands=True)
async def flight(play: Play) -> None:
    await play.until("a flight section", lambda s: s["mode"] == "flight")
    await play.act("pod_fire", on=False)
    await play.now()
    at, _ = await play.do("hold the guns and press the missile burst twice", 8)
    silent(play, at)
    play.check(all(s["program_ready"] for _, s in play.rows(at)), "No burst by the human")
    on, _, _ = await play.act("pod_fire", on=True)
    fired = await play.until("her guns", lambda s: s["pod_feedback"]["firing"], since=on,
                             seconds=10, must=False)
    play.check(fired is not None, "Her pod_fire fires the guns")
    await play.until("the burst ready", lambda s: s["program_ready"])
    await play.fire()
    play.look("the human still steers and melees")


@row("L8", "The human's fire in the hacking game", hands=True)
async def hacking(play: Play) -> None:
    at, _ = await play.do("start a hack with 9S and keep firing in it",
                          shows=lambda s: s["mode"] == "hacking")
    await asyncio.sleep(5)
    await play.now()
    rows = [s for t, s in play.rows(at + 1) if s["mode"] == "hacking"]
    play.check(bool(rows) and not any(s["pod_feedback"]["controlled"] for s in rows),
               "Neuro did not hold the Pod during the hack", f"{len(rows)} snapshots")
    play.look("the human's fire works in the hacking game")


@row("L9", "F8", hands=True)
async def f8(play: Play) -> None:
    await play.until("Neuro's Pod in play", lambda s: s["pod_feedback"]["controlled"])
    at, _ = await play.do("press F8 twice, 2 s apart", 8)
    play.check(all(s["pod_feedback"]["controlled"] for _, s in play.rows(at)
                   if s["mode"] == "world"), "The Pod stayed Neuro's")
    play.look("F8 did nothing")


@row("A1", "Fire by the human before Neuro has given an action", hands=True)
async def no_action(play: Play) -> None:
    await play.near()
    if any(c["fire"] for _, c in play.controls(time.monotonic() - 2)):
        raise Skip("the gun is on; restart the bridge first")
    at, _ = await play.do("hold fire for 5 s", 8)
    silent(play, at)
    play.look("fire was held and nothing happened")


@row("A2", "pod_fire on, then off, then pod_target locked, then Pod B's beam")
async def gun(play: Play) -> None:
    await play.act("pod_target", target="locked")
    await play.act("pod_fire", on=False)
    await play.near()

    async def shoots(action: str, **data) -> None:
        at, _, _ = await play.act(action, **data)
        await asyncio.sleep(5)
        s = await play.now()
        rows = {s["seq"]: s for _, s in play.rows(at)}
        aims = [aimed_by_locked(c, rows[c["based_on_seq"]]) for t, c in play.controls(at + 0.3)
                if c["fire"] and c["based_on_seq"] in rows]
        if not aims:
            raise Skip("no target in reach while the gun was on")
        first = next(iter(rows.values()))
        frames = s["pod_feedback"]["fire_frames"] - first["pod_feedback"]["fire_frames"]
        if s["source"] == "native":
            play.check(frames > 0, "The gun fired", f"{frames} frames")
        play.check(sum(aims) >= 0.9 * len(aims), "It aimed at the lock-on target or the nearest",
                   f"{sum(aims)} of {len(aims)} controls")
        lost = lost_hp([(0, s) for s in rows.values()])
        play.check(lost > 0, f"Pod {s['pod']}'s gun took HP", f"{lost} HP")

    await play.part("pod_fire on", shoots("pod_fire", on=True))
    off, _, _ = await play.act("pod_fire", on=False)
    await asyncio.sleep(2)
    await play.now()
    silent(play, off + 0.5)
    await play.part("pod_target locked", shoots("pod_target", target="locked"))
    if pod_row(await play.now(), "B"):
        await play.select("B")
        await play.part("Pod B's beam", shoots("pod_target", target="locked"))


@row("A3", "The force at under 25% HP", hands=True)
async def critical(play: Play) -> None:
    start = time.monotonic()
    support = ("Repair", "P Shield", "M Shield")
    if not set(support) & set(equipped(await play.now())):
        raise Skip("neither Repair nor a shield is equipped")
    at, _ = await play.do(
        "let the android drop under 25% HP in a fight",
        shows=lambda s: s["mode"] == "world" and s["player_max_hp"] and hostiles(s)
        and 0 < s["player_hp"] < s["player_max_hp"] / 4
        and any(p["program"] in support and p["ready"] for p in s["pods"]))
    await asyncio.sleep(max(0.0, at + 10 - time.monotonic()))
    forces = [data for t, command, data in play.neuro.heard
              if t >= start and command == "actions/force"
              and matching("forces.critical.query", data["query"])]
    play.check(len(forces) == 1, "The force came once", f"{len(forces)} in 10 s")
    if forces:
        play.check({"pod_program", "pod_stand_by"} <= set(forces[0]["action_names"]),
                   "It offers pod_program and pod_stand_by", forces[0]["query"])


# The line on the screen, a peaceful creature and the program kit


SHOWN = "screen line shown: "
LINES = 10
LINE_SECONDS = 5.5  # settled for 2 s, then offered for 1 s, and shown for 3 s
RADIO_SECONDS = 150.0  # how long a radio talk may keep her lines off the screen
RULES = ("bullets", "locked")
# native/programs.hpp, for the programs named in the adapter's log
PROGRAM_IDS = {
    "Laser": 1, "Mirage": 2, "Hammer": 3, "Blade": 4, "Spear": 5, "M Shield": 6, "P Shield": 7,
    "Wave": 8, "Wire": 9, "Decoy": 10, "Slow": 11, "Repair": 12, "Bomb": 15, "Gravity": 19,
    "Volt": 21, "Missile": 22, "Scanner": 24,
}


@row("M1", "Her lines on the screen, one after the other (M1, M2, M6)")
async def screen_lines(play: Play) -> None:
    if play.neuro.native.path is None:
        raise Skip("needs --native-log")
    await play.until("Neuro's Pod in play", lambda s: s["mode"] == "world"
                     and s["pod_feedback"]["controlled"])
    start = time.monotonic()
    came = held_back = 0
    for number in itertools.count():
        rule = RULES[number % len(RULES)]
        at, _, _ = await play.act("pod_target", target=rule)
        due = {TEXT["screen.target"].format(target=TEXT[f"screen.rule.{rule}"])}
        if number == 0:
            due.add(TEXT["screen.gun_on"])  # if that was the rule already
        if number % 5 == 4:
            await play.act("pod_fire", on=False)
            due = {TEXT["screen.gun_off"]}
        await asyncio.sleep(max(0.0, at + LINE_SECONDS - time.monotonic()))
        lines = [line for line in play.log(at) if line.startswith("screen line ")]
        shown = [line.removeprefix(SHOWN) for line in lines if line.startswith(SHOWN)]
        if not shown and time.monotonic() < start + RADIO_SECONDS and any(
            line.endswith((" waits: radio window", " waits: radio call")) for line in lines
        ):
            held_back += 1  # by a radio talk; the next line takes its turn
            continue
        if not play.check(len(shown) == 1 and shown[0] in due, f"Line {came + 1} came once",
                          ", ".join(shown) or "; ".join(lines) or "none"):
            break
        came += 1
        if came == LINES:
            break
    if held_back:
        play.saw(f"A radio talk kept {held_back} more lines off the screen")
    # The one freeze after a line came 2.5 s after it. The light needs a frame of the game.
    await asyncio.sleep(3)
    lit = (await play.now())["light_on"]
    at, _, _ = await play.act("pod_light", on=not lit)
    alive = await play.until("the light", lambda s: s["light_on"] != lit, 5, since=at, must=False)
    play.check(alive is not None, "The game still ran after the last line")
    await play.act("pod_light", on=lit)
    lines = {TEXT["screen.gun_off"], TEXT["screen.gun_on"]} | {
        TEXT["screen.target"].format(target=TEXT[f"screen.rule.{rule}"]) for rule in RULES}
    spoken = [data for t, command, data in play.neuro.heard if t >= start
              and command == "speech/started" and data.get("text") in lines]
    told = [data for t, command, data in play.neuro.heard if t >= start and command == "context"
            and any(line in data["message"] for line in lines)]
    play.check(not spoken and not told, "Neuro was not told her own lines")
    play.look("each line stood where radio subtitles stand, for about 3 s")


@row("T2", "A peaceful creature as her target, then the rule locked (T2, T4)")
async def peaceful(play: Play) -> None:
    def calm(s: dict) -> dict[str, dict]:
        return {e["id"]: e for e in s["enemies"] if e["hostile"] is not True and e["hp"] > 0
                and not e["ally"] and e["targetable"] and e["visible"] is not False
                and e["distance"] <= 20}

    _, s = await play.until("a calm creature within 20 m",
                            lambda s: s["mode"] == "world" and calm(s))
    _, _, status = await play.act("pod_status")
    listed = status.partition(TEXT["status.not_hostile"])[2]
    unfit = (TEXT["status.row.untargetable"], TEXT["status.row.out_of_sight"],
             TEXT["status.row.ally"].format(player=s["player"]))
    names = [found[1] for line in listed.splitlines()
             if (found := re.match(r"- .*?\[([^]]+)\]", line))
             and not any(text in line for text in unfit)]
    if not names:
        raise Skip("pod_status lists no creature that is not hostile")
    at, accepted, message = await play.act("pod_target", target=names[0])
    if not play.check(accepted and matching("results.pod_target.may_start_fight", message),
                      f"{names[0]} was accepted with the warning", message.split(".")[0]):
        return

    def struck(s: dict) -> bool:
        aimed = {c["target"] for t, c in play.controls(at) if c["fire"]}
        return any(e["id"] in aimed and e["hp"] < before.get(e["id"], 0) for e in s["enemies"])

    before = {e["id"]: e["hp"] for e in s["enemies"]}
    hit = await play.until(f"a hit on {names[0]}", struck, 15, since=at, must=False)
    play.check(hit is not None, f"The gun hurt {names[0]}")
    at, _, _ = await play.act("pod_target", target="locked")
    await asyncio.sleep(4)
    await play.now()
    rows = {s["seq"]: s for _, s in play.rows(at)}
    wrong = {e["name"] for t, c in play.controls(at + 0.3)
             for e in rows.get(c["based_on_seq"], {"enemies": []})["enemies"]
             if c["fire"] and e["id"] == c["target"] and e["hostile"] is not True
             and e["hp"] >= before.get(e["id"], 0)}  # one that she has hurt is fair game
    play.check(not wrong, "With the rule locked it left the calm ones alone", ", ".join(wrong))


def offered(play: Play) -> list[str]:
    action = play.neuro.actions.get("pod_program") or {}
    return ((action.get("schema") or {}).get("properties", {}).get("program") or {}).get("enum", [])


def launched(play: Play, program: str, since: float) -> bool:
    """Whether the adapter has logged that the game launched this program for her."""
    return any(re.fullmatch(rf"program {PROGRAM_IDS[program]} nonce=\d+ activated", line)
               for line in play.log(since))


def loadout(s: dict) -> dict[str, str | None]:
    return {p["pod"]: p["program"] for p in s["pods"] or ()}


async def kit_programs(play: Play) -> list[str]:
    """What she can fire that no Pod carries. The Laser, which needs a target, is left out."""
    carried = equipped(await play.now())
    kit = [name for name in offered(play) if name not in carried and name != LASER]
    if not kit:
        raise Skip("nothing to lend: start the bridge with --program-kit")
    return kit


def some_pod_ready(s: dict) -> bool:
    return s["mode"] == "world" and any(
        p["program"] and p["cooldown_left"] == 0 and p["ready"] is not False
        for p in s["pods"] or ())


@row("H1", "Each program of the kit that no Pod carries, the last one charged (H1, H3, H10)")
async def kit(play: Play) -> None:
    names = await kit_programs(play)
    carried = loadout(await play.now())
    for name in names:
        charge = int(name == names[-1])
        await play.until("every Pod ready" if charge else "a Pod ready",
                         cooled if charge else some_pod_ready)
        start = time.monotonic()
        shot = await play.fire(name, charge)
        if shot is None:
            continue
        play.check(shot.level == charge and shot.pod in shot.cooldowns,
                   f"{name} started the cooldown of Pod {shot.pod}")
        if play.neuro.native.path is None:
            play.missed.append(f"which program the game launched for {name}: needs --native-log")
        else:
            play.check(launched(play, name, start), f"The game launched {name} itself")
    play.check(loadout(await play.now()) == carried, "The Pods carry what they did before")
    play.look("the android and the Pods look normal after the last program")


@row("H4", "The menu opened while a kit program charges, and another program equipped there "
     "(H4, H5, D9, D10)", hands=True)
async def kit_menu(play: Play) -> None:
    name = (await kit_programs(play))[0]
    s = await play.now()
    pod = "C" if "C" in loadout(s) else s["pod"]
    if s["pod"] != pod:
        await play.select(pod)
    _, s = await play.until("every Pod ready", cooled)
    carried = loadout(s)
    at, nonce = await play.charge(name)
    await play.until("the charge", lambda s: s["pod_feedback"]["program_nonce"] != nonce
                     and s["pod_feedback"]["program_status"] == "charging", 5, since=at)
    await play.do("open the system menu at once", shows=lambda s: s["mode"] != "world")
    await play.tell(f"take a screenshot of Pod {pod}'s program in the menu, equip the Scanner in "
                    "its place, and close the menu")
    closed, _ = await play.until("the menu closed", lambda s: s["mode"] == "world", 180)
    await play.until("the end of the press", lambda s: s["pod_feedback"]["program_status"]
                     in ("activated", "rejected"), 15, since=closed, must=False)
    await asyncio.sleep(3)
    s = await play.now()
    feedback = s["pod_feedback"]
    fired = feedback["program_nonce"] != nonce and feedback["program_status"] == "activated"
    told = play.heard("context.program.failed_because", at)
    play.check(len(told) == int(not fired),
               f"{name} fired" if fired else f"{name} did not fire and she was told once",
               "; ".join([feedback["program_status"], *told]))
    if fired and play.neuro.native.path is not None:
        play.check(launched(play, name, at), f"The game launched {name} itself")
    # The Pods that took part in hers start to cool down, and no other one.
    cooling = [pod for _, pod, _ in rises(play.rows(at))]
    play.check(len(cooling) == (feedback["program_charge"] + 1 if fired else 0),
               "The human's program did not go off",
               f"cooldowns started: {', '.join(cooling) or 'none'}")
    now = loadout(s)
    if now == carried:
        play.missed.append("another program in the menu: the Pods carry what they did before")
    else:
        play.check(now[pod] is not None and now[pod] not in (carried[pod], name)
                   and now[pod] in offered(play),
                   f"Pod {pod} carries what the human chose, and she is offered it",
                   f"{now[pod]}")
    play.look(f"the menu showed {carried[pod]} on Pod {pod}, and the charge's sound and effect "
              "ended with the press")


@row("H6", "The bridge killed while a kit program charges, and started again (H6, H2, L5)",
     hands=True)
async def kit_killed(play: Play) -> None:
    name = (await kit_programs(play))[0]
    _, s = await play.until("every Pod ready", cooled)
    carried = loadout(s)
    at, nonce = await play.charge(name)
    await play.until("the charge", lambda s: s["pod_feedback"]["program_nonce"] != nonce
                     and s["pod_feedback"]["program_status"] == "charging", 5, since=at)
    await play.tell("kill -9 the bridge at once")
    end = time.monotonic() + play.limit
    while play.neuro.ws is not None:
        if time.monotonic() > end:
            raise Skip("the bridge was not killed")
        await asyncio.sleep(0.05)
    if play.neuro.native.path is None:
        play.missed.append("the end of the press: needs --native-log")
    else:
        end, dropped, fired = time.monotonic() + 5, False, False
        while not (dropped or fired) and time.monotonic() < end:
            await asyncio.sleep(0.1)
            dropped = "program kit: latch cleared" in play.log(at)
            fired = launched(play, name, at)
        play.check(dropped or fired, f"{name} was launched or dropped",
                   "launched" if fired else "dropped" if dropped else "neither in the log for 5 s")
    pressed = time.monotonic()
    await play.tell("press the program button and fire, then start the bridge again with the same "
                    "options")
    _, s = await play.until("the bridge back", lambda s: s["mode"] == "world"
                            and s["pod_feedback"]["controlled"], 180, since=pressed)
    play.check(loadout(s) == carried, "The Pods carry what they did before")
    presses = play.neuro.probe_presses(pressed)
    if presses is None:
        play.missed.append("the human's program button without the bridge: needs --probe-log")
    else:
        play.check(any(int(row["reached"], 16) & PROGRAM_BUTTON for row in presses),
                   "The human's program button reached the game without the bridge")
    # That the press reached the game does not show that the game acts on it.
    free = await play.until("every Pod ready", cooled, 2 * play.limit, must=False)
    if not play.check(free is not None, "Every Pod got ready again, so no press is stuck"):
        return
    s = free[1]
    if pod_row(s, s["pod"])["program"] in (None, "", SCANNER):
        await play.select(next(p["pod"] for p in s["pods"] if p["program"] not in
                               (None, "", SCANNER)))
    await play.neuro.drop(float("inf"))
    try:
        await play.until("the lease over", lambda s: not s["pod_feedback"]["controlled"], 5)
        start = time.monotonic()
        await play.tell("press the program button")
        # From a snapshot before the press on, or the start of the cooldown is not seen.
        went = await play.until("a cooldown", lambda s: rises(play.rows(start - 0.5)),
                                since=start, must=False)
        play.check(went is not None, "The human's program button fires a program")
    finally:
        play.neuro.refuse_until = 0.0
    await play.back()
    play.look("the human's program went off and not the kit's, and the charge's sound ended")


@row("Q1", "The Scanner, until it stops by itself (Q1, Q8)")
async def scan(play: Play) -> None:
    await play.act("pod_fire", on=False)
    await play.ready(SCANNER)
    at, accepted, message = await play.act("pod_program", program=SCANNER)
    if not play.check(accepted, "The Scanner was accepted", message.split(".")[0]):
        return
    began = await play.until("the search", lambda s: s["scan"], 10, since=at, must=False)
    if not play.check(began is not None, "The search started"):
        return
    over, _ = await play.until("the end of the search", lambda s: not s["scan"], 30,
                               since=began[0])
    seconds = over - began[0]
    play.check(17 <= seconds <= 22, "It stopped by itself after about 20 s", f"{seconds:.1f} s")
    await asyncio.sleep(2)
    await play.now()
    found = max(s["scan"]["hidden_items"] for _, s in play.rows(at, over) if s["scan"])
    told = [text for key in ("none", "one", "many")
            for text in play.heard(f"context.scan.{key}", at)]
    play.check(len(told) == 1 and (str(found) in told[0] if found else True),
               f"She was told once of {found} items", "; ".join(told))
    left = [left for _, _, left in rises(play.rows(over - 1))]
    play.check(not left, "It had no cooldown", ", ".join(f"{value:.1f} s" for value in left))


# Fights


@row("N1", "What the Laser did to a hostile, with the gun off and the human's hands off (N1, N2)")
async def outcome(play: Play) -> None:
    await play.act("pod_fire", on=False)
    await play.ready(LASER)
    shot = await play.fire(LASER)
    if shot is None:
        return
    told, end = [], time.monotonic() + 12
    while not told and time.monotonic() < end:
        await asyncio.sleep(0.5)
        told = [text for key in ("hit", "destroyed", "destroyed_and_hit")
                for text in play.heard(f"context.program_outcome.{key}", shot.t - 1)
                if LASER in text]
    await play.now()
    rows = play.rows(shot.t - 1)
    hit = {e["name"] for _, s in rows for e in s["enemies"] if e["program_hit"] == LASER}
    kills = {kill["id"] for _, s in rows for kill in s["kills"] if kill["program"] == LASER}
    play.check(bool(hit or kills), "The game recorded the Laser's hit",
               f"hit: {', '.join(hit) or 'none'}; destroyed: {len(kills)}")
    play.check(bool(told), "She was told what it did", " / ".join(told))


@row("F3", "A taunt with the gun on, and another at once (F3, F4, F5)")
async def taunt(play: Play) -> None:
    await play.near(15)
    await play.act("pod_target", target="locked")
    before = await play.now()
    nonce = before["pod_feedback"]["taunt_nonce"]
    at, accepted, message = await play.act("pod_taunt")
    if not play.check(accepted, "The taunt was accepted", message.split(".")[0]):
        return
    done, s = await play.until("the last flash", lambda s: s["pod_feedback"]["taunt_nonce"] != nonce
                               and s["pod_feedback"]["taunt_status"] in ("activated", "rejected"),
                               12, since=at)
    play.check(s["pod_feedback"]["taunt_status"] == "activated", "The light flashed",
               s["pod_feedback"]["taunt_reason"])
    _, again, answer = await play.act("pod_taunt")
    await asyncio.sleep(2)
    s = await play.now()
    taken = {e["id"]: e["taunt_multiplier"] for _, s in play.rows(at, done + 2)
             for e in s["enemies"] if (e["taunt_left"] or 0) > 13}
    told = [text for key in ("one", "many") for text in play.heard(f"context.taunt.took.{key}", at)]
    counted = sum(int(re.search(r"Taunted (\d+)", text)[1]) for text in told)
    play.check(bool(taken) and counted == len(taken), "The machines taunted are those she was "
               "told of", f"{len(taken)} in the snapshots with factors "
               f"{sorted(set(taken.values()), key=str)}; told: {' / '.join(told) or 'nothing'}")
    play.saw(f"The second taunt was {'accepted' if again else 'refused'}: {answer.split('.')[0]}")
    if not again:
        play.check(s["light_on"] == before["light_on"], "The light ended as it was")


def lost_hp(rows: list[tuple[float, dict]]) -> int:
    """The HP that hostiles near the android lost, whoever took it."""
    lost = 0
    for (_, old), (_, new) in itertools.pairwise(rows):
        left = {e["id"]: e["hp"] for e in new["enemies"]}
        gone = {kill["id"] for kill in new["kills"]}
        for enemy in hostiles(old, 30):
            after = left.get(enemy["id"], 0 if enemy["id"] in gone else enemy["hp"])
            lost += max(0, enemy["hp"] - after)
    return lost


@row("P2", "The partner on Passive, Aggressive and Passive again, hands off (P1, P2, P3)")
async def partner(play: Play) -> None:
    _, s = await play.until("a partner", lambda s: s["mode"] == "world" and s["partner"])
    if "partner_stance" not in play.neuro.actions:
        play.check(False, "partner_stance is offered while there is a partner")
        return
    setting = s["partner"]["stance_setting"]
    await play.act("pod_fire", on=False)
    start, _, _ = await play.act("partner_stance", stance="Passive")
    await play.near(20)
    await asyncio.sleep(4)  # an attack that is under way goes on
    quiet = time.monotonic()
    await asyncio.sleep(8)
    s = await play.now()
    if not hostiles(s, 30):
        raise Skip("no hostile stayed near the partner")
    lost = lost_hp(play.rows(quiet))
    play.check(lost == 0, "On Passive the partner hurt nothing for 8 s", f"{lost} HP")
    at, _, _ = await play.act("partner_stance", stance="Aggressive")
    hurt = await play.until("a hit by the partner", lambda s: lost_hp(play.rows(at)) > 0, 25,
                            since=at, must=False)
    play.check(hurt is not None, "On Aggressive the partner attacked",
               f"after {hurt[0] - at:.1f} s" if hurt else "")
    await play.act("partner_stance", stance="Passive")
    s = await play.now()
    play.check(bool(s["partner"]) and s["partner"]["stance_setting"] == setting,
               "The human's setting stayed", f"{setting}")
    play.logged("partner stance of Neuro's: Aggressive", start, "The adapter took the style over")


@row("P4", "Settings with her combat style active, and the switch to Hard (P4, P6, P7)", hands=True)
async def settings(play: Play) -> None:
    began = time.time()
    s = await play.now()
    mate = s["partner"]
    if mate is None:
        play.missed.append("the combat style: no partner")
    else:
        # Any style but the human's, so that a leak into the setting shows.
        style = "Cautious" if mate["stance_setting"] == "Passive" else "Passive"
        await play.act("partner_stance", stance=style)
    if s["difficulty"] not in ("hard", "very_hard") or mate is not None:
        await play.do("open Settings, take a screenshot of Partner NPC Combat Style, set the "
                      "difficulty to Hard and self-destruct to on, and close it",
                      shows=lambda s: s["mode"] != "world")
        _, s = await play.until("play on Hard", lambda s: s["mode"] == "world"
                                and s["difficulty"] in ("hard", "very_hard"), 180)
    if mate is not None:
        play.check(bool(s["partner"])
                   and s["partner"]["stance_setting"] == mate["stance_setting"],
                   "Settings left the human's combat style", mate["stance_setting"])
        if play.neuro.slot_file is None:
            play.missed.append("the combat style in the save: needs --slot-file")
        elif play.neuro.slot_file.stat().st_mtime < began:
            play.missed.append("the combat style in the save: Settings did not write the slot file")
        else:
            saved, = struct.unpack_from("<i", play.neuro.slot_file.read_bytes(), 0x39744)
            play.check(saved == STANCES.index(mate["stance_setting"]),
                       "The slot file holds the human's combat style", f"{saved}")
        play.look(f"Settings showed {mate['stance_setting']} as the combat style")


@row("G10", "Lock-on on Hard, with Neuro and without (G10, G11)", hands=True)
async def lock_on_hard(play: Play) -> None:
    s = await play.near()
    if s["difficulty"] not in ("hard", "very_hard"):
        raise Skip("the difficulty is not Hard")
    start = time.monotonic()
    # The game itself drops a lock when something stands between the camera and the
    # target for 2 seconds.
    await play.tell("hold lock-on on a hostile in full view until you are told")
    try:
        locked = await play.until("the lock", lambda s: s["human_target"], since=start, must=False)
        await asyncio.sleep(3)
        await play.now()
        held = [bool(s["human_target"]) for _, s in play.rows(locked[0])] if locked else []
        if play.check(bool(held) and sum(held) >= 0.9 * len(held), "On Hard the lock held",
                      f"{sum(held)} of {len(held)} snapshots" if locked else "it never took"):
            at = time.monotonic()
            await play.neuro.drop(5)
            await asyncio.sleep(4)
            await play.now()
            after = [bool(s["human_target"]) for _, s in play.rows(at + 1.5)]
            play.check(bool(after) and not any(after),
                       "Without Neuro the lock dropped and stayed off",
                       f"locked in {sum(after)} of {len(after)} snapshots")
            play.logged("lock-on on Hard put back", at, "The game's own test is back")
    finally:
        await play.tell("let go of lock-on")
    await play.back()


@row("G3", "Neuro gone during the countdown of her self-destruct")
async def destruct_dropped(play: Play) -> None:
    before = await play.back()
    at, accepted, message = await play.act("self_destruct")
    if not accepted:
        raise Skip(message)
    await play.until("the countdown", lambda s: s["player_action"] == "self_destruct", 5, since=at)
    await play.neuro.drop(2)
    await asyncio.sleep(3)
    await play.back()
    await asyncio.sleep(3)
    s = await play.now()
    rows = play.rows(at)
    exploded = any(s["player_action"] == "self_destruct_final"
                   or s["pod_feedback"]["self_destruct_status"] in ("committed", "activated")
                   for _, s in rows)
    play.check(not exploded and s["player_hp"] > 1, "The countdown stopped, and none started by "
               "itself later", f"{before['player_hp']} to {s['player_hp']} HP")


@row("G1", "Her self-destruct, another at once, then a recovery item twice "
     "(G1, G2, E1, E3, E8, A3)")
async def destruct(play: Play) -> None:
    before = await play.back()
    nonce = before["pod_feedback"]["self_destruct_nonce"]
    near = len(hostiles(before, 10))
    at, accepted, message = await play.act("self_destruct")
    if not play.check(accepted, "self_destruct was accepted", message.split(".")[0]):
        return
    _, s = await play.until(
        "the end of her self-destruct", lambda s: s["pod_feedback"]["self_destruct_nonce"] != nonce
        and s["pod_feedback"]["self_destruct_status"] in ("activated", "rejected"), 15, since=at)
    if not play.check(s["pod_feedback"]["self_destruct_status"] == "activated", "It went off",
                      s["pod_feedback"]["self_destruct_reason"]):
        return
    done, s = await play.until("the android back in control",
                               lambda s: s["mode"] == "world" and not s["player_action"], 10)
    lowest = min(s["player_hp"] for _, s in play.rows(at) if s["player_hp"] is not None)
    play.check(lowest == 1, "It left 1 HP", f"lowest {lowest}, {near} hostiles within 10 m before")
    play.check(not play.heard("context.self_destruct.human", at), "It was not told as the human's")
    _, again, message = await play.act("self_destruct")
    play.check(not again and matching("results.self_destruct.cooling", message),
               "Another one is refused with the time left", message.split(".")[0])
    if hostiles(s):
        await asyncio.sleep(3)
        forces = [data for t, command, data in play.neuro.heard if t >= at
                  and command == "actions/force"
                  and matching("forces.critical.query", data["query"])]
        if forces:
            play.check(len(forces) == 1 and "pod_heal" in forces[0]["action_names"],
                       "The force at under 25% HP came once and offers pod_heal", f"{len(forces)}")
        else:
            play.missed.append("the force at under 25% HP: none came, and it needs a fight")
    else:
        play.missed.append("the force at under 25% HP: no hostile was left")
    s = await play.now()
    nonce = s["pod_feedback"]["heal_nonce"]
    stock = next((count for count in (s["recovery_by_size"] or {}).values() if count), 0)
    healed_at, accepted, message = await play.act("pod_heal")
    if not play.check(accepted, "pod_heal was accepted", message.split(".")[0]):
        return
    play.check(matching("context.heal.used", message), "The result says what it did",
               message.split(". ")[0])
    _, s = await play.until("the recovery item", lambda s: s["pod_feedback"]["heal_nonce"] != nonce
                            and s["pod_feedback"]["heal_status"] in ("activated", "rejected"),
                            5, since=healed_at)
    feedback = s["pod_feedback"]
    play.check(feedback["heal_status"] == "activated"
               and feedback["heal_hp_after"] > feedback["heal_hp_before"], "The item healed",
               feedback["heal_reason"]
               or f"{feedback['heal_hp_before']} to {feedback['heal_hp_after']} HP")
    await asyncio.sleep(2)
    play.check(feedback["heal_left"] == stock - 1, "One item is gone from the stock",
               f"{stock} to {feedback['heal_left']}")
    play.check(not play.heard("context.heal.used", healed_at), "She was not told of it again")
    play.look("the explosion, the notice for the item and its sound came")


# Fishing


@row("R2", "Her reel_in with the line out and the gun on (R1, R2, R8)", hands=True)
async def fish(play: Play) -> None:
    await play.act("pod_target", target="locked")
    cast, _ = await play.do("sit down to fish and cast, then hands off",
                            shows=lambda s: (s["fishing"] or {}).get("phase") == "out")
    at, accepted, message = await play.act("reel_in")
    if not play.check(accepted, "reel_in was accepted", message.split(".")[0]):
        return
    landed, _ = await play.until("the catch", lambda s: (s["fishing"] or {}).get("phase")
                                 in ("landed", "returning", "seated"), 90, since=at)
    await asyncio.sleep(4)
    s = await play.now()
    phases = [phase for phase, _ in itertools.groupby(
        (s["fishing"] or {}).get("phase", "none") for _, s in play.rows(cast))]
    play.check("landed" in phases and "returning" not in phases,
               "The line came in at the bite with a catch on it", ", ".join(phases))
    play.check(phases.count("out") == 1, "The gun neither cast nor reeled in")
    play.check(s["mode"] == "world" and s["pod_feedback"]["controlled"], "The Pod stayed Neuro's")
    told = play.heard("context.fishing.caught", at)
    play.check(len(told) == 1, "She was told once what she reeled in", "; ".join(told))
    play.logged("reel nonce=", at, "The adapter answered her request")
    play.look("the game's line named the same catch")


# Dialogue choices


def choice_of(s: dict) -> tuple[int, str] | None:
    return (s["choice"]["menu"], s["choice"]["hold"]) if s["choice"] else None


async def held_choice(play: Play, after: int = -1) -> dict:
    """The next choice that is Neuro's."""
    _, s = await play.until("a choice that is hers", lambda s: s["choice"]
                            and s["choice"]["menu"] > after and s["choice"]["hold"] == "held")
    return s["choice"]


async def choose(play: Play, choice: dict, option: str) -> None:
    """Give her answer and check that the game takes it."""
    action = play.neuro.actions.get("choose")
    if action is None:
        raise Skip("choose is not registered")
    number = action["schema"]["properties"]["choice_number"]["enum"][0]
    at, accepted, message = await play.act("choose", option=option, choice_number=number)
    if not play.check(accepted, f"Her answer {option} was accepted", message):
        return
    done = await play.until("the confirmed option", lambda s: any(
        line["choice"] and line["menu"] == choice["menu"] for line in s["dialogue"]),
        6, since=at, must=False)
    picked = [line["text"] for line in done[1]["dialogue"]
              if line["choice"] and line["menu"] == choice["menu"]] if done else []
    play.check(picked == [option], f"The game took {option}",
               f"{', '.join(picked) or 'nothing'}" + (f" after {done[0] - at:.1f} s" if done
                                                      else ""))
    play.logged("choice confirmed by=neuro", at, "The adapter confirmed it for her")


@row("J1", "The human's buttons at a choice, her answer, and No to the question after it "
     "(J1, J2, J3)", hands=True)
async def choices(play: Play) -> None:
    choice = await held_choice(play)
    menu = choice["menu"]
    shown = [t for t, s in play.rows(0) if s["choice"] and s["choice"]["menu"] == menu]
    free = [t for t, s in play.rows(0) if choice_of(s) == (menu, "free")]
    play.check(not free or free[-1] - shown[0] < 0.7, "It was held within half a second")
    play.saw(f"\"{choice['question']}\": {', '.join(choice['options'])}")
    at, s = await play.do("press confirm twice, move the cursor, then press cancel twice on the "
                          "last option", 12)
    play.check({choice_of(s) for _, s in play.rows(at)} == {(menu, "held")},
               "No press of the human took or closed the choice")
    cursor = s["choice"]["cursor"] if s["choice"] else None
    # An option away from the cursor, so that the cursor has to move.
    first = next(o for i, o in enumerate(choice["options"]) if i != (cursor or 0))
    await choose(play, choice, first)
    sure = await held_choice(play, menu)
    if "No" not in sure["options"]:
        raise Skip(f"the next choice was \"{sure['question']}\", not a yes or no")
    await choose(play, sure, "No")
    again = await held_choice(play, sure["menu"])
    play.check(again["options"] == choice["options"], "The first question came back as a new one",
               f"menus {menu}, {sure['menu']}, {again['menu']}")
    play.look("the highlight went to her option and stood there for about a second")


@row("J5", "Neuro gone at an open choice, and back")
async def choice_dropped(play: Play) -> None:
    menu = (await held_choice(play))["menu"]
    at = time.monotonic()
    await play.neuro.drop(3)
    free = await play.until("the choice free", lambda s: choice_of(s) == (menu, "free"), 5,
                            since=at + 0.2, must=False)
    play.check(free is not None and free[0] - at < 1.5, "The human had the choice within a second",
               f"{free[0] - at:.1f} s" if free else "")
    await play.until("the choice hers again", lambda s: choice_of(s) == (menu, "held"),
                     since=at + 2)
    await asyncio.sleep(1.5)
    forces = [data for t, command, data in play.neuro.heard if t >= at + 1
              and command == "actions/force" and "choose" in data["action_names"]]
    play.check(len(forces) == 1, "She was asked again once", f"{len(forces)}")


@row("J4", "F8 at an open choice, then the human's confirm", hands=True)
async def choice_taken(play: Play) -> None:
    menu = (await held_choice(play))["menu"]
    at, _ = await play.do("press F8", shows=lambda s: choice_of(s) == (menu, "taken"))
    play.check(True, "F8 gave the human the choice")
    await play.do("pick an option by hand and confirm it",
                  shows=lambda s: not s["choice"] or s["choice"]["menu"] != menu)
    play.logged("choice confirmed by=human", at, "The human's confirm was taken")
    await asyncio.sleep(2)
    told = play.heard("context.choice.taken", at)
    play.check(len(told) == 1, "She was told what the human picked", "; ".join(told))
    await held_choice(play, menu)
    play.check(True, "The next choice is hers again")


# Lines of the adapter's log that say a hook is missing or failed. Lines with game text are none.
FAULT = re.compile(
    r"^(?!dialogue |UI text |compose |choice confirmed ).*"
    r"(hook error|loop error|hooks? unavailable|do not match|mismatch|cannot be changed"
    r"|\bfailed|^program table: .* not written"
    r"|\b(installed|hook|observer|raycast|kit|items|test|screen line|hold)=0\b)")


@row("END", "What the native log and the whole session show (G7, H10)")
async def end(play: Play) -> None:
    if play.neuro.native.path is None:
        play.missed.append("the native log: needs --native-log")
    else:
        lines = play.log(float("-inf"))
        faults = [line for line in lines if FAULT.search(line)]
        play.check(bool(lines) and not faults, "The native log has no fault",
                   "; ".join(dict.fromkeys(faults)) or f"{len(lines)} lines")
        play.saw(f"{sum(line.startswith(SHOWN) for line in lines)} lines on the screen")
    rows = play.rows(0)
    kills = Counter((kill["by"], kill["program"]) for kill in {
        (s["session"], kill["id"]): kill for _, s in rows for kill in s["kills"]}.values())
    play.saw("destroyed: " + (", ".join(
        f"{count} by {by}{f' with {program}' if program else ''}"
        for (by, program), count in kills.items()) or "none"))
    shots = max((s["pod_feedback"]["intercept_shots"] for _, s in rows), default=0)
    play.saw(f"shots at enemy bullets: {shots}")
    if told := play.heard("context.fight_end.self_destruct", 0):
        play.saw(f"The fight with the self-destruct: {told[-1]}")
    await play.now()


# The rows of each part of the run sheet in docs/testing.md, in its order.
GROUPS = {
    "line": ["M1"],
    "pods": ["T2", "D1", "D3", "D5", "H1", "H4", "Q1"],
    "fight": ["A2", "N1", "F3", "L1", "L5", "H6", "END"],
    "fishing": ["R2", "END"],
    "desert": ["P2", "P4", "G10", "G3", "G1", "END"],
    "choice": ["J1", "J5", "J4", "END"],
}


async def run_rows(neuro: Neuro, words: list[str]) -> bool:
    """Run rows one after the other and print their table; False when one failed."""
    limit, names = LIMIT, []
    for word in words:
        if word.startswith("limit="):
            limit = float(word.removeprefix("limit="))
        elif word.lower() == "auto":
            names += [name for name, row in ROWS.items() if not row.hands]
        elif word.lower() in GROUPS:
            names += GROUPS[word.lower()]
        elif word.upper() in ROWS:
            names.append(word.upper())
        else:
            raise ValueError(f"no row {word}; there are {', '.join([*ROWS, *GROUPS])} and auto")
    if neuro.running.locked():
        raise ValueError("rows are running already")
    table = []
    async with neuro.running:
        for name in names:
            play = Play(neuro, limit, name)
            neuro.note(f"{name}: {ROWS[name].title}")
            try:
                await ROWS[name].run(play)
            except Skip as reason:
                play.missed.append(str(reason))
            except Exception as error:  # the pass goes on with the next row
                play.failed.append(f"the row stopped with {error!r}")
            if unused := neuro.hands.pop(name, None):
                neuro.say(f"   {name} did not use: " + "; ".join(unused))
            if play.gun:
                with contextlib.suppress(Skip):
                    await play.act("pod_fire", on=False)
            neuro.note(f"{name}: {play.result}. {play.text}")
            table.append((name, play.result, play.text.replace("|", "\\|").replace("\n", " ")))
    neuro.say("\n".join(["", "| # | Result | What was seen |", "| --- | --- | --- |",
                         *(f"| {' | '.join(cells)} |" for cells in table)]))
    return not any(result == "Fail" for _, result, _ in table)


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
    rows = commands.add_parser("run", help="Run rows; without any, list them")
    for command in (server, rows):
        command.add_argument("--record-dir", type=Path, action="append",
                             help="Where the bridge records (default: ./artifacts, ./recordings)")
        command.add_argument("--log", type=Path, help="Default: artifacts/live-pass-TIME.jsonl")
        command.add_argument("--probe-log", type=Path,
                             help="neur-automata-probe.log, to check the human's presses with")
        command.add_argument("--native-log", type=Path, help="neur-automata-native.log, for the "
                             "rows that need what the adapter did")
        command.add_argument("--slot-file", type=Path,
                             help="The save slot's file, to check what Settings wrote; only read")
    rows.add_argument("rows", nargs="*", metavar="ROW")
    one = commands.add_parser("do", help="Hand one command to the running server")
    one.add_argument("words", nargs=argparse.REMAINDER, metavar="COMMAND")
    args = parser.parse_args()
    if args.mode == "run" and not args.rows:
        for name, listed in ROWS.items():
            print(f"{name:4}{'hands ' if listed.hands else '      '}{listed.title}")
        for name, listed in GROUPS.items():
            print(f"{name:10}{' '.join(listed)}")
        return
    words = {"do": getattr(args, "words", []), "run": ["run", *getattr(args, "rows", [])]}
    fine = asyncio.run(forward(args.port, shlex.join(words.get(args.mode, []))))
    if fine is not None and args.mode != "serve":
        raise SystemExit(0 if fine else 1)
    if fine is not None:
        parser.exit(2, f"A server is already running on port {args.port}.\n")
    if args.mode == "do":
        parser.exit(2, f"No server on port {args.port}. Start it with `serve`.\n")
    log = args.log or Path("artifacts") / f"live-pass-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    recording = Recording(args.record_dir or [Path("artifacts"), Path("recordings")])

    async def work() -> bool:
        neuro = Neuro(args.port, log, recording, args.probe_log, args.native_log,
                      args.slot_file)

        async def run() -> bool:
            for _ in range(600):
                if neuro.actions:
                    break
                await asyncio.sleep(0.1)
            return await neuro.command(shlex.join(words["run"]))

        return await neuro.serve(run if args.mode == "run" else None)

    with contextlib.suppress(KeyboardInterrupt):
        raise SystemExit(0 if asyncio.run(work()) else 1)


if __name__ == "__main__":
    main()
