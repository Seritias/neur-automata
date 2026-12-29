"""Spoken game dialogue, reported to Neuro line by line while it plays.

While a line is open she does not start talking, so every line that is started
is also ended: by the next spoken line in the same game window, by the game
leaving the mode the line started in, by the line leaving the snapshot, or when
the time its text takes to say has passed. The adapter keeps a line in the snapshot long
after it was spoken, so in practice the next line and the clock end most lines.
What is said during a fight goes to her as context instead (neuro.py), except the rest of a
radio call that began before it. It still ends an open line in its window.
"""

from collections import deque
from collections.abc import Awaitable, Callable, Container
from dataclasses import dataclass, replace

from .context import clean, speaker_name, spoken
from .models import Snapshot

# What Neuro does once the dialogue has gone quiet: "never", "maybe" or "always".
REPLY = "maybe"
# The same for a line that the game goes on from by itself, and for a bark.
NO_REPLY = "never"
# The adapter does not report how long a line plays. Radio lines in the
# recordings are followed by the next one after about this long.
BASE_MS = 1000
MS_PER_CHARACTER = 65
LONGEST_MS = 30_000
# The lines of one radio call, or of one stretch of dialogue, follow each other within this time.
CALL_GAP_SECONDS = 3.0
# How long into a fight a call can go on as speech. The longest one recorded took less.
CALL_SECONDS = 45.0
# The game window of radio lines.
RADIO = "say"
# The one of cutscene subtitles. Lines of one speaker that come faster than this there are text
# that flashes by, like a list of alarms. Said lines were at least 0.6 s apart in the recordings.
SUBTITLES = "sub"
FLASH_SECONDS = 0.5
# The names of machines that have none of their own. "Machine" is the one of SPEAKERS.
NAMELESS_MACHINES = frozenset({"Machine Lifeform", "Machine Lifeforms", "Machine"})


def duration_ms(text: str) -> int:
    return min(BASE_MS + MS_PER_CHARACTER * len(text), LONGEST_MS)


def window(line_id: str) -> str:
    """The game window that shows a line: RADIO, `npc`, `sub`, `pod`."""
    return line_id.rpartition("-")[0]


@dataclass(frozen=True)
class Line:
    # The adapter's session and its ID for this line. The adapter numbers every
    # line it captures, so a line spoken twice has two keys. The session is new
    # for every adapter connection, so a line the adapter still holds when it
    # reconnects comes back under a new key.
    key: tuple[str, str]
    speaker: str
    text: str
    # Another page of the same call or conversation follows.
    more: bool = False
    # Nobody waits for a reply to it, see Speech._bark.
    bark: bool = False

    @property
    def id(self) -> str:
        return ":".join(self.key)

    @property
    def window(self) -> str:
        return window(self.key[1])

    def started(self) -> dict:
        return {
            "id": self.id,
            "speaker": self.speaker,
            "text": self.text,
            "expected_duration_ms": duration_ms(self.text),
            "reply": NO_REPLY if self.more or self.bark else REPLY,
        }

    def ended(self) -> dict:
        return {"id": self.id}


@dataclass(frozen=True)
class _Open:
    line: Line
    mode: str
    until: float


Send = Callable[[str, Line], Awaitable[None]]


class Speech:
    def __init__(self):
        self.seen: deque[tuple[str, str]] = deque(maxlen=512)
        # Lines Neuro has not been told about yet, oldest first.
        self.waiting: deque[Line] = deque(maxlen=32)
        # A game window shows one line at a time.
        self.open: dict[str, _Open] = {}
        # Until when the next radio line belongs to the call she is hearing, and until when
        # that can be so in a fight.
        self.call_until = self.call_limit = float("-inf")
        # Who has said what to her since the last load.
        self.heard: set[tuple[str, str]] = set()
        # Until when the next line belongs to the same stretch of dialogue as one that is
        # no bark.
        self.talk_until = float("-inf")
        # Whose subtitle came last, and when.
        self.subtitle = ("", float("-inf"))
        self.session: str | None = None

    def reset_connection(self) -> None:
        # Neuro's side ended every open line when the connection closed.
        self.open.clear()
        self.heard.clear()
        self.talk_until = float("-inf")

    def _observe(self, snapshot: Snapshot, told: Container[tuple[str, str]]) -> None:
        if snapshot.session != self.session:
            self.seen.clear()
            self.waiting.clear()
            self.session = snapshot.session
            self.heard.clear()
            self._hang_up()
        if snapshot.mode in ("loading", "dead"):
            self.heard.clear()  # what is told again after a load is the story
            self._hang_up()
        for line in snapshot.dialogue:
            key = (snapshot.session, line.id)
            # A line can get its speaker a moment after its text. If it went out as
            # context by then, it is not said again.
            if key in self.seen or key in told or not spoken(line):
                continue
            self.seen.append(key)
            self.waiting.append(
                Line(key, speaker_name(line.speaker), clean(line.text, 500), line.more)
            )

    def _hang_up(self) -> None:
        """The next radio line belongs to no call that she has heard."""
        self.call_until = float("-inf")

    def _bark(self, line: Line, now: float) -> bool:
        """Whether a line is background noise: a nameless machine shouts it, or she has heard
        the same words from the same speaker since the last load.

        One that follows other dialogue closely is not. Neuro goes by the last line of a
        stretch, so a bark there would take away the chance to reply to what came before.
        """
        shout = (line.window == RADIO and line.speaker in NAMELESS_MACHINES
                 and line.text.endswith("!"))
        return (shout or (line.speaker, line.text) in self.heard) and now >= self.talk_until

    def _flashes(self, line: Line, now: float) -> bool:
        """Whether a line only flashes by, right after another one of its speaker. Lines that
        come at the same moment do not: she was not there for the first of them."""
        if line.window != SUBTITLES:
            return False
        speaker, before = self.subtitle
        self.subtitle = (line.speaker, now)
        return line.speaker == speaker and 0 < now - before < FLASH_SECONDS

    def carries(self, snapshot: Snapshot, now: float) -> set[tuple[str, str]]:
        """The lines on screen that are speech in a fight too: the ones that have started, and
        the next ones of a radio call."""
        return {
            (snapshot.session, line.id) for line in snapshot.dialogue
            if (snapshot.session, line.id) in self.seen
            or window(line.id) == RADIO and now < self.call_until
            and snapshot.session == self.session
        }

    def skip(self, snapshot: Snapshot) -> None:
        """Leave out the lines on screen, which were said while nobody was there to hear them."""
        self._observe(snapshot, ())
        self.waiting.clear()
        self._hang_up()

    async def _end(self, name: str, send: Send) -> None:
        # Forgotten first: a send fails only when the connection closes, which ends the line.
        await send("speech/ended", self.open.pop(name).line)

    async def report(
        self,
        snapshot: Snapshot | None,
        now: float,
        send: Send,
        told: Container[tuple[str, str]] = (),
        *,
        fighting: bool = False,
    ) -> None:
        """Start the lines that appeared and end the ones that are over.

        `told` holds the lines she already got as context. Without game state only
        the clock ends lines. A line that starts while `fighting` opens no radio call, or the
        talk of a whole boss fight would be one.
        """
        newest: dict[str, tuple[str, str]] = {}
        if snapshot is not None:
            self._observe(snapshot, told)
            newest = {
                window(line.id): (snapshot.session, line.id)
                for line in snapshot.dialogue
                if spoken(line)
            }
        for name, spoken_line in list(self.open.items()):
            gone = snapshot is not None and (
                spoken_line.line.key != newest.get(name) or snapshot.mode != spoken_line.mode
            )
            if gone or now >= spoken_line.until:
                await self._end(name, send)
        while snapshot is not None and self.waiting:
            line = self.waiting[0]
            if self._flashes(line, now):
                self.waiting.popleft()
                continue
            if line.window in self.open:
                await self._end(line.window, send)
            line = replace(line, bark=self._bark(line, now))
            await send("speech/started", line)
            # Kept until here, so a line whose send failed is told after the reconnect.
            self.waiting.popleft()
            until = now + duration_ms(line.text) / 1000
            self.open[line.window] = _Open(line, snapshot.mode, until)
            self.heard.add((line.speaker, line.text))
            if not line.bark:
                self.talk_until = until + CALL_GAP_SECONDS
            if line.window == RADIO:
                if not fighting:
                    self.call_limit = now + CALL_SECONDS
                if not fighting or now < self.call_until:
                    self.call_until = min(until + CALL_GAP_SECONDS, self.call_limit)

    async def end_all(self, send: Send) -> None:
        for name in list(self.open):
            await self._end(name, send)
