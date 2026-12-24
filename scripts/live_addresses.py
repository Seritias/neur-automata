"""The addresses the live memory scripts read, for the game build that is running.

The build is told from the image in memory by PE timestamp and image size, as the
adapter does. An unknown build is refused: an address of another build reads
unrelated memory.
"""

import struct
from types import SimpleNamespace

from address_tables import tables

BASE = 0x140000000
# Globals only these scripts read. The adapter finds the entity list by a code scan
# and does not read the others. Build 26534214's were mapped from 7020666's and
# confirmed in both builds' code.
SCRIPT_ONLY = {
    "7020666": {
        "entity_list": 0x101C430, "entity_count": 0x101C420, "slow_motion": 0x1243E68,
        "save": 0xF505A8, "hacking_flags": 0x11DF06C, "hacking_phase": 0x11DF078,
    },
    "26534214": {
        "entity_list": 0x1029860, "entity_count": 0x1029850, "slow_motion": 0x12512E8,
        "save": 0xF5E478, "hacking_flags": 0x11EA244, "hacking_phase": 0x11EA248,
    },
}


def running_build(read) -> str:
    """The build mapped at BASE; `read(address, size)` reads the game's memory."""
    _, keys = tables()
    header = read(BASE, 0x400)
    pe = struct.unpack_from("<I", header, 0x3C)[0]
    if header[:2] != b"MZ" or pe + 84 > len(header) or header[pe : pe + 4] != b"PE\0\0":
        raise SystemExit("no executable image at the game's base address")
    # TimeDateStamp in the file header, SizeOfImage in the optional header.
    key = struct.unpack_from("<I", header, pe + 8)[0], struct.unpack_from("<I", header, pe + 80)[0]
    if key not in keys:
        raise SystemExit(
            f"unknown game build (PE timestamp {key[0]:#x}, image size {key[1]:#x}); "
            f"these scripts know builds {' and '.join(sorted(keys.values(), key=int))}"
        )
    return keys[key]


def addresses(read) -> SimpleNamespace:
    """Every address of the running build, absolute: the adapter's table and SCRIPT_ONLY."""
    build = running_build(read)
    builds, _ = tables()
    named = {name: values[0] for name, values in builds[build].items()} | SCRIPT_ONLY[build]
    return SimpleNamespace(build=build, **{name: BASE + rva for name, rva in named.items()})
