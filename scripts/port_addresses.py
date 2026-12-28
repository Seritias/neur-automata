"""Port native/'s address table to another build of the game (development tool).

Usage: python scripts/port_addresses.py OLD_EXE NEW_EXE [--write STEAM_BUILD]

Finds every address of the old build's table in the new executable and says how sure it
is. An entry is "sure" only if two independent things agree, such as the code of a
function and the functions that call it. Everything else is "check", with the best
candidate, or "missing". It also lists the expected code bytes and the struct offsets that
changed. --write puts the table and the build's timestamp and image size into the sources.
An entry that is not sure gets 0 there, which check_addresses.py refuses.

If the new build has a table already, the result is compared with it: that is the test of
this tool. Both executables must be unencrypted; one that SteamStub protects needs a
decrypted copy. Takes about a minute. Needs `pip install pefile capstone`.
"""

import argparse
import bisect
import re
import sys
import textwrap
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

import build_7020666
import check_addresses
from address_tables import NATIVE, code_patterns, source, tables
from live_addresses import SCRIPT_ONLY
from port_match import FIELD, STACK, Image, Match, Names

COMMON = 0x200  # a smaller struct offset is used by too many classes to say anything
AROUND = 6  # instructions on each side by which a place inside a changed function is known


class Found(NamedTuple):
    state: str  # "sure", "check" or "missing"
    at: int | None
    why: str


def find(match: Match, rva: int) -> Found:
    if not match.old.in_text(rva):
        return find_data(match, rva)
    if rva in match.old.functions:
        return find_function(match, rva)
    return find_place(match, rva)


def find_function(match: Match, rva: int) -> Found:
    to = match.to.get(rva)
    votes = match.votes.get(rva, {})
    said = ", ".join(f"{len(v)} say {b:x}" for b, v in
                     sorted(votes.items(), key=lambda item: -len(item[1]))[:3]) or "nothing uses it"
    if to is None:
        to = match.favourite(rva) or match.between(rva)
        return Found("check" if to else "missing", to, f"no function is like it; {said}")
    why = f"code {match.likeness(rva, to):.1%} the same; {said}"
    if match.between(rva) == to:
        why += "; same neighbours"
    return Found("sure" if match.sure(rva) else "check", to, why)


def find_data(match: Match, rva: int) -> Found:
    votes = {}
    for to, users in match.votes.get(rva, {}).items():
        if users := {f for f in users if f not in match.to or match.sure(f)}:
            votes[to] = users
    if votes:
        best = max(votes, key=lambda to: len(votes[to]))
        why = ", ".join(f"{len(v)} say {b:x}" for b, v in
                        sorted(votes.items(), key=lambda item: -len(item[1]))[:3])
        return Found("sure" if match.agreed(votes, best) else "check", best, why)
    # Nothing uses it directly. What lies around it may have moved as one piece.
    near = []
    for step in (-4, 4):
        for distance in range(4, 0x1000, 4):
            if (to := match.favourite(rva + step // 4 * distance)) is not None:
                near.append(to - (rva + step // 4 * distance))
                break
    if near:
        return Found("check", rva + near[0], "nothing uses it; moved like the data "
                     + ("on both sides" if len(near) == 2 and near[0] == near[1] else "beside it"))
    return Found("missing", None, "nothing uses it")


def find_place(match: Match, rva: int) -> Found:
    """An address inside a function: the instruction with the same code around it."""
    owner = match.old.owner(rva)
    if owner is None:
        return Found("missing", None, "in no function that the executable lists")
    if owner not in match.to:
        return Found("missing", None, f"its function {owner:x} was not found")
    to = match.to[owner]
    old, new = match.old.functions[owner], match.new.functions[to]
    i = bisect.bisect_right(old.starts, rva) - 1
    j = dict(match.pairs[owner]).get(i)
    if j is None:
        return Found("missing", None, f"no such instruction in {to:x}, was {owner:x}")

    def around(shape, at):
        return shape[max(0, at - AROUND) : at + AROUND + 1]

    code = around(old.shape, i)
    same = old.shape == new.shape or around(new.shape, j) == code and all(
        sum(around(shape, at) == code for at in range(len(shape))) == 1
        for shape in (old.shape, new.shape))
    at = new.starts[j] + rva - old.starts[i]
    return Found("sure" if same and match.sure(owner) else "check", at,
                 f"in {to:x}, was {owner:x}" + ("" if same else "; the code around it changed"))


def known_table(key) -> dict[str, list[int]] | None:
    builds, keys = tables()
    if key in keys:
        return builds[keys[key]]
    return build_7020666.ADDRESSES if key == build_7020666.KEY else None


def mapped_key():
    """The build whose addresses stand in the check scripts."""
    return next(key for key, build in tables()[1].items() if build == check_addresses.MAPPED)


def adapter_offsets() -> list[int]:
    """The struct offsets in the adapter's sources: hex numbers that are added to something."""
    text = "\n".join(source(p.name) for p in sorted(NATIVE.glob("*.[hc]pp")))
    return sorted({int(n, 16) for n in re.findall(r"\+ (0x[0-9a-f]+)", text)} - set(range(0x40)))


def moved_offsets(match: Match, names: Names) -> tuple[Counter, dict[int, dict[int, set[int]]]]:
    """How many instructions use each offset, and where another one stands now: old offset
    -> new offset -> functions."""
    field = [m if (m := FIELD.search(t)) and m[1] not in STACK else None for t in names.texts]
    uses, moved = Counter(), defaultdict(lambda: defaultdict(set))
    for a, pairs in match.pairs.items():
        old, new = match.old.functions[a].tokens, match.new.functions[match.to[a]].tokens
        for i, j in pairs:
            if m := field[old[i]]:
                offset = int(m[2], 16)
                uses[offset] += 1
                if old[i] != new[j] and (n := field[new[j]]) and n[2] != m[2]:
                    moved[offset][int(n[2], 16)].add(a)
    return uses, moved


def check_constants(match: Match) -> dict[str, tuple[int, Found]]:
    """The addresses in check_addresses.py, which belong to one build."""
    return {name: (value, find(match, value)) for name, value in vars(check_addresses).items()
            if name.isupper() and isinstance(value, int)}


def report_links(match: Match, addresses, table, constants):
    """check_addresses.py also follows references in the code. They must agree with the table."""
    print("\nLinks (scripts/check_addresses.py)")
    places = {name: (values[0], table[name][0]) for name, values in addresses.items()}
    places |= {value: (value, found) for value, found in constants.values()}
    good = 0
    for origin, offset, after, to in check_addresses.LINKS:
        start, moved = places[origin]
        # The offset names the four bytes behind an opcode. Look for their instruction.
        place = find_place(match, start + offset)
        name = origin if isinstance(origin, str) else f"{origin:x}"
        if place.at is None or moved.at is None or places[to][1].at is None:
            print(f"  {name} +{offset:#x} -> {to}: not checked, {place.why}")
            continue
        leads = (place.at + 4 + match.new.u32(place.at) + after) & 0xFFFFFFFF
        good += leads == places[to][1].at
        if leads != places[to][1].at:
            print(f"  {name} +{offset:#x} leads to {leads:x}, but {to} is {places[to][1].at:x}")
        elif place.at - moved.at != offset:
            print(f"  {name} +{offset:#x} is now +{place.at - moved.at:#x}")
    print(f"  {good} of {len(check_addresses.LINKS)} agree with the table")


def report_code(match: Match, table):
    print("\nExpected code (native/code_checks.hpp)")
    changed = 0
    for name, pattern in code_patterns():
        at = table[name][0].at
        wanted = pattern.split()
        if at is None:
            continue
        have = [f"{byte:02X}" for byte in match.new.mem[at : at + len(wanted)]]
        if any(w not in ("?", h) for w, h in zip(wanted, have, strict=True)):
            changed += 1
            print(f"  {name} at {at:x} changed:\n    was {' '.join(wanted)}\n"
                  f"    now {' '.join(have)}")
    print(f"  {changed} changed")


def report_offsets(match: Match, names: Names, addresses):
    print("\nStruct offsets")
    uses, moved = moved_offsets(match, names)
    offsets = [offset for offset in adapter_offsets() if offset >= COMMON]
    print(f"  The adapter's own from +{COMMON:x} on, over the whole game "
          f"({sum(not moved[o] for o in offsets)} of {len(offsets)} are where they were):")
    for offset in offsets:
        for to, functions in moved[offset].items():
            print(f"    +{offset:x} is +{to:x} in {len(functions)} functions, {uses[offset]} "
                  f"uses in all: {', '.join(f'{f:x}' for f in sorted(functions)[:4])}")
        if not uses[offset]:
            print(f"    +{offset:x} is never read by number")
    print("  Any offset, in the functions of the table that changed:")
    owners = {match.old.owner(rva): name for name, rvas in reversed(addresses.items())
              for rva in rvas if match.old.in_text(rva)}
    for a, name in sorted((a, name) for a, name in owners.items() if a in match.to):
        b = match.to[a]
        old, new = match.old.functions[a].tokens, match.new.functions[b].tokens
        if old == new:
            continue
        other = Counter()
        for i, j in match.pairs[a]:
            was, now = FIELD.search(names.texts[old[i]]), FIELD.search(names.texts[new[j]])
            if was and now and was[1] not in STACK and was[2] != now[2]:
                other[f"+{int(was[2], 16):x} is +{int(now[2], 16):x}"] += 1
        print(f"    {b:x} ({name}), code {match.likeness(a, b):.1%} the same: "
              + (", ".join(other) or "same offsets"))


def write_scripts(build: str, constants, live):
    """Move the check scripts' own addresses to the new build."""
    path = Path(check_addresses.__file__)
    text = path.read_text(encoding="utf-8")
    for name, (value, found) in constants.items():
        at = found.at if found.state == "sure" else 0
        text, count = re.subn(rf"^{name} = 0x[0-9A-F]+", f"{name} = 0x{at:X}", text, flags=re.M)
        if count != 1:
            raise SystemExit(f"could not find {name} {value:x} in {path.name}")
    path.write_text(text.replace(f'MAPPED = "{check_addresses.MAPPED}"', f'MAPPED = "{build}"'),
                    encoding="utf-8")
    path = path.with_name("live_addresses.py")
    values = "".join(f'        "{name}": 0x{found.at if found.state == "sure" else 0:X},\n'
                     for name, (_, found) in live.items())
    start = "SCRIPT_ONLY = {\n"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(start, f'{start}    "{build}": {{\n{values}    }},\n'),
                    encoding="utf-8")


def write(build: str, key, table):
    """Put the table into addresses.hpp and the build into steam.py."""
    header = NATIVE / "addresses.hpp"
    text = header.read_text(encoding="utf-8")
    before = "// The table for an executable's PE timestamp"
    choice = "  return nullptr;\n}"
    steam = NATIVE.parent / "src" / "neur_automata" / "steam.py"
    python = steam.read_text(encoding="utf-8")
    listed = re.search(r"SUPPORTED_BUILDS = \{(.*?)\}", python, re.S)
    if text.count(before) != 1 or text.count(choice) != 1 or not listed:
        raise SystemExit("could not find where the table goes")
    lines = []
    for name, founds in table.items():
        values = ", ".join(f"{f.at:#x}" if f.state == "sure" else "0" for f in founds)
        line = f"    .{name} = " + (f"{{{values}}}" if len(founds) > 1 else values) + ","
        lines += [f"    // {f.state}: {f.at or 0:x}, {f.why}" for f in founds if f.state != "sure"]
        lines += textwrap.wrap(line, 100, subsequent_indent=" " * (line.index("=") + 3))
    text = text.replace(before, f"inline constexpr Addresses build_{build}{{\n"
                        + "\n".join(lines) + "\n};\n\n" + before)
    text = text.replace(choice, f"  if (timestamp == {key[0]:#x} && image_size == {key[1]:#x})\n"
                        f"    return &build_{build};\n" + choice)
    header.write_text(text, encoding="utf-8")
    entry = f'    (0x{key[0]:X}, 0x{key[1]:X}): "{build}",\n'
    known = "".join(f"    {pair},\n" for pair in re.findall(r'\([^)]*\): "\d+"', listed[1]))
    steam.write_text(python.replace(listed[0], f"SUPPORTED_BUILDS = {{\n{known}{entry}}}"),
                     encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("old", type=Path, help="executable of a build with a table")
    parser.add_argument("new", type=Path, help="executable of the new build")
    parser.add_argument("--write", metavar="STEAM_BUILD", help="put the table into the sources")
    args = parser.parse_args()
    names = Names()
    old = Image(args.old, names)
    if (addresses := known_table(old.key)) is None:
        raise SystemExit(f"{args.old}: no address table for this build")
    if args.write and not (args.write.isdecimal() and old.key == mapped_key()):
        raise SystemExit("--write takes the number of the new Steam build, and needs the "
                         f"executable of build {check_addresses.MAPPED} as the old one")
    new = Image(args.new, names)
    match = Match(old, new)
    print(f"timestamp {new.key[0]:#x}, image size {new.key[1]:#x}; "
          f"{len(match.to)} of {len(old.functions)} functions found")
    table = {name: [find(match, rva) for rva in rvas] for name, rvas in addresses.items()}
    truth = known_table(new.key)
    counts = Counter()
    for name, founds in table.items():
        for i, (rva, found) in enumerate(zip(addresses[name], founds, strict=True)):
            right = truth and ("right" if truth[name][i] == found.at else "WRONG")
            counts[found.state, right] += 1
            print(f"{found.state:8}{name} {rva:x} -> {found.at or 0:x}  {found.why}"
                  + (f"  [{right}]" if right else ""))
    print(", ".join(f"{n} {' '.join(filter(None, key))}" for key, n in sorted(counts.items())))
    constants, live = {}, {}
    if old.key == mapped_key():
        constants = check_constants(match)
        live = {name: (value, find(match, value))
                for name, value in SCRIPT_ONLY[check_addresses.MAPPED].items()}
        print("\nThe check scripts' own addresses")
        for name, (value, found) in (constants | live).items():
            print(f"{found.state:8}{name} {value:x} -> {found.at or 0:x}  {found.why}")
        report_links(match, addresses, table, constants)
    report_code(match, table)
    report_offsets(match, names, addresses)
    if args.write:
        write(args.write, new.key, table)
        write_scripts(args.write, constants, live)
    sys.exit(bool(counts["sure", "WRONG"]))


if __name__ == "__main__":
    main()
