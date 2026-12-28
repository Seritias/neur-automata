"""Read native/'s address tables from the headers, for the scripts that need them."""

import re
from pathlib import Path

NATIVE = Path(__file__).resolve().parents[1] / "native"


def source(name: str) -> str:
    return re.sub(r"//[^\n]*", "", (NATIVE / name).read_text(encoding="utf-8"))


def numbers(text: str) -> list[int]:
    return [int(n, 0) for n in re.findall(r"0x[0-9a-fA-F]+|\d+", text)]


def code_patterns() -> list[tuple[str, str]]:
    """The code that code_checks.hpp expects: field name -> hex bytes, ? for any byte."""
    code = source("code_checks.hpp")
    checks = [
        (name, " ".join(f"{n:02X}" for n in numbers(value)))
        for name, value in re.findall(r"Check \w+\{&Addresses::(\w+), \{([^}]*)\}\}", code)
    ]
    patterns = [
        (name, " ".join("".join(re.findall(r'"([^"]*)"', value)).split()))
        for name, value in re.findall(r"\{&Addresses::(\w+),((?:\s*\"[^\"]*\")+)\}", code)
    ]
    if len(checks) + len(patterns) != code.count("{&Addresses::"):
        raise SystemExit("could not read every code check")
    return checks + patterns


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
