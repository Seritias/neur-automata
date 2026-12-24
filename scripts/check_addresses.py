"""Check native/'s address tables against game executables on disk (development tool).

Usage: python scripts/check_addresses.py EXE... [--tsv addresses.tsv]

Picks each executable's table by PE timestamp and image size, as the adapter does,
then checks every scan, expected-bytes check, vtable slot and text caller against
the file. The code section must not be encrypted: build 7020666 needs a decrypted
dump. With --tsv, also checks that each address of build 26534214 is the new_rva of
the verified row for its 7020666 address. Needs `pip install pefile`.
"""

import argparse
import csv
import re
import struct
import sys
from pathlib import Path

import pefile

NATIVE = Path(__file__).resolve().parents[1] / "native"
OLD, NEW = "7020666", "26534214"
# Vtable slots the adapter reads: (vtable field, slot offset, function field).
SLOTS = (
    ("bullet_vtable", 0x40, "bullet_update"),
    ("collider_vtable", 0x20, "raycast_method"),
)


def source(name: str) -> str:
    return re.sub(r"//[^\n]*", "", (NATIVE / name).read_text(encoding="utf-8"))


def numbers(text: str) -> list[int]:
    return [int(n, 0) for n in re.findall(r"0x[0-9a-fA-F]+|\d+", text)]


def tables() -> tuple[dict[str, dict[str, list[int]]], dict[tuple[int, int], str]]:
    """Field name -> addresses for each build, and the builds by (timestamp, size)."""
    text = source("addresses.hpp")
    builds = {
        build: {
            name: numbers(value)
            for name, value in re.findall(r"\.(\w+) = (\{[^}]*\}|\w+)", body)
        }
        for build, body in re.findall(r"Addresses build_(\d+)\{(.*?)\n\};", text, re.S)
    }
    keys = {
        (int(stamp, 0), int(size, 0)): build
        for stamp, size, build in re.findall(
            r"timestamp == (\w+) && image_size == (\w+)\)\s*return &build_(\d+)", text
        )
    }
    declared = re.findall(r"(?:uint32_t|>) (\w+);", text.split("struct Addresses {")[1]
                          .split("\n};")[0])
    for build, table in builds.items():
        if list(table) != declared:
            raise SystemExit(f"could not read every field of build_{build}")
    if set(keys.values()) != set(builds):
        raise SystemExit("could not read addresses_for")
    return builds, keys


class Report:
    def __init__(self):
        self.failed = 0

    def check(self, what: str, good: bool):
        self.failed += not good
        print(f"  {'ok  ' if good else 'FAIL'} {what}")


def hexes(values) -> str:
    return ", ".join(f"{v:x}" for v in values)


def find(section: bytes, start: int, pattern: str) -> list[int]:
    expression = b"".join(
        b"." if byte == "?" else re.escape(bytes([int(byte, 16)])) for byte in pattern.split()
    )
    return [start + m.start() for m in re.finditer(b"(?=" + expression + b")", section, re.S)]


def check_exe(path: Path, builds, keys, report: Report) -> dict[str, dict[str, int]]:
    """Check one executable; returns what the scans found, by build."""
    pe = pefile.PE(str(path), fast_load=True)
    key = (pe.FILE_HEADER.TimeDateStamp, pe.OPTIONAL_HEADER.SizeOfImage)
    build = keys.get(key)
    print(f"{path.name}: timestamp {key[0]:#x}, image size {key[1]:#x} -> "
          + (f"build {build}" if build else "rejected, no table"))
    if build is None:
        return {}
    table = {name: values[0] for name, values in builds[build].items()}
    image = pe.get_memory_mapped_image()
    base = pe.OPTIONAL_HEADER.ImageBase
    text = next(s for s in pe.sections if s.Name.startswith(b".text"))
    start = text.VirtualAddress
    section = image[start : start + text.Misc_VirtualSize]
    code = source("code_checks.hpp")

    def u32(rva):
        return struct.unpack_from("<I", image, rva)[0]

    def target(rva):
        """Where the rel32 at rva points."""
        return (rva + 4 + u32(rva)) & 0xFFFFFFFF

    # The scans, as find_loaded_image uses them.
    scans = {
        name: find(section, start, "".join(re.findall(r'"([^"]*)"', value)))
        for name, value in re.findall(r"char (\w+)_scan\[\] =([^;]*);", code)
    }
    found = {}
    report.check(f"processed scan: 1 match at {hexes(scans['processed'])}",
                 len(scans["processed"]) == 1)
    report.check(f"entity scan: 1 match at {hexes(scans['entity'])}", len(scans["entity"]) == 1)
    if len(scans["processed"]) == 1:
        processed = found["processed"] = scans["processed"][0]
        gap = image.rfind(b"\xcc\xcc\xcc", processed - 0x1000, processed)
        entry = found["process_buttons"] = gap + 3
        held = [h for h in scans["held"] if entry <= h < processed]
        report.check(f"ProcessButtons entry {entry:x}: 1 held match inside",
                     gap > 0 and len(held) == 1)
        prologue = bytes(numbers(re.search(r"process_buttons_entry\[\] = \{([^}]*)\}", code)[1]))
        report.check(f"ProcessButtons entry {entry:x}: {len(prologue)} bytes",
                     image[entry : entry + len(prologue)] == prologue)
    if len(scans["entity"]) == 1:
        entity = scans["entity"][0]
        found["entity_list"] = target(entity + 7)
        found["entity_count"] = target(entity - 6)
        report.check(f"entity list {found['entity_list']:x}, count {found['entity_count']:x}",
                     image[entity - 8 : entity - 6] == b"\x3b\x0d")

    checks = re.findall(r"Check \w+\{&Addresses::(\w+), \{([^}]*)\}\}", code)
    if len(checks) != len(re.findall(r"inline constexpr Check ", code)):
        raise SystemExit("could not read every code check")
    for name, value in checks:
        expected, at = bytes(numbers(value)), table[name]
        report.check(f"{name} {at:x}: {len(expected)} bytes",
                     image[at : at + len(expected)] == expected)

    # Checks with relative displacements, which the adapter computes.
    for name in ("r010_copy_calls", "beam_copy_call"):
        for at in builds[build][name]:
            report.check(f"{name} {at:x}: calls copy_vec4",
                         image[at] == 0xE8 and target(at + 1) == table["copy_vec4"])
    at = table["raycast"]
    wrapper = bytearray(numbers(re.search(r"35> code\{([^}]*)\}", code)[1]))
    struct.pack_into("<i", wrapper, 21, table["collision_world"] - (at + 25))
    struct.pack_into("<i", wrapper, 26, table["raycast_query"] - (at + 30))
    report.check(f"raycast {at:x}: {len(wrapper)} bytes", image[at : at + 35] == wrapper)
    for vtable, offset, method in SLOTS:
        slot = struct.unpack_from("<Q", image, table[vtable] + offset)[0]
        report.check(f"{vtable} {table[vtable]:x} slot +{offset:x} holds {method}",
                     slot == base + table[method])

    # The adapter does not check the text callers itself.
    for at in builds[build]["text_callers"]:
        report.check(f"text_callers {at:x}: returns from a call to render_text",
                     image[at - 5] == 0xE8 and target(at - 4) == table["render_text"])
    return {build: found}


def check_tsv(path: Path, builds, scanned, report: Report):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = {
            int(row["old_rva"], 16): row
            for row in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
        }
    print(f"{path.name}: build {NEW} against its verified rows")

    def matches(old: int, new: int) -> bool:
        row = rows.get(old)
        return bool(row) and row["status"] == "verified" and int(row["new_rva"], 16) == new

    count = 0
    for name, olds in builds[OLD].items():
        news = builds[NEW][name]
        count += len(news)
        if len(olds) != len(news) or not all(map(matches, olds, news)):
            report.check(f"{name}: {hexes(olds)} -> {hexes(news)}", False)
    report.check(f"{count} addresses in {len(builds[NEW])} fields compared", count > 0)
    if {OLD, NEW} <= set(scanned):
        for name, old in scanned[OLD].items():
            new = scanned[NEW][name]
            report.check(f"scan result {name}: {old:x} -> {new:x}", matches(old, new))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("exe", type=Path, nargs="+")
    parser.add_argument("--tsv", type=Path, help="old to new address map")
    args = parser.parse_args()
    builds, keys = tables()
    report = Report()
    scanned = {}
    for exe in args.exe:
        scanned |= check_exe(exe, builds, keys, report)
    if args.tsv:
        check_tsv(args.tsv, builds, scanned, report)
    print(f"{report.failed} failed")
    sys.exit(bool(report.failed))


if __name__ == "__main__":
    main()
