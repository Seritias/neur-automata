import math
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import teleport  # noqa: E402

PLAYER, POOL, CAMERA = 0x1000000, 0x5000000, 0x6000000
FORMATS = {"u32": "<I", "i32": "<i", "u64": "<Q", "f32": "<f"}


class Game:
    """The game's memory as the scripts read it, zero where nothing was put."""

    def __init__(self):
        self.bytes, self.kinds, self.cast = {}, {}, []
        self.at = SimpleNamespace(location_manager=POOL - teleport.GOALS, flags_sta=0x7000000,
                                  camera=0x7000100, ground_missing=0x7000200)
        self.put(POOL + 8, "<Q", POOL + 0x20)
        self.put(self.at.camera, "<Q", CAMERA)
        self.actor("Player", PLAYER, (0.0, 0.0, 100.0), ".?AVPl0000@@")

    def put(self, address, layout, *values):
        for i, byte in enumerate(struct.pack(layout, *values)):
            self.bytes[address + i] = byte

    def actor(self, name, behavior, position, kind, *, flags=0, mode=2, ally=-1):
        self.cast.append((name, behavior))
        self.kinds[behavior] = kind
        self.put(behavior + 0x50, "<3f", *position)
        self.put(behavior + 0x598, "<I", flags)
        self.put(behavior + 0x5F40, "<I", mode)
        self.put(behavior + 0x2AD18, "<i", ally)

    def goal(self, position, *, shown=1, radius=-1.0, special=0):
        count = self.value(POOL + 0x10, "u64")
        record = POOL + 0x20 + count * 0x30
        self.put(record, "<3f", *position)
        self.put(record + 0x20, "<if", shown, radius)
        self.put(record + 0x2C, "<i", special)
        self.put(POOL + 0x10, "<Q", count + 1)

    def read(self, address, size):
        return bytes(self.bytes.get(address + i, 0) for i in range(size))

    def value(self, address, kind):
        layout = FORMATS[kind]
        return struct.unpack(layout, self.read(address, struct.calcsize(layout)))[0]

    def rtti(self, behavior):
        return self.kinds[behavior]

    def actors(self):
        return [{"name": name, "behavior": hex(behavior),
                 "position": struct.unpack("<3f", self.read(behavior + 0x50, 12))}
                for name, behavior in self.cast]


HERE = (0.0, 0.0, 100.0)


def test_writing_moves_every_copy_and_holds_her_while_the_ground_loads():
    game = Game()
    for offset in teleport.COPIES:
        game.put(PLAYER + offset, "<3f", *HERE)
    game.put(PLAYER + 0x1870, "<3f", 0, 1, 100)  # a sweep starts a metre up
    game.put(PLAYER + 0x17890, "<3f", 0, 0, 0)  # no ground was noted yet
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds
        game.put(game.at.ground_missing, "<I", now[0] < 3)

    def write(address, data):
        for i, byte in enumerate(data):
            game.bytes[address + i] = byte

    spot = teleport.by_write(game, write, PLAYER, HERE, (0, 0, 0), 8,
                             sleep=sleep, clock=lambda: now[0])
    assert spot == (0, 0.5, 8)
    assert 3.4 < now[0] < 3.6
    for offset in teleport.COPIES:
        height = 1.5 if offset == 0x1870 else 0.5
        at = struct.unpack("<3f", game.read(PLAYER + offset, 12))
        assert math.dist(at, (0, height, 8)) < 1e-4, hex(offset)
