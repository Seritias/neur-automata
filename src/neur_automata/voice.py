"""The stand-in's ears and voice: a terminal and two shell commands.

None of them can stop the stand-in. What goes wrong with one is logged once.
"""

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import Callable

LOG = logging.getLogger(__name__)

# No line takes this long to read out, so the command hangs.
SPEAK_SECONDS = 60.0
# The pause after each line keeps a command that floods its output from starving the rest.
LISTEN_PAUSE_SECONDS = 0.05
MAX_LINE_CHARS = 500


def clean(raw: bytes) -> str:
    """One line of text without control characters, or "" if it holds no words."""
    text = raw.decode("utf-8", "ignore")
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text[:MAX_LINE_CHARS] if any(c.isalnum() for c in text) else ""


@contextlib.asynccontextmanager
async def running(command: str, **pipes):
    """A shell command in its own process group, which is killed if it still runs at the end."""
    process = await asyncio.create_subprocess_shell(command, start_new_session=True, **pipes)
    try:
        yield process
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            # wait() alone may need the end of the output, which a full reader never gets to.
            await process.communicate()


async def listen(command: str, heard: Callable[[str], None]) -> None:
    """Pass on each line that the command prints, until it ends."""
    overlong = False
    try:
        async with running(
            command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE
        ) as process:
            while True:
                try:
                    raw = await process.stdout.readline()
                except ValueError:  # longer than the reader's buffer, which is now empty
                    if not overlong:
                        LOG.warning("--listen printed a line that is too long; ignored")
                    overlong = True
                    raw = b"\n"
                if not raw:
                    break
                if line := clean(raw):
                    heard(line)
                await asyncio.sleep(LISTEN_PAUSE_SECONDS)
    except OSError as error:
        LOG.warning("--listen could not run: %s", error)
        return
    LOG.warning("--listen ended; the stand-in no longer hears that command")


@contextlib.contextmanager
def typed_lines(fd: int | None, heard: Callable[[str], None]):
    """Pass on each line typed into the terminal `fd` while the block runs."""
    if fd is None:
        yield
        return
    loop = asyncio.get_running_loop()

    def read() -> None:
        try:
            # Reading from the background would stop the whole process.
            foreground = os.tcgetpgrp(fd) == os.getpgrp()
        except OSError:  # not the controlling terminal, so there is no background
            foreground = True
        try:
            raw = os.read(fd, 4096) if foreground else b""
        except OSError:
            raw = b""
        if not raw:
            loop.remove_reader(fd)
            LOG.info("No longer reading lines from the terminal")
        for part in raw.splitlines():
            if line := clean(part):
                heard(line)

    try:
        loop.add_reader(fd, read)
    except (OSError, NotImplementedError) as error:
        LOG.warning("Cannot read lines from the terminal: %s", error)
    try:
        yield
    finally:
        with contextlib.suppress(OSError, NotImplementedError):
            loop.remove_reader(fd)


class Speaker:
    """Runs the command once per line, one after the other, with the line on standard input."""

    def __init__(self, command: str):
        self.command = command
        self.waiting: str | None = None
        self.wake = asyncio.Event()
        self.warned = False

    def say(self, text: str) -> None:
        """Speak this next, in place of a line that has not started yet."""
        self.waiting = text
        self.wake.set()

    async def run(self) -> None:
        while True:
            await self.wake.wait()
            self.wake.clear()
            text, self.waiting = self.waiting, None
            problem = await self.speak(text)
            if problem and not self.warned:
                self.warned = True
                LOG.warning("--speak %s; further failures are not logged", problem)

    async def speak(self, text: str) -> str | None:
        """Read one line out; what went wrong, if anything."""
        try:
            async with running(
                self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL
            ) as process:
                async with asyncio.timeout(SPEAK_SECONDS):
                    await process.communicate(f"{text}\n".encode("utf-8", "replace"))
        except TimeoutError:
            return f"did not end within {SPEAK_SECONDS:.0f} s and was stopped"
        except OSError as error:
            return f"could not run: {error}"
        return f"ended with exit code {process.returncode}" if process.returncode else None
