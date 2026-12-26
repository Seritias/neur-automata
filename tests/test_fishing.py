"""Fishing: the line the human casts and what comes in on it."""

from helpers import Bridge

from neur_automata.models import FishingLine, Notice
from neur_automata.scenes import TICK


def line(phase, catch=None):
    return FishingLine(phase=phase, catch=catch)


async def play(bridge, *steps):
    """Steps of 0.1 s; returns what Neuro read during them, and whether each was silent."""
    start = len(bridge.sent())
    for fields in steps:
        await bridge.step(round(bridge.now + TICK, 3), **fields)
    return bridge.sent(start)


async def fishing(**options):
    """A bridge in the game, past its first messages and the line about the first cast."""
    bridge = Bridge(human="Vedal", idle_check=False, **options)
    await play(bridge, {}, dict(fishing=line("seated")))
    told = await play(bridge, dict(fishing=line("out")))
    assert told == [("Vedal is fishing, with your Pod as the lure. The line is out.", True)]
    return bridge


async def test_catches_soon_after_each_other_are_told_silently():
    bridge = await fishing()
    carp, bass = Notice(id="p-1", text="Carp obtained."), Notice(id="p-2", text="Bass obtained.")
    told = await play(
        bridge, dict(fishing=line("landed", "fish"), pickups=[carp]),
        dict(fishing=line("seated"), pickups=[carp]), dict(fishing=line("out"), pickups=[carp]),
        dict(fishing=line("landed", "fish"), pickups=[carp, bass]),
    )
    assert told == [("Vedal reeled in: Carp.", False), ("Vedal has cast the line again.", True),
                    ("Vedal reeled in: Bass.", True)]


async def test_only_an_item_that_comes_with_the_landing_is_the_catch():
    bridge = await fishing()
    rows = [Notice(id=f"p-{n}", text=f"{item} obtained.")
            for n, item in enumerate(("Iron Ore", "1,200 G", "Carp", "50 G"))]
    told = await play(
        bridge, dict(fishing=line("hooked")), dict(fishing=line("hooked"), pickups=rows[:1]),
        dict(fishing=line("landed", "fish"), pickups=rows[:2]),
        dict(fishing=line("landed", "fish"), pickups=rows),
    )
    assert told == [("Vedal reeled in: Carp.", False)]


async def test_a_missed_bite_is_told_silently_and_an_empty_line_not_at_all():
    bridge = await fishing()
    told = await play(bridge, dict(fishing=line("bite")), *[dict(fishing=line("spent"))] * 3)
    assert told == [("Something bit and got away. Nothing more bites on this line.", True)]
    assert await play(
        bridge, dict(fishing=line("returning")), dict(fishing=line("seated")),
        dict(fishing=line("out")), dict(fishing=line("returning")), dict(fishing=line("seated")),
    ) == [("Vedal has cast the line again.", True)]


async def test_pod_status_says_where_the_line_is():
    bridge = await fishing()
    assert "2B is fishing. The line is out.\n" in (await bridge.act("pod_status"))["message"]
    await play(bridge, {})
    assert "fishing" not in (await bridge.act("pod_status"))["message"]
