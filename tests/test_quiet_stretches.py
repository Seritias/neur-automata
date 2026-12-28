"""What Neuro hears in long pauses and silent fights, and the news that waits for a fight line."""

from helpers import Bridge, enemy

from neur_automata.models import Kill


async def playing(**fields) -> Bridge:
    bridge = Bridge(human="Vedal")
    bridge.session.controller.gun_used = True
    await run(bridge, 0, 2, **fields)
    bridge.socket.messages.clear()
    return bridge


async def run(bridge: Bridge, start: float, end: float, *enemies, **fields) -> None:
    for tick in range(int(start * 2), int(end * 2)):
        await bridge.step(tick / 2, enemies=list(enemies), **fields)


def heard(bridge: Bridge) -> list[str]:
    return [text for text, _ in bridge.sent()]


# Fights -----------------------------------------------------------------------


async def test_hostiles_that_fell_in_a_silent_fight_are_told_after_half_a_minute():
    bridge = await playing()
    a, b, c = (enemy(name, distance=20) for name in "abc")
    await run(bridge, 2, 10, a, b, c)
    # A pause is no time of the fight.
    await run(bridge, 10, 28, a, b, c, mode="paused")
    fell = [Kill(id="c", by="human")]
    await run(bridge, 28, 49, a, b, kills=fell)
    assert len(heard(bridge)) == 1
    await run(bridge, 49, 120, a, b, kills=fell)
    # Once: nothing fell after it.
    assert heard(bridge)[1:] == ["2 hostiles left."]


async def test_a_level_in_a_short_fight_waits_and_uses_up_no_update():
    bridge = await playing(player_level=13)
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 4, a, player_level=13)
    await run(bridge, 4, 12, a, player_level=14)
    assert len(heard(bridge)) == 1
    await run(bridge, 12, 16, a, b, player_level=14)
    assert heard(bridge)[1:] == ["More hostiles: Small Biped.\n2B reached level 14."]
