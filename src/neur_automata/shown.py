"""What the terminal shows. A stream can show it too, and people paste it into public issues."""

import logging
import re
import sys
import traceback
from pathlib import Path


def without_home(text: str) -> str:
    """The text with ~ for the home folder, which often has the person's real name."""
    home = Path.home()
    # Where /home is a link, the game's folder comes with the other name, which can contain this.
    for folder in sorted({home, home.resolve()}, key=lambda path: len(str(path)), reverse=True):
        if folder != Path(folder.anchor):
            text = re.sub(re.escape(str(folder)) + r"(?![\w-])", "~", text)
    return text


def host_of(url: str) -> str:
    """Scheme, host and port of an address. The rest of it can hold a password or a token."""
    scheme, host = re.match(r"(\w+://)?(?:[^/?#]*@)?([^/?#]*)", url).groups()
    return (scheme or "") + host


class LogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return without_home(super().format(record))


def crash(*error) -> None:
    """In place of sys.excepthook: a traceback names the folder of every file."""
    sys.stderr.write(without_home("".join(traceback.format_exception(*error))))
