import json
import math
import socket
import struct
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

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


def test_the_marker_is_the_nearest_shown_one():
    game = Game()
    with pytest.raises(teleport.Refused, match="no objective marker"):
        teleport.target(game, ["marker"], None, HERE)
    game.goal((0, 0, 90), shown=0)
    game.goal((0, 0, 95), special=1)
    game.goal((300, 5, 100))
    game.goal((0, 5, 300))
    point, stop, _ = teleport.target(game, ["marker"], None, HERE)
    assert (point, stop) == ((0, 5, 300), 8)
    assert teleport.target(game, ["marker"], 3, HERE)[1] == 3


def test_an_area_is_stopped_short_of_at_its_edge():
    game = Game()
    game.goal((0, 0, 300), radius=25.0)
    assert teleport.target(game, ["marker"], None, HERE)[1] == 33


def test_the_enemy_is_neither_peaceful_nor_an_ally_nor_an_animal():
    game = Game()
    game.actor("Em0000", 0x2000000, (0, 0, 98), ".?AVEm0000@@", flags=0x80000)
    game.actor("Em0010", 0x2100000, (0, 0, 97), ".?AVEm0010@@", flags=0x800, mode=0)
    game.actor("Em0030", 0x2200000, (0, 0, 96), ".?AVEm0030@@", ally=0)
    game.actor("Baa010", 0x2300000, (0, 0, 95), ".?AVBaa010@@")
    with pytest.raises(teleport.Refused, match="no hostile machine"):
        teleport.target(game, ["enemy"], None, HERE)
    game.actor("Em0040", 0x2400000, (0, 0, 20), ".?AVEm0040@@", mode=0)
    game.actor("Em0050", 0x2500000, (0, 0, 50), ".?AVEm0050@@")
    assert teleport.target(game, ["enemy"], None, HERE) == ((0, 0, 50), 10, "Em0050")


def test_the_commands(capsys):
    args = teleport.options(["to", "-12.5", "3", "-800", "--stop", "4"])
    assert (args.target, args.stop, args.way) == (["-12.5", "3", "-800"], 4, "call")
    assert teleport.target(Game(), args.target, None, HERE)[:2] == ((-12.5, 3, -800), 0)
    assert teleport.options(["to", "marker", "--way", "write"]).way == "write"
    for wrong in (["to", "1", "2"], ["to", "home"], ["to", "1", "2", "nan"],
                  ["to", "marker", "--stop", "-1"], []):
        with pytest.raises(SystemExit):
            teleport.options(wrong)
    capsys.readouterr()


@pytest.mark.parametrize("now, good, word", [
    ((0, 0, 8), True, "arrived"),
    ((0, 0, 100), False, "put back"),
    ((0, -40, 8), False, "fell"),
    ((20, 0, 8), False, "moved away"),
])
def test_what_became_of_a_placement(now, good, word):
    ok, text = teleport.verdict(HERE, (0, 0, 8), now)
    assert ok is good and text.startswith(word)


def adapter(replies):
    """The probe's port, answering each request with the next reply."""
    listener = socket.create_server(("127.0.0.1", 0))
    requests = []

    def serve():
        for reply in replies:
            link, _ = listener.accept()
            with link, link.makefile("rwb") as stream:
                requests.append(json.loads(stream.readline()))
                stream.write((json.dumps(reply) + "\n").encode())
        listener.close()

    threading.Thread(target=serve, daemon=True).start()
    return listener.getsockname()[1], requests


def test_a_call_waits_until_the_adapter_has_placed_her(capsys):
    port, requests = adapter([
        {"ok": True, "id": 4},
        {"ok": True, "id": 4, "phase": "loading"},
        {"ok": True, "id": 4, "phase": "placed", "places": 2, "spot": [0, 1, 8],
         "clear_way": False},
    ])
    spot = teleport.by_call((0, 0, 0), 8, port=port, sleep=lambda _: None)
    assert spot == (0, 1, 8)
    assert requests[0] == {"cmd": "move", "to": [0, 0, 0], "stop": 8}
    assert requests[1:] == [{"cmd": "move-state"}] * 2
    assert "something solid" in capsys.readouterr().out


@pytest.mark.parametrize("replies, why", [
    ([{"ok": False, "error": "unknown command"}], "--move"),
    ([{"ok": False, "error": "9S controls a machine"}], "9S controls"),
    ([{"ok": True, "id": 1}, {"ok": True, "id": 1, "phase": "failed", "reason": "no place"}],
     "no place"),
    ([{"ok": True, "id": 1}, {"ok": True, "id": 2, "phase": "loading"}], "another move"),
])
def test_a_call_says_why_nothing_moved(replies, why):
    port, _ = adapter(replies)
    with pytest.raises(teleport.Refused, match=why):
        teleport.by_call((0, 0, 0), 8, port=port, sleep=lambda _: None)


def test_a_call_gives_up_when_the_world_does_not_run():
    port, _ = adapter([{"ok": True, "id": 1}, {"ok": True, "id": 1, "phase": "loading"}])
    times = iter((0, 0, teleport.LOAD_SECONDS + 1))
    with pytest.raises(teleport.Refused, match="not done after"):
        teleport.by_call((0, 0, 0), 8, port=port, sleep=lambda _: None, clock=lambda: next(times))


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
