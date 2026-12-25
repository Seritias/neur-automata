"""What Neuro hears around a fight, the capability card, and the two forces."""

import pytest
from helpers import FULL, Bridge, enemy

from neur_automata.models import Kill, Notice, PodFeedback

BOSS = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000, level=30, boss=True)
REPAIR = dict(program_name="Repair", program_aimed=False)


async def playing(**options) -> Bridge:
    """A bridge that has said its first lines, one second in."""
    bridge = Bridge(human="Vedal", **options)
    await bridge.step(0)
    await bridge.step(1)
    bridge.socket.messages.clear()
    return bridge


async def run(bridge: Bridge, start: float, end: float, *enemies, **fields) -> None:
    """Half-second steps from start up to but not including end."""
    for tick in range(int(start * 2), int(end * 2)):
        await bridge.step(tick / 2, **{"enemies": list(enemies), **fields})


def heard(bridge: Bridge) -> list[str]:
    return [text for text, _ in bridge.sent()]


# Fights -----------------------------------------------------------------------


async def test_a_short_fight_is_three_lines_and_kills_are_in_the_last_one():
    bridge = await playing()
    a, b = enemy("a", level=12), enemy("b", level=13)
    c = enemy("c", name="Small Biped", level=14)
    await run(bridge, 2, 4, a, b)
    await run(bridge, 4, 12, a, b, c, player_hp=700)
    await run(bridge, 12, 14, c, player_hp=700,
              kills=[Kill(id="a", by="neuro"), Kill(id="b", by="human")])
    await run(bridge, 14, 20, player_hp=640, kills=[Kill(id="c", by="other")])
    assert bridge.sent() == [
        ("Fight started, 2 hostiles: 2 Small Stubby (levels 12 to 13).", True),
        ("More hostiles: Small Biped (level 14).", True),
        ("Fight over after 12 s. Your Pod destroyed Small Stubby. Vedal destroyed Small Stubby. "
         "Also destroyed: Small Biped. 2B took 360 damage and has 640/1000 HP.", True),
    ]


async def test_updates_are_five_seconds_apart_and_told_as_they_stand_then():
    bridge = await playing()
    foe = enemy("tank", name="Goliath Tank", hp=20000, max_hp=20000)
    await run(bridge, 2, 34, foe)
    bridge.socket.messages.clear()
    for start, end, hp, player in ((34, 37, 14000, 1000), (37, 39, 9000, 450), (39, 40, 4000, 380),
                                   (40, 41, 3900, 240), (41, 60, 3800, 230)):
        await run(bridge, start, end, foe.model_copy(update={"hp": hp}), player_hp=player)
    assert bridge.sent() == [
        ("Goliath Tank [goliath-tank-1] is down to three quarters: 14000/20000 HP.", True),
        ("2B is in danger: 240/1000 HP! Goliath Tank [goliath-tank-1] is down to a quarter: "
         "3900/20000 HP.", True),
    ]


async def test_no_two_updates_are_closer_than_five_seconds():
    bridge = await playing()
    sent_at = []
    crowd = []
    for tick in range(4, 160):
        if tick % 3 == 0:
            crowd.append(enemy(f"e{tick}"))
        before = len(bridge.sent())
        await bridge.step(tick / 2, enemies=[enemy("a"), *crowd])
        sent_at += [tick / 2] * (len(bridge.sent()) - before)
    assert len(sent_at) > 8
    gaps = [later - earlier for earlier, later in zip(sent_at, sent_at[1:], strict=False)]
    assert min(gaps) >= 5
    # One update in the first 30 seconds.
    assert sum(at < 32 for at in sent_at) == 2


async def test_a_quarter_of_the_hp_is_told_even_after_the_first_update_of_a_short_fight():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"))
    await run(bridge, 4, 12, enemy("a"), enemy("b"))
    await run(bridge, 12, 16, enemy("a"), enemy("b"), player_hp=200)
    assert heard(bridge)[1:] == ["More hostiles: Small Stubby.", "2B is in danger: 200/1000 HP!"]


async def test_a_crowd_is_named_in_a_few_groups():
    bridge = await playing()
    crowd = [enemy(f"e{i}", name=f"Kind {i % 7}") for i in range(40)]
    await run(bridge, 2, 3, *crowd)
    assert heard(bridge) == [
        "Fight started, 40 hostiles: 6 Kind 0, 6 Kind 1, 6 Kind 2, 6 Kind 3, 16 more."
    ]


async def test_a_flight_fight_is_told_like_one_on_foot():
    bridge = await playing()
    flight = dict(mode="flight", program_name="Missile burst", program_aimed=False,
                  capabilities=FULL.model_copy(update={"independent_target": False}))
    engels = BOSS.model_copy(update={"name": "Engels", "distance": 150.0})
    await run(bridge, 2, 5, **flight)
    await run(bridge, 5, 7, engels, **flight)
    assert heard(bridge)[-1] == "Fight started, 1 hostile: Engels (boss, level 30)."
    await bridge.act("pod_fire", {"on": True})
    result = await bridge.act("pod_status")
    assert "The flight unit fires where Vedal steers it." in result["message"]


# Loud messages ----------------------------------------------------------------


async def test_a_boss_a_death_and_a_completed_quest_are_loud():
    bridge = await playing()
    await run(bridge, 2, 4, BOSS)
    assert bridge.sent() == [("Fight started, 1 hostile: Goliath Biped (boss, level 30).", False)]
    other = await playing()
    plain = BOSS.model_copy(update={"boss": False})
    await run(other, 2, 4, plain)
    await run(other, 4, 6, BOSS)
    await run(other, 6, 7, BOSS, player_hp=0)
    assert other.sent() == [
        ("Fight started, 1 hostile: Goliath Biped (level 30).", True),
        ("A boss appeared: Goliath Biped [goliath-biped-1], level 30, 20000/20000 HP.", False),
        ("2B has fallen!", False),
    ]


async def test_over_two_loud_messages_a_minute_the_rest_are_sent_silent():
    bridge = await playing()
    done = []
    for index, at in enumerate((2, 10, 20, 30, 63)):
        done = [Notice(id=f"q{index}", text=f'"Quest {index}" complete.')]
        await bridge.step(at, quests=done)
    assert bridge.sent() == [
        ("Quest complete: Quest 0.", False),
        ("Quest complete: Quest 1.", False),
        ("Quest complete: Quest 2.", True),
        ("Quest complete: Quest 3.", True),
        ("Quest complete: Quest 4.", False),
    ]


# pod_status and results -------------------------------------------------------


async def test_status_reports_kills_and_pickups_once():
    bridge = await playing()

    def got(*items):
        return [Notice(id=f"get-{i}", text=text) for i, text in items]

    a, b = enemy("a"), enemy("b")
    await run(bridge, 2, 4, a, b)
    loot = got((1, "Iron Ore obtained."), (2, "Iron Ore obtained."), (3, "1,030 G obtained."))
    await run(bridge, 4, 6, b, kills=[Kill(id="a", by="neuro")], pickups=loot)
    assert not any("picked up" in text or "destroyed" in text for text in heard(bridge))
    last = (await bridge.act("pod_status"))["message"].splitlines()[-1]
    assert last == ("Since the last fight or status: Your Pod destroyed Small Stubby. "
                    "2B picked up Iron Ore x2, 1030 G.")
    assert "Since the last" not in (await bridge.act("pod_status"))["message"]
    # The end of a fight starts a new count too.
    await run(bridge, 6, 12, kills=[Kill(id="b", by="human")])
    assert heard(bridge)[-1].startswith("Fight over after 4 s. Your Pod destroyed Small Stubby. V")
    assert "Since the last" not in (await bridge.act("pod_status"))["message"]


async def test_every_result_says_what_is_true_now():
    bridge = await playing()
    near, far = enemy("near", distance=5), enemy("far", distance=30, hp=90)
    await run(bridge, 2, 3, near, far)

    async def says(name, data=None):
        return (await bridge.act(name, data))["message"]

    laser = " Pod program: Laser, ready."
    assert await says("pod_fire", {"on": True}) == (
        "Gun on, target: nearest, shooting Small Stubby [small-stubby-1]." + laser
    )
    assert await says("pod_target", {"target": "weakest"}) == (
        "The gun and the Laser aim at the hostile with the least HP first. "
        "Gun on, target: weakest, shooting Small Stubby [small-stubby-2]." + laser
    )
    assert await says("pod_target", {"target": "small-stubby-1"}) == (
        "Gun on, target: Small Stubby [small-stubby-1], then weakest." + laser
    )
    assert (await says("pod_target", {"target": "ghost"})).endswith(
        "Gun on, target: Small Stubby [small-stubby-1], then weakest." + laser
    )
    assert await says("pod_light", {"on": True}) == (
        "Pod light on. Gun on, target: Small Stubby [small-stubby-1], then weakest." + laser
    )
    assert await says("pod_program") == (
        "Laser queued at Small Stubby [small-stubby-1]. You hear back only if it does not fire. "
        "Gun on, target: Small Stubby [small-stubby-1], then weakest."
    )
    bridge.socket.messages.clear()
    fired = PodFeedback(program_nonce=1, program_status="activated")
    await bridge.step(3, enemies=[near, far], program_ready=False, pod_feedback=fired)
    assert heard(bridge) == []
    assert (await says("pod_fire", {"on": False})).endswith("Pod program: Laser, cooling down.")
    await bridge.step(4, enemies=[], mode="paused", program_ready=False)
    assert (await says("pod_target", {"target": "nearest"})).startswith(
        "The gun and the Laser aim at the nearest hostile. "
        "Gun off, target: nearest. On hold: the game is paused."
    )


# The capability card ----------------------------------------------------------


def cards(bridge: Bridge) -> list[tuple[str, bool]]:
    return [(text, silent) for text, silent in bridge.sent() if text.startswith("Pod status.")]


async def test_the_card_on_connecting_has_the_state_and_leaves_the_actions_to_the_introduction():
    bridge = Bridge(human="Vedal")
    await bridge.reconnect()
    await bridge.step(0, mode="menu", pod="A")
    assert cards(bridge) == []
    await bridge.step(1, pod="A")
    state = ("Pod status. Gun off, target: nearest. Selected Pod: A (gatling gun). "
             "Pod program: Laser, ready.")
    assert cards(bridge) == [(state, True)]
    await bridge.act("pod_fire", {"on": True})
    await bridge.reconnect()
    await bridge.step(2, pod="A")
    assert cards(bridge) == [(state.replace("Gun off", "Gun on"), True)]
    assert "Gun on" not in heard(bridge)[0]  # the introduction


async def test_the_card_comes_every_ten_minutes_of_play_and_waits_for_the_end_of_a_fight():
    bridge = await playing()  # the first card went out at 0 s
    await run(bridge, 1.5, 300)
    await run(bridge, 300, 900, mode="paused")
    await run(bridge, 900, 1100, mode="menu")
    await run(bridge, 1100, 1399)
    assert cards(bridge) == []
    # The ten minutes are over inside a fight.
    await run(bridge, 1399, 1410, enemy("a"))
    assert cards(bridge) == []
    await run(bridge, 1410, 1420)
    [(card, silent)] = cards(bridge)
    assert silent and card == (
        "Pod status. Gun off, target: nearest. Pod program: Laser, ready. Your actions: "
        "pod_target, pod_fire, pod_program, pod_status, pod_light, pod_stand_by."
    )


async def test_the_card_stays_under_700_characters_with_the_longest_state():
    bridge = Bridge(human="V" * 40, provoke=True)
    long = enemy("a", name="Goliath " + "x" * 60)
    fields = dict(enemies=[long], pod="A", program_name="P" * 80)
    await bridge.step(0, **fields)
    await bridge.act("pod_fire", {"on": True})
    await bridge.act("pod_target", {"target": "a"})
    await run(bridge, 0.5, 601, player_hp=1000, **{**fields, "enemies": []})
    assert len(cards(bridge)) == 2
    assert all(len(text) < 700 for text, _ in cards(bridge))


# Forces -----------------------------------------------------------------------


async def test_the_critical_moment_asks_once_a_minute_while_it_lasts():
    bridge = await playing()
    foe = enemy("a")
    await run(bridge, 2, 4, foe, player_hp=250, **REPAIR)  # a quarter is not under a quarter
    assert bridge.forces() == []
    await run(bridge, 4, 5, foe, player_hp=150, **REPAIR)
    [force] = bridge.forces()
    assert force["query"] == "2B is at 150/1000 HP in a fight. Ready: Repair."
    assert force["action_names"] == ["pod_program", "pod_stand_by"]
    assert (force["priority"], force["ephemeral_context"], force["silent"]) == ("high", True, False)
    assert "Gun off, target: nearest." in force["state"]
    # The light does not answer it; standing by does.
    await bridge.act("pod_light", {"on": True})
    await run(bridge, 5, 70, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    await bridge.act("pod_stand_by")
    await run(bridge, 70, 71, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 2
    await bridge.act("pod_stand_by")
    await run(bridge, 71, 129.5, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 2
    await run(bridge, 129.5, 131, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 3


@pytest.mark.parametrize("fields", [
    dict(program_name="Laser"),
    dict(program_ready=False),
    dict(human_override=True),
    dict(mode="cutscene"),
    dict(enemies=[]),
    dict(player_hp=600),
])
async def test_the_critical_moment_needs_a_fight_low_hp_and_a_defensive_program(fields):
    bridge = await playing()
    await run(bridge, 2, 8, **{"enemies": [enemy("a")], "player_hp": 150, **REPAIR, **fields})
    assert bridge.forces() == []


async def idle_fight(bridge: Bridge, quiet: float, fight: float) -> None:
    """Play without an action for `quiet` seconds, then fight for `fight` seconds."""
    await run(bridge, 1.5, quiet)
    await run(bridge, quiet, quiet + fight, enemy("a"))


async def test_the_idle_check_needs_ten_seconds_of_fight_and_five_minutes_without_an_action():
    bridge = await playing()
    await idle_fight(bridge, 310, 9.5)
    assert bridge.forces() == []
    await run(bridge, 319.5, 321, enemy("a"))
    [force] = bridge.forces()
    assert force["query"] == (
        "The fight has run for 10 s. You have used no action for 5 minutes of play."
    )
    assert force["action_names"] == ["pod_target", "pod_fire", "pod_program", "pod_stand_by"]
    assert (force["priority"], force["ephemeral_context"], force["silent"]) == ("low", True, True)
    # Any action starts the five minutes again.
    await bridge.act("pod_stand_by")
    await run(bridge, 321, 620, enemy("a"))
    assert len(bridge.forces()) == 1
    await run(bridge, 620, 622, enemy("a"))
    assert len(bridge.forces()) == 2


async def test_the_idle_check_counts_play_time_and_any_action():
    bridge = await playing()
    await run(bridge, 1.5, 200)
    await run(bridge, 200, 400, mode="paused")
    await run(bridge, 400, 450, enemy("a"))
    assert bridge.forces() == []
    acted = await playing()
    await run(acted, 1.5, 200)
    await acted.act("pod_status")
    await run(acted, 200, 330)
    await run(acted, 330, 350, enemy("a"))
    assert acted.forces() == []


async def test_the_idle_check_can_be_switched_off():
    bridge = await playing(idle_check=False)
    await idle_fight(bridge, 310, 30)
    assert bridge.forces() == []


async def test_every_option_of_a_force_succeeds_even_when_the_moment_has_passed():
    data = {"pod_target": {"target": "nearest"}, "pod_fire": {"on": True}}
    options = ("pod_target", "pod_fire", "pod_program", "pod_stand_by")
    for option in options:
        for later in (dict(enemies=[enemy("a")]), dict(program_ready=False), dict(mode="menu"),
                      dict(human_override=True)):
            bridge = await playing()
            await idle_fight(bridge, 310, 12)
            [force] = bridge.forces()
            assert force["action_names"] == list(options)
            await bridge.step(322, **later)
            result = await bridge.act(option, data.get(option))
            assert result["success"], (option, later, result)
            if option == "pod_program" and "program_ready" in later:
                assert result["message"].startswith("The Laser is cooling down.")
                # Only the answer to the force is spared the failure.
                assert not (await bridge.act("pod_program"))["success"]


async def test_a_force_offers_only_what_works_at_that_moment():
    bridge = await playing()
    await run(bridge, 1.5, 310)
    await run(bridge, 310, 322, enemy("a"), program_ready=False)
    assert bridge.forces()[0]["action_names"] == ["pod_target", "pod_fire", "pod_stand_by"]
