"""Check native/'s address tables against game executables on disk (development tool).

Usage: python scripts/check_addresses.py EXE... [--tsv addresses.tsv]

Picks each executable's table by PE timestamp and image size, as the adapter does,
then checks every scan, expected-bytes check, vtable slot and text caller against
the file. For build 26534214 it also checks the probe (native/probe.hpp): the code
at every site it hooks or calls, and a reference in the executable to each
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
# The code the android's levers expect, with the displacements the adapter computes:
# (field, function in code_checks.hpp, bytes, (offset of the rel32, bytes of the
# instruction after it, field it reaches)).
LEVERS = (
    ("self_destruct_input", "self_destruct_input", 40,
     ((6, 4, "flags_stop"), (18, 4, "flags_stop2"), (30, 4, "flags_game"))),
    ("lockon_difficulty", "lockon_test", 21, ((1, 0, "difficulty_getter"),)),
    ("difficulty_getter", "difficulty_getter", 7, ((2, 0, "difficulty"),)),
)
# Functions of build 26534214 that the probe does not use and that pin one of its
# addresses: each holds a reference the probe's table must agree with.
PET_COUNTER = 0x4C9200  # adds to the petting counts
UI_STEP_CALL = 0x9D51CD  # the UI step's only caller: lea rcx, [manager]; call
OPTS_VTABLE = 0xC28520  # what ties opts_init and opts_destroy to the options class
SCANNER_SEARCH = 0x6FB49E  # the Scanner's search: mov rbx, [first hidden item]
WINDOW_VTABLE = 0xD03D40  # cUINormalMessageWindow, the dialogue window's class
# References the probe's addresses must agree with: (from, offset of the rel32,
# bytes of the instruction after it, to). A name is a field of the probe's table
# or, failing that, of the adapter's.
PROBE_LINKS = (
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
# The --tsv map is keyed by the addresses of build 7020666, the build the adapter was
# written against. These are that build's addresses for every field, so that the map
# ties each field to its own row: a value that is some other row's address fails.
TABLE_OLD = {
    "render_text": [0x12EAC0], "raycast": [0x7BA470], "raycast_query": [0x1BA940],
    "raycast_method": [0x1B9000], "copy_vec4": [0x25E3C0], "pod_aim_point": [0x637910],
    "pod_aim_entity": [0x6379C0], "bullet_update": [0x66DE00], "beam_update": [0x6C9F80],
    "r010_update": [0x6EE900], "choice_confirm": [0x88A490], "compose_text": [0x8B8320],
    "ui_step": [0x94AA60], "window_puts": [0x8B7F30],
    "opts_init": [0x3CA720], "opts_destroy": [0x311BF0], "string_intern": [0x1502F0],
    "string_release": [0x150930],
    "special_press": [0x52432B], "special_held": [0x524372], "special_decay": [0x524B08],
    "special_consumer": [0x49944B], "primary_press": [0x524426], "primary_consumer": [0x499276],
    "beam_copy_call": [0x6CA896],
    "auto_use_item": [0x5082E0], "item_count": [0x7DB330], "item_usable": [0x7E6A20],
    "use_item": [0x83B830], "item_log": [0x8BEB10], "item_sound": [0x8881E0],
    "item_manager": [0xF490F8], "inventory": [0x132E410],
    "r010_copy_calls": [0x6EECAA, 0x6EECE9, 0x6EEECA, 0x6EF193, 0x6EF307, 0x6EF347, 0x6EF6D1],
    "text_callers": [
        0x8FFB38, 0x8D1E51, 0x9A1316, 0x9A88C8, 0x8FF84E, 0x8D1F0D, 0x8FFC78, 0x8FBD8D, 0x8FBDC4,
        0x900430, 0x96D06C, 0x8FF8D4, 0x900B40, 0x8FFBD8, 0x8FFA9F, 0x8FF7C6,
    ],
    "string_vtable": [0xC27338], "bullet_vtable": [0xC584D8], "lockon_vtable": [0xC834B0],
    "collider_vtable": [0xDA15A0], "stream_x": [0xF498B0], "stream_z": [0xF498B4],
    "stream_valid": [0xF498BC], "stream_enabled": [0xF498C4], "open_world": [0x11D6D84],
    "room_table": [0xF518B0], "room_slot": [0x12FF410], "room_slot_used": [0x12FF414],
    "phase": [0xF57A80], "subphase": [0xF57A88], "fast_travel_destination": [0xFB2E20],
    "scene_flags": [0xFB5398], "scene_flag_count": [0xFB53A0], "charname_table": [0xFB5AA0],
    "lockon_type": [0x1000384], "camera": [0x10137E0], "flags_sta": [0x101C6D0],
    "flags_stop": [0x101C6E0], "flags_stop2": [0x101C6E4], "flags_game": [0x101C700],
    "scene_state": [0x101CF38], "continue_state": [0x11DFA4C], "game_mode": [0x11DFA5C],
    "area": [0x1487584], "collision_world": [0x12437B8], "location_manager": [0x1250E80],
    "message_manager": [0x14071B8], "text_windows": [0x1407548, 0x14078F0],
    "boss_bar": [0x1408EB0], "subtitle_manager": [0x1409A80], "item_slots": [0x147F3B4],
    "more_item_slots": [0x1480254], "equipped_programs": [0x1487578],
    "hidden_items": [0x1246D70],
    "difficulty": [0x1488590], "partner_stance_setting": [0x1488594],
    "self_destruct_setting": [0x148859C],
}
# Fields without a verified row in the --tsv map. They were confirmed by reading the
# code, and check_exe pins them to the executable.
TABLE_READ = {
    "charge_stop": [0x483A90],
    "partner_stance_getter": [0x9C1920],
    "partner_stance_calls": [0x49719D, 0x4971ED, 0x49723D, 0x49728D, 0x4972DD],
    "self_destruct_input": [0x4985B0], "difficulty_getter": [0x9C18A0],
    "lockon_difficulty": [0x514A97],
}
PROBE_OLD = {
    "message_manager": 0x14071B0, "pet_counts": 0x1487440,
    "choice_recorder": 0xF60928, "choice_highlight": 0x8CC450,
}
PROBE_READ = {"pet_counts", "choice_recorder", "choice_highlight"}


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

    patterns = [
        (name, " ".join("".join(re.findall(r'"([^"]*)"', value)).split()))
        for name, value in re.findall(r"\{&Addresses::(\w+),((?:\s*\"[^\"]*\")+)\}", code)
    ]
    if len(checks) + len(patterns) != code.count("{&Addresses::"):
        raise SystemExit("could not read every code pattern")
    for name, pattern in patterns:
        at, size = table[name], len(pattern.split())
        report.check(f"{name} {at:x}: {size} bytes",
                     find(image[at : at + size], at, pattern) == [at])

    # Checks with relative displacements, which the adapter computes.
    for name in ("r010_copy_calls", "beam_copy_call"):
        for at in builds[build][name]:
            report.check(f"{name} {at:x}: calls copy_vec4",
                         image[at] == 0xE8 and target(at + 1) == table["copy_vec4"])
    report.check(f"hidden_items: the Scanner's search {SCANNER_SEARCH:x} starts there",
                 image[SCANNER_SEARCH : SCANNER_SEARCH + 3] == b"\x48\x8b\x1d"
                 and target(SCANNER_SEARCH + 3) == table["hidden_items"])
    at = table["partner_stance_getter"]
    getter = bytearray(b"\x8b\x05\0\0\0\0\xc3")
    struct.pack_into("<i", getter, 2, table["partner_stance_setting"] - (at + 6))
    report.check(f"partner_stance_getter {at:x}: {len(getter)} bytes",
                 image[at : at + 7] == getter)
    for call in builds[build]["partner_stance_calls"]:
        report.check(f"partner_stance_calls {call:x}: calls partner_stance_getter",
                     image[call] == 0xE8 and target(call + 1) == at)
    at = table["raycast"]
    wrapper = bytearray(numbers(re.search(r"35> code\{([^}]*)\}", code)[1]))
    struct.pack_into("<i", wrapper, 21, table["collision_world"] - (at + 25))
    struct.pack_into("<i", wrapper, 26, table["raycast_query"] - (at + 30))
    report.check(f"raycast {at:x}: {len(wrapper)} bytes", image[at : at + 35] == wrapper)
    for name, function, size, links in LEVERS:
        at = table[name]
        lever = bytearray(numbers(re.search(
            rf"> {function}\(.*?{size}> code\{{([^}}]*)\}}", code, re.S)[1]))
        for offset, after, to in links:
            struct.pack_into("<i", lever, offset, table[to] - (at + offset + 4 + after))
        report.check(f"{name} {at:x}: {size} bytes",
                     len(lever) == size and image[at : at + size] == lever)
    lock_on = source("lock_on.hpp")
    at = table["lockon_difficulty"] + int(re.search(r"level_offset = (\d+)", lock_on)[1])
    level = int(re.search(r"\bhard = (\d+)", lock_on)[1])
    report.check(f"lock-on byte {at:x}: the level of cmp eax, {level}",
                 image[at - 2 : at + 1] == bytes([0x83, 0xF8, level]))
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
    """The probe's code sites, and a reference for every address."""
    table = probe["table"]
    print(f"  probe (native/probe.hpp, build {probe['build']})")
    for name, pattern in probe["sites"]:
        at, tokens = table[name], pattern.split()
        here = all(t == "?" or image[at + i] == int(t, 16) for i, t in enumerate(tokens))
        report.check(f"probe {name} {at:x}: {len(tokens)} bytes; the pattern occurs "
                     f"{len(find(section, start, pattern))}x in .text", here)
    slot = WINDOW_VTABLE + probe["choice_highlight_slot"]
    report.check(f"probe dialogue window vtable {WINDOW_VTABLE:x} "
                 f"+{probe['choice_highlight_slot']:#x} holds choice_highlight",
                 struct.unpack_from("<Q", image, slot)[0] == base + table["choice_highlight"])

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
        rows = {
            int(row["old_rva"], 16): row
            for row in csv.DictReader(stream, delimiter="	", quoting=csv.QUOTE_NONE)
        }
    verified = {int(r["new_rva"], 16) for r in rows.values() if r["status"] == "verified"}
    print(f"{path.name}: build {MAPPED} against its verified rows")

    def matches(old: int, new: int) -> bool:
        row = rows.get(old)
        return bool(row) and row["status"] == "verified" and int(row["new_rva"], 16) == new

    if set(table) != set(TABLE_OLD) | set(TABLE_READ):
        raise SystemExit("TABLE_OLD does not name every field of the address table")
    for name, news in table.items():
        if name in TABLE_READ:
            print(f"  note {name}: {hexes(TABLE_READ[name])} -> {hexes(news)} was read in the "
                  "code, not mapped")
            continue
        olds = TABLE_OLD[name]
        if name in TABLE_READ:
            print(f"  note {name}: {hexes(olds)} -> {hexes(news)} was read in the code, not mapped")
            continue
        if len(olds) != len(news) or not all(map(matches, olds, news)):
            report.check(f"{name}: {hexes(olds)} -> {hexes(news)}", False)
    mapped = [news for name, news in table.items() if name not in TABLE_READ]
    count = sum(map(len, mapped))
    report.check(f"{count} addresses in {len(mapped)} fields compared", count > 0)
    probe = probe_table()["table"]
    if set(probe) != set(PROBE_OLD):
        raise SystemExit("PROBE_OLD does not name every probe address")
    for name, new in probe.items():
        old = PROBE_OLD[name]
        if name in PROBE_READ:
            print(f"  note probe {name}: {old:x} -> {new:x} was read in the code, not mapped")
        else:
            report.check(f"probe {name}: {old:x} -> {new:x}", matches(old, new))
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
