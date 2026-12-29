"""What waits while Neuro says that she is speaking, and what does not."""

import asyncio
import json

from helpers import Bridge, enemy

from neur_automata.models import Document, Kill, Notice

BOSS = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000, level=30, boss=True)
QUEST = Notice(id="get-1", text='"Lost Girl" accepted.')
async def finished(bridge: Bridge, final: object, **data) -> None:
    """Neuro reports that a part of what she says is over, or all of it."""
    message = {"command": "speech_finished", "data": {"isFinal": final, **data}}
    await bridge.socket.incoming.put(json.dumps(message))
    receiving = asyncio.create_task(bridge.session.receive(bridge.socket))
    while not bridge.socket.incoming.empty():
        await asyncio.sleep(0)
    await asyncio.sleep(0)
    receiving.cancel()
    await asyncio.gather(receiving, return_exceptions=True)


async def playing(*, speaking: bool = True, **options) -> Bridge:
    """A bridge that has said its first lines, one second in."""
    bridge = Bridge(human="Vedal", **options)
    await bridge.step(0)
    await bridge.step(1)
    bridge.socket.messages.clear()
    if speaking:
        await finished(bridge, False)
    return bridge


async def run(bridge: Bridge, start: float, end: float, *enemies, **fields) -> None:
    for tick in range(int(start * 2), int(end * 2)):
        await bridge.step(tick / 2, **{"enemies": list(enemies), **fields})


def quests(*notices: Notice) -> dict:
    return {"quests": list(notices)}


async def test_a_document_waits_and_silent_news_does_not():
    bridge = await playing()
    fields = dict(document=Document(id="doc-1", title="Old note", text="Nobody came back."))
    await run(bridge, 2, 4, **fields)
    await run(bridge, 4, 8, objective="Go to the camp.", **fields)
    assert [silent for _, silent in bridge.sent()] == [True]
    assert "Go to the camp." in bridge.sent()[0][0]
    await finished(bridge, True)
    await run(bridge, 8, 9, objective="Go to the camp.", **fields)
    assert "Nobody came back." in bridge.sent()[1][0] and len(bridge.sent()) == 2


async def test_the_request_at_the_start_of_a_fight_waits_and_names_all_that_came_by_then():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"))
    await run(bridge, 4, 6, enemy("a"), enemy("b"))
    assert bridge.sent() == [] and bridge.forces() == []
    await finished(bridge, True)
    await run(bridge, 6, 7, enemy("a"), enemy("b"))
    assert [force["query"] for force in bridge.forces()] == [
        "Fight started, 2 hostiles: 2 Small Stubby. Your order?"]


async def test_a_boss_fight_is_told_when_she_has_finished():
    bridge = await playing()
    bridge.session.controller.gun_used = True
    await run(bridge, 2, 6, BOSS)
    assert bridge.sent() == []
    await finished(bridge, True)
    await run(bridge, 6, 7, BOSS)
    [(text, silent)] = bridge.sent()
    assert "Goliath Biped" in text and not silent


async def test_the_end_of_a_fight_waits_and_comes_before_the_next_fight():
    async def fought() -> Bridge:
        bridge = await playing(speaking=False)
        await run(bridge, 2, 40, enemy("a"))
        await finished(bridge, False)
        bridge.socket.messages.clear()
        await run(bridge, 40, 54, kills=[Kill(id="a", by="human")])
        assert bridge.sent() == []
        return bridge

    bridge = await fought()
    await finished(bridge, True)
    await run(bridge, 54, 55)
    assert [text[:10] for text, silent in bridge.sent() if not silent] == ["Fight over"]
    bridge = await fought()
    await run(bridge, 54, 56, enemy("b"))
    told = "\n".join(text for text, _ in bridge.sent())
    assert told.index("Fight over") < told.index("Fight started")


async def test_a_death_does_not_wait_and_takes_along_what_does():
    bridge = await playing()
    await run(bridge, 2, 4, **quests(QUEST))
    await run(bridge, 4, 5, mode="dead", player_hp=0, **quests(QUEST))
    [(text, silent)] = bridge.sent()
    assert "Lost Girl" in text and "fallen" in text and not silent
