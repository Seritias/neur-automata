"""Build the diagnostic NieR:Automata x64 dinput8 proxy DLL.

With --move it builds native/build/dinput8-move.dll instead, for developers: the same
DLL, which can also move the player for scripts/teleport.py, start and end hacking
minigames for scripts/start_hack.py and scripts/end_hack.py, and start the credits of
ending E for scripts/ending_e.py. It keeps the game's network off.
"""

import argparse
import hashlib
import subprocess
import sys
import tarfile
import urllib.request
from io import BytesIO
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
parser.add_argument("--move", action="store_true",
                    help="Development: build dinput8-move.dll, with the cheats for tests")
MOVE = parser.parse_args().move
ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "native"
OUT = NATIVE / "build"
OUT.mkdir(exist_ok=True)
JSON_URL = (
    "https://raw.githubusercontent.com/nlohmann/json/v3.11.2/single_include/nlohmann/json.hpp"
)
JSON_SHA256 = "665fa14b8af3837966949e8eb0052d583e2ac105d3438baba9951785512cf921"
header = OUT / "deps" / "nlohmann" / "json.hpp"
header.parent.mkdir(parents=True, exist_ok=True)
if not header.exists() or hashlib.sha256(header.read_bytes()).hexdigest() != JSON_SHA256:
    payload = urllib.request.urlopen(JSON_URL, timeout=30).read()
    if hashlib.sha256(payload).hexdigest() != JSON_SHA256:
        raise RuntimeError("nlohmann/json download failed SHA-256 verification")
    header.write_bytes(payload)
MINHOOK_URL = "https://github.com/TsudaKageyu/minhook/archive/refs/tags/v1.3.4.tar.gz"
MINHOOK_SHA256 = "1aebeae4ca898330c507860acc2fca2eb335fe446a3a2b8444c3bf8b2660a14e"
minhook_root = OUT / "deps" / "minhook"
minhook_header = minhook_root / "include" / "MinHook.h"
sources = ["src/hook.c", "src/buffer.c", "src/trampoline.c", "src/hde/hde64.c"]
minhook_missing = (
    not minhook_header.exists()
    or not (minhook_root / "LICENSE.txt").exists()
    or not all((minhook_root / source).exists() for source in sources)
)
if minhook_missing:
    payload = urllib.request.urlopen(MINHOOK_URL, timeout=30).read()
    if hashlib.sha256(payload).hexdigest() != MINHOOK_SHA256:
        raise RuntimeError("MinHook download failed SHA-256 verification")
    with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            relative = Path(member.name).relative_to("minhook-1.3.4")
            wanted = relative.parts[0] in {"src", "include"} or relative == Path("LICENSE.txt")
            if not wanted:
                continue
            destination = minhook_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source:
                destination.write_bytes(source.read())
objects = []
for source in sources:
    obj = OUT / (Path(source).stem + ".o")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ziglang",
            "cc",
            "-target",
            "x86_64-windows-gnu",
            "-O2",
            "-I",
            str(minhook_root / "include"),
            "-c",
            str(minhook_root / source),
            "-o",
            str(obj),
        ],
        cwd=ROOT,
        check=True,
    )
    objects.append(str(obj))
cmd = [
    sys.executable,
    "-m",
    "ziglang",
    "c++",
    "-target",
    "x86_64-windows-gnu",
    "-std=c++20",
    "-O2",
    "-shared",
    "-fno-rtti",
    "-Wall",
    "-Wextra",
    "-Werror",
    *(["-DNEUR_PROBE_MOVE"] if MOVE else []),
    "-I",
    str(OUT / "deps"),
    "-I",
    str(minhook_root / "include"),
    str(NATIVE / "dinput8.cpp"),
    "-o",
    str(OUT / ("dinput8-move.dll" if MOVE else "dinput8.dll")),
    *objects,
    "-lws2_32",
    "-lole32",
    "-luuid",
]
print(" ".join(cmd))
subprocess.run(cmd, cwd=ROOT, check=True)
