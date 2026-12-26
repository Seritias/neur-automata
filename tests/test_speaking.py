"""What waits while Neuro says that she is speaking, and what does not."""

import asyncio
import json

import pytest
from helpers import Bridge, enemy, line
from test_choices import hacked

from neur_automata.models import Document, Ending, Hack, Kill, Notice
from neur_automata.neuro import SPEAKING_SECONDS

BOSS = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000, level=30, boss=True)
QUEST = Notice(id="get-1", text='"Lost Girl" accepted.')
TOLD = [('Quest accepted: Lost Girl.', False)]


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


async def test_news_that_invites_a_reaction_waits_until_she_has_finished():
    bridge = await playing()
    await run(bridge, 2, 5, **quests(QUEST))
    await finished(bridge, False)
    await run(bridge, 5, 8, **quests(QUEST))
    assert bridge.sent() == []
    await finished(bridge, True)
    await run(bridge, 8, 10, **quests(QUEST))
    assert bridge.sent() == TOLD


async def test_speech_that_was_cut_off_is_over():
    bridge = await playing()
    await run(bridge, 2, 4, **quests(QUEST))
    await finished(bridge, True, cancelled=True, reason="interrupted")
    await run(bridge, 4, 5, **quests(QUEST))
    assert bridge.sent() == TOLD


@pytest.mark.parametrize("final", [None, "false", 0])
async def test_a_message_without_a_proper_is_final_changes_nothing(final):
    bridge = await playing(speaking=False)
    await finished(bridge, final)
    await run(bridge, 2, 3, **quests(QUEST))
    assert bridge.sent() == TOLD


async def test_a_lost_final_message_holds_nothing_for_longer_than_the_limit():
    bridge = await playing()  # she began at 1 s
    await run(bridge, 2, 10, **quests(QUEST))
    await finished(bridge, False)  # does not extend the wait
    await run(bridge, 10, 1 + SPEAKING_SECONDS, **quests(QUEST))
    assert bridge.sent() == []
    await run(bridge, 1 + SPEAKING_SECONDS, 23, **quests(QUEST))
    assert bridge.sent() == TOLD


async def test_a_new_connection_does_not_take_her_to_be_speaking():
    bridge = await playing()
    await bridge.reconnect()
    await run(bridge, 2, 3, **quests(QUEST))
    assert TOLD[0] in bridge.sent()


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


async def test_a_boss_fight_is_told_when_she_has_finished():
    bridge = await playing()
    await run(bridge, 2, 6, BOSS)
    assert bridge.sent() == []
    await finished(bridge, True)
    await run(bridge, 6, 7, BOSS)
    [(text, silent)] = bridge.sent()
    assert "Goliath Biped" in text and not silent


async def test_a_boss_fight_waits_only_until_there_is_more_of_it():
    bridge = await playing()
    await run(bridge, 2, 6, BOSS)
    hurt = dict(player_hp=300)
    await run(bridge, 6, 7, BOSS, **hurt)
    [(text, _)] = bridge.sent()
    assert text.index("Fight started") < text.index("300/1000")


async def test_silent_news_does_not_wait_with_a_boss_fight():
    bridge = await playing()
    await run(bridge, 2, 4, BOSS)
    await run(bridge, 4, 12, BOSS, objective="Defeat it.")
    assert "Defeat it." in "\n".join(text for text, _ in bridge.sent())


async def test_the_end_of_a_fight_waits_and_comes_before_the_next_fight():
    async def fought() -> Bridge:
        bridge = await playing(speaking=False)
        await run(bridge, 2, 40, enemy("a"))
        await finished(bridge, False)
        bridge.socket.messages.clear()
        await run(bridge, 40, 50, kills=[Kill(id="a", by="human")])
        assert bridge.sent() == []
        return bridge

    bridge = await fought()
    await finished(bridge, True)
    await run(bridge, 50, 51)
    assert [text[:10] for text, silent in bridge.sent() if not silent] == ["Fight over"]
    bridge = await fought()
    await run(bridge, 50, 52, enemy("b"))
    told = "\n".join(text for text, _ in bridge.sent())
    assert told.index("Fight over") < told.index("Fight started")


async def test_an_ending_does_not_wait():
    bridge = await playing()
    card = Ending(id="ending-1", letter="U", title="deb[U]nked")
    await run(bridge, 2, 3, mode="paused", ending=card)
    assert bridge.sent() == [('The game has reached ending U: "deb[U]nked".', False)]


async def test_a_death_does_not_wait_and_takes_along_what_does():
    bridge = await playing()
    await run(bridge, 2, 4, **quests(QUEST))
    await run(bridge, 4, 5, mode="dead", player_hp=0, **quests(QUEST))
    [(text, silent)] = bridge.sent()
    assert "Lost Girl" in text and "fallen" in text and not silent


async def test_a_load_ends_the_wait():
    bridge = await playing()
    await run(bridge, 2, 4, **quests(QUEST))
    await run(bridge, 4, 5, mode="loading", **quests(QUEST))
    assert bridge.sent() == TOLD


async def test_several_pats_are_one_line():
    bridge = await playing()
    for start in (2, 8, 14):
        await run(bridge, start, start + 1, player_action="pat")
        await run(bridge, start + 1, start + 6)
    await finished(bridge, True)
    await run(bridge, 20, 21)
    assert len(bridge.sent()) == 1 and bridge.sent()[0][0].count("Vedal") == 1


async def test_what_came_of_a_hack_does_not_wait():
    bridge = await playing()
    await run(bridge, 1, 2, enemy("a"), player="9S", mode="hacking")
    hack = Hack(id=1, machine="a", outcome="failed")
    await run(bridge, 2, 4, enemy("a"), player="9S", hack=hack)
    assert any("9S's hack of Small Stubby" in text for text, _ in bridge.sent()), bridge.sent()


async def test_the_menu_after_a_hack_does_not_wait():
    bridge = await playing()
    await run(bridge, 1, 2, **hacked())
    assert [force["action_names"] for force in bridge.forces()] == [["choose"]]


async def test_spoken_lines_do_not_wait():
    bridge = await playing()
    await bridge.step(2, line("say-1", "Look at that."))
    await bridge.step(5, line("say-1", "Look at that."))
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]


async def test_the_critical_moment_does_not_wait_and_the_idle_check_does():
    bridge = await playing(speaking=False)
    foe = enemy("a", hp=90000, max_hp=90000)
    await run(bridge, 2, 299, foe)
    await finished(bridge, False)
    await run(bridge, 299, 312, foe)
    assert bridge.forces() == []
    await finished(bridge, True)
    await run(bridge, 312, 313, foe)
    assert [force["priority"] for force in bridge.forces()] == ["low"]

    bridge = await playing()
    fields = dict(player_hp=100, program_name="Repair", program_aimed=False)
    await run(bridge, 2, 6, foe, **fields)
    assert [force["priority"] for force in bridge.forces()] == ["high"]
