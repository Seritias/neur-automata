import asyncio
import contextlib
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from .models import PROTOCOL, Control, Snapshot
from .recording import SessionRecorder
from .world import Bodies, Bystanders, Pauses, with_next_machine, with_one_body_each

LOG = logging.getLogger(__name__)
# The game sends a snapshot many times a second.
SILENT_SECONDS = 3
# Snapshots kept for a bridge that is behind: about as long as one counts as fresh.
UNSEEN_LIMIT = 16


async def within(seconds: float, waited: Awaitable):
    """Wait for something that long at most. asyncio.wait_for would do, but on Python 3.11 it
    can lose the cancellation of its task, and Neuro then keeps the Pod after a disconnect."""
    async with asyncio.timeout(seconds):
        return await waited


class Gateway:
    def __init__(
        self,
        port: int = 9877,
        recorder: SessionRecorder | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ):
        self.port = port
        self.clock = clock or time.monotonic
        self.recorder = recorder
        self.snapshot: Snapshot | None = None
        self.received_at = 0.0
        self.bodies = Bodies()
        self.pauses = Pauses()
        self.bystanders = Bystanders()
        # What arrived since the bridge last looked, with the time of each, oldest first.
        self.unseen: deque[tuple[float, Snapshot]] = deque(maxlen=UNSEEN_LIMIT)
        self.connected_at = float("-inf")  # the adapter
        self.writer: asyncio.StreamWriter | None = None
        self.events: deque[dict] = deque(maxlen=64)
        self.connection_generation = 0
        self.server: asyncio.Server | None = None
        self.closing = False
        self.refused_protocols: set[str] = set()

    @property
    def fresh(self) -> Snapshot | None:
        if self.writer is not None and self.clock() - self.received_at < 1.5:
            return self.snapshot
        return None

    def take(self, snapshot: Snapshot) -> None:
        self.received_at = self.clock()
        snapshot = self.bodies.follow(with_one_body_each(snapshot), self.received_at)
        snapshot = self.bystanders.without(with_next_machine(snapshot), self.received_at)
        self.snapshot = self.pauses.bridge(snapshot, self.received_at)
        self.unseen.append((self.received_at, self.snapshot))

    def forget(self) -> None:
        """The adapter is gone, or another one is here."""
        self.snapshot = None
        self.pauses = Pauses()
        self.bystanders = Bystanders()
        self.unseen.clear()

    async def start(self):
        self.server = await asyncio.start_server(self.accept, "127.0.0.1", self.port, limit=65536)
        self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.closing = True
        if self.writer:
            self.writer.close()
            with contextlib.suppress(ConnectionError, OSError):
                await self.writer.wait_closed()
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    async def refuse(self, reader: asyncio.StreamReader, raw: bytes, protocol: object):
        """Hold on to an adapter of another protocol without reading it.

        Closing the connection would only make it come back every second."""
        spoken = str(protocol)[:20]
        if spoken not in self.refused_protocols:
            self.refused_protocols.add(spoken)
            LOG.error(
                "The adapter DLL in the running game speaks snapshot protocol %s and this bridge "
                "speaks %s, so Neuro gets no game state. Quit the game, run `neur-automata "
                "install` and start the game again.",
                spoken,
                PROTOCOL,
            )
            if self.recorder:
                self.recorder.write(
                    "adapter_rejected",
                    {
                        "reason": f"adapter protocol {spoken}, bridge protocol {PROTOCOL}",
                        "raw": raw[:4096].decode("utf-8", "replace"),
                        "raw_bytes": len(raw),
                    },
                )
        while await within(SILENT_SECONDS, reader.read(65536)):
            pass

    async def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        if self.writer is not None:
            if self.recorder:
                self.recorder.write(
                    "adapter_connection", {"state": "rejected", "reason": "occupied"}
                )
            writer.close()
            await writer.wait_closed()
            return
        self.writer = writer
        self.forget()
        self.connected_at = self.clock()
        self.connection_generation += 1
        if self.recorder:
            self.recorder.write(
                "adapter_connection",
                {"state": "connected", "generation": self.connection_generation},
            )
        retired_sessions: set[str] = set()
        try:
            while raw := await within(SILENT_SECONDS, reader.readline()):
                try:
                    payload = json.loads(raw)
                except (ValueError, TypeError) as error:
                    if self.recorder:
                        self.recorder.write(
                            "adapter_rejected",
                            {
                                "reason": str(error)[:250],
                                "raw": raw[:4096].decode("utf-8", "replace"),
                                "raw_bytes": len(raw),
                            },
                        )
                    raise
                if not isinstance(payload, dict):
                    if self.recorder:
                        self.recorder.write(
                            "adapter_rejected",
                            {"reason": "not_object", "raw": raw[:4096].decode("utf-8", "replace")},
                        )
                    raise ValueError("adapter message must be an object")
                if payload.get("type") == "event":
                    self.events.append(payload)
                    if self.recorder:
                        self.recorder.write(
                            "adapter_event",
                            payload,
                            connection_generation=self.connection_generation,
                        )
                    continue
                if payload.get("protocol", PROTOCOL) != PROTOCOL:
                    await self.refuse(reader, raw, payload["protocol"])
                    break
                try:
                    snapshot = Snapshot.model_validate(payload)
                    if snapshot.session in retired_sessions:
                        raise ValueError("adapter replayed a retired session")
                    if self.snapshot:
                        if snapshot.session == self.snapshot.session:
                            if snapshot.seq <= self.snapshot.seq:
                                raise ValueError("snapshot sequence did not increase")
                        else:
                            retired_sessions.add(self.snapshot.session)
                            if len(retired_sessions) > 256:
                                raise ValueError("too many sessions; reconnect adapter")
                except (ValueError, ValidationError) as error:
                    if self.recorder:
                        self.recorder.write(
                            "adapter_rejected",
                            {
                                "reason": str(error)[:500],
                                "raw": raw[:4096].decode("utf-8", "replace"),
                                "raw_bytes": len(raw),
                            },
                            connection_generation=self.connection_generation,
                        )
                    raise
                if self.snapshot is None:
                    LOG.info("The game is connected.")
                self.take(snapshot)
                if self.recorder:
                    self.recorder.write(
                        "snapshot",
                        snapshot.model_dump(),
                        session=snapshot.session,
                        seq=snapshot.seq,
                        connection_generation=self.connection_generation,
                    )
        except (TimeoutError, ValueError, ValidationError, ConnectionError) as error:
            reason = str(error) or f"it sent nothing for {SILENT_SECONDS} s"
            LOG.warning("Adapter disconnected: %s", reason)
        finally:
            if self.snapshot is not None and not self.closing:
                LOG.info("The game is disconnected. Waiting for it to connect again.")
            if self.recorder:
                self.recorder.write(
                    "adapter_connection",
                    {
                        "state": "disconnected",
                        "generation": self.connection_generation,
                        "session": self.snapshot.session if self.snapshot else None,
                    },
                )
            self.forget()
            self.writer = None
            self.connection_generation += 1
            writer.close()
            # A killed game resets the socket; closing it again must not raise.
            with contextlib.suppress(ConnectionError, OSError):
                await writer.wait_closed()

    def addressed(self, control: Control) -> Control:
        """The control with the game's own IDs."""
        return control.model_copy(update={
            "target": self.bodies.of(control.target),
            "taunt_target": self.bodies.of(control.taunt_target),
        })

    async def send(self, control: Control):
        control = self.addressed(control)
        if self.writer is None:
            if self.recorder:
                self.recorder.write(
                    "control_failed",
                    {"reason": "no_writer", **control.model_dump()},
                    session=control.session,
                    seq=control.based_on_seq,
                    revision=control.revision,
                )
            return
        if self.recorder:
            self.recorder.write(
                "control_attempt",
                control.model_dump(),
                session=control.session,
                seq=control.based_on_seq,
                revision=control.revision,
            )
        try:
            self.writer.write((control.model_dump_json() + "\n").encode())
            await within(0.2, self.writer.drain())
        except (ConnectionError, TimeoutError, OSError) as error:
            if self.recorder:
                self.recorder.write(
                    "control_failed",
                    {"reason": type(error).__name__, "error": str(error)[:250]},
                    session=control.session,
                    seq=control.based_on_seq,
                    revision=control.revision,
                )
            raise
        if self.recorder:
            self.recorder.write(
                "control",
                control.model_dump(),
                session=control.session,
                seq=control.based_on_seq,
                revision=control.revision,
            )
