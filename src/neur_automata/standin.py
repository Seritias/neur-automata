"""A stand-in for Neuro: her side of the Neuro game API with a language model behind it.

It is a pessimistic double for offline tests. The model sees a small rolling context that
it shares with chat, and it answers late. The report shows how it used the actions.
"""

import asyncio
import contextlib
import json
import logging
import os
import random
import re
import socket
import statistics
import threading
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .controller import DEFAULT_HUMAN
from .simulator import Trace
from .voice import Speaker, listen, typed_lines

LOG = logging.getLogger(__name__)

# The specification's limits for a missing action result and an unfinished spoken line.
RESULT_SECONDS = 20.0
SPEECH_SECONDS = 30.0
# Lines this close together are one stretch of dialogue.
SPEECH_QUIET_SECONDS = 1.0
# How long she takes to say something.
SECONDS_PER_CHARACTER = 0.065
# The same call again within this long is a repeat.
REPEAT_SECONDS = 30.0
# A force is put to the model this often, then answered with random valid calls.
MODEL_TRIES = 3
FALLBACK_TRIES = 5

# Read by the test model only. None of this is ever sent to Neuro.
PROMPT = """You are an AI streamer playing a game together with a human. You receive messages \
from the game and from your chat, and you can call the actions listed below.

{player}Reply with one JSON object with these keys:
"say": what you say out loud, or "" to stay quiet
"action": the name of the action you call, or "" to call none
"data": an object with the action's parameters, or {{}} if it has none

Actions:
"""
# Added once the player has said something.
PLAYER_PROMPT = """The human is {human}, who plays the game and talks with you. What {human} says \
to you is marked [player]. Answer it in "say", and call an action if {human} asks for one.

"""
REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string"},
        "action": {"type": "string"},
        "data": {"type": "object"},
    },
    "required": ["say", "action", "data"],
}
# For a turn that nothing new asked for.
UNPROMPTED = ("Call an action or say something if you want to. "
              "Do not repeat what you have already said.")
CHATTERS = ("mothwing", "k_ferro", "tinyllama", "ada_l", "nightbus", "rowan77")
CHAT_LINES = (
    "hi, just got here, what did I miss",
    "what game is this?",
    "the soundtrack is so good",
    "did you see the football yesterday",
    "how long is the stream today",
    "my cat just walked over the keyboard",
    "what's your favourite food",
    "LOL",
    "greetings from Finland",
    "can you sing something later?",
    "that looked painful",
    "is this the first playthrough?",
    "I have an exam tomorrow, wish me luck",
    "volume is a bit low on my side",
    "play the other game again",
    "clip it",
    "what do you think about pineapple on pizza",
    "ok I have to go, good night everyone",
)

Model = Callable[[list[dict]], Awaitable[str]]


class ChatModel:
    """An OpenAI-compatible chat-completions endpoint."""

    def __init__(self, url: str, model: str, timeout: float = 60.0):
        self.url = url.rstrip("/") + "/chat/completions"
        self.model = model
        self.timeout = timeout

    async def __call__(self, messages: list[dict]) -> str:
        url = urlsplit(self.url)
        kind = HTTPSConnection if url.scheme == "https" else HTTPConnection
        connection = kind(url.netloc, timeout=self.timeout)
        cancelled = threading.Event()
        try:
            return await asyncio.to_thread(self._request, connection, cancelled, messages)
        except asyncio.CancelledError:
            # The endpoint works on the answer until the connection ends, and the next
            # request may have to wait for it.
            cancelled.set()
            if (sock := connection.sock) is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
            raise

    def _request(
        self, connection: HTTPConnection, cancelled: threading.Event, messages: list[dict]
    ) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": REPLY_SCHEMA},
            },
        }
        headers = {"Content-Type": "application/json"}
        if key := os.environ.get("STANDIN_API_KEY"):
            headers["Authorization"] = f"Bearer {key}"
        with contextlib.closing(connection):
            connection.connect()
            if cancelled.is_set():  # before there was a connection to end
                raise ConnectionAbortedError("the turn was cut short")
            connection.request("POST", urlsplit(self.url)._replace(scheme="", netloc="").geturl(),
                               json.dumps(body).encode(), headers)
            response = connection.getresponse()
            text = response.read()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}: {text[:200].decode(errors='replace')}")
        answer = json.loads(text)
        try:
            return answer["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError(f"not a chat completion: {str(answer)[:200]}") from error


# --- Messages from the game. Unknown fields are ignored and bad messages dropped, as she does.


class Action(BaseModel):
    name: str
    description: str = ""
    # `schema` is taken on a pydantic model.
    parameters: dict | None = Field(default=None, alias="schema")


class ContextData(BaseModel):
    message: str
    silent: bool = False


class RegisterData(BaseModel):
    actions: list[Action]


class UnregisterData(BaseModel):
    action_names: list[str]


class ForceData(BaseModel):
    query: str
    action_names: list[str]
    state: str | None = None
    ephemeral_context: bool | None = False
    priority: Literal["low", "medium", "high", "critical"] = "low"
    silent: bool | None = False


class ResultData(BaseModel):
    id: str
    success: bool
    message: str | None = None


class SpeechStartedData(BaseModel):
    id: str = Field(max_length=256)
    speaker: str = Field(max_length=200)
    text: str | None = Field(default=None, max_length=4000)
    expected_duration_ms: int | None = Field(default=None, ge=0, le=600_000)
    reply: Literal["never", "maybe", "always"] = "maybe"


class SpeechEndedData(BaseModel):
    id: str


@dataclass
class Force:
    data: ForceData
    received: float
    acted: bool = False


@dataclass
class Reply:
    say: str
    action: str
    data: object


def read_reply(text: str) -> Reply | None:
    """The first JSON object in the model's text that looks like a reply."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start >= 0:
        try:
            value, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            value = None
        if isinstance(value, dict) and ("action" in value or "say" in value):
            action = value.get("action")
            if not isinstance(action, str) or action.strip().lower() in ("none", "null"):
                action = ""
            say = value.get("say")
            data = value.get("data")
            return Reply(
                say.strip() if isinstance(say, str) else "",
                action.strip(),
                {} if data is None else data,
            )
        start = text.find("{", start + 1)
    return None


_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool,
    "integer": int, "number": (int, float), "null": type(None),
}


def schema_error(value: object, schema: dict, where: str = "data") -> str | None:
    """Check the JSON-schema keywords the specification expects games to use."""
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(
        isinstance(value, _TYPES.get(kind, object))
        and not (isinstance(value, bool) and kind in ("integer", "number"))
        for kind in kinds
    ):
        return f"{where} is not of type {' or '.join(kinds)}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is not one of the allowed values"
    if isinstance(value, int | float) and not isinstance(value, bool):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            return f"{where} is out of range"
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                return f"{where}.{key} is missing"
        for key, item in value.items():
            if key in properties:
                if error := schema_error(item, properties[key], f"{where}.{key}"):
                    return error
            elif schema.get("additionalProperties") is False:
                return f"{where}.{key} is not a parameter"
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            if error := schema_error(item, schema["items"], f"{where}[{index}]"):
                return error
    return None


def sample(schema: dict, rng: random.Random) -> tuple[object, bool]:
    """A value that fits the schema, and whether it had to invent free text."""
    if schema.get("enum"):
        return rng.choice(schema["enum"]), False
    kind = schema.get("type", "object")
    if kind == "object":
        properties = schema.get("properties", {})
        parts = {key: sample(properties.get(key, {}), rng) for key in schema.get("required", [])}
        return {key: value for key, (value, _) in parts.items()}, any(
            guessed for _, guessed in parts.values()
        )
    if kind == "boolean":
        return rng.random() < 0.5, False
    if kind in ("integer", "number"):
        return schema.get("minimum", 0), False
    return ([] if kind == "array" else "unknown"), True


@dataclass
class Entry:
    source: str  # game, chat, player or you
    text: str
    shown: bool = False  # whether the model has seen it in a request


@dataclass
class Memory:
    """The rolling context: the newest messages that fit in a number of characters."""

    budget: int
    entries: deque[Entry] = field(default_factory=deque)
    size: int = 0
    dropped_messages: Counter = field(default_factory=Counter)
    dropped_chars: Counter = field(default_factory=Counter)
    unseen_chars: Counter = field(default_factory=Counter)

    def add(self, source: str, text: str) -> None:
        text = f"[{source}] {text}"
        if len(text) > self.budget:
            self.dropped_chars[source] += len(text) - self.budget
            self.unseen_chars[source] += len(text) - self.budget
            text = text[-self.budget:]
        self.entries.append(Entry(source, text))
        self.size += len(text)
        while self.size > self.budget:
            old = self.entries.popleft()
            self.size -= len(old.text)
            self.dropped_messages[old.source] += 1
            self.dropped_chars[old.source] += len(old.text)
            if not old.shown:
                self.unseen_chars[old.source] += len(old.text)

    def show(self, reserved: int) -> list[Entry]:
        """The newest messages that fit beside `reserved` characters, oldest first."""
        room = self.budget - reserved
        entries = []
        for entry in reversed(self.entries):
            room -= len(entry.text)
            if room < 0:
                break
            entries.append(entry)
        return entries[::-1]


class StandIn:
    def __init__(
        self,
        model: Model,
        *,
        model_name: str = "",
        context_chars: int = 6000,
        delay: float = 2.0,
        chat_per_minute: float = 20.0,
        unprompted_per_minute: float = 1.0,
        seed: int = 0,
        out: Path | None = None,
        human: str = DEFAULT_HUMAN,
        listen_command: str | None = None,
        speak_command: str | None = None,
        terminal: int | None = None,
    ):
        self.model = model
        self.settings = {
            "model": model_name,
            "context_chars": context_chars,
            "delay_seconds": delay,
            "chat_per_minute": chat_per_minute,
            "unprompted_per_minute": unprompted_per_minute,
            "seed": seed,
        }
        self.delay = delay
        self.chat_per_minute = chat_per_minute
        self.unprompted_per_minute = unprompted_per_minute
        self.chat_rng = random.Random(f"{seed}-chat")
        self.turn_rng = random.Random(f"{seed}-turn")
        self.out = out
        self.human = human
        self.listen_command = listen_command
        self.terminal = terminal  # file descriptor whose typed lines are the player's
        self.speaker = Speaker(speak_command) if speak_command else None
        self.trace = Trace(out / "log.jsonl" if out else None)
        self.memory = Memory(context_chars)
        self.port = 0

        # The connection's state.
        self.ws = None
        self.connected_at = 0.0
        self.actions: dict[str, Action] = {}
        self.forces: deque[Force] = deque()
        self.force: Force | None = None  # the one being answered
        self.results: dict[str, asyncio.Future[ResultData]] = {}
        self.prompted = False  # something she might respond to has arrived
        self.turn: asyncio.Task | None = None  # an unforced turn, which can be cut short
        self.sentences: deque[str] = deque()  # what she has still to say
        self.voice: asyncio.Task | None = None  # while she is speaking
        self.lines: dict[str, float] = {}  # open spoken lines and when they expire
        self.ended_lines: set[str] = set()
        self.speech_reply: str | None = None  # what the stretch of dialogue asks for
        self.quiet_since = 0.0
        self.player_lines: list[tuple[float, str]] = []  # arrival and text, still to be answered

        # What the report counts.
        self.connected_seconds = 0.0
        self.calls = 0
        self.actions_used: Counter[str] = Counter()
        self.origins: Counter[str] = Counter()
        self.outcomes: Counter[str] = Counter()
        self.invalid: Counter[str] = Counter()
        self.repeats: Counter[str] = Counter()
        self.last_said = ""
        self.recent: dict[tuple[str, str], float] = {}
        self.force_counts: Counter[str] = Counter()
        self.delays: list[float] = []
        self.player_heard = 0
        self.player_delays: list[float] = []
        self.received: Counter[str] = Counter()
        self.model_counts: Counter[str] = Counter()
        self.ignored = 0  # messages from the game that Neuro would drop

    # --- Server

    async def serve(self, port: int, ready: asyncio.Event | None = None) -> None:
        """Serve one game at a time until cancelled, then write the report."""
        helpers = []
        if self.listen_command:
            helpers.append(asyncio.create_task(listen(self.listen_command, self.player_says)))
        if self.speaker:
            helpers.append(asyncio.create_task(self.speaker.run()))
        try:
            async with serve(self.connection, "127.0.0.1", port) as server:
                self.port = server.sockets[0].getsockname()[1]
                LOG.info("Stand-in listening on ws://127.0.0.1:%s", self.port)
                if ready:
                    ready.set()
                with typed_lines(self.terminal, self.player_says):
                    await asyncio.get_running_loop().create_future()
        finally:
            for task in helpers:
                task.cancel()
            await asyncio.gather(*helpers, return_exceptions=True)
            self.write_report()
            self.trace.close()

    async def connection(self, ws) -> None:
        if self.ws is not None:
            await ws.close(1013, "another game is connected")
            return
        self.ws = ws
        self.connected_at = time.monotonic()
        self.trace.write("connection", {"state": "connected"})
        tasks = [asyncio.create_task(self.receive()), asyncio.create_task(self.play())]
        if self.chat_per_minute > 0:
            tasks.append(asyncio.create_task(self.chat()))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except ConnectionClosed:
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.connected_seconds += time.monotonic() - self.connected_at
            self.trace.write("connection", {"state": "disconnected"})
            self.force_counts["dropped"] += self.force is not None
            self.force = None
            self.forget_game()
            self.results.clear()
            self.prompted = False
            self.sentences.clear()
            if self.voice is not None:
                self.voice.cancel()
                self.voice = None
            self.player_lines.clear()
            self.lines.clear()
            self.ended_lines.clear()
            self.speech_reply = None
            self.ws = None
            self.write_report()

    def forget_game(self) -> None:
        """Forget the game's registrations and waiting forces; the rolling context stays."""
        self.force_counts["dropped"] += len(self.forces)
        self.forces.clear()
        self.actions.clear()

    async def send(self, command: str, data: dict) -> None:
        message = {"command": command, "data": data}
        self.trace.write("out", message)
        await self.ws.send(json.dumps(message, ensure_ascii=False))

    async def receive(self) -> None:
        async for raw in self.ws:
            try:
                if not isinstance(raw, str):
                    raise ValueError("binary frame")
                message = json.loads(raw)
                self.trace.write("in", message)
                await self.handle(message["command"], message.get("data") or {})
            except (ValueError, TypeError, KeyError, RecursionError) as error:
                LOG.warning("Ignored a message from the game: %s", error)
                self.ignored += 1
                self.trace.write("ignored", {"reason": str(error)[:500], "raw": str(raw)[:4096]})

    async def handle(self, command: str, data: dict) -> None:
        now = time.monotonic()
        if command == "startup":
            self.forget_game()
            await self.send("startup", {"session": {
                "sessionId": f"standin-{int(self.connected_at)}",
                "characterId": "neuro",
                "displayName": "Neuro stand-in",
            }})
        elif command == "context":
            context = ContextData.model_validate(data)
            self.hear("context", context.message)
            self.prompted |= not context.silent
        elif command == "actions/register":
            for action in RegisterData.model_validate(data).actions:
                self.actions[action.name] = action
        elif command == "actions/unregister":
            for name in UnregisterData.model_validate(data).action_names:
                self.actions.pop(name, None)
            # A force that has not been taken up yet goes with the last of its actions.
            for force in list(self.forces):
                if not self.actions.keys() & set(force.data.action_names):
                    self.forces.remove(force)
                    self.force_counts["dropped"] += 1
        elif command == "actions/force":
            force = Force(ForceData.model_validate(data), now)
            self.received["force"] += len(force.data.state or "") + len(force.data.query)
            self.force_counts["received"] += 1
            # She handles one at a time; a game that sends a second has a bug.
            self.force_counts["overlapping"] += bool(self.forces or self.force)
            self.forces.append(force)
            if force.data.priority in ("high", "critical"):
                await self.interrupt()
        elif command == "action/result":
            result = ResultData.model_validate(data)
            waiting = self.results.pop(result.id, None)
            if waiting is not None and not waiting.done():
                waiting.set_result(result)
        elif command == "speech/started":
            await self.speech_started(SpeechStartedData.model_validate(data), now)
        elif command == "speech/ended":
            line = SpeechEndedData.model_validate(data).id
            if self.lines.pop(line, None) is not None:
                self.ended_lines.add(line)
                self.quiet_since = now
        else:
            raise ValueError(f"unknown command {command!r}")

    async def speech_started(self, line: SpeechStartedData, now: float) -> None:
        if line.id in self.lines or line.id in self.ended_lines:
            return
        duration = line.expected_duration_ms
        self.lines[line.id] = now + (SPEECH_SECONDS if duration is None else duration / 1000 + 1)
        self.speech_reply = line.reply
        self.hear("speech", f"{line.speaker}: {line.text}" if line.text
                  else f"{line.speaker} is talking.")
        await self.interrupt()

    def hear(self, kind: str, text: str) -> None:
        self.received[kind] += len(text)
        self.memory.add("game", text)

    def player_says(self, text: str) -> None:
        """Put a line of the human player into the context, and let her answer it soon."""
        LOG.info("%s: %s", self.human, text)
        self.trace.write("player", text)
        self.memory.add("player", f"{self.human}: {text}")
        self.player_heard += 1
        if self.ws is not None:
            self.player_lines.append((time.monotonic(), text))

    def say(self, text: str) -> None:
        self.last_said = text
        self.memory.add("you", text)
        if self.speaker:
            self.speaker.say(text)
        self.sentences.extend(re.split(r"(?<=[.!?])\s+", text))
        if self.voice is None:
            self.voice = asyncio.create_task(self.talk())

    async def talk(self) -> None:
        """Say the sentences, and tell the game after each one whether it was the last."""
        with contextlib.suppress(ConnectionClosed):
            final = False
            while not final:
                await asyncio.sleep(len(self.sentences.popleft()) * SECONDS_PER_CHARACTER)
                if final := not self.sentences:
                    self.voice = None
                await self.send("speech_finished", {"isFinal": final})

    async def interrupt(self) -> None:
        """Cut short what she is saying, and the turn she is thinking about unless an action
        of hers awaits its result."""
        if self.turn is not None and not self.results:
            self.turn.cancel()
        if self.voice is not None:
            self.voice.cancel()
            self.voice = None
            self.sentences.clear()
            await self.send("speech_finished", {
                "isFinal": True, "cancelled": True, "reason": "interrupted"})

    # --- Turns

    async def chat(self) -> None:
        while True:
            await asyncio.sleep(self.chat_rng.expovariate(self.chat_per_minute / 60))
            line = f"{self.chat_rng.choice(CHATTERS)}: {self.chat_rng.choice(CHAT_LINES)}"
            self.trace.write("chat", line)
            self.memory.add("chat", line)

    def next_unprompted(self) -> float:
        if self.unprompted_per_minute <= 0:
            return float("inf")
        return time.monotonic() + self.turn_rng.expovariate(self.unprompted_per_minute / 60)

    def listening(self, now: float) -> bool:
        """Follow the spoken lines; True while she should not start talking."""
        for line, deadline in list(self.lines.items()):
            if now >= deadline:
                del self.lines[line]
                self.ended_lines.add(line)
                self.quiet_since = now
        if self.lines:
            return True
        if self.speech_reply is None:
            return False
        if now - self.quiet_since < SPEECH_QUIET_SECONDS:
            return True
        self.prompted |= self.speech_reply != "never"
        self.speech_reply = None
        return False

    async def play(self) -> None:
        """Take one turn at a time: forces first, then reactions, then unprompted actions.
        Each waits until she has finished speaking, which an urgent force makes her do sooner."""
        unprompted_at = self.next_unprompted()
        while True:
            now = time.monotonic()
            quiet = not self.listening(now) and self.voice is None
            if self.forces and self.voice is not None:
                priority = self.forces[0].data.priority
                if priority in ("high", "critical"):
                    await self.interrupt()
                elif priority == "medium":
                    self.sentences.clear()  # the sentence she is in is the last
                await asyncio.sleep(0.05)
            elif self.forces:
                self.force = self.forces.popleft()
                await self.answer(self.force)
                self.force = None
            elif quiet and (self.prompted or self.player_lines):
                self.prompted = False
                task = "Respond to the latest messages if you want to."
                if self.player_lines:
                    said = " ".join(text for _, text in self.player_lines)
                    task = f"{self.human} just said to you: {said}\nAnswer {self.human}."
                await self.unforced("reaction", task)
            elif quiet and now >= unprompted_at:
                if self.actions:
                    await self.unforced("unprompted", UNPROMPTED)
                unprompted_at = self.next_unprompted()
            else:
                await asyncio.sleep(0.05)

    async def unforced(self, origin: str, task: str) -> None:
        self.turn = asyncio.create_task(self.respond(origin, task))
        try:
            await asyncio.wait({self.turn})
            if not self.turn.cancelled():
                self.turn.result()
        finally:
            self.turn.cancel()
            self.turn = None

    async def respond(self, origin: str, task: str) -> None:
        lines = list(self.player_lines)
        reply = await self.ask(task, self.actions)
        # A turn that was cut short does not get here, so its lines are put to her again.
        del self.player_lines[:len(lines)]
        if reply is None:
            return
        if reply.say or reply.action in self.actions:
            now = time.monotonic()
            self.player_delays += [now - received for received, _ in lines]
        if reply.say and not (origin == "unprompted" and reply.say == self.last_said):
            self.say(reply.say)
            if lines:
                LOG.info("Stand-in: %s", reply.say)
        if reply.action:
            await self.act(reply.action, reply.data, self.actions, origin)

    async def answer(self, force: Force) -> None:
        """Ask until the game accepts an answer, in the end with a random valid call."""
        data = force.data
        situation = f"{data.state}\n{data.query}" if data.state else data.query
        outcome = "gave_up"
        for attempt in range(MODEL_TRIES + FALLBACK_TRIES):
            offered = {name: self.actions[name] for name in data.action_names
                       if name in self.actions}
            if not offered:
                outcome = "dropped"
                break
            if attempt < MODEL_TRIES:
                task = f"[game] {situation}\nCall one of these actions now: {', '.join(offered)}."
                reply = await self.ask(task, offered)
                if reply is None or not reply.action:
                    self.force_counts["no_call"] += 1
                    continue
                if reply.say and not data.silent:
                    self.say(reply.say)
                call, origin = (reply.action, reply.data), "forced"
            else:
                call, origin = self.random_call(offered), "fallback"
                self.force_counts["fallback_calls"] += 1
            if await self.act(*call, offered, origin, force):
                outcome = "answered"
                break
        self.force_counts[outcome] += 1
        if not data.ephemeral_context:
            self.memory.add("game", situation)

    def random_call(self, offered: dict[str, Action]) -> tuple[str, object]:
        calls = [(name, *sample(action.parameters or {}, self.turn_rng))
                 for name, action in offered.items()]
        certain = [call for call in calls if not call[2]]
        name, data, _ = self.turn_rng.choice(certain or calls)
        return name, data

    async def ask(self, task: str, offered: dict[str, Action]) -> Reply | None:
        """One model request, which takes at least the configured delay."""
        listed = [
            f"- {action.name}: {action.description}"
            + (f" Parameters: {json.dumps(action.parameters)}" if action.parameters else "")
            for action in offered.values()
        ]
        shown = self.memory.show(len(task))
        player = PLAYER_PROMPT.format(human=self.human) if self.player_heard else ""
        prompt = PROMPT.format(player=player)
        messages = [
            {"role": "system", "content": prompt + ("\n".join(listed) or "(none right now)")},
            {"role": "user", "content": "\n".join([*(entry.text for entry in shown), task])},
        ]
        self.trace.write("model_request", messages)
        self.model_counts["requests"] += 1
        started = time.monotonic()
        try:
            text = await self.model(messages)
        except (OSError, ValueError, HTTPException) as error:
            LOG.warning("Model request failed: %s", error)
            self.trace.write("model_error", str(error)[:1000])
            self.model_counts["errors"] += 1
            return None
        for entry in shown:
            entry.shown = True
        self.trace.write("model_reply", {"seconds": time.monotonic() - started, "text": text})
        await asyncio.sleep(max(0.0, self.delay - (time.monotonic() - started)))
        reply = read_reply(text)
        self.model_counts["unreadable_replies"] += reply is None
        return reply

    async def act(
        self,
        name: str,
        data: object,
        offered: dict[str, Action],
        origin: str,
        force: Force | None = None,
    ) -> bool:
        """Send one call as she would; True when the game accepted it.

        A fallback call is the stand-in's own, so it is sent and counted as sent, and left
        out of everything that describes what the model did.
        """
        by_model = origin != "fallback"
        if name not in offered:
            # She can only call registered actions, so this one never leaves.
            self.invalid["unknown_action"] += 1
            self.trace.write("invalid_call", {"name": name, "data": data, "why": "unknown action"})
            self.memory.add("you", f"(tried to call {name}, which is not available)")
            return False
        now = time.monotonic()
        parameters = offered[name].parameters
        # The specification warns games that her data may not match, so it is still sent.
        problem = schema_error(data, parameters) if parameters else None
        if problem and by_model:
            self.invalid["schema_failure"] += 1
            self.trace.write("invalid_call", {"name": name, "data": data, "why": problem})
        encoded = json.dumps(data, sort_keys=True, ensure_ascii=False)
        if by_model:
            if now - self.recent.get((name, encoded), float("-inf")) <= REPEAT_SECONDS:
                self.repeats[name] += 1
            self.recent[name, encoded] = now
            self.actions_used[name] += 1
            if force and not force.acted:
                force.acted = True
                self.delays.append(now - force.received)
        self.calls += 1
        self.origins[origin] += 1
        identifier = f"standin-{self.calls}"
        call = {"id": identifier, "name": name}
        if parameters or data != {}:
            call["data"] = encoded
        waiting = self.results[identifier] = asyncio.get_running_loop().create_future()
        self.memory.add("you", f"(called {name} {encoded})")
        await self.send("action", call)
        try:
            async with asyncio.timeout(RESULT_SECONDS):
                result = await waiting
        except TimeoutError:
            self.results.pop(identifier, None)
            self.outcomes["no_result"] += 1
            return False
        self.outcomes["accepted" if result.success else "refused"] += 1
        if not result.success and not problem and by_model:
            self.invalid["refused"] += 1
        if result.message:
            self.hear("result", result.message)
        return result.success

    # --- Report

    def report(self) -> dict:
        connected = self.connected_seconds
        if self.ws is not None:
            connected += time.monotonic() - self.connected_at
        minutes = connected / 60
        memory = self.memory

        def rate(chars: int) -> float:
            return round(chars / minutes, 1) if minutes else 0.0

        def counts(counter: Counter, *names: str) -> dict:
            return {name: counter[name] for name in names}

        def seconds(delays: list[float]) -> dict:
            return {
                "count": len(delays),
                "median": round(statistics.median(delays), 2) if delays else None,
                "max": round(max(delays), 2) if delays else None,
            }

        return {
            "settings": self.settings,
            "connected_seconds": round(connected, 1),
            "actions_used": dict(self.actions_used.most_common()),
            "calls": {
                "sent": self.calls,
                **counts(self.origins, "forced", "fallback", "reaction", "unprompted"),
                **counts(self.outcomes, "accepted", "refused", "no_result"),
            },
            "invalid_calls": counts(self.invalid, "unknown_action", "schema_failure", "refused"),
            "repeats": {
                "window_seconds": REPEAT_SECONDS,
                "total": self.repeats.total(),
                "by_action": dict(self.repeats.most_common()),
            },
            "forces": counts(
                self.force_counts, "received", "answered", "gave_up", "dropped", "overlapping",
                "no_call", "fallback_calls",
            ),
            "decision_delay_seconds": seconds(self.delays),
            "player": {
                "lines": self.player_heard,
                "answered": len(self.player_delays),
                "answer_seconds": seconds(self.player_delays),
            },
            "context_received": {
                "chars": self.received.total(),
                "chars_per_minute": rate(self.received.total()),
                "by_type_per_minute": {
                    kind: rate(chars) for kind, chars in self.received.most_common()
                },
            },
            "rolling_context": {
                "dropped_messages": dict(memory.dropped_messages),
                "dropped_chars": dict(memory.dropped_chars),
                "dropped_before_the_model_saw_them_chars": dict(memory.unseen_chars),
            },
            "model": counts(self.model_counts, "requests", "errors", "unreadable_replies"),
            "ignored_messages": self.ignored,
        }

    def write_report(self) -> None:
        if self.out:
            (self.out / "report.json").write_text(
                json.dumps(self.report(), indent=2) + "\n", encoding="utf-8"
            )
