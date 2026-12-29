"""What the terminal shows. A stream can show it too, and people paste it into public issues."""

import re
from pathlib import Path


def without_home(text: str) -> str:
    """The text with ~ for the home folder, which often has the person's real name."""
    home = Path.home()
    # Where /home is a link, the game's folder comes with the other name, which can contain this.
    for folder in sorted({home, home.resolve()}, key=lambda path: len(str(path)), reverse=True):
        if folder != Path(folder.anchor):
            # Windows errors name a file with every backslash doubled.
            name = re.escape(str(folder)).replace(r"\\", r"\\{1,2}")
            text = re.sub(name + r"(?![\w-])", "~", text)
    return text


class Shown:
    """Standard output or standard error, without the home folder."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text: str) -> int:
        return self.stream.write(without_home(text))

    def __getattr__(self, name: str):
        return getattr(self.stream, name)


def host_of(url: str) -> str:
    """Scheme, host and port of an address. The rest of it can hold a password or a token."""
    # An @ further on can belong to a password with a / or # in it, so that no host is certain.
    parts = re.match(r"([\w.+-]+://)?(?:[^/?#]*@)?([^/?#@]*)[^@]*$", url)
    return (parts[1] or "") + parts[2] if parts else "…"


def only_hosts(text: str) -> str:
    """The text with each address in it cut to what `host_of` shows."""
    return re.sub(r"[\w.+-]+://\S+", lambda address: host_of(address[0]), text)
