"""Read bounded actor samples from the supported Linux/Proton game for local research.

This probe never writes game memory. Offsets supplied with --field are observations,
not verified behavior labels. Run beside the game, and keep raw dumps local.
"""

import argparse
import hashlib
import json
import math
import os
import struct
import time
from pathlib import Path

from live_addresses import BASE, addresses
from play_randy import find_game_processes

from neur_automata.steam import SUPPORTED_BUILDS, installations

FORMATS = {"u32": "<I", "i32": "<i", "u64": "<Q", "f32": "<f"}


class Memory:
    def __init__(self, pid: int):
        self.fd = os.open(f"/proc/{pid}/mem", os.O_RDONLY)
        # Exits on a build whose addresses are not known.
        self.at = addresses(self.read)

    def close(self):
        os.close(self.fd)

    def read(self, address: int, size: int) -> bytes:
        if not 0x10000 <= address < 0x800000000000 or not 0 < size <= 2 * 1024 * 1024:
            raise ValueError("invalid memory range")
        data = os.pread(self.fd, size, address)
        if len(data) != size:
            raise OSError("short process memory read")
        return data

    def value(self, address: int, kind: str):
        fmt = FORMATS[kind]
        return struct.unpack(fmt, self.read(address, struct.calcsize(fmt)))[0]

    def rtti(self, behavior: int) -> str:
        """The MSVC RTTI class name of an object, such as .?AVEm0010@@."""
        try:
            vtable = self.value(behavior, "u64")
            locator = self.value(vtable - 8, "u64")
            type_rva = self.value(locator + 12, "i32")
            raw = self.read(BASE + type_rva + 0x10, 64)
            return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")
        except (OSError, ValueError, struct.error):
            return ""

    def actors(self) -> list[dict]:
        table = self.value(self.at.entity_list, "u64")
        count = self.value(self.at.entity_count, "u32")
        if not 0 < count <= 65536:
            return []
        descriptors = self.read(table, count * 16)
        actors = []
        for offset in range(0, len(descriptors), 16):
            handle, _, entity = struct.unpack_from("<IIQ", descriptors, offset)
            if not entity:
                continue
            try:
                meta = self.read(entity, 0x50)
                object_id, flags, actual_handle = struct.unpack_from("<III", meta, 0x28)
                if (handle ^ actual_handle) & 0xFFFFFF00 or flags & 3:
                    continue
                if object_id >> 16 not in (1, 2):
                    continue
                behavior = struct.unpack_from("<Q", meta, 0x48)[0]
                if self.value(behavior + 0x610, "u64") != entity:
                    continue
                state = self.read(behavior, 0x860)
                hp, max_hp = struct.unpack_from("<ii", state, 0x858)
                position = struct.unpack_from("<3f", state, 0x50)
                if not all(math.isfinite(v) and abs(v) < 1_000_000 for v in position):
                    continue
                name = meta[8:40].split(b"\0", 1)[0].decode("ascii", errors="replace")
                if hp <= 0 or hp > 10_000_000:
                    continue
                actors.append({
                    "handle": hex(actual_handle), "entity": hex(entity),
                    "behavior": hex(behavior), "object_id": hex(object_id),
                    "model": hex(struct.unpack_from("<I", state, 0x5B8)[0]),
                    "name": name, "hp": hp, "max_hp": max_hp, "position": position,
                })
            except (OSError, ValueError):
                continue
        return actors


def field_spec(value: str) -> tuple[str, int, str]:
    try:
        label, offset, kind = value.split(":")
        offset = int(offset, 0)
        if not label or kind not in FORMATS or not 0 <= offset <= 0x30000:
            raise ValueError
        return label, offset, kind
    except ValueError as exc:
        raise argparse.ArgumentTypeError("field must be name:offset:u32|i32|u64|f32") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--game-dir", type=Path)
    parser.add_argument("--seconds", type=float, default=1)
    parser.add_argument("--interval", type=float, default=.2)
    parser.add_argument("--radius", type=float, default=100)
    parser.add_argument("--handle", action="append", default=[])
    parser.add_argument("--field", type=field_spec, action="append", default=[])
    parser.add_argument("--dump-dir", type=Path)
    parser.add_argument("--dump-size", type=lambda x: int(x, 0), default=0x900)
    args = parser.parse_args()
    if not 0 < args.seconds <= 600 or not .05 <= args.interval <= 10:
        parser.error("seconds must be in (0,600], interval in [0.05,10]")
    if not 0 < args.radius <= 1000 or not 0x860 <= args.dump_size <= 0x30000:
        parser.error("invalid radius or dump size")
    games = find_game_processes()
    if len(games) != 1:
        parser.error("exactly one running NieR process is required")
    installs = [args.game_dir] if args.game_dir else installations()
    if len(installs) != 1:
        parser.error("specify --game-dir")
    exe = installs[0] / "NieRAutomata.exe"
    if hashlib.sha256(exe.read_bytes()).hexdigest() not in SUPPORTED_BUILDS:
        parser.error("unsupported game executable")
    pid, started = next(iter(games.items()))
    memory = Memory(pid)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.dump_dir:
        args.dump_dir.mkdir(parents=True, exist_ok=True)
    dumped = set()
    try:
        with args.output.open("x") as output:
            end = time.monotonic() + args.seconds
            while time.monotonic() < end:
                if find_game_processes().get(pid) != started:
                    break
                actors = memory.actors()
                player = next((a for a in actors if a["name"] == "Player"), None)
                selected = []
                for actor in actors:
                    if args.handle and actor["handle"] not in args.handle:
                        continue
                    if player:
                        actor["distance"] = math.dist(player["position"], actor["position"])
                        if actor["distance"] > args.radius:
                            continue
                    elif actor["name"] != "Player":
                        continue
                    address = int(actor["behavior"], 16)
                    values = {}
                    for label, offset, kind in args.field:
                        try:
                            value = memory.value(address + offset, kind)
                            if isinstance(value, float) and not math.isfinite(value):
                                value = None
                            values[label] = hex(value) if kind.startswith("u") else value
                        except (OSError, ValueError):
                            values[label] = None
                    actor["fields"] = values
                    selected.append(actor)
                    if args.dump_dir and actor["handle"] not in dumped:
                        try:
                            data = memory.read(address, args.dump_size)
                            (args.dump_dir / (actor["handle"] + ".bin")).write_bytes(data)
                            dumped.add(actor["handle"])
                        except (OSError, ValueError):
                            pass
                output.write(json.dumps({"t": time.monotonic(), "pid": pid,
                                         "actors": selected}, allow_nan=False) + "\n")
                output.flush()
                time.sleep(args.interval)
    finally:
        memory.close()


if __name__ == "__main__":
    main()
