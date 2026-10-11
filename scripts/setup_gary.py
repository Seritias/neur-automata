#!/usr/bin/env python3
"""Download the pinned official Gary Linux AppImage without installing packages."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.2"
ASSET = f"Gary-{VERSION}_linux-amd64.AppImage"
URL = f"https://github.com/Govorunb/gary/releases/download/v{VERSION}/{ASSET}"
SHA256 = "52da9c4af50fc11a19217ba1128fea6d134ebcf210128f11726972fa2d8b6897"


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def install(destination: Path, *, url: str = URL) -> Path:
    """Fetch and atomically install the release asset after digest verification."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if digest(destination) == SHA256:
            destination.chmod(destination.stat().st_mode | 0o111)
            return destination
        raise RuntimeError(f"Existing {destination} does not match Gary {VERSION}; remove it first")
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with urllib.request.urlopen(url) as response:
                shutil.copyfileobj(response, stream)
            if digest(temporary) != SHA256:
                raise RuntimeError("Downloaded Gary asset failed its published SHA-256 check")
            temporary.chmod(0o755)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=ROOT / ".tools" / "gary" / ASSET)
    args = parser.parse_args()
    try:
        print(f"Gary {VERSION} ready: {install(args.destination.resolve())}")
    except (OSError, RuntimeError, urllib.error.URLError) as error:
        parser.exit(1, f"Cannot set up Gary: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
