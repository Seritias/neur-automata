"""Check native/'s address tables against game executables on disk (development tool).

Usage: python scripts/check_addresses.py EXE... [--tsv addresses.tsv]

Picks each executable's table by PE timestamp and image size, as the adapter does,
then checks every scan, expected-bytes check, vtable slot and text caller against
the file. For build 26534214 it also checks the probe (native/probe.hpp): the code
at every site it hooks, patches or calls, and a reference in the executable to each
of its other addresses. The code section must not be encrypted; an executable that
SteamStub protects needs a decrypted dump. With --tsv, also checks that each address
of build 26534214 is the new_rva of a verified row. Needs `pip install pefile`.
"""

import argparse
import csv
import re
import struct
import sys
from pathlib import Path

import pefile
from address_tables import numbers, probe_table, source, tables
from live_addresses import SCRIPT_ONLY

MAPPED = "26534214"  # the build the --tsv map leads to
# Vtable slots the adapter reads: (vtable field, slot offset, function field).
SLOTS = (
    ("bullet_vtable", 0x40, "bullet_update"),
    ("collider_vtable", 0x20, "raycast_method"),
)
# Functions of build 26534214 that the probe does not use and that pin one of its
# addresses: each holds a reference the probe's table must agree with.
DIFFICULTY_GETTER = 0x9CAAB0  # mov eax, [difficulty]; ret
SELF_DESTRUCT_START = 0x47E0B0  # starts action 0x37; tests the setting
PET_COUNTER = 0x4C9200  # adds to the petting counts
UI_STEP_CALL = 0x9D51CD  # the UI step's only caller: lea rcx, [manager]; call
OPTS_VTABLE = 0xC28520  # what ties opts_init and opts_destroy to the options class
WINDOW_VTABLE = 0xD03D40  # cUINormalMessageWindow, the dialogue window's class
# References the probe's addresses must agree with: (from, offset of the rel32,
# bytes of the instruction after it, to). A name is a field of the probe's table
# or, failing that, of the adapter's.
PROBE_LINKS = (
    ("lockon_difficulty", 1, 0, DIFFICULTY_GETTER),
    (DIFFICULTY_GETTER, 2, 0, "difficulty"),
    ("self_destruct_input", 0x06, 4, "flags_stop"),
    ("self_destruct_input", 0x12, 4, "flags_stop2"),
    ("self_destruct_input", 0x1E, 4, "flags_game"),
    (SELF_DESTRUCT_START, 0x22D, 1, "self_destruct_setting"),
    (PET_COUNTER, 0x158, 0, "pet_counts"),
    ("auto_use_item", 0x132, 0, "item_manager"),
    ("auto_use_item", 0x137, 0, "item_count"),
    ("auto_use_item", 0x298, 0, "use_item"),
    ("auto_use_item", 0x29F, 0, "item_log"),
    ("item_log", 0x43, 0, "item_manager"),
    ("item_count", 0x14, 0, "inventory"),
    ("item_usable", 0x56, 0, "inventory"),
    ("opts_init", 0x11, 0, OPTS_VTABLE),
    ("opts_destroy", 0x1A, 0, OPTS_VTABLE),
    ("string_intern", 0x68, 0, "string_release"),
    ("choice_confirm", 0x28, 1, "choice_recorder"),
    (UI_STEP_CALL, -4, 0, "message_manager"),
    (UI_STEP_CALL, 1, 0, "ui_step"),
)
# Probe addresses that are not verified rows of the --tsv map: they were confirmed by
# reading the code, and a link above or a vtable slot pins each to the executable.
PROBE_READ = {"lockon_difficulty", "pet_counts", "choice_recorder", "choice_highlight"}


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
        report.check("the live scripts' entity list and count are the scanned ones",
                     all(SCRIPT_ONLY[build][name] == found[name]
                         for name in ("entity_list", "entity_count")))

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
    probe = probe_table()
    if build == probe["build"]:
        check_probe(probe, table, image, base, section, start, report)
    return {build: found}


def check_probe(probe, adapter, image, base, section, start, report: Report):
    """The probe's code sites, the byte it patches, and a reference for every address."""
    table = probe["table"]
    print(f"  probe (native/probe.hpp, build {probe['build']})")
    for name, pattern in probe["sites"]:
        at, tokens = table[name], pattern.split()
        here = all(t == "?" or image[at + i] == int(t, 16) for i, t in enumerate(tokens))
        report.check(f"probe {name} {at:x}: {len(tokens)} bytes; the pattern occurs "
                     f"{len(find(section, start, pattern))}x in .text", here)
    at = table["lockon_difficulty"] + probe["lockon_level_offset"]
    report.check(f"probe lock-on patch {at:x}: the level of cmp eax, {probe['lockon_level']}",
                 image[at - 2 : at + 1] == bytes([0x83, 0xF8, probe["lockon_level"]])
                 and probe["lockon_never"] > 3)
    slot = WINDOW_VTABLE + probe["choice_highlight_slot"]
    report.check(f"probe dialogue window vtable {WINDOW_VTABLE:x} "
                 f"+{probe['choice_highlight_slot']:#x} holds choice_highlight",
                 struct.unpack_from("<Q", image, slot)[0] == base + table["choice_highlight"])
    report.check(f"probe difficulty getter {DIFFICULTY_GETTER:x}: mov eax, [rip+x]; ret",
                 image[DIFFICULTY_GETTER : DIFFICULTY_GETTER + 2] == b"\x8b\x05"
                 and image[DIFFICULTY_GETTER + 6] == 0xC3)

    def rva(name) -> int:
        return name if isinstance(name, int) else table.get(name, adapter.get(name))

    def label(name) -> str:
        return f"{name:x}" if isinstance(name, int) else f"{name} {rva(name):x}"

    for origin, offset, after, to in PROBE_LINKS:
        at = rva(origin) + offset
        found = (at + 4 + after + struct.unpack_from("<i", image, at)[0]) & 0xFFFFFFFF
        report.check(f"probe link {label(origin)} {offset:+#x} -> {label(to)}", found == rva(to))
    pinned = {name for name, _ in probe["sites"]} | {
        to for *_, to in PROBE_LINKS if isinstance(to, str)
    }
    loose = [name for name in table if name not in pinned]
    report.check("every probe address is a checked site or the target of a link"
                 + (f"; not {', '.join(loose)}" if loose else ""), not loose)


def check_tsv(path: Path, table, scanned, report: Report):
    with path.open(encoding="utf-8", newline="") as stream:
        verified = {
            int(row["new_rva"], 16)
            for row in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
            if row["status"] == "verified"
        }
    print(f"{path.name}: build {MAPPED} against its verified rows")
    for name, values in table.items():
        if not verified.issuperset(values):
            report.check(f"{name}: {hexes(values)}", False)
    count = sum(map(len, table.values()))
    report.check(f"{count} addresses in {len(table)} fields compared", count > 0)
    for name, at in probe_table()["table"].items():
        if name in PROBE_READ:
            print(f"  note probe {name}: {at:x} was read in the code, not mapped")
        else:
            report.check(f"probe {name}: {at:x}", at in verified)
    for name, at in scanned.items():
        report.check(f"scan result {name}: {at:x}", at in verified)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("exe", type=Path, nargs="+")
    parser.add_argument("--tsv", type=Path, help="address map with new_rva and status columns")
    args = parser.parse_args()
    builds, keys = tables()
    report = Report()
    scanned = {}
    for exe in args.exe:
        scanned |= check_exe(exe, builds, keys, report)
    if args.tsv:
        check_tsv(args.tsv, builds[MAPPED], scanned.get(MAPPED, {}), report)
    print(f"{report.failed} failed")
    sys.exit(bool(report.failed))


if __name__ == "__main__":
    main()
