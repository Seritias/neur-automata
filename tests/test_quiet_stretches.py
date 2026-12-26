"""What Neuro hears in long pauses and silent fights, and the news that waits for a fight line."""

import pytest
from helpers import Bridge, enemy, line, scene

from neur_automata.world import LevelReached, WorldTracker

PAUSED = "The game is paused."
OVER = "The game is no longer paused."


async def playing(**fields) -> Bridge:
    bridge = Bridge(human="Vedal")
    await run(bridge, 0, 2, **fields)
    bridge.socket.messages.clear()
    return bridge


async def run(bridge: Bridge, start: float, end: float, *enemies, **fields) -> None:
    for tick in range(int(start * 2), int(end * 2)):
        await bridge.step(tick / 2, enemies=list(enemies), **fields)


def heard(bridge: Bridge) -> list[str]:
    return [text for text, _ in bridge.sent()]


# Pauses -----------------------------------------------------------------------


async def test_a_long_pause_is_told_and_so_is_its_end():
    bridge = await playing()
    await run(bridge, 2, 21, mode="paused")
    assert heard(bridge) == []
    await run(bridge, 21, 60, mode="paused")
    assert bridge.sent() == [(PAUSED, True)]
    await run(bridge, 60, 70)
    assert bridge.sent() == [(PAUSED, True), (OVER, True)]


async def test_a_short_pause_has_no_line():
    bridge = await playing()
    await run(bridge, 2, 15, mode="paused")
    await run(bridge, 15, 25)
    await run(bridge, 25, 40, mode="paused")
    await run(bridge, 40, 45)
    assert heard(bridge) == []


async def test_the_end_of_a_pause_comes_before_the_dialogue_that_follows():
    bridge = await playing()
    await run(bridge, 2, 30, mode="paused")
    bridge.socket.messages.clear()
    await bridge.step(30, line("1", "Let us go."))
    said = [m["command"] for m in bridge.socket.messages]
    assert heard(bridge)[0] == OVER
    assert said.index("context") < said.index("speech/started")


async def test_the_end_of_a_pause_is_told_after_a_reconnect():
    bridge = await playing()
    await run(bridge, 2, 30, mode="paused")
    await bridge.reconnect()
    await run(bridge, 30, 60, mode="paused")
    assert PAUSED not in heard(bridge)
    await run(bridge, 60, 65)
    assert heard(bridge).count(OVER) == 1


@pytest.mark.parametrize("lost", [PAUSED, OVER])
async def test_a_pause_line_that_was_not_delivered_is_sent_again(lost):
    bridge = await playing()
    bridge.socket.fail_when = lambda text: text == lost
    with pytest.raises(ConnectionError):
        await run(bridge, 2, 30, mode="paused")
        await run(bridge, 30, 35)
    await bridge.reconnect()
    if lost == PAUSED:
        await run(bridge, 35, 60, mode="paused")
        assert PAUSED in heard(bridge)
    await run(bridge, 60, 65)
    assert heard(bridge).count(OVER) == 1


async def test_a_game_that_closed_in_a_pause_has_no_end_of_the_pause():
    bridge = await playing()
    await run(bridge, 2, 30, mode="paused")
    await run(bridge, 30, 60, gone=True)
    await run(bridge, 60, 70)
    assert "The game has closed." in heard(bridge)
    assert OVER not in heard(bridge)


async def test_the_end_of_a_pause_comes_before_the_news_of_the_fight_that_goes_on():
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 10, a)
    await run(bridge, 10, 40, a, mode="paused")
    await run(bridge, 40, 50, a, b)
    assert heard(bridge) == [
        "Fight started, 1 hostile: Small Stubby.", PAUSED, OVER, "More hostiles: Small Biped."
    ]


async def test_no_pause_line_while_a_request_waits_for_her_answer():
    bridge = await playing()
    hurt = dict(player_hp=200, program_name="Repair", program_aimed=False)
    await run(bridge, 2, 6, enemy("a"), **hurt)
    assert len(bridge.forces()) == 1
    await run(bridge, 6, 40, enemy("a"), mode="paused", **hurt)
    assert PAUSED not in heard(bridge)
    await bridge.act("pod_stand_by")
    await run(bridge, 40, 42, enemy("a"), mode="paused", **hurt)
    assert heard(bridge)[-1] == PAUSED


async def test_a_pause_that_ended_with_her_question_open_leaves_no_second_line():
    bridge = await playing()
    hurt = dict(player_hp=200, program_name="Repair", program_aimed=False)
    await run(bridge, 2, 6, enemy("a"), **hurt)
    await run(bridge, 6, 40, enemy("a"), mode="paused", **hurt)
    await run(bridge, 40, 50, enemy("a"), **hurt)
    assert not {PAUSED, OVER} & set(heard(bridge))


async def test_another_game_process_ends_a_pause_without_a_line():
    bridge = await playing()
    await run(bridge, 2, 30, mode="paused")
    await run(bridge, 30, 40, session="game-2")
    assert OVER not in heard(bridge)


# Fights -----------------------------------------------------------------------


async def test_hostiles_that_fell_in_a_silent_fight_are_told_after_half_a_minute():
    bridge = await playing()
    a, b, c = (enemy(name, distance=20) for name in "abc")
    await run(bridge, 2, 10, a, b, c)
    # A pause is no time of the fight.
    await run(bridge, 10, 28, a, b, c, mode="paused")
    await run(bridge, 28, 49, a, b)
    assert len(heard(bridge)) == 1
    await run(bridge, 49, 120, a, b)
    # Once: nothing fell after it.
    assert heard(bridge)[1:] == ["2 hostiles left."]


async def test_the_end_of_a_fight_counts_the_perfect_dodges_in_it():
    bridge = await playing(perfect_dodges=4)
    await run(bridge, 2, 4, enemy("a"), perfect_dodges=4)
    await run(bridge, 4, 6, enemy("a"), perfect_dodges=6)
    await run(bridge, 6, 12, perfect_dodges=6)
    assert heard(bridge)[-1] == "Fight over. Destroyed: Small Stubby. 2B made 2 perfect dodges."
    await run(bridge, 12, 14, enemy("b"), perfect_dodges=7)
    await run(bridge, 14, 20, perfect_dodges=7)
    assert heard(bridge)[-1] == "Fight over. Destroyed: Small Stubby."


async def test_a_level_in_a_short_fight_waits_and_uses_up_no_update():
    bridge = await playing(player_level=13)
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 4, a, player_level=13)
    await run(bridge, 4, 12, a, player_level=14)
    assert len(heard(bridge)) == 1
    await run(bridge, 12, 16, a, b, player_level=14)
    assert heard(bridge)[1:] == ["More hostiles: Small Biped.\n2B reached level 14."]


# Level ------------------------------------------------------------------------


def changes(*snapshots) -> list:
    tracker, events = WorldTracker(), []
    for second, snapshot in enumerate(snapshots):
        events += tracker.update(snapshot, float(second))
    return [e for e in events if isinstance(e, LevelReached)]


@pytest.mark.parametrize("other", [{"scene": "player-2"}, {"session": "game-2"}, {"player": "A2"}])
def test_a_level_is_news_only_when_the_same_android_gains_it(other):
    assert changes(scene(player_level=3), scene(player_level=4)) == [LevelReached(4)]
    assert changes(scene(player_level=3), scene(player_level=9, **other)) == []
    assert changes(scene(player_level=3), scene(player_level=None), scene(player_level=3)) == []


async def test_a_silent_fight_with_a_steered_machine_gets_its_update():
    bridge = await playing()
    foes = [enemy(name) for name in "abc"]
    await run(bridge, 2, 6, *foes)
    bridge.socket.messages.clear()
    await run(bridge, 6, 20, *foes, mode="controlling")
    await run(bridge, 20, 60, *foes[1:], mode="controlling")
    assert any("2 hostiles" in text for text in heard(bridge)), heard(bridge)
