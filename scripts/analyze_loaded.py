"""Analyze a local loaded-code dump. This never patches or attaches to a game."""

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

import pefile
from capstone import CS_ARCH_X86, CS_MODE_64, Cs


def matches(data: bytes, pattern: str) -> list[int]:
    regex = b"".join(
        b"." if byte == "?" else re.escape(bytes([int(byte, 16)])) for byte in pattern.split()
    )
    return [match.start() for match in re.finditer(regex, data, re.DOTALL)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--text-dump", type=Path, required=True)
    parser.add_argument("--base", type=lambda value: int(value, 0), default=0x140000000)
    parser.add_argument("--output", type=Path, default=Path("artifacts/native/analysis.json"))
    args = parser.parse_args()
    pe = pefile.PE(str(args.exe))
    section = next(s for s in pe.sections if s.Name.rstrip(b"\0") == b".text")
    code = args.text_dump.read_bytes()
    if len(code) != section.Misc_VirtualSize:
        parser.error("Dump size does not match executable .text section")
    base = args.base + section.VirtualAddress
    patterns = {
        "processed_buttons": "C7 ? 90 07 00 00 14 00 00 00 48",
        "held_flags": "48 89 81 40 07 00 00",
        "entity_list": "48 C1 E1 04 48 03 ? ? ? ? ? 8B 01 33 C2 A9 00 FF FF FF 75 0F 48 8B 41 08",
    }
    hits = {name: matches(code, pattern) for name, pattern in patterns.items()}
    report = {
        "exe_sha256": hashlib.sha256(args.exe.read_bytes()).hexdigest(),
        "text_sha256": hashlib.sha256(code).hexdigest(),
        "addresses": {name: [hex(base + n) for n in values] for name, values in hits.items()},
        "status": "Source and disassembly evidence only. No gameplay verification.",
    }
    if len(hits["processed_buttons"]) == 1:
        end = hits["processed_buttons"][0]
        search_start = max(0, end - 0x1000)
        separator = code.rfind(b"\xcc\xcc\xcc", search_start, end)
        if separator >= 0:
            start = separator + 3
            instructions = list(
                Cs(CS_ARCH_X86, CS_MODE_64).disasm(
                    code[start : end + 21],
                    base + start,
                )
            )
            report["process_buttons_entry"] = hex(base + start)
            report["local_held_matches"] = [
                hex(base + n) for n in hits["held_flags"] if start <= n < start + 0x100
            ]
            report["process_buttons_disassembly"] = [
                f"{i.address:x}: {i.mnemonic} {i.op_str}" for i in instructions
            ]
    if len(hits["entity_list"]) == 1:
        ref = hits["entity_list"][0] + 7
        displacement = struct.unpack_from("<i", code, ref)[0]
        report["entity_list_global"] = hex(base + ref + 4 + displacement)
    mapped = pe.get_memory_mapped_image()
    descriptor_name = mapped.find(b".?AVBehaviorFunnel@@")
    if descriptor_name >= 16:
        descriptor = descriptor_name - 16
        for ref in matches(mapped, struct.pack("<I", descriptor).hex(" ")):
            col = ref - 12
            if col < 0 or struct.unpack_from("<I", mapped, col)[0] != 1:
                continue
            if struct.unpack_from("<I", mapped, col + 20)[0] != col:
                continue
            for vref in matches(
                mapped, struct.pack("<Q", pe.OPTIONAL_HEADER.ImageBase + col).hex(" ")
            ):
                vtable = vref + 8
                report["pod_vtable_rva"] = hex(vtable)
                report["pod_v10_rva"] = hex(
                    struct.unpack_from("<Q", mapped, vtable + 10 * 8)[0]
                    - pe.OPTIONAL_HEADER.ImageBase
                )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "process_buttons_disassembly"}, indent=2
        )
    )


if __name__ == "__main__":
    main()
