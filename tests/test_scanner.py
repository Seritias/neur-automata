"""The Scanner: what she hears about a scan, and the simulator's scan."""

from helpers import Bridge

from neur_automata.models import ObjectiveMarker, Scan


def found(count, nonce=1, **nearest):
    where = ObjectiveMarker(**{"distance": 42.0, "up": 0.0, "ahead": 30.0, "right": -30.0,
                               **nearest})
    return Scan(nonce=nonce, hidden_items=count, nearest=where if count else None)


async def heard(bridge, start, end, **fields):
    """Every message about a scan in this time, with whether it was silent."""
    before = len(bridge.sent())
    for tenth in range(int(start * 10), int(end * 10)):
        await bridge.step(tenth / 10, **fields)
    return [row for row in bridge.sent()[before:] if "Scanner found" in row[0]]


async def test_a_scan_is_told_once_in_one_line():
    scan = found(1, up=-20.0)
    text = ("The Scanner found 1 hidden item, about 40 m away in a straight line and 20 m "
            "below 2B, a little to the left of where the camera faces.")
    bridge = Bridge(human="Vedal")
    assert await heard(bridge, 0, 5) == []
    assert await heard(bridge, 5, 25, scan=scan) == [(text, False)]
    assert await heard(bridge, 27, 30) == []
