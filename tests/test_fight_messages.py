"""What Neuro hears around a fight, the capability card, and the two forces."""

import asyncio

import pytest
from helpers import FULL, SHARED, Bridge, enemy, scene

from neur_automata import cli
from neur_automata.models import (
    Capabilities,
    Hack,
    HackedMachine,
    Incoming,
    Kill,
    LastHit,
    Notice,
    Partner,
    PodFeedback,
    PodState,
)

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
    await run(bridge, 14, 29, player_hp=640, kills=[Kill(id="c", by="other")])
    assert bridge.sent() == [
        ("Fight started, 2 hostiles: 2 Small Stubby (levels 12 to 13).", True),
        ("More hostiles: Small Biped (level 14).", True),
        ("Fight over. Your Pod destroyed Small Stubby. Vedal destroyed Small Stubby. "
         "Also destroyed: Small Biped. 2B took 360 damage and has 640/1000 HP.", True),
    ]


async def test_the_partners_kills_carry_the_partners_name():
    partner = Partner(name="9S", hp=820, max_hp=1100)
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 12, a, b, partner=partner)
    await run(bridge, 12, 27, partner=partner,
              kills=[Kill(id="a", by="partner"), Kill(id="b", by="other")])
    assert heard(bridge)[-1] == (
        "Fight over. 9S destroyed Small Stubby. Also destroyed: Small Biped."
    )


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
        ("2B is hurt: 450/1000 HP. Goliath Tank [goliath-tank-1] is at half health: "
         "9000/20000 HP.", True),
        ("2B is in danger: 240/1000 HP! Goliath Tank [goliath-tank-1] is down to a quarter: "
         "3900/20000 HP.", True),
    ]


async def test_that_the_android_is_hurt_is_told_at_once():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b", name="Small Biped"), enemy("c", name="Moose")
    await run(bridge, 2, 5, a)
    await run(bridge, 5, 9, a, b)  # the one update of a short fight
    await bridge.step(9, enemies=[a, b, c])
    bridge.socket.messages.clear()
    await bridge.step(9.5, enemies=[a, b, c], player_hp=450)
    assert heard(bridge) == ["2B is hurt: 450/1000 HP. More hostiles: Moose."]
    # It is news again only after a heal.
    await run(bridge, 10, 20, a, b, c, player_hp=400)
    assert len(heard(bridge)) == 1


async def test_an_update_ends_with_the_hostiles_left_once_some_have_fallen():
    bridge = await playing()
    foes = [enemy(name) for name in "abcd"]
    await run(bridge, 2, 28, *foes[1:])
    await run(bridge, 28, 34, *foes)  # a line to her, so that the fight is not a silent one
    bridge.socket.messages.clear()
    dead = [Kill(id=name, by="human") for name in "abc"]
    await run(bridge, 34, 38, *foes[1:], kills=dead[:1])  # a death alone sends nothing
    await run(bridge, 38, 44, *foes[1:], kills=dead[:1], player_hp=450)
    await run(bridge, 44, 50, *foes[1:], kills=dead[:1], player_hp=200)
    await run(bridge, 50, 54, *foes[3:], kills=dead, player_hp=800)
    await run(bridge, 54, 60, *foes[3:], kills=dead, player_hp=440)
    assert heard(bridge) == [
        "2B is hurt: 450/1000 HP. 3 hostiles left.",
        "2B is in danger: 200/1000 HP!",
        "2B is hurt: 440/1000 HP. 1 hostile left.",
    ]


async def test_other_news_in_a_fight_does_not_use_up_the_count_of_the_hostiles_left():
    bridge = await playing()
    foes = [enemy(name) for name in "abcd"]
    await run(bridge, 2, 28, *foes[1:])
    await run(bridge, 28, 34, *foes)  # a line to her, so that the fight is not a silent one
    bridge.socket.messages.clear()
    dead = [Kill(id=name, by="human") for name in "ab"]
    await run(bridge, 34, 40, *foes[2:], kills=dead, objective="Find 9S")
    await run(bridge, 40, 50, *foes[2:], kills=dead, objective="Find 9S", player_hp=450)
    assert [text.split(":")[0] for text in heard(bridge)] == ["Objective", "2B is hurt"]
    assert heard(bridge)[1].endswith("450/1000 HP. 2 hostiles left.")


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
    # More hostiles alone are told fifteen seconds apart.
    assert len(sent_at) > 4
    gaps = [later - earlier for earlier, later in zip(sent_at, sent_at[1:], strict=False)]
    assert min(gaps) >= 5
    # One update in the first 30 seconds.
    assert sum(at < 32 for at in sent_at) == 2


async def test_only_a_long_fight_ends_with_its_length_and_that_it_cost_no_hp():
    bridge = await playing()
    await run(bridge, 2, 40, enemy("a"))
    await run(bridge, 40, 55, kills=[Kill(id="a", by="neuro")])
    assert heard(bridge)[-1] == (
        "Fight over after 38 s. Your Pod destroyed Small Stubby. 2B took no damage."
    )
    await run(bridge, 55, 61, enemy("b"))
    await run(bridge, 61, 76, kills=[Kill(id="b", by="neuro")])
    assert heard(bridge)[-1] == "Fight over. Your Pod destroyed Small Stubby."


async def test_more_hostiles_alone_are_told_fifteen_seconds_apart_after_the_first_update():
    bridge = await playing()
    crowd = [enemy(name, name="Small Biped") for name in "abcdefg"]
    await run(bridge, 2, 36, crowd[0])
    # One more comes every five seconds, from the 36th second on.
    for index in range(1, 7):
        start = 31 + index * 5
        await run(bridge, start, start + 5, *crowd[:index + 1])
    assert heard(bridge)[1:] == [
        "More hostiles: Small Biped.",
        "More hostiles: 3 Small Biped.",
    ]
    # Other news of the fight does not wait for them, and takes them along.
    await run(bridge, 66, 68, *crowd, player_hp=450)
    assert heard(bridge)[-1] == "2B is hurt: 450/1000 HP. More hostiles: 2 Small Biped."


async def test_a_quarter_of_the_hp_is_told_even_after_the_first_update_of_a_short_fight():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"))
    await run(bridge, 4, 12, enemy("a"), enemy("b"))
    await run(bridge, 12, 16, enemy("a"), enemy("b"), player_hp=200)
    assert heard(bridge)[1:] == ["More hostiles: Small Stubby.", "2B is in danger: 200/1000 HP!"]


async def test_a_crowd_is_named_in_a_few_groups():
    bridge = await playing()
    crowd = [enemy(f"e{i}", name=f"Kind {i % 7}") for i in range(40)]
    await run(bridge, 2, 4, *crowd)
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
        ("2B has fallen! Goliath Biped had 20000/20000 HP left.", False),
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


async def test_a_death_is_loud_even_when_the_budget_is_spent():
    bridge = await playing()
    for index in (1, 2, 3):
        done = [Notice(id=f"q{index}", text=f'"Quest {index}" complete.')]
        await bridge.step(index * 5, quests=done)
    await bridge.step(20, player_hp=0)
    assert [silent for _, silent in bridge.sent()] == [False, False, True, False]
    assert heard(bridge)[-1] == "2B has fallen!"


NOT_FIRED = PodFeedback(
    program_nonce=1, program_status="rejected", program_reason="not_ready"
)


async def test_an_urgent_line_goes_alone_and_leaves_held_updates_waiting():
    bridge = await playing()
    foe, more = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 8, foe)
    await run(bridge, 8, 10, foe, player_hp=450)
    await run(bridge, 10, 11, foe, more, player_hp=450)
    await bridge.act("pod_program")
    await run(bridge, 11, 13, foe, more, player_hp=450, pod_feedback=NOT_FIRED)
    await run(bridge, 13, 28, player_hp=450)
    texts = heard(bridge)
    assert [text.split()[0] for text in texts] == ["Fight", "2B", "Laser", "Fight"]
    # The second change stayed under the limit of a short fight.
    assert not any("More hostiles" in text for text in texts)


async def test_an_urgent_line_does_not_use_up_the_update_of_a_short_fight():
    bridge = await playing()
    foe, more = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 4, foe)
    await bridge.act("pod_program")
    await run(bridge, 4, 6, foe, pod_feedback=NOT_FIRED)
    assert heard(bridge)[-1] == "Laser did not fire: it was not ready."
    await run(bridge, 6, 12, foe, more, player_hp=450)
    assert heard(bridge)[-1] == "2B is hurt: 450/1000 HP. More hostiles: Small Biped."


async def test_a_load_drops_what_was_waiting_and_the_kills_it_undid():
    bridge = await playing()
    foe, more = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 4, foe, more)
    await run(bridge, 4, 5, more, enemy("c", name="Moose"), kills=[Kill(id="a", by="neuro")])
    await run(bridge, 5, 6, player_hp=0, enemies=[more])
    bridge.socket.messages.clear()
    # The same creatures stand there again after the reload.
    again = dict(scene="player-2", enemies=[foe, more, enemy("c", name="Moose")])
    await run(bridge, 6, 14, **again)
    assert not any("More hostiles" in text for text in heard(bridge))
    assert any("Fight started, 3 hostiles" in text for text in heard(bridge))
    assert "Recently" not in (await bridge.act("pod_status"))["message"]


async def test_a_death_drops_the_updates_that_were_waiting_and_ends_the_fight():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b"), enemy("c", name="Moose")
    await run(bridge, 2, 5, a, b)
    await run(bridge, 5, 6, b, c, kills=[Kill(id="a", by="neuro")])
    await run(bridge, 6, 7, b, c, player_hp=0, mode="dead")
    await run(bridge, 7, 20, player_hp=0, mode="dead")
    assert heard(bridge) == [
        "Fight started, 2 hostiles: 2 Small Stubby.",
        "2B has fallen! Your Pod destroyed Small Stubby.",
    ]


async def test_a_death_outside_a_fight_is_told_without_one():
    bridge = await playing()
    await run(bridge, 2, 4, player_hp=0, mode="dead")
    assert heard(bridge) == ["2B has fallen!"]


async def test_the_start_of_a_fight_names_all_that_come_within_a_second():
    bridge = await playing()
    a, b = enemy("a", level=12), enemy("b", level=14)
    await bridge.step(2, enemies=[a])
    await bridge.step(2.4, enemies=[a, b, BOSS])
    await bridge.step(2.8, enemies=[b, BOSS], kills=[Kill(id="a", by="human")])
    assert heard(bridge) == []
    await run(bridge, 3, 10, b, BOSS)
    assert bridge.sent() == [(
        "Fight started, 3 hostiles: 2 Small Stubby (levels 12 to 14), "
        "Goliath Biped (boss, level 30).", False,
    )]


async def test_the_end_of_a_fight_names_the_hostiles_that_nobody_destroyed():
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Small Biped")
    boss = BOSS.model_copy(update={"hp": 9000})
    await run(bridge, 2, 4, a, b, BOSS)
    await run(bridge, 4, 5, b, boss, kills=[Kill(id="a", by="neuro")], mode="cutscene")
    bridge.socket.messages.clear()
    await run(bridge, 5, 20, b.model_copy(update={"hostile": False}))
    assert heard(bridge)[0] == (
        "Fight over. Your Pod destroyed Small Stubby. Goliath Biped had "
        "9000/20000 HP left. Still alive: Small Biped."
    )


@pytest.mark.parametrize("after, expected", [
    (dict(player_hp=0, mode="dead"),
     ["2B has fallen!"]),
    (dict(scene="player-2"), []),
])
async def test_a_fight_that_is_over_before_its_start_was_told_is_not_told(after, expected):
    bridge = await playing()
    # An action looks at the snapshot in which the fight starts, ahead of the next step.
    bridge.gateway.fresh = scene(enemy("a"))
    await bridge.act("pod_light", {"on": True})
    await run(bridge, 2, 10, **after)
    assert heard(bridge) == expected


async def test_a_pause_does_not_make_a_short_fight_long():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b"), enemy("c", name="Small Biped")
    await run(bridge, 2, 4, a)
    await run(bridge, 4, 10, a, b)
    await run(bridge, 10, 60, a, b, mode="paused")
    await run(bridge, 60, 70, a, b, c)
    assert heard(bridge)[1:] == [
        "More hostiles: Small Stubby.", "The game is paused.", "The game is no longer paused."
    ]


async def test_an_update_that_did_not_reach_her_does_not_use_up_the_one_of_a_short_fight():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b"), enemy("c", name="Small Biped")
    await run(bridge, 2, 4, a)
    bridge.socket.fail_when = lambda text: text.startswith("More hostiles")
    with pytest.raises(ConnectionError):
        await run(bridge, 4, 12, a, b)
    await bridge.reconnect()
    await run(bridge, 12, 13, a, b)
    # The line that names every hostile stands in for the one that was lost.
    assert heard(bridge)[-1] == "A fight is running. Hostiles: 2 Small Stubby."
    assert not any("More hostiles" in text for text in heard(bridge))
    await run(bridge, 13, 25, a, b, c)
    assert heard(bridge)[-1] == "More hostiles: Small Biped."


async def test_the_end_of_a_target_leaves_out_the_rule_once_she_has_picked_another():
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 4, a, b)
    await bridge.act("pod_target", {"target": "small-stubby-1"})
    # A fight holds the line back for a few seconds.
    await run(bridge, 4, 5, b, kills=[Kill(id="a", by="human")])
    await bridge.act("pod_target", {"target": "small-biped-1"})
    await run(bridge, 5, 13, b)
    assert heard(bridge)[1:] == ["Your target Small Stubby was destroyed."]


async def test_an_action_sees_what_changed_since_the_last_step():
    bridge = await playing()
    await run(bridge, 2, 3, enemy("a"), enemy("b", name="Small Biped", distance=20))
    await bridge.act("pod_target", {"target": "small-stubby-1"})
    # The target dies, and she acts before the bridge has looked at that snapshot.
    bridge.gateway.fresh = scene(enemy("b", name="Small Biped", distance=20),
                                 kills=[Kill(id="a", by="human")])
    result = await bridge.act("pod_fire", {"on": True})
    assert result["success"]
    assert bridge.session.controller.focus is None


async def test_the_start_of_a_fight_comes_before_the_hit_that_came_with_it():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"), player_hp=450)
    assert heard(bridge) == ["Fight started, 1 hostile: Small Stubby.\n2B is hurt: 450/1000 HP."]


async def test_kills_nobody_is_credited_with_are_not_called_further_kills():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"))
    await run(bridge, 4, 19, kills=[Kill(id="a", by="other")])
    assert heard(bridge)[-1] == (
        "Fight over. Destroyed: Small Stubby."
    )


# pod_status and results -------------------------------------------------------


async def test_status_reports_kills_once():
    bridge = await playing()
    a, b = enemy("a"), enemy("b")
    await run(bridge, 2, 4, a, b)
    await run(bridge, 4, 6, b, kills=[Kill(id="a", by="neuro")])
    assert not any("destroyed" in text for text in heard(bridge))
    last = (await bridge.act("pod_status"))["message"].splitlines()[-1]
    assert last == "Recently: Your Pod destroyed Small Stubby."
    assert "Recently" not in (await bridge.act("pod_status"))["message"]
    # The end of a fight starts a new count too.
    await run(bridge, 6, 21, kills=[Kill(id="b", by="human")])
    assert heard(bridge)[-1].startswith("Fight over. Your Pod destroyed Small Stubby. V")
    assert "Recently" not in (await bridge.act("pod_status"))["message"]


@pytest.mark.parametrize("fields, reason", [
    (dict(enemies=[]), "the target was lost"),
    (dict(capabilities=Capabilities()), "the game paused or the Pod was unavailable"),
])
async def test_a_program_dropped_before_the_adapter_saw_it_is_reported(fields, reason):
    told = f"Laser did not fire: {reason}."
    bridge = await playing()
    foe = enemy("a")
    await bridge.step(2, enemies=[foe])
    assert (await bridge.act("pod_program"))["message"].startswith("Firing the Laser at")
    await bridge.step(2.1, **{"enemies": [foe], **fields})
    await bridge.step(2.2, **{"enemies": [foe], **fields})
    assert not any(control.program_nonce for control in bridge.gateway.controls)
    assert "\n".join(heard(bridge)).splitlines().count(told) == 1

    # Once the adapter has the request, its own rejection is the only line.
    sent = await playing()
    await sent.step(2, enemies=[foe])
    await sent.act("pod_program")
    await sent.step(2.1, enemies=[foe])
    assert sent.gateway.controls[-1].program_nonce == 1
    await sent.step(2.2, **{"enemies": [foe], **fields})
    assert not any("did not fire" in text for text in heard(sent))
    rejected = PodFeedback(
        program_nonce=1, program_status="rejected", program_reason="ownership_lost"
    )
    for at in (2.3, 2.4):
        await sent.step(at, **{"enemies": [foe], **fields, "pod_feedback": rejected})
    assert sum("did not fire" in text for text in heard(sent)) == 1


@pytest.mark.parametrize("name", [["pod_fire"], {"pod_fire": 1}, None, 7])
async def test_an_action_whose_name_is_not_text_gets_a_result(name):
    bridge = await playing()
    result = await asyncio.wait_for(bridge.act(name), 1)
    assert not result["success"]


async def test_a_result_says_what_the_action_changed_and_nothing_else():
    bridge = await playing()
    near, far = enemy("near", distance=5), enemy("far", distance=30, hp=90)
    await run(bridge, 2, 4, near, far)

    async def says(name, data=None):
        return (await bridge.act(name, data))["message"]

    assert await says("pod_fire", {"on": True}) == "The gun is on now."
    assert await says("pod_fire", {"on": True}) == "The gun already was on."
    assert await says("pod_target", {"target": "locked"}) == "The gun already aimed this way."
    pick = {"target": "small-stubby-1"}
    assert await says("pod_target", pick) == "Small Stubby [small-stubby-1] is the target now."
    assert await says("pod_target", pick) == "Small Stubby [small-stubby-1] already was the target."
    assert (await says("pod_target", {"target": "ghost"})).endswith("[small-stubby-2].")
    assert await says("pod_light", {"on": True}) == "Pod light on."
    await bridge.step(3, enemies=[near, far], light_on=True)
    assert await says("pod_light", {"on": True}) == "The Pod light already was on."
    assert await says("pod_stand_by") == "Standing by."
    assert await says("pod_fire", {"on": False}) == "The gun is off now."
    # The rule is the same as before she picked one, and the gun was off.
    assert await says("pod_target", {"target": "locked"}) == (
        "Your target is what Vedal is locked onto, otherwise the nearest hostile. "
        "The gun is on now."
    )


@pytest.mark.parametrize("fields, why", [
    (dict(mode="paused"), "On hold: the game is paused."),
    (dict(mode="flight"), "The flight unit fires where Vedal steers it."),
    (dict(capabilities=SHARED), "This Pod can only fire where Vedal aims."),
])
async def test_a_gun_setting_says_what_keeps_it_from_acting(fields, why):
    bridge = await playing()
    await bridge.step(3, enemies=[enemy("a")], **fields)
    assert (await bridge.act("pod_fire", {"on": True}))["message"] == f"The gun is on now. {why}"
    assert (await bridge.act("pod_target", {"target": "locked"}))["message"].endswith(why)


# The capability card ----------------------------------------------------------


def cards(bridge: Bridge) -> list[tuple[str, bool]]:
    return [(text, silent) for text, silent in bridge.sent() if text.startswith("Pod status.")]


async def test_the_card_on_connecting_has_the_state_and_leaves_the_actions_to_the_introduction():
    bridge = Bridge(human="Vedal")
    await bridge.reconnect()
    await bridge.step(0, mode="menu", pod="A")
    assert cards(bridge) == []
    await bridge.step(1, pod="A")
    aim = "what Vedal locks onto, otherwise the nearest hostile."
    rest = " Selected Pod: A (gatling gun). Pod program: Laser, ready."
    assert cards(bridge) == [
        (f"Pod status. Gun off. Switched on, it shoots {aim}{rest}", True)]
    await bridge.act("pod_fire", {"on": True})
    await bridge.reconnect()
    await bridge.step(2, pod="A")
    assert cards(bridge) == [
        (f"Pod status. Gun on, shooting {aim}{rest}", True)]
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
    await run(bridge, 1410, 1425)
    [(card, silent)] = cards(bridge)
    assert silent and card == (
        "Pod status. Gun off. Switched on, it shoots what Vedal locks onto, otherwise the nearest "
        "hostile. Pod program: Laser, ready."
    )


async def test_the_card_stays_under_700_characters_with_the_longest_state():
    bridge = Bridge(human="V" * 40)
    long = enemy("a", name="Goliath " + "x" * 60)
    fields = dict(enemies=[long], pod="A", program_name="P" * 80)
    await bridge.step(0, **fields)
    await bridge.act("pod_fire", {"on": True})
    await bridge.act("pod_target", {"target": "a"})
    await run(bridge, 0.5, 601, player_hp=1000, **{**fields, "enemies": []})
    assert len(cards(bridge)) == 2
    assert all(len(text) < 700 for text, _ in cards(bridge))


async def test_connecting_in_the_middle_of_a_fight_says_so_once_after_the_card():
    bridge = await playing()
    foes = [enemy("a", level=12), enemy("b", level=12), BOSS]
    await run(bridge, 2, 4, *foes)
    assert not any("A fight is running" in text for text in heard(bridge))
    await bridge.reconnect()
    await run(bridge, 4, 40, *foes)
    introduction, game, card, fight = heard(bridge)
    assert game == "The game is running: Vedal is playing 2B (1000/1000 HP)."
    assert card.startswith("Pod status.")
    assert fight == (
        "A fight is running. Hostiles: 2 Small Stubby (level 12), Goliath Biped (boss, level 30)."
    )
    # A fight whose start she hears needs no second line.
    fresh = Bridge(human="Vedal")
    await fresh.reconnect()
    await run(fresh, 0, 4, *foes)
    assert not any("A fight is running" in text for text in heard(fresh))


async def test_a_fight_that_ended_while_she_was_away_is_not_told():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"), player_hp=900)
    await bridge.reconnect()
    await run(bridge, 606, 620, player_hp=400)
    assert not any("Fight" in text for text in heard(bridge))
    # The next one has its own length and damage.
    await run(bridge, 620, 630, enemy("b"), player_hp=400)
    await run(bridge, 630, 645, player_hp=400)
    assert heard(bridge)[-1] == (
        "Fight over. Destroyed: Small Stubby.")


@pytest.mark.parametrize("there", ["a", "b"])
async def test_a_fight_that_runs_when_she_comes_back_is_told_as_running(there):
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a", boss=True))
    await bridge.reconnect()
    await run(bridge, 66, 76, enemy(there, boss=True), player_hp=600)
    assert not any("Fight started" in text for text in heard(bridge))
    [(text, silent)] = [m for m in bridge.sent() if "A fight is running" in m[0]]
    assert "Small Stubby" in text and silent
    await run(bridge, 76, 91, player_hp=600)
    # The one she knew ends with its whole length, another one from when she was back.
    end = ("Fight over after 74 s. Destroyed: Small Stubby. 2B took 400 damage"
           if there == "a" else "Fight over. Destroyed: Small Stubby.")
    assert heard(bridge)[-1].startswith(end)


async def test_what_became_of_her_program_and_the_objective_survive_a_drop():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a", hp=5000, max_hp=5000))
    await bridge.act("pod_program")
    nonce = bridge.session.controller.program_nonce
    bridge.socket.fail_when = lambda text: "did not fire" in text
    refused = PodFeedback(program_nonce=nonce, program_status="rejected",
                          program_reason="cooldown")
    with pytest.raises(ConnectionError):
        await run(bridge, 6, 10, enemy("a", hp=5000, max_hp=5000), pod_feedback=refused)
    await bridge.reconnect()
    await run(bridge, 70, 80, enemy("a", hp=5000, max_hp=5000), pod_feedback=refused)
    assert sum("Laser did not fire: cooldown." in text for text in heard(bridge)) == 1

    cutscene = dict(mode="cutscene", capabilities=Capabilities(dialogue=True))
    await run(bridge, 80, 90)
    await run(bridge, 90, 92, objective="Defeat Simone.", **cutscene)
    await bridge.reconnect()
    await run(bridge, 152, 154, objective="", **cutscene)
    await run(bridge, 154, 164, objective="Defeat Simone.")
    assert sum("Objective: Defeat Simone" in text for text in heard(bridge)) == 1


async def test_the_game_is_introduced_before_what_changed_in_it():
    bridge = await playing()
    await bridge.reconnect()
    await run(bridge, 66, 76, player_hp=400)
    text = next(text for text in heard(bridge) if "The game is running" in text)
    assert text.index("The game is running") < text.index("is hurt")


# Forces -----------------------------------------------------------------------


async def test_the_critical_moment_asks_once_while_the_hp_stays_low():
    bridge = await playing()
    foe = enemy("a")
    await run(bridge, 1, 2, player_hp=250, **REPAIR)
    await run(bridge, 2, 4, foe, player_hp=250, **REPAIR)  # a quarter is not under a quarter
    assert bridge.forces() == []
    await run(bridge, 4, 5, foe, player_hp=150, **REPAIR)
    [force] = bridge.forces()
    assert force["query"] == "2B is at 150/1000 HP in a fight. Ready to use: Repair."
    assert force["action_names"] == ["pod_program", "pod_stand_by"]
    assert (force["priority"], force["ephemeral_context"]) == ("high", True)
    # False is the default. Gary drops a force that has the field.
    assert "silent" not in force
    assert "Gun off. Switched on, it shoots what Vedal locks onto" in force["state"]
    # The light does not answer it; standing by does.
    await bridge.act("pod_light", {"on": True})
    await run(bridge, 5, 70, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    await bridge.act("pod_stand_by")
    await run(bridge, 70, 300, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    # It has been out of danger, and is in it again.
    await run(bridge, 300, 301, foe, player_hp=1000, **REPAIR)
    await run(bridge, 301, 302, foe, player_hp=240, **REPAIR)
    assert len(bridge.forces()) == 2
    # Two are at least a minute apart.
    await bridge.act("pod_stand_by")
    await run(bridge, 302, 303, foe, player_hp=1000, **REPAIR)
    await run(bridge, 303, 360.5, foe, player_hp=240, **REPAIR)
    assert len(bridge.forces()) == 2
    await run(bridge, 360.5, 362, foe, player_hp=240, **REPAIR)
    assert len(bridge.forces()) == 3


async def test_the_critical_moment_comes_again_in_the_next_fight():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"), player_hp=150, **REPAIR)
    await bridge.act("pod_stand_by")
    await run(bridge, 4, 70, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    await run(bridge, 70, 72, enemy("b"), player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 2


async def test_the_critical_moment_asks_again_when_the_hp_falls_under_a_quarter():
    bridge = await playing()
    foe = enemy("a")
    await run(bridge, 2, 4, foe, **REPAIR)
    await run(bridge, 4, 6, foe, player_hp=490, **REPAIR)
    assert len(bridge.forces()) == 1  # one more hit would kill
    await bridge.act("pod_stand_by")
    await run(bridge, 6, 70, foe, player_hp=400, **REPAIR)
    assert len(bridge.forces()) == 1
    await run(bridge, 70, 72, foe, player_hp=200, **REPAIR)
    assert len(bridge.forces()) == 2


@pytest.mark.parametrize("fields", [
    dict(program_name="Laser"),
    dict(program_ready=False),
    dict(mode="cutscene"),
    dict(enemies=[]),
    dict(player_hp=600),
])
async def test_the_critical_moment_needs_a_fight_low_hp_and_a_defensive_program(fields):
    bridge = await playing()
    await run(bridge, 2, 8, **{"enemies": [enemy("a")], "player_hp": 150, **REPAIR, **fields})
    assert bridge.forces() == []


async def test_the_critical_moment_comes_when_one_more_hit_would_kill():
    bridge = await playing()
    foe = enemy("a")
    await run(bridge, 2, 4, foe, **REPAIR)
    await run(bridge, 4, 5, foe, player_hp=510, **REPAIR)  # another 490 would leave some
    assert bridge.forces() == []
    await run(bridge, 5, 6, foe, player_hp=490, **REPAIR)
    [force] = bridge.forces()
    assert force["query"] == (
        "2B is at 490/1000 HP in a fight. The hardest hit so far took 490 HP. Ready to use: Repair."
    )


async def test_a_chip_that_the_menu_takes_out_is_no_hit():
    bridge = await playing()
    foe, less = enemy("a"), dict(player_max_hp=600)
    await run(bridge, 2, 4, foe, player_hp=1000, **REPAIR)
    await run(bridge, 4, 5, foe, mode="menu", player_hp=600, **less, **REPAIR)
    await run(bridge, 5, 6, foe, player_hp=390, **less, **REPAIR)
    assert bridge.forces() == []


async def test_a_hit_of_the_last_fight_does_not_bring_the_critical_moment():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"), **REPAIR)
    await run(bridge, 4, 5, enemy("a"), player_hp=510, **REPAIR)
    await run(bridge, 5, 20, player_hp=480, **REPAIR)
    await run(bridge, 20, 24, enemy("b"), player_hp=480, **REPAIR)
    assert bridge.forces() == []


async def test_after_a_self_destruct_the_critical_moment_waits_until_the_android_is_up():
    bridge = await playing()
    hurt = dict(player_hp=1, **REPAIR)
    await run(bridge, 2, 12, enemy("a"), player_action="self_destruct_final", **hurt)
    assert bridge.forces() == []
    await run(bridge, 12, 13, enemy("a"), **hurt)
    assert len(bridge.forces()) == 1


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
    assert force["action_names"] == [
        "pod_target", "pod_fire", "pod_program", "pod_taunt", "pod_stand_by"
    ]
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


async def test_a_critical_moment_does_not_wait_for_an_idle_check():
    for answered in (True, False):
        bridge = await playing()
        await idle_fight(bridge, 310, 12)
        assert [force["priority"] for force in bridge.forces()] == ["low"]
        if answered:
            await bridge.act("pod_stand_by")
        low = dict(player_hp=150, **REPAIR)
        await run(bridge, 322, 330, enemy("a"), **low)
        assert [force["priority"] for force in bridge.forces()] == ["low", "high"]
        # The answer counts for the critical moment, which then has its minute.
        assert (await bridge.act("pod_program"))["success"]
        await run(bridge, 330, 380, enemy("a"), **low)
        assert len(bridge.forces()) == 2


async def test_an_idle_check_and_the_critical_moment_in_its_place_both_take_one_answer():
    # Whatever she picks no longer works, and a failure would make the SDK ask again.
    for answers in (("pod_taunt", "pod_program"), ("pod_program", "pod_taunt"),
                    ("pod_stand_by", "pod_program")):
        bridge = await playing()
        await idle_fight(bridge, 310, 12)
        low = dict(player_hp=150, **REPAIR)
        await run(bridge, 322, 325, enemy("a"), **low)
        assert len(bridge.forces()) == 2
        await bridge.step(325, enemies=[enemy("a", distance=60)],
                          **{**low, "program_ready": False})
        for name in answers:
            assert (await bridge.act(name))["success"], (answers, name)
        assert not (await bridge.act("pod_program"))["success"]


async def test_the_critical_moment_names_the_programs_equipped_now():
    def pods(program):
        return dict(pod="A", pods=[
            PodState(pod="A", program="Laser", ready=True, cooldown_left=0.0),
            PodState(pod="B", program=program, ready=True, cooldown_left=0.0)])

    bridge = await playing(program_kit=False)
    for start, end, foes in ((1.5, 310, []), (310, 322, [enemy("a")])):
        await run(bridge, start, end, *foes, **pods("Bomb"))
    assert len(bridge.forces()) == 1
    await bridge.step(322, mode="menu")
    await run(bridge, 323, 326, enemy("a"), player_hp=150, **pods("Repair"))
    assert "Repair" in bridge.forces()[1]["query"]
    [action] = [a for a in bridge.session.registered if a["name"] == "pod_program"]
    assert action["schema"]["properties"]["program"]["enum"] == ["Laser", "Repair"]


async def test_a_request_that_the_closed_game_left_behind_holds_back_no_other():
    bridge = await playing()
    low = dict(player_hp=150, **REPAIR)
    await run(bridge, 2, 10, enemy("a"), **low)
    await bridge.step(80, gone=True)
    assert len(bridge.forces()) == 1
    await run(bridge, 90, 100, enemy("a"), **low)
    assert len(bridge.forces()) == 2


async def test_the_idle_check_can_be_switched_off():
    bridge = await playing(idle_check=False)
    await idle_fight(bridge, 310, 30)
    assert bridge.forces() == []


async def test_every_option_of_a_force_succeeds_even_when_the_moment_has_passed():
    data = {"pod_target": {"target": "locked"}, "pod_fire": {"on": True}}
    options = ("pod_target", "pod_fire", "pod_program", "pod_taunt", "pod_stand_by")
    for option in options:
        for later in (dict(enemies=[enemy("a")]), dict(program_ready=False), dict(mode="menu")):
            bridge = await playing()
            await idle_fight(bridge, 310, 12)
            [force] = bridge.forces()
            assert force["action_names"] == list(options)
            await bridge.step(322, **later)
            result = await bridge.act(option, data.get(option))
            assert result["success"], (option, later, result)
            if option == "pod_program" and "program_ready" in later:
                assert result["message"].startswith(
                    "The Laser is cooling down, so this request is dropped.")
                # Only the answer to the force is spared the failure.
                assert not (await bridge.act("pod_program"))["success"]


async def test_a_force_open_when_the_game_closes_still_takes_every_option():
    data = {"pod_target": {"target": "locked"}, "pod_fire": {"on": True}}
    for option in ("pod_target", "pod_fire", "pod_program", "pod_taunt", "pod_stand_by"):
        bridge = await playing()
        await idle_fight(bridge, 310, 12)
        assert len(bridge.forces()) == 1
        await bridge.step(340, gone=True)
        assert heard(bridge)[-1] == "The game has closed."
        assert (await bridge.act(option, data.get(option)))["success"], option


async def test_an_unanswered_force_holds_back_the_next_one_for_five_minutes():
    bridge = await playing()
    low = dict(player_hp=150, **REPAIR)
    await run(bridge, 2, 301, enemy("a"), **low)
    assert len(bridge.forces()) == 1
    await run(bridge, 301, 304, enemy("a"), **low)
    assert len(bridge.forces()) == 2
    # The answer counts for the new one.
    await bridge.step(305, enemies=[enemy("a")], **{**low, "program_ready": False})
    assert (await bridge.act("pod_program"))["success"]
    assert not (await bridge.act("pod_program"))["success"]


async def test_a_force_she_never_answered_covers_no_action_after_five_minutes():
    bridge = await playing()
    low = dict(player_hp=150, **REPAIR)
    await run(bridge, 2, 10, enemy("a"), **low)
    assert len(bridge.forces()) == 1
    await run(bridge, 10, 310, **low)  # no fight, so no new force
    await bridge.step(310, **{**low, "program_ready": False})
    assert not (await bridge.act("pod_program"))["success"]


async def test_a_reconnect_ends_an_open_force_and_keeps_the_minute_between_two():
    bridge = await playing()
    low = dict(player_hp=150, **REPAIR)
    await run(bridge, 2, 10, enemy("a"), **low)
    assert len(bridge.forces()) == 1
    await bridge.reconnect()
    await bridge.step(10, enemies=[enemy("a")], **{**low, "program_ready": False})
    # Nobody retries the old force, so the action has its real result.
    assert not (await bridge.act("pod_program"))["success"]
    await run(bridge, 10.5, 61, enemy("a"), **low)
    assert bridge.forces() == []
    await run(bridge, 61, 63, enemy("a"), **low)
    assert len(bridge.forces()) == 1


@pytest.mark.parametrize("flags, expected", [([], 1), (["--no-idle-check"], 0)])
def test_the_idle_check_flag_reaches_the_bridge(monkeypatch, flags, expected):
    asked = []

    class Session(cli.NeuroSession):
        async def run(self):
            bridge = Bridge(human="Vedal")
            self.gateway, self.clock = bridge.gateway, lambda: bridge.now
            self.connected, bridge.session = True, self
            await bridge.step(0)
            await idle_fight(bridge, 310, 12)
            asked.extend(bridge.forces())

    monkeypatch.setattr(cli, "NeuroSession", Session)
    monkeypatch.setattr("sys.argv", ["neur-automata", "bridge", "--port", "0", *flags])
    cli.main()
    assert len(asked) == expected


async def test_a_force_offers_only_what_works_at_that_moment():
    bridge = await playing()
    await run(bridge, 1.5, 310)
    await run(bridge, 310, 322, enemy("a"), program_ready=False)
    assert bridge.forces()[0]["action_names"] == [
        "pod_target", "pod_fire", "pod_taunt", "pod_stand_by"
    ]


async def test_only_9s_is_said_to_hack():
    for player, start, end in (
        ("9S", "9S started hacking. The Pod waits.", "9S finished hacking."),
        ("2B", "2B is in a hacking minigame. The Pod waits.", "2B's hacking minigame is over."),
    ):
        bridge = await playing()
        await run(bridge, 1.5, 3, player=player)
        await run(bridge, 3, 8, player=player, mode="hacking")
        await run(bridge, 8, 14, player=player)
        assert [line for line in heard(bridge) if "hacking" in line] == [start, end]


async def test_what_came_of_a_hack():
    # The rows can be from before the explosion, so the hack itself says what is left.
    target = enemy("a", distance=5, hp=9000, max_hp=9000)
    label = "Small Stubby [small-stubby-1]"
    for outcome, destroyed, said in (
        ("failed", False, f"9S's hack of {label} failed."),
        ("detonated", True, "9S hacked Small Stubby, and it blew up."),
        ("detonated", False, f"9S hacked {label} and set off an explosion in it. "
                             "It still stands, with 2000/9000 HP."),
        ("subjugated", False, "9S hacked Small Stubby. It fights on 9S's side now."),
        ("succeeded", False, f"9S hacked {label}."),
    ):
        bridge = await playing()
        await run(bridge, 1.5, 4, target, player="9S")
        await run(bridge, 4, 8, target, player="9S", mode="hacking")
        row = target.model_copy(update={"ally": outcome == "subjugated"})
        rows = [] if destroyed else [row]
        hack = Hack(id=1, machine="a", outcome=outcome, destroyed=destroyed,
                    hp=0 if destroyed else 2000)
        await run(bridge, 8, 11, *rows, player="9S", hack=hack)
        await run(bridge, 11, 13, *rows, player="9S")
        assert [text for text in heard(bridge) if "hack" in text and "started" not in text] == [
            said]


async def test_remote_control_says_who_takes_the_damage_and_not_that_a_minigame_runs():
    bridge = await playing()
    machine = HackedMachine(id="m", name="Small Biped", level=12, hp=3200, max_hp=3200)
    await run(bridge, 1.5, 4, player="9S")
    await run(bridge, 4, 8, player="9S", mode="controlling", controlled=machine)
    hit = machine.model_copy(update={"hp": 800})
    away = dict(player="9S", mode="controlling", controlled=hit, capabilities=Capabilities())
    await bridge.step(8, **away)
    status = (await bridge.act("pod_status", {}))["message"]
    assert "9S steers Small Biped by remote control. The machine: 800/3200 HP." in status
    assert "On hold: 9S is steering a machine by remote control." in status
    await bridge.step(8.5, **away)
    held = await bridge.act("pod_program", {"program": "Laser"})
    assert held["success"] and "9S is steering a machine by remote control" in held["message"]
    await run(bridge, 9, 12, player="9S")
    assert [text for text in heard(bridge) if "steers" in text] == [
        "9S now steers Small Biped (level 12) by remote control. The machine has 3200/3200 HP "
        "and takes the damage in 9S's place. The Pod waits.",
        "9S no longer steers Small Biped.",
    ]


async def test_hacking_in_a_fight_is_told_at_once_and_leaves_the_fight_its_update():
    bridge = await playing()
    near, far = enemy("near", distance=5), enemy("far", distance=9)
    await run(bridge, 1.5, 4, near)
    await run(bridge, 4, 9, near, mode="hacking")
    await run(bridge, 9, 20, near, far)
    assert heard(bridge) == [
        "Fight started, 1 hostile: Small Stubby.",
        "2B is in a hacking minigame. The Pod waits.",
        "2B's hacking minigame is over.",
        "More hostiles: Small Stubby.",
    ]


async def test_a_pod_switch_that_waited_is_told_only_while_it_holds():
    for pod, told in ("B", True), ("C", False):
        bridge = await playing()
        near = enemy("near", distance=5)
        await run(bridge, 1.5, 2.5, pod="A")
        await run(bridge, 2.5, 5, near, pod="B")
        await run(bridge, 5, 20, near, pod=pod)
        assert any("The selected Pod is now Pod B" in line for line in heard(bridge)) is told


# Enemy bullets ------------------------------------------------------------------

BULLETS = Capabilities(fire=True, independent_target=True, intercept=True)


async def test_an_update_ends_with_who_is_shooting_and_that_alone_is_no_update():
    bridge = await playing()
    foe, flyer = enemy("a"), enemy("b", name="Small Flyer")
    under_fire = dict(incoming=Incoming(interceptable=3, shooter="b"))
    await run(bridge, 2, 12, foe, flyer, **under_fire)
    assert len(heard(bridge)) == 1  # the start of the fight
    await run(bridge, 12, 13, foe, flyer, player_hp=400)
    assert heard(bridge)[1:] == [
        "2B is hurt: 400/1000 HP. Small Flyer [small-flyer-1] is shooting at 2B."]


@pytest.mark.parametrize("quiet, hit_by, target", [
    (6, None, None),  # the last bullet was longer ago
    (0, "b", None),  # the line names it already
    (0, None, "small-flyer-1"),  # her own target
])
async def test_an_update_leaves_the_shooter_out_when_it_says_nothing_new(quiet, hit_by, target):
    bridge = await playing()
    foes = [enemy("a"), enemy("b", name="Small Flyer")]
    await run(bridge, 2, 12, *foes, last_hit=LastHit(seq=1),
              incoming=Incoming(interceptable=3, shooter="b"))
    if target:
        assert (await bridge.act("pod_target", {"target": target}))["success"]
    await run(bridge, 12, 12 + quiet, *foes, last_hit=LastHit(seq=1))
    await run(bridge, 12 + quiet, 13 + quiet, *foes, player_hp=400,
              last_hit=LastHit(seq=2, by=hit_by))
    assert "is hurt" in heard(bridge)[-1]
    assert not any("is shooting at" in text for text in heard(bridge))


async def test_the_status_names_the_shooter_while_it_stands():
    bridge = await playing()
    foes = [enemy("a"), enemy("b", name="Small Flyer")]
    await run(bridge, 2, 4, *foes, incoming=Incoming(interceptable=3, shooter="b"))
    line = "Small Flyer [small-flyer-1] is shooting at 2B."
    assert line in (await bridge.act("pod_status"))["message"].splitlines()
    await run(bridge, 4, 5, foes[0])
    assert "is shooting at" not in (await bridge.act("pod_status"))["message"]


@pytest.mark.parametrize("shots, told", [
    (12, "The gun sent 12 shots at enemy bullets."),
    (1, "The gun sent 1 shot at enemy bullets."),
    (0, "The gun's target was bullets, and it fired no shot."),
])
@pytest.mark.parametrize("dies", [False, True])
async def test_the_end_of_a_fight_says_what_the_target_bullets_did(shots, told, dies):
    bridge = await playing()
    foe = enemy("a")
    # What an earlier fight added to the counter is not told again.
    before = dict(capabilities=BULLETS, pod_feedback=PodFeedback(intercept_shots=40))
    after = dict(capabilities=BULLETS, pod_feedback=PodFeedback(intercept_shots=40 + shots))
    await run(bridge, 1, 6, foe, **before)
    assert (await bridge.act("pod_target", {"target": "bullets"}))["success"]
    await run(bridge, 6, 14, foe, **after)
    if dies:
        await run(bridge, 14, 15, foe, **after, mode="dead", player_hp=0)
        assert heard(bridge)[-1] == "2B has fallen!"  # the death is the news
    else:
        await run(bridge, 14, 29, **after)
        assert heard(bridge)[-1] == f"Fight over. Destroyed: Small Stubby. {told}"


async def test_a_fight_without_the_target_bullets_says_nothing_about_it():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.act("pod_fire", {"on": False})
    await run(bridge, 2, 10, enemy("a"), capabilities=BULLETS)
    await run(bridge, 10, 25, capabilities=BULLETS)
    assert heard(bridge)[-1].startswith("Fight over") and "bullets" not in heard(bridge)[-1]


# Fights that follow each other ------------------------------------------------


async def test_small_fights_that_follow_each_other_are_one_fight():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b", name="Small Biped"), enemy("c", name="Flyer")
    dead = [Kill(id="a", by="neuro"), Kill(id="b", by="human"), Kill(id="c", by="neuro")]
    await run(bridge, 2, 6, a, player_hp=900)
    await run(bridge, 6, 18, player_hp=900, kills=dead[:1])
    status = (await bridge.act("pod_status"))["message"]
    assert "No hostiles nearby." in status and "Your Pod destroyed Small Stubby." in status
    await run(bridge, 18, 22, b, player_hp=800, kills=dead[:1])
    await run(bridge, 22, 29, player_hp=800, kills=dead[:2])
    # Also told soon, in the first 30 seconds and after another update.
    await run(bridge, 29, 31, c, player_hp=800, kills=dead[:2])
    assert heard(bridge) == [
        "Fight started, 1 hostile: Small Stubby.",
        "More hostiles: Small Biped.",
        "More hostiles: Flyer.",
    ]
    await run(bridge, 31, 43.5, player_hp=800, kills=dead)
    assert len(heard(bridge)) == 3
    await run(bridge, 43.5, 45, player_hp=800, kills=dead)
    # The length is that from the first hostile to the last one.
    assert bridge.sent()[3:] == [(
        "Fight over. Your Pod destroyed Small Stubby, Flyer. Vedal destroyed Small Biped. "
        "2B took 200 damage and has 800/1000 HP.", True)]
    # Another one after that is a new fight.
    await run(bridge, 45, 47, enemy("d"), player_hp=800)
    assert heard(bridge)[-1] == "Fight started, 1 hostile: Small Stubby."


async def test_the_end_of_small_fights_that_took_long_together_is_loud():
    bridge = await playing()
    await run(bridge, 2, 14, enemy("a"))
    await run(bridge, 14, 22)
    await run(bridge, 22, 36, enemy("b"))
    await run(bridge, 36, 51)
    [(end, silent)] = [m for m in bridge.sent() if "Fight over" in m[0]]
    assert end.startswith("Fight over after 34 s.") and not silent


async def test_a_boss_that_comes_after_a_lull_is_loud_and_in_the_same_fight():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 12)
    await run(bridge, 12, 14, BOSS)
    assert bridge.sent()[1:] == [
        ("A boss appeared: Goliath Biped [goliath-biped-1], level 30, 20000/20000 HP.", False)]


LOADING = dict(mode="loading", player_hp=None, player_max_hp=None, player="")


@pytest.mark.parametrize("later", [
    dict(mode="menu"),  # a conversation
    dict(mode="cutscene"),
    LOADING,
    LOADING | dict(scene="player-2"),
    dict(scene="player-2"),
    dict(mode="hacking"),
    dict(mode="flight"),
])
async def test_the_end_of_a_fight_is_not_held_back_when_something_else_begins(later):
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"), player_hp=900)
    await run(bridge, 6, 10, player_hp=900, kills=[Kill(id="a", by="neuro")])
    assert len(heard(bridge)) == 1
    await run(bridge, 10, 11, **{"player_hp": 900, **later})
    assert heard(bridge)[1] == ("Fight over. Your Pod destroyed Small Stubby. "
                                "2B took 100 damage and has 900/1000 HP.")
    await run(bridge, 11, 40)
    assert sum("Fight over" in text for text in heard(bridge)) == 1


async def test_the_end_of_a_fight_comes_before_the_area_that_the_human_went_to():
    bridge = await playing()
    await run(bridge, 1, 6, location="City Ruins")
    await run(bridge, 6, 10, enemy("a"), location="City Ruins")
    await run(bridge, 10, 14, location="City Ruins")
    await run(bridge, 14, 19, location="Forest Zone")
    assert heard(bridge)[-1] == "Fight over. Destroyed: Small Stubby.\n2B entered Forest Zone."


async def test_a_pause_holds_the_end_of_a_fight_back_no_longer():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 10)
    await run(bridge, 10, 18, mode="paused")
    assert len(heard(bridge)) == 1
    await run(bridge, 18, 21, mode="paused")
    assert heard(bridge)[1:] == ["Fight over. Destroyed: Small Stubby."]


@pytest.mark.parametrize("away, danger", [(1, True), (60, False)])
async def test_a_reconnect_while_the_end_is_held_back(away, danger):
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 14)
    await bridge.reconnect()
    back = 14 + away
    if danger:
        await run(bridge, back, back + 1)
        await run(bridge, back + 1, back + 3, player_hp=100)
        assert any("2B is in danger: 100/1000 HP" in text for text in heard(bridge))
    else:  # she comes back long after it
        await run(bridge, back, back + 20)
        assert not any("Fight" in text for text in heard(bridge))


async def test_a_death_while_the_end_is_held_back_is_told_at_once_with_the_kills():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 11, kills=[Kill(id="a", by="neuro")])
    await bridge.step(11, player_hp=0, mode="dead")
    assert bridge.sent()[1:] == [("2B has fallen! Your Pod destroyed Small Stubby.", False)]
    await run(bridge, 11.5, 30, player_hp=0, mode="dead")
    assert len(heard(bridge)) == 2


async def test_a_death_in_a_hack_while_the_end_is_held_back_is_told_once():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 11, kills=[Kill(id="a", by="neuro")])
    await bridge.step(11, player_hp=0, mode="hacking")
    await run(bridge, 11.1, 30, player_hp=None, player_max_hp=None, mode="loading")
    assert sum("destroyed Small Stubby" in text for text in heard(bridge)) == 1


async def test_what_the_android_loses_after_the_last_hostile_is_no_damage_of_the_fight():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"), player_hp=900)
    await run(bridge, 6, 11, player_hp=900)
    await run(bridge, 11, 21, player_hp=700)  # a fall
    assert heard(bridge)[-1].endswith("2B took 100 damage and has 700/1000 HP.")
