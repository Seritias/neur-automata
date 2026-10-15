"""Bounded auxiliary logs and reproducibility metadata for a play session."""

import contextlib
import hashlib
import json
import os
import threading
from pathlib import Path


class BoundedLog:
    """Drain child stdout even after its on-disk budget has been exhausted."""

    def __init__(self, path: Path, limit: int = 32 * 1024 * 1024):
        self.path, self.limit = path, limit
        self.written = self.omitted = 0
        self.error = None
        self.reader, self.writer = os.pipe()
        self.thread = threading.Thread(target=self._drain, daemon=True)
        self.thread.start()

    def fileno(self):
        return self.writer

    def _drain(self):
        output = None
        try:
            try:
                output = self.path.open("wb")
            except OSError as error:
                self.error = str(error)
            with os.fdopen(self.reader, "rb", buffering=0) as source:
                while chunk := source.read(65536):
                    keep = chunk[: max(0, self.limit - self.written)] if output else b""
                    if keep:
                        try:
                            output.write(keep)
                            output.flush()
                            self.written += len(keep)
                        except OSError as error:
                            self.error = str(error)
                            with contextlib.suppress(OSError):
                                output.close()
                            output = None
                            keep = b""
                    self.omitted += len(chunk) - len(keep)
        finally:
            if output:
                with contextlib.suppress(OSError):
                    output.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close_writer()

    def close_writer(self):
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None

    def finish(self):
        self.close_writer()
        self.thread.join(timeout=2)
        return {
            "file": self.path.name,
            "bytes": self.written,
            "omitted_bytes": self.omitted,
            "error": self.error,
            "drain_incomplete": self.thread.is_alive(),
        }


class NativeLogSlice:
    def __init__(self, source: Path, destination: Path, limit: int = 16 * 1024 * 1024):
        self.source, self.destination, self.limit = source, destination, limit
        self.offset = self.written = self.omitted = self.replacements = 0
        self.identity = None
        self.error = None
        try:
            stat = source.stat()
            self.identity, self.offset = (stat.st_dev, stat.st_ino), stat.st_size
        except FileNotFoundError:
            pass
        self.start_offset = self.offset

    def poll(self):
        try:
            with self.source.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                identity = (stat.st_dev, stat.st_ino)
                if self.identity != identity or stat.st_size < self.offset:
                    if self.identity is not None:
                        self.replacements += 1
                    self.identity, self.offset = identity, 0
                stream.seek(self.offset)
                if self.written >= self.limit:
                    self.omitted += max(0, stat.st_size - self.offset)
                    self.offset = stat.st_size
                    return
                chunk = stream.read(1024 * 1024)
                self.offset += len(chunk)
            keep = chunk[: max(0, self.limit - self.written)]
            if keep:
                with self.destination.open("ab") as output:
                    output.write(keep)
                self.written += len(keep)
            self.omitted += len(chunk) - len(keep)
        except FileNotFoundError:
            pass
        except OSError as error:
            self.error = str(error)

    def status(self):
        try:
            unread = max(0, self.source.stat().st_size - self.offset)
        except OSError:
            unread = None
        return {
            "file": self.destination.name,
            "start_offset": self.start_offset,
            "end_offset": self.offset,
            "bytes": self.written,
            "omitted_bytes": self.omitted,
            "replacements": self.replacements,
            "error": self.error,
            "unread_bytes": unread,
        }

    def finish(self):
        for _ in range(18):
            self.poll()
            if not self.status()["unread_bytes"] or self.error:
                break
        return self.status()


def fingerprints(root: Path, game: Path) -> dict:
    files = [root / "pyproject.toml"]
    for directory, pattern in (
        ("src", "*.py"),
        ("scripts", "*.py"),
        ("native", "*.cpp"),
        ("native", "*.hpp"),
    ):
        files.extend((root / directory).rglob(pattern))
    source = {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
        if p.is_file()
    }
    installed = {}
    for name in (
        "dinput8.dll",
        "neur-automata-native.json",
        "neur-automata-catalog.json",
        "NieRAutomata.exe",
    ):
        path = game / name
        if path.is_file():
            with path.open("rb") as stream:
                installed[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "source_sha256": source,
        "installed_sha256": installed,
        "source_bundle_sha256": hashlib.sha256(
            json.dumps(source, sort_keys=True).encode()
        ).hexdigest(),
    }
