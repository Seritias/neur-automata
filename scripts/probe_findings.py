"""Live read-only check of the static findings behind the adapter's newer reads.

Reads the running supported game's memory from Linux (/proc/<pid>/mem) and
prints, once per interval, what the adapter would derive: room and area,
objective marker, boss bar, player level and hits, and per-creature level,
ally, shield and wildlife state, plus enemy shots. It never writes memory and
needs no adapter. Every sample also goes to a JSONL file for later review.
"""

import argparse
import json
import math
import struct
import time
from pathlib import Path

from play_randy import find_game_processes
from probe_behavior import BASE, Memory

ROOM_TABLE = BASE + 0xF518B0
CAMERA = BASE + 0x10137E0
MARKERS = BASE + 0x1250E80
GOALS, ACCESS_POINTS = 0xA980, 0x54C0
BOSS_BAR = BASE + 0x1408EB0
STA, AREA, PHASE = BASE + 0x101C6D0, BASE + 0x1487584, BASE + 0xF57A80


def rtti(memory: Memory, behavior: int) -> str:
    try:
        vtable = memory.value(behavior, "u64")
        locator = memory.value(vtable - 8, "u64")
        type_rva = memory.value(locator + 12, "i32")
        raw = memory.read(BASE + type_rva + 0x10, 64)
        return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")
    except (OSError, ValueError, struct.error):
        return ""


def room(memory: Memory) -> dict:
    open_world = memory.value(BASE + 0x11D6D84, "u32")
    x, z = memory.value(BASE + 0xF498B0, "i32"), memory.value(BASE + 0xF498B4, "i32")
    valid, enabled = memory.value(BASE + 0xF498BC, "u32"), memory.value(BASE + 0xF498C4, "u32")
    slot, used = memory.value(BASE + 0x12FF410, "u32"), memory.value(BASE + 0x12FF414, "u32")
    found = None
    if open_world == 1 and valid == 1 and enabled == 1 and 0 <= x <= 99 and 0 <= z <= 99:
        code = 0x10000 | (x // 10) << 12 | (x % 10) << 8 | (z // 10) << 4 | z % 10
        table = memory.read(ROOM_TABLE, 9 * 0x84)
        for entry in range(9):
            number = struct.unpack_from("<I", table, entry * 0x84)[0]
            for k in range(16):
                lo, hi = struct.unpack_from("<II", table, entry * 0x84 + 4 + k * 8)
                if lo and lo <= code <= hi:
                    found = found or number
    elif open_world != 1 and used:
        found = slot
    return {"room": hex(found) if found else None, "open_world": open_world, "cell": [x, z],
            "slot0": hex(slot), "area": memory.value(AREA, "i32"),
            "phase": hex(memory.value(PHASE, "u32"))}


def markers(memory: Memory, player: tuple, pool_offset: int) -> dict | None:
    pool = MARKERS + pool_offset
    count = memory.value(pool + 0x10, "u64")
    if memory.value(pool + 8, "u64") != pool + 0x20 or count > 150:
        return {"error": "goal pool header mismatch"}
    special = bool(memory.value(STA, "u32") & 0x400000)
    view = struct.unpack("<12f", memory.read(memory.value(CAMERA, "u64") + 0xC0, 48))
    forward, right = (-view[8], -view[10]), (view[0], view[2])
    goals = []
    for i in range(count):
        rec = memory.read(pool + 0x20 + i * 0x30, 0x30)
        x, y, z = struct.unpack_from("<3f", rec)
        shown, radius = struct.unpack_from("<if", rec, 0x20)
        flag = struct.unpack_from("<i", rec, 0x2C)[0]
        dx, dz = x - player[0], z - player[2]
        goals.append({"shown": bool(shown) and bool(flag) == special,
                      "distance": math.hypot(dx, dz), "up": y - player[1], "radius": radius,
                      "ahead": dx * forward[0] + dz * forward[1],
                      "right": dx * right[0] + dz * right[1]})
    return {"goals": goals, "camera_forward": forward, "camera_right": right}


def creature(memory: Memory, actor: dict, kind: str) -> dict:
    b = int(actor["behavior"], 16)
    row = {"name": actor["name"], "class": kind, "handle": actor["handle"],
           "hp": actor["hp"], "distance": round(actor.get("distance", 0), 1)}
    try:
        if kind.startswith(".?AVEm"):
            row |= {
                "level": memory.value(b + 0x28030, "i32"),
                "ai_mode": memory.value(b + 0x5F40, "u32"),
                "flags": hex(memory.value(b + 0x598, "u32")),
                "ally": [memory.value(b + 0x28228, "u32"), memory.value(b + 0x2AD18, "i32"),
                         memory.value(b + 0x28254, "u32"), memory.value(b + 0x2AD04, "u32")],
                "shield": [memory.value(b + 0x5FA8, "u32"), hex(memory.value(b + 0x670, "u32"))],
                "last_hit": [hex(memory.value(b + 0x280D0, "u32")),
                             hex(memory.value(b + 0x28104, "u32")),
                             hex(memory.value(b + 0x28108, "u32"))],
            }
        elif kind in (".?AVBaa010@@", ".?AVBaa000@@"):
            moose = kind == ".?AVBaa010@@"
            row |= {
                "action": hex(memory.value(b + 0x670, "u32")),
                "hostile_spawn": memory.value(b + 0x2BEC, "i32"),
                "counter": memory.value(b + (0x2C6C if moose else 0x2C68), "i32"),
                "target": hex(memory.value(b + (0x2DD0 if moose else 0x2E20), "u32")),
                "rider": memory.value(b + 0x2BE0, "i32"),
            }
    except (OSError, ValueError, struct.error) as error:
        row["error"] = str(error)
    return row


def shots(memory: Memory) -> dict:
    """Enemy BehaviorBullet entries, read from the full entity list."""
    table = memory.value(BASE + 0x101C430, "u64")
    count = memory.value(BASE + 0x101C420, "u32")
    found = {"flying": 0, "shootable": 0, "purple": 0, "samples": []}
    if not 0 < count <= 65536:
        return found
    descriptors = memory.read(table, count * 16)
    for offset in range(0, len(descriptors), 16):
        entity = struct.unpack_from("<Q", descriptors, offset + 8)[0]
        try:
            behavior = memory.value(entity + 0x48, "u64") if entity else 0
            if not behavior or memory.value(behavior, "u64") != BASE + 0xC584D8:
                continue
            side = memory.value(behavior + 0xDC8, "u32")
            state = memory.value(behavior + 0x674, "u32")
            if side != 0 or state != 1:
                continue
            attack = memory.value(behavior + 0xDC0, "u32")
            hp = memory.value(behavior + 0x10A8, "i32")
            found["flying"] += 1
            found["purple"] += attack == 0x3D
            found["shootable"] += 1 <= hp <= 1000 and attack != 0x3D
            if len(found["samples"]) < 4:
                found["samples"].append({
                    "attack": hex(attack), "hp": hp, "kind": memory.value(behavior + 0xC84, "u32"),
                    "step": [round(v, 3) for v in struct.unpack(
                        "<3f", memory.read(behavior + 0xDF0, 12))],
                    "scale": [memory.value(behavior + 0xC80, "f32"),
                              memory.value(behavior + 0xE58, "f32")]})
        except (OSError, ValueError, struct.error):
            continue
    return found


def sample(memory: Memory, radius: float) -> dict:
    actors = memory.actors()
    player = next((a for a in actors if a["name"] == "Player"), None)
    out = {"t": time.time(), "where": room(memory)}
    gauge = memory.value(BOSS_BAR + 0x280, "u64")
    out["boss_bar"] = [hex(memory.value(BOSS_BAR + 0x274, "u32")),
                       hex(memory.value(BOSS_BAR + 0x278, "u32"))] if gauge else None
    if player is None:
        return out
    p = int(player["behavior"], 16)
    out["player"] = {
        "level": memory.value(p + 0x14BC, "i32"), "hp": player["hp"],
        "hit_seq": memory.value(p + 0x106EC, "i32"),
        "hit_by": hex(memory.value(p + 0x103A0, "u32")),
        "controlling_machine": memory.value(p + 0x12A68, "u32"),
        "action": hex(memory.value(p + 0x670, "u32")),
        "slow_motion": [memory.value(BASE + 0x1243E68, "u32"),
                        memory.value(BASE + 0x1243E68 + 0x14, "f32")],
    }
    out["objective"] = markers(memory, player["position"], GOALS)
    out["access_points"] = markers(memory, player["position"], ACCESS_POINTS)
    save = memory.value(BASE + 0xF505A8, "u64")
    out["hacking"] = {
        "active": bool(memory.value(BASE + 0x101C700, "u32") & 0x4000),
        "phase": memory.value(BASE + 0x11DF078, "i32"),
        "flags": hex(memory.value(BASE + 0x11DF06C, "u32")),
        "clears": memory.value(save + 0x7FF4, "u32") if save else None,
    }
    rows = []
    for actor in actors:
        if actor is player:
            continue
        actor["distance"] = math.dist(player["position"], actor["position"])
        if actor["distance"] <= radius:
            kind = rtti(memory, int(actor["behavior"], 16))
            if kind.startswith((".?AVEm", ".?AVBaa")):
                rows.append(creature(memory, actor, kind))
    out["creatures"] = sorted(rows, key=lambda r: r["distance"])[:16]
    out["shots"] = shots(memory)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/live-findings.jsonl"))
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--radius", type=float, default=80)
    args = parser.parse_args()
    games = find_game_processes()
    if len(games) != 1:
        parser.error("exactly one running NieR process is required")
    pid, started = next(iter(games.items()))
    memory = Memory(pid)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with args.output.open("a") as log:
            end = time.monotonic() + args.seconds
            while time.monotonic() < end and find_game_processes().get(pid) == started:
                try:
                    data = sample(memory, args.radius)
                except (OSError, ValueError, struct.error) as error:
                    data = {"t": time.time(), "error": str(error)}
                log.write(json.dumps(data) + "\n")
                log.flush()
                print(json.dumps({k: v for k, v in data.items()
                                  if k not in ("objective", "access_points")})[:400])
                time.sleep(args.interval)
    finally:
        memory.close()


if __name__ == "__main__":
    main()
