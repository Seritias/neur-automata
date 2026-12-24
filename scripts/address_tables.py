"""Read native/'s address tables from the headers, for the scripts that need them."""

import re
from pathlib import Path

NATIVE = Path(__file__).resolve().parents[1] / "native"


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


def probe_table() -> dict:
    """The probe's build, addresses, code sites and lock-on patch from native/probe.hpp."""
    text = source("probe.hpp")
    declared = re.findall(r"uint32_t (\w+);", text.split("struct Addresses {")[1].split("\n};")[0])
    found = re.findall(r"Addresses build_(\d+)\{(.*?)\n\};", text, re.S)
    if len(found) != 1:
        raise SystemExit("could not read the probe's one address table")
    build, body = found[0]
    table = {name: int(value, 0) for name, value in re.findall(r"\.(\w+) = (\w+)", body)}
    if list(table) != declared:
        raise SystemExit("could not read every probe address")
    sites = [
        (name, " ".join("".join(re.findall(r'"([^"]*)"', value)).split()))
        for name, value in re.findall(r"\{&Addresses::(\w+),([^}]*)\}", text)
    ]
    if len(sites) != text.count("{&Addresses::") or not all(p for _, p in sites):
        raise SystemExit("could not read every probe code site")
    patch = {
        name: int(re.search(rf"\b{name} = (\w+)", text)[1], 0)
        for name in ("lockon_level_offset", "lockon_level", "lockon_never",
                     "choice_highlight_slot")
    }
    return {"build": build, "table": table, "sites": sites, **patch}
