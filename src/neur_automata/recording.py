"""Bounded, off-loop JSONL recording for a playthrough."""

import copy
import json
import logging
import os
import queue
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

LOG = logging.getLogger(__name__)

# Eight hours at the 7.3 MiB a minute of the busiest five minutes recorded so far, and some room.
DEFAULT_MAX_MIB = 4096


class SessionRecorder:
    def __init__(
        self,
        record_dir: Path | None = None,
        trace_path: Path | None = None,
        max_bytes: int = DEFAULT_MAX_MIB * 1024**2,
        segment_bytes: int = 16 * 1024**2,
        queue_limit: int = 2048,
    ):
        if (record_dir is None) == (trace_path is None):
            raise ValueError("choose exactly one recording destination")
        if max_bytes <= 0 or segment_bytes <= 0 or queue_limit < 16:
            raise ValueError("invalid recording bounds")
        self.record_dir = Path(record_dir) if record_dir is not None else None
        self.trace_path = Path(trace_path) if trace_path is not None else None
        if self.record_dir is not None:
            self.record_dir.mkdir(parents=True, exist_ok=True)
            if any(self.record_dir.iterdir()):
                raise FileExistsError(
                    f"The folder {self.record_dir} is not empty. Pass a new folder to --record-dir."
                )
        else:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.segment_bytes = segment_bytes
        self.queue_limit = queue_limit
        self._queue: queue.Queue[tuple | None] = queue.Queue(maxsize=queue_limit)
        self._lock = threading.Lock()
        self._dropped: Counter[str] = Counter()
        self._accepted = 0
        self._written = 0
        self._bytes = 0
        self._segments = 0
        self._segment_ranges: list[dict] = []
        self._event_id = 0
        self._state = "running"
        self._error: str | None = None
        self._closing = False
        self._critical = {
            "adapter_rejected",
            "adapter_connection",
            "control",
            "control_failed",
            "action_execute",
            "action_replay",
            "action_rejected",
            "ws_failed",
            "ws_connection",
            "recording_stopped",
            "context_delivery",
            "force_delivery",
            "speech_delivery",
            "in",
            "out",
        }
        self._thread = threading.Thread(
            target=self._run, name="neur-automata-recorder", daemon=True
        )
        self._thread.start()

    def write(self, kind: str, data, **correlation) -> None:
        # Preserve the event at this boundary; JSON conversion belongs to the writer.
        payload = copy.deepcopy(data)
        with self._lock:
            if self._closing or self._state != "running":
                self._dropped[kind] += 1
                return
            reserve = min(64, max(1, self.queue_limit // 4))
            if kind not in self._critical and self._queue.qsize() >= self.queue_limit - reserve:
                self._dropped[kind] += 1
                return
            try:
                self._queue.put_nowait(
                    (kind, payload, correlation, time.monotonic(), datetime.now(UTC).isoformat())
                )
                self._accepted += 1
            except queue.Full:
                self._dropped[kind] += 1

    @property
    def status(self) -> dict:
        with self._lock:
            return self._status_locked()

    def _status_locked(self) -> dict:
        return {
            "state": self._state,
            "accepted": self._accepted,
            "written": self._written,
            "dropped_by_kind": dict(self._dropped),
            "bytes": self._bytes,
            "segments": self._segments,
            "error": self._error,
            "queue_limit": self.queue_limit,
            "max_bytes": self.max_bytes,
            "segment_bytes": self.segment_bytes,
            "segment_ranges": copy.deepcopy(self._segment_ranges),
            "coverage": {
                "snapshot": "one per validated adapter line",
                "native_events": "bounded by native and bridge queues",
                "websocket_out": "send completion, not receiver processing",
            },
        }

    def _save_status(self) -> None:
        if self.record_dir is None:
            return
        path = self.record_dir / "status.json"
        temporary = self.record_dir / "status.json.tmp"
        with self._lock:
            state = self._status_locked()
        temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)

    def _run(self) -> None:
        file = None
        file_bytes = 0
        last_status = 0.0
        last_flush = 0.0
        previous_drops = Counter()

        def append(kind, data, correlation, mono, wall, *, reserve=1024):
            nonlocal file, file_bytes
            event_id = self._event_id + 1
            row = {
                "schema": 1,
                "event_id": event_id,
                "t": mono,
                "wall_time": wall,
                "kind": kind,
                "data": data,
                **correlation,
            }
            text = json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
            encoded = text.encode("utf-8", "replace")  # Neuro can send half an emoji
            if self._bytes + len(encoded) + reserve > self.max_bytes:
                return False
            if file is None or (self.record_dir and file_bytes + len(encoded) > self.segment_bytes):
                if file is not None:
                    file.flush()
                    file.close()
                self._segments += 1
                number = self._segments
                path = (
                    self.record_dir / f"events-{number:06d}.jsonl"
                    if self.record_dir
                    else self.trace_path
                )
                file = path.open("xb" if self.record_dir else "wb")
                file_bytes = 0
                if self.record_dir:
                    self._segment_ranges.append(
                        {
                            "file": path.name,
                            "first_event_id": event_id,
                            "last_event_id": event_id,
                            "bytes": 0,
                        }
                    )
            file.write(encoded)
            file_bytes += len(encoded)
            with self._lock:
                self._event_id = event_id
                self._bytes += len(encoded)
                self._written += 1
                if self.record_dir:
                    segment = self._segment_ranges[-1]
                    segment["last_event_id"] = event_id
                    segment["bytes"] = file_bytes
            return True

        try:
            while True:
                try:
                    item = self._queue.get(timeout=0.1)
                except queue.Empty:
                    item = ()
                if item is None:
                    break
                if item:
                    kind, data, correlation, mono, wall = item
                    if self._state in ("cap_reached", "write_failed"):
                        with self._lock:
                            self._dropped[kind] += 1
                    elif not append(kind, data, correlation, mono, wall):
                        with self._lock:
                            self._state = "cap_reached"
                            self._dropped[kind] += 1
                        append(
                            "recording_stopped",
                            {"reason": "cap_reached", "dropped_kind": kind},
                            {},
                            time.monotonic(),
                            datetime.now(UTC).isoformat(),
                            reserve=0,
                        )
                        LOG.warning("Recording cap reached: %s", self.record_dir)
                        print("Recording cap reached; earlier segments retained", file=sys.stderr)
                now = time.monotonic()
                if now - last_flush >= 0.5:
                    if file is not None:
                        file.flush()
                    last_flush = now
                if now - last_status >= 1:
                    with self._lock:
                        drops = self._dropped.copy()
                    if drops != previous_drops and self._state == "running":
                        if append(
                            "recording_health",
                            {"dropped_by_kind": dict(drops)},
                            {},
                            now,
                            datetime.now(UTC).isoformat(),
                        ):
                            previous_drops = drops
                    self._save_status()
                    last_status = now
            if file is not None:
                file.flush()
            with self._lock:
                if self._state == "running":
                    self._state = "closed"
        except (OSError, TypeError, ValueError, OverflowError) as error:
            with self._lock:
                self._state = "write_failed"
                self._error = str(error)
            print(f"Recording failed: {error}", file=sys.stderr)
            LOG.error("Recording failed: %s", error)
        finally:
            if file is not None:
                try:
                    file.close()
                except OSError as error:
                    with self._lock:
                        self._state = "write_failed"
                        self._error = str(error)
                    print(f"Recording close failed: {error}", file=sys.stderr)
            while True:
                try:
                    pending = self._queue.get_nowait()
                except queue.Empty:
                    break
                if pending is not None:
                    with self._lock:
                        self._dropped[pending[0]] += 1
            try:
                self._save_status()
            except OSError as error:
                print(f"Recording status failed: {error}", file=sys.stderr)

    def close(self) -> dict:
        with self._lock:
            if not self._closing:
                self._closing = True
        if self._thread.is_alive():
            try:
                self._queue.put(None, timeout=5)
            except queue.Full:
                with self._lock:
                    self._error = "writer did not drain before close timeout"
                    self._state = "write_failed"
            self._thread.join(timeout=5)
            if self._thread.is_alive():
                with self._lock:
                    self._error = "writer did not close before timeout"
                    self._state = "write_failed"
                print("Recording writer did not close before timeout", file=sys.stderr)
        return self.status
