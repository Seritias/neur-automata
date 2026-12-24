import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import address_tables  # noqa: E402
import live_addresses  # noqa: E402


def image(timestamp: int, size: int):
    """A reader over a PE header with that timestamp and image size at the game's base."""
    header = bytearray(0x400)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 0x100)
    header[0x100:0x104] = b"PE\0\0"
    struct.pack_into("<I", header, 0x108, timestamp)
    struct.pack_into("<I", header, 0x150, size)

    def read(address, length):
        assert address == live_addresses.BASE
        return bytes(header[:length])

    return read


def test_each_build_reads_its_own_addresses():
    builds, keys = address_tables.tables()
    seen = {}
    for (timestamp, size), build in keys.items():
        at = live_addresses.addresses(image(timestamp, size))
        assert at.build == build
        assert at.flags_sta == live_addresses.BASE + builds[build]["flags_sta"][0]
        own = live_addresses.SCRIPT_ONLY[build]
        assert at.entity_list == live_addresses.BASE + own["entity_list"]
        seen[build] = at
    assert set(seen) == {"7020666", "26534214"} == set(live_addresses.SCRIPT_ONLY)
    # No address of one build is silently used for the other.
    old, new = vars(seen["7020666"]), vars(seen["26534214"])
    assert old.keys() == new.keys() and all(old[name] != new[name] for name in old)


def test_an_unknown_build_is_refused():
    # NieRAutomataCompat.exe, which the adapter rejects too.
    with pytest.raises(SystemExit, match="unknown game build"):
        live_addresses.addresses(image(0x6AC89501, 0x18B0000))
    with pytest.raises(SystemExit, match="no executable image"):
        live_addresses.addresses(lambda address, length: bytes(length))


def test_the_probe_table_reads_whole():
    probe = address_tables.probe_table()
    assert probe["build"] == "26534214"
    sites = dict(probe["sites"])
    assert len(sites) == len(probe["sites"]) and set(sites) <= set(probe["table"])
    # The byte the lock-on patch changes is inside the checked pattern.
    pattern = sites["lockon_difficulty"].split()
    assert int(pattern[probe["lockon_level_offset"]], 16) == probe["lockon_level"]
