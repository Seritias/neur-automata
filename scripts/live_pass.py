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
  run [limit=SECONDS] ROW ...    run rows, then print their table; a row waits 60 s for its
                                 condition unless limit says otherwise; `auto` is every row
                                 that needs no hands on the pad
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
import tempfile
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from string import Formatter

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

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

    def __init__(self, port: int, log: Path, recording: Recording, probe_log: Path | None = None):
        self.port = port
        self.recording = recording
        self.probe_log = probe_log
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


def aimed_at(control: dict, s: dict, key: Callable[[dict], float]) -> bool:
    """Whether the control's target comes first among the hostiles the gun can hit."""
    open_to_fire = [e for e in hostiles(s) if e["visible"] is not False and not e["shielded"]]
    target = next((e for e in open_to_fire if e["id"] == control["target"]), None)
    return target is not None and key(target) <= min(map(key, open_to_fire))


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

    def __init__(self, neuro: Neuro, limit: float = LIMIT):
        self.neuro = neuro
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

    async def do(
        self, instruction: str, seconds: float = HANDS,
        shows: Callable[[dict], object] | None = None,
    ) -> tuple[float, dict]:
        """Tell the hands what to do, and wait until the game shows it or the time is over."""
        self.neuro.hands_done.clear()
        self.neuro.note(f"do: {instruction}")
        at = time.monotonic()
        if shows is not None:
            return await self.until(f"the hands ({instruction})", shows, since=at)
        with contextlib.suppress(TimeoutError):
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
        at, _, _ = await play.act("pod_target", target="nearest")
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


@row("D12", "P Shield under machine shots and melee hits, then M Shield")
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
        play.look("P Shield stops shots and lets melee hits through" if program == "P Shield"
                  else "M Shield stops melee hits and lets shots through")

    await play.part("P Shield", under("P Shield", "machine shots in the air", lambda s: (
        s["incoming"]["interceptable"] + s["incoming"]["unstoppable"] > 0)))
    await play.part("M Shield", under("M Shield", "a hostile attacking within 5 m", lambda s: any(
        e["attacking_player"] for e in hostiles(s, 5))))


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
            play.neuro.note("do: stop pressing")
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
    at, _, _ = await play.act("pod_target", target="nearest")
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
    play.neuro.note("do: let go of fire")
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
    await play.until("the bridge back", lambda s: s["pod_feedback"]["controlled"])
    await play.do("suspend the bridge with kill -STOP, press the five buttons, then kill -CONT")
    play.look("all five buttons worked within a second of the kill -STOP")
    play.missed.append("a killed bridge, which takes the recording with it")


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
    await play.act("pod_target", target="nearest")
    await play.act("pod_fire", on=False)
    await play.now()
    start = time.monotonic()
    play.neuro.note("do: hold fire until you are told, and kill the nearest machines with the "
                    "sword")
    await play.until("two targets destroyed", lambda s: len(lost_targets(play, start)) >= 2, 120)
    await play.now()
    silent(play, start + 0.5)
    on, _, _ = await play.act("pod_fire", on=True)
    await play.until("a target destroyed with the gun on, and another one left",
                     lambda s: any(new for _, new in lost_targets(play, on)), 120)
    play.check(True, "With the gun on it went to the next target",
               f"{len(lost_targets(play, start))} targets were lost in all")
    play.neuro.note("do: let go of fire")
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


@row("M1", "Fire by the human before Neuro has given an action", hands=True)
async def no_action(play: Play) -> None:
    await play.near()
    if any(c["fire"] for _, c in play.controls(time.monotonic() - 2)):
        raise Skip("the gun is on; restart the bridge first")
    at, _ = await play.do("hold fire for 5 s", 8)
    silent(play, at)
    play.look("fire was held and nothing happened")


@row("M2", "pod_fire on, then off, then pod_target weakest")
async def gun(play: Play) -> None:
    await play.act("pod_target", target="nearest")
    await play.act("pod_fire", on=False)
    await play.near()

    async def shoots(name: str, key: Callable[[dict], float], action: str, **data) -> None:
        at, _, _ = await play.act(action, **data)
        await asyncio.sleep(5)
        s = await play.now()
        rows = {s["seq"]: s for _, s in play.rows(at)}
        aims = [aimed_at(c, rows[c["based_on_seq"]], key) for t, c in play.controls(at + 0.3)
                if c["fire"] and c["based_on_seq"] in rows]
        if not aims:
            raise Skip("no target in reach while the gun was on")
        first = next(iter(rows.values()))
        frames = s["pod_feedback"]["fire_frames"] - first["pod_feedback"]["fire_frames"]
        if s["source"] == "native":
            play.check(frames > 0, f"The gun fired at the {name}", f"{frames} frames")
        play.check(sum(aims) >= 0.9 * len(aims), f"It aimed at the {name} machine",
                   f"{sum(aims)} of {len(aims)} controls")

    await play.part("pod_fire on", shoots("nearest", lambda e: e["distance"], "pod_fire", on=True))
    off, _, _ = await play.act("pod_fire", on=False)
    await asyncio.sleep(2)
    await play.now()
    silent(play, off + 0.5)
    await play.part("pod_target weakest",
                    shoots("weakest", lambda e: e["hp"], "pod_target", target="weakest"))


@row("M3", "The force at under 25% HP", hands=True)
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


async def run_rows(neuro: Neuro, words: list[str]) -> bool:
    """Run rows one after the other and print their table; False when one failed."""
    limit, names = LIMIT, []
    for word in words:
        if word.startswith("limit="):
            limit = float(word.removeprefix("limit="))
        elif word.lower() == "auto":
            names += [name for name, row in ROWS.items() if not row.hands]
        elif word.upper() in ROWS:
            names.append(word.upper())
        else:
            raise ValueError(f"no row {word}; there are {', '.join(ROWS)} and auto")
    if neuro.running.locked():
        raise ValueError("rows are running already")
    table = []
    async with neuro.running:
        for name in names:
            play = Play(neuro, limit)
            neuro.note(f"{name}: {ROWS[name].title}")
            try:
                await ROWS[name].run(play)
            except Skip as reason:
                play.missed.append(str(reason))
            except Exception as error:  # the pass goes on with the next row
                play.failed.append(f"the row stopped with {error!r}")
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
    rows.add_argument("rows", nargs="*", metavar="ROW")
    one = commands.add_parser("do", help="Hand one command to the running server")
    one.add_argument("words", nargs=argparse.REMAINDER, metavar="COMMAND")
    args = parser.parse_args()
    if args.mode == "run" and not args.rows:
        for name, listed in ROWS.items():
            print(f"{name:4}{'hands ' if listed.hands else '      '}{listed.title}")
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
        neuro = Neuro(args.port, log, recording, args.probe_log)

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
