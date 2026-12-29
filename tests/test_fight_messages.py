"""What Neuro hears around a fight, the capability card, and the two forces."""


import pytest
from helpers import FULL, Bridge, enemy

from neur_automata import cli
from neur_automata.models import (
    Capabilities,
    Dialogue,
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


async def playing(*, gun_used: bool = True, **options) -> Bridge:
    """A bridge that has said its first lines, one second in."""
    bridge = Bridge(human="Vedal", **options)
    bridge.session.controller.gun_used = gun_used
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
        ("Fight started: 2 Small Stubby (levels 12 to 13).", True),
        ("More hostiles: Small Biped.", True),
        ("Fight over. Your Pod destroyed Small Stubby. Vedal destroyed Small Stubby. "
         "Also destroyed: Small Biped. 2B took 360 damage and has 640/1000 HP.", True),
    ]


async def test_a_fight_that_ends_in_a_cutscene_is_told_in_silence():
    for mode, silent in (("world", False), ("cutscene", True)):
        bridge = await playing()
        await run(bridge, 2, 40, BOSS)
        gone = dict(kills=[Kill(id="boss", by="human")], mode=mode)
        await run(bridge, 40, 60, **gone)
        text, quiet = bridge.sent()[-1]
        assert text.startswith("Fight over after") and quiet is silent


async def test_the_end_of_her_target_is_told_once():
    bridge = await playing()
    a = enemy("a", name="Moose")
    await run(bridge, 2, 6, a)
    await bridge.act("pod_target", {"target": "moose-1"})
    await run(bridge, 6, 8, a)
    await run(bridge, 8, 25, kills=[Kill(id="a", by="neuro")])
    assert "\n".join(heard(bridge)).count("destroyed") == 1
    assert "Your target is now what Vedal is locked onto" in heard(bridge)[-1]


async def test_the_partners_kills_carry_the_partners_name():
    partner = Partner(name="9S", hp=820, max_hp=1100)
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Small Biped")
    await run(bridge, 2, 18, a, b, partner=partner)
    await run(bridge, 18, 33, partner=partner,
              kills=[Kill(id="a", by="partner"), Kill(id="b", by="other")])
    assert heard(bridge)[-1] == (
        "Fight over. 9S destroyed Small Stubby. Also destroyed: Small Biped."
    )


async def test_an_update_ends_with_the_hostiles_left_once_some_have_fallen():
    bridge = await playing()
    foes = [enemy("a", name="Small Biped"), *(enemy(name) for name in "bcd")]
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
        "2B is hurt: 440/1000 HP. 1 hostile left: Small Stubby [small-stubby-3].",
    ]
    # Another one comes and falls. The one that is left is the same as before.
    flyer = enemy("f", name="Flyer")
    await run(bridge, 60, 66, *foes[3:], flyer, kills=dead, player_hp=800)
    await run(bridge, 66, 72, *foes[3:], kills=[*dead, Kill(id="f", by="human")], player_hp=430)
    assert heard(bridge)[-1] == "2B is hurt: 430/1000 HP."


async def test_a_hurt_line_that_waited_gives_the_maximum_of_now():
    bridge = await playing()
    # The line goes out together with the start of the fight, a moment later.
    await bridge.step(2, enemies=[enemy("a")], player_hp=450)
    await run(bridge, 2.5, 6, enemy("a"), player_hp=450, player_max_hp=900)
    assert "2B is hurt: 450/900 HP." in heard(bridge)[0]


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


async def test_a_fight_of_seconds_in_which_she_did_nothing_ends_with_no_tally():
    bridge = await playing()
    await run(bridge, 2, 10, enemy("a"))
    await run(bridge, 10, 25, kills=[Kill(id="a", by="human")], player_hp=950)
    assert bridge.sent()[-1] == ("Fight over.", True)
    # An order of hers, or HP that count, are worth the whole line.
    await run(bridge, 25, 28, enemy("b"), player_hp=950)
    await bridge.act("pod_fire", {"on": True})
    await run(bridge, 28, 43, kills=[Kill(id="b", by="human")], player_hp=950)
    assert heard(bridge)[-1] == "Fight over. Vedal destroyed Small Stubby."
    await run(bridge, 43, 46, enemy("c"), player_hp=950)
    await run(bridge, 46, 61, kills=[Kill(id="c", by="human")], player_hp=700)
    assert heard(bridge)[-1] == (
        "Fight over. Vedal destroyed Small Stubby. 2B took 250 damage and has 700/1000 HP.")


async def test_more_hostiles_of_the_same_kind_are_told_once_they_are_a_wave():
    bridge = await playing()
    crowd = [enemy(name, name="Small Biped") for name in "abcdefg"]
    await run(bridge, 2, 36, crowd[0])
    # One more comes every five seconds, from the 36th second on.
    for index in range(1, 7):
        start = 31 + index * 5
        await run(bridge, start, start + 5, *crowd[:index + 1])
    assert heard(bridge)[1:] == [
        "More hostiles: 2 Small Biped.", "More hostiles: 3 Small Biped."]
    # The last two are few among the five that she knows.
    await run(bridge, 66, 68, *crowd, player_hp=450)
    assert heard(bridge)[-1] == "2B is hurt: 450/1000 HP."


async def test_a_wave_that_comes_in_two_halves_is_one_line():
    # From a recording: the line was due for the 30 s of silence, between the two halves.
    bridge = await playing()
    a, b = enemy("a"), enemy("b", name="Medium Biped")
    spheres = [enemy(f"s{n}", name="Small Sphere") for n in range(5)]
    walkers = [enemy(f"w{n}", name="Medium Quadruped") for n in range(2)]
    fallen = [Kill(id="a", by="neuro"), Kill(id="b", by="human")]
    await run(bridge, 2, 12, a, b)
    await run(bridge, 12, 32, b, kills=fallen[:1])
    for tick in range(320, 355):
        await bridge.step(tick / 10, kills=fallen, enemies=[
            *spheres[:3 if tick < 324 else 5], *walkers[:0 if tick < 332 else 2]])
    assert heard(bridge)[1:] == ["More hostiles: 5 Small Sphere, 2 Medium Quadruped."]


async def test_an_update_leaves_out_what_the_status_has_just_told():
    bridge = await playing()
    a, b, c = (enemy(name, name="Small Biped") for name in "abc")
    await run(bridge, 2, 32, a, program_ready=False)
    await run(bridge, 32, 34, a, b, program_ready=False)  # an update, so the next one waits
    await run(bridge, 34, 36, a, b, c, BOSS)
    status = (await bridge.act("pod_status"))["message"]
    assert "[small-biped-3]" in status and "Laser, ready" in status
    bridge.socket.messages.clear()
    await run(bridge, 36, 38, a, b, c, BOSS, enemy("d", name="Flyer"))
    await run(bridge, 38, 40, a, b, c, BOSS, enemy("d", name="Flyer"), player_hp=450)
    assert heard(bridge) == ["2B is hurt: 450/1000 HP. More hostiles: Flyer."]


async def test_the_state_of_a_boss_waits_while_the_boss_has_healed_above_it():
    bridge = await playing()
    await run(bridge, 2, 4, BOSS)
    low, healed = (BOSS.model_copy(update={"hp": hp}) for hp in (4900, 6400))
    await run(bridge, 4, 5, low)
    await run(bridge, 5, 12, healed)
    assert len(heard(bridge)) == 1
    await run(bridge, 12, 14, low)
    assert heard(bridge)[1:] == [
        "Goliath Biped [goliath-biped-1] is down to a quarter: 4900/20000 HP."]


async def test_the_state_of_a_boss_has_the_maximum_hp_of_its_new_level():
    bridge = await playing()
    await run(bridge, 2, 4, BOSS)
    await run(bridge, 4, 5, BOSS.model_copy(update={"hp": 14000}))
    await run(bridge, 5, 12, BOSS.model_copy(update={"hp": 13000, "max_hp": 24000, "level": 9}))
    assert heard(bridge)[1:] == [
        "Goliath Biped [goliath-biped-1] is down to three quarters: 13000/24000 HP."]


async def test_a_boss_that_gets_its_hp_back_is_told():
    bridge = await playing()
    low, hit = (BOSS.model_copy(update={"hp": hp}) for hp in (4900, 19000))
    await run(bridge, 2, 30, BOSS)
    await run(bridge, 30, 38, low)
    await run(bridge, 38, 39, BOSS)
    await run(bridge, 39, 46, hit)
    # Not when it has lost them again by then.
    await run(bridge, 46, 47, low)
    await run(bridge, 47, 48, BOSS)
    await run(bridge, 48, 56, low)
    assert heard(bridge)[2:] == [
        "Goliath Biped [goliath-biped-1] is back at 19000/20000 HP.",
        "Goliath Biped [goliath-biped-1] is down to a quarter: 4900/20000 HP."]


async def test_a_boss_that_comes_back_does_not_wait_for_the_next_update():
    bridge = await playing()
    a, b = enemy("a", name="Small Biped"), enemy("b", name="Flyer")
    await run(bridge, 2, 6, BOSS)
    await run(bridge, 6, 30)
    await run(bridge, 30, 34, a)
    await run(bridge, 34, 38, a, b)
    await run(bridge, 38, 41, a, b, BOSS)
    assert heard(bridge)[-2:] == [
        "More hostiles: Flyer.", "More hostiles: Goliath Biped (boss).",
    ]


async def test_a_boss_that_changes_its_body_stays_the_target_and_out_of_reach_of_her_shots():
    bridge = await playing()
    other = enemy("other", distance=2)

    async def fight(start, end, body, hp):
        await run(bridge, start, end, BOSS.model_copy(update={"id": body, "hp": hp}), other,
                  pod_feedback=PodFeedback(firing=True))

    await fight(2, 4, "one", 20000)
    await bridge.act("pod_target", {"target": "goliath-biped-1"})
    await fight(4, 24, "one", 20000)
    # The scene can also go back to the body of before.
    for start, body in ((24, "two"), (44, "one")):
        bridge.gateway.controls.clear()
        await fight(start, start + 20, body, 15000)
        assert {control.target for control in bridge.gateway.controls} == {body}
    assert sum("shots don't hurt" in text for text in heard(bridge)) == 1
    assert not any("can be hurt now" in text for text in heard(bridge))
    await fight(64, 66, "one", 14000)
    assert any("can be hurt now: 14000/20000 HP" in text for text in heard(bridge))


async def test_a_flight_fight_is_told_like_one_on_foot():
    bridge = await playing()
    flight = dict(mode="flight", program_name="Missile burst", program_aimed=False,
                  capabilities=FULL.model_copy(update={"independent_target": False}))
    engels = BOSS.model_copy(update={"name": "Engels", "distance": 150.0})
    await run(bridge, 2, 5, **flight)
    await run(bridge, 5, 7, engels, **flight)
    assert heard(bridge)[-1] == "Fight started: Engels (boss, level 30)."
    await bridge.act("pod_fire", {"on": True})
    result = await bridge.act("pod_status")
    assert "The flight unit fires where Vedal steers it." in result["message"]
    result = await bridge.act("pod_fire", {"on": False})
    assert result["message"] == "The gun is off now."


async def test_shots_without_effect_do_not_wait_for_the_next_update():
    bridge = await playing()
    await bridge.act("pod_fire", {"on": True})
    fighting = dict(pod_feedback=PodFeedback(firing=True))
    await run(bridge, 2, 8, BOSS, **fighting)
    await run(bridge, 8, 14, BOSS, **fighting)
    await run(bridge, 14, 16, BOSS, enemy("a"), **fighting)
    assert heard(bridge)[-1] == "More hostiles: Small Stubby."
    await run(bridge, 16, 18, BOSS, enemy("a"), **fighting)
    assert "shots don't hurt Goliath Biped [goliath-biped-1] right now" in heard(bridge)[-1]


@pytest.mark.parametrize("order", [
    ("pod_fire", {"on": False}), ("pod_target", {"target": "bullets"}), None])
async def test_shots_without_effect_are_told_only_while_the_gun_is_to_hurt_someone(order):
    bridge = await playing()
    await bridge.act("pod_fire", {"on": True})
    hidden = enemy("a", visible=False)
    fighting = dict(pod_feedback=PodFeedback(firing=True))
    await run(bridge, 2, 12, BOSS, hidden, **fighting)
    if order:
        await bridge.act(*order)
    await run(bridge, 12, 30, BOSS, hidden, **fighting)
    told = [text for text in heard(bridge) if "shots don't hurt" in text]
    # The gun has no other hostile in sight to go for.
    assert told == ([] if order else [
        "Your Pod's shots don't hurt Goliath Biped [goliath-biped-1] right now."])


async def test_the_loser_of_a_training_fight_is_defeated_and_not_destroyed():
    bridge = await playing()
    master = enemy("s", name="Father Servo", hp=9000, max_hp=9000, training=True)
    await run(bridge, 2, 20, master)
    await run(bridge, 20, 22, master.model_copy(update={"hp": 0}),
              kills=[Kill(id="s", by="neuro")])
    await run(bridge, 22, 40, enemy("s", name="Father Servo", hp=9000, max_hp=9000, hostile=False))
    assert "Fight over. Your Pod defeated Father Servo." in heard(bridge)


async def test_a_death_is_loud_even_when_the_budget_is_spent():
    bridge = await playing()
    for index in (1, 2, 3):
        done = [Notice(id=f"q{index}", text=f'"Quest {index}" complete.')]
        await bridge.step(index * 5, quests=done)
    await bridge.step(20, player_hp=0)
    assert [silent for _, silent in bridge.sent()] == [False, False, True, False]
    assert heard(bridge)[-1] == "2B has fallen!"


# Loud messages ----------------------------------------------------------------


async def test_a_death_drops_the_updates_that_were_waiting_and_ends_the_fight():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b"), enemy("c", name="Moose")
    await run(bridge, 2, 5, a, b)
    await run(bridge, 5, 6, b, c, kills=[Kill(id="a", by="neuro")])
    await run(bridge, 6, 7, b, c, player_hp=0, mode="dead")
    await run(bridge, 7, 20, player_hp=0, mode="dead")
    assert heard(bridge) == [
        "Fight started: 2 Small Stubby.",
        "2B has fallen! Your Pod destroyed Small Stubby.",
    ]


async def test_the_start_of_a_fight_names_all_that_stand_after_a_second():
    bridge = await playing()
    a, b = enemy("a", level=12), enemy("b", level=14)
    await bridge.step(2, enemies=[a])
    await bridge.step(2.4, enemies=[a, b, BOSS])
    await bridge.step(2.8, enemies=[b, BOSS], kills=[Kill(id="a", by="human")])
    assert heard(bridge) == []
    await run(bridge, 3, 10, b, BOSS)
    assert bridge.sent() == [(
        "Fight started, 2 hostiles: Goliath Biped (boss, level 30), Small Stubby (level 14).",
        False,
    )]


async def test_a_fight_whose_first_hostile_falls_at_once_is_told_when_the_next_one_comes():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 40, kills=[Kill(id="a", by="human")])
    bridge.socket.messages.clear()
    await run(bridge, 40, 40.5, enemy("b"))
    await run(bridge, 40.5, 41.5, kills=[Kill(id="b", by="human")])
    await run(bridge, 41.5, 50, BOSS.model_copy(update={"boss": False}))
    assert heard(bridge) == ["A fight is running. Hostiles: Goliath Biped (level 30)."]


async def test_machines_that_come_with_the_ids_of_destroyed_ones_are_more_hostiles():
    bridge = await playing()
    wave = [enemy(name) for name in "abcd"]
    await run(bridge, 2, 10, BOSS, *wave)
    await run(bridge, 10, 40, BOSS, kills=[Kill(id=name, by="neuro") for name in "abcd"])
    bridge.socket.messages.clear()
    await run(bridge, 40, 50, BOSS, *wave)
    assert any("More hostiles: 4 Small Stubby" in text for text in heard(bridge))


async def test_a_machine_that_9s_turned_is_no_kill_of_the_fight():
    bridge = await playing()
    foe = enemy("b", name="Small Biped")
    await run(bridge, 2, 6, enemy("a"), foe)
    await run(bridge, 6, 10, enemy("a", ally=True, hostile=None), foe)
    await run(bridge, 10, 18, foe, kills=[Kill(id="a", by="other")])
    await run(bridge, 18, 33, kills=[Kill(id="b", by="human")])
    assert heard(bridge)[-1] == "Fight over. Vedal destroyed Small Biped."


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


async def test_a_strong_one_left_is_not_taken_for_one_of_its_name_that_was_destroyed():
    bridge = await playing()
    a, b = (enemy(id, name="Medium Biped", hp=9000, max_hp=9000) for id in "ab")
    await run(bridge, 2, 4, a, b)
    await run(bridge, 4, 5, b, kills=[Kill(id="a", by="neuro")])
    await run(bridge, 5, 20, b.model_copy(update={"hostile": False}))
    assert heard(bridge)[1] == (
        "Fight over. Your Pod destroyed Medium Biped. Still alive: Medium Biped.")


async def test_a_pause_does_not_make_a_short_fight_long():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b", name="Small Biped"), enemy("c", name="Flyer")
    await run(bridge, 2, 4, a)
    await run(bridge, 4, 10, a, b)
    await run(bridge, 10, 80, a, b, mode="paused")
    await run(bridge, 80, 90, a, b, c)
    assert heard(bridge)[1:] == [
        "More hostiles: Small Biped.", "The game is paused.", "The game is no longer paused."
    ]


async def test_a_pause_in_which_the_story_talks_is_not_told():
    bridge = await playing()
    old, new = (Dialogue(id=id, speaker="9S", text="Can you hear me?") for id in "ab")
    for second in range(2, 100):
        await bridge.step(second, *[old, new][:1 if second < 18 else 2], mode="paused")
    assert "The game is paused." not in heard(bridge)
    await bridge.step(100, old, new)
    for second in range(101, 162):
        await bridge.step(second, old, new, mode="paused")
    assert heard(bridge)[-1] == "The game is paused."


async def test_an_update_that_did_not_reach_her_does_not_use_up_the_one_of_a_short_fight():
    bridge = await playing()
    a, b, c = enemy("a"), enemy("b", name="Flyer"), enemy("c", name="Small Biped")
    await run(bridge, 2, 4, a)
    bridge.socket.fail_when = lambda text: text.startswith("More hostiles")
    with pytest.raises(ConnectionError):
        await run(bridge, 4, 12, a, b)
    await bridge.reconnect()
    await run(bridge, 12, 13, a, b)
    # The line that names every hostile stands in for the one that was lost.
    assert heard(bridge)[-1] == "A fight is running. Hostiles: Small Stubby, Flyer."
    assert not any("More hostiles" in text for text in heard(bridge))
    await run(bridge, 13, 25, a, b, c)
    assert heard(bridge)[-1] == "More hostiles: Small Biped."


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


async def test_a_program_dropped_before_the_adapter_saw_it_is_reported():
    fields = dict(capabilities=Capabilities())
    reason = "the game paused or the Pod was unavailable"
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


async def test_a_result_says_what_the_action_changed_and_nothing_else():
    bridge = await playing()
    near, far = enemy("near", distance=5), enemy("far", distance=30, hp=90)
    await run(bridge, 2, 4, near, far)

    async def says(name, data=None):
        return (await bridge.act(name, data))["message"]

    assert await says("pod_fire", {"on": True}) == "The gun is on now."
    assert await says("pod_fire", {"on": True}) == "The gun already was on."
    assert await says("pod_target", {"target": "locked"}) == "That is already your target."
    pick = {"target": "small-stubby-1"}
    assert await says("pod_target", pick) == "Small Stubby [small-stubby-1] is the target now."
    assert await says("pod_target", pick) == "Small Stubby [small-stubby-1] already was the target."
    assert (await says("pod_target", {"target": "ghost"})).endswith("[small-stubby-2].")
    assert await says("pod_light", {"on": True}) == "Pod light on."
    await bridge.step(3, enemies=[near, far], light_on=True)
    assert await says("pod_light", {"on": True}) == "The Pod light already was on."
    # The adapter reports no light in a pause; the Pod still has one.
    await bridge.step(4, mode="paused", capabilities=Capabilities(light=False))
    assert (await says("pod_light", {"on": False})) == (
        "Can't use this now: the game is paused.")
    await bridge.step(5, enemies=[near, far], light_on=True)
    assert await says("pod_stand_by") == "Standing by."
    assert await says("pod_fire", {"on": False}) == "The gun is off now."
    # The rule is the same as before she picked one, and the gun was off.
    assert await says("pod_target", {"target": "locked"}) == (
        "Your target is now what Vedal is locked onto, otherwise the nearest hostile. "
        "The gun is on now."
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


async def test_a_flight_that_she_connects_in_tells_the_gun_once():
    bridge = Bridge(human="Vedal")
    await bridge.reconnect()
    await run(bridge, 0, 3, mode="flight", program_name="Missile burst", program_aimed=False)
    assert sum("gun is off" in text for text in heard(bridge)[1:]) == 1
    assert cards(bridge) == []
    await run(bridge, 3, 6, pod="A")
    assert len(cards(bridge)) == 1
    # When the flight had begun before she connected, she gets one for each.
    flight = dict(mode="flight", program_name="Missile burst", program_aimed=False)
    await run(bridge, 6, 9, **flight)
    await bridge.reconnect()
    await run(bridge, 9, 12, **flight)
    assert len(cards(bridge)) == 1
    await run(bridge, 12, 15, pod="A")
    assert ["Selected Pod" in text for text, _ in cards(bridge)] == [False, True]


async def test_a_fight_that_ended_while_she_was_away_is_not_told():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"), player_hp=900)
    await bridge.reconnect()
    await run(bridge, 606, 620, player_hp=400)
    assert not any("Fight" in text for text in heard(bridge))
    # The next one has its own length and damage.
    await run(bridge, 620, 630, enemy("b"), player_hp=400)
    await run(bridge, 630, 645, player_hp=400)
    assert heard(bridge)[-1] == "Fight over."


async def test_a_fight_that_runs_when_she_comes_back_is_told_as_running():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a", boss=True))
    await bridge.reconnect()
    await run(bridge, 66, 70, enemy("b", hp=200, boss=True), player_hp=600)
    await run(bridge, 70, 76, enemy("b", hp=30, boss=True), player_hp=600)
    assert not any("Fight started" in text for text in heard(bridge))
    [(text, silent)] = [m for m in bridge.sent() if "A fight is running" in m[0]]
    assert "Small Stubby" in text and silent
    await run(bridge, 76, 91, player_hp=600)
    # It is not the fight she knew, so it counts from when she was back.
    assert heard(bridge)[-1].startswith("Fight over. Destroyed: Small Stubby.")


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
    # Two are a few seconds apart, however fast the HP goes up and down.
    await bridge.act("pod_stand_by")
    await run(bridge, 302, 303, foe, player_hp=1000, **REPAIR)
    await run(bridge, 303, 305, foe, player_hp=240, **REPAIR)
    assert len(bridge.forces()) == 2
    await run(bridge, 305, 310, foe, player_hp=240, **REPAIR)
    assert len(bridge.forces()) == 3


async def test_the_news_that_the_android_is_hurt_opens_the_critical_moment():
    bridge = await playing()
    foe = enemy("a", attacking_player=True)
    await run(bridge, 2, 10, foe, **REPAIR)
    before = heard(bridge)
    await run(bridge, 10, 14, foe, player_hp=150, **REPAIR)
    [force] = bridge.forces()
    assert force["query"] == ("2B is in danger: 150/1000 HP! The hardest hit so far took 850 HP. "
                              "Ready to use: Repair.")
    assert "150/1000" not in force["state"] and not force["ephemeral_context"]
    assert heard(bridge) == before
    await bridge.act("pod_stand_by")
    # Without anything to use the news comes alone.
    await run(bridge, 14, 30, foe, player_hp=1000, **REPAIR)
    await run(bridge, 30, 34, foe, player_hp=150, program_ready=False)
    assert heard(bridge)[-1].startswith("2B is in danger: 150/1000 HP!")
    assert len(bridge.forces()) == 1


@pytest.mark.parametrize("speaking", [False, True])
async def test_a_hit_right_after_the_start_of_a_fight_tells_the_low_hp_once(speaking):
    bridge = await playing()
    foe = enemy("a", attacking_player=True)
    if speaking:
        bridge.session.speaking_until = 20
        bridge.session.controller.gun_used = False
    await bridge.step(2, enemies=[foe], **REPAIR)
    await run(bridge, 2.5, 10, foe, player_hp=150, **REPAIR)
    [force] = bridge.forces()
    assert force["query"] == ("Fight started: Small Stubby.\n"
                              "2B is in danger: 150/1000 HP! The hardest hit so far took 850 HP. "
                              "Ready to use: Repair.")
    assert "150/1000" not in force["state"] and heard(bridge) == []


async def test_an_answer_that_did_nothing_brings_the_next_critical_moment_after_a_minute():
    bridge = await playing()
    foe = enemy("a")
    await run(bridge, 2, 4, foe, player_hp=150, **REPAIR)
    await bridge.act("pod_stand_by")
    bridge.session.force_scheduler.failed("pod_stand_by")
    await run(bridge, 4, 60, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    await run(bridge, 60, 64, foe, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 2


async def test_the_critical_moment_comes_again_in_the_next_fight():
    bridge = await playing()
    await run(bridge, 2, 4, enemy("a"), player_hp=150, **REPAIR)
    await bridge.act("pod_stand_by")
    await run(bridge, 4, 70, player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 1
    await run(bridge, 70, 72, enemy("b"), player_hp=150, **REPAIR)
    assert len(bridge.forces()) == 2


async def idle_fight(bridge: Bridge, quiet: float, fight: float) -> None:
    """Play without an action for `quiet` seconds, then fight for `fight` seconds."""
    await run(bridge, 1.5, quiet)
    await run(bridge, quiet, quiet + fight, enemy("a"))


@pytest.mark.parametrize("answer, asked", [
    (("pod_fire", {"on": False}), 1),
    (("pod_stand_by", None), 2),  # holds for that fight only
])
async def test_the_start_of_a_fight_is_a_request_while_the_gun_has_never_been_hers(answer, asked):
    bridge = await playing(gun_used=False)
    await run(bridge, 2, 5, enemy("a"))
    [force] = bridge.forces()
    assert force["query"] == "Fight started: Small Stubby. Your order?"
    assert force["action_names"] == [
        "pod_target", "pod_fire", "pod_program", "pod_taunt", "pod_stand_by"]
    assert not force["ephemeral_context"]
    await bridge.act(*answer)
    await run(bridge, 5, 200, enemy("a"))
    assert len(bridge.forces()) == 1 and heard(bridge) == []
    await run(bridge, 200, 220)
    # Less than five minutes after the request.
    await run(bridge, 220, 240, enemy("b"))
    assert len(bridge.forces()) == 1
    assert heard(bridge)[-1] == "Fight started: Small Stubby."
    await run(bridge, 240, 320)
    await run(bridge, 320, 340, enemy("c"))
    # The other request is the one after five minutes without an action.
    assert [force["query"] for force in bridge.forces()].count(force["query"]) == asked


async def test_the_first_fight_after_a_restart_of_the_game_asks_again():
    bridge = await playing(gun_used=False)
    await run(bridge, 2, 5, enemy("a"))
    await bridge.act("pod_stand_by")
    await bridge.step(30, gone=True)
    await run(bridge, 60, 62, session="next")
    await run(bridge, 62, 65, enemy("a"), session="next")
    assert len(bridge.forces()) == 2


async def test_the_request_at_the_start_leaves_out_what_the_status_card_has_just_said():
    def pods(left):
        return [PodState(pod="A", program="Laser", ready=True, cooldown_left=0.0),
                PodState(pod="B", program="Bomb", ready=not left, cooldown_left=left)]

    for start, repeated in ((3, False), (30, True)):
        bridge = Bridge(human="Vedal")
        await run(bridge, 0, start, pods=pods(0.0))
        assert any(text.startswith("Pod status. Gun off.") for text in heard(bridge))
        await run(bridge, start, start + 3, enemy("a"), pods=pods(9.0))
        [force] = bridge.forces()
        lines = force["state"].splitlines()
        assert lines[0] == "2B: 1000/1000 HP." and "Hostiles:" in lines
        assert any(line.startswith("Pod B") and "9 s" in line for line in lines)  # is new
        assert ("Gun off." in force["state"]) is repeated
        assert ("Pod A (" in force["state"]) is repeated


async def test_a_fight_that_starts_at_low_hp_asks_about_the_hp_before_the_gun():
    bridge = await playing(gun_used=False)
    # The HP was low before, so the critical moment comes with the first snapshot of the fight.
    await run(bridge, 2, 4, player_hp=200, **REPAIR)
    await run(bridge, 4, 5, enemy("a"), player_hp=200, **REPAIR)
    assert heard(bridge)[-1] == "Fight started: Small Stubby."
    [force] = bridge.forces()
    assert force["query"] == "2B is at 200/1000 HP in a fight. Ready to use: Repair."
    assert force["action_names"] == ["pod_program", "pod_stand_by"]
    # An order to shoot does not answer it.
    await bridge.act("pod_taunt")
    assert bridge.session.force_scheduler.open(5)
    await bridge.act("pod_program")
    await run(bridge, 5, 20, enemy("a"), player_hp=200, **REPAIR)
    assert [force["query"] for force in bridge.forces()[1:]] == [
        "The fight has run for 10 s. Your order?"]


async def test_of_two_requests_a_failed_answer_leaves_the_danger_open():
    bridge = await playing(gun_used=False)
    await run(bridge, 2, 5, enemy("a"), **REPAIR)
    await run(bridge, 5, 6, enemy("a"), player_hp=200, **REPAIR)
    assert len(bridge.forces()) == 2
    await bridge.act("pod_stand_by")
    bridge.gateway.fresh = bridge.gateway.fresh.model_copy(update={"program_ready": False})
    await bridge.act("pod_program")  # one of them answers the start of the fight
    await run(bridge, 6, 70, enemy("a"), player_hp=200, **REPAIR)
    assert len(bridge.forces()) == 3


async def test_an_order_to_shoot_leaves_a_failed_answer_to_the_low_hp_open():
    bridge = await playing(gun_used=False)
    await run(bridge, 2, 5, enemy("a"), **REPAIR)
    await run(bridge, 5, 6, enemy("a"), player_hp=200, **REPAIR)
    await bridge.act("pod_program")
    await bridge.act("pod_fire", {"on": True})  # answers the start of the fight
    nonce = bridge.session.controller.program_nonce
    refused = PodFeedback(program_nonce=nonce, program_status="rejected",
                          program_reason="no_activation")
    await run(bridge, 6, 70, enemy("a"), player_hp=200, pod_feedback=refused, **REPAIR)
    assert len(bridge.forces()) == 3


async def test_a_request_that_could_not_be_the_start_of_the_fight_comes_after_ten_seconds():
    bridge = await playing(gun_used=False)
    choice = dict(mode="world", capabilities=Capabilities())
    await run(bridge, 2, 5, enemy("a"), **choice)
    assert heard(bridge) == ["Fight started: Small Stubby."]
    await run(bridge, 5, 14, enemy("a"))
    assert bridge.forces() == []
    await run(bridge, 14, 17, enemy("a"))
    [force] = bridge.forces()
    assert force["query"] == "The fight has run for 13 s. Your order?"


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
                    "Can't use this now: the Laser is cooling down.")
                # Only the answer to the force is spared the failure.
                assert not (await bridge.act("pod_program"))["success"]


async def test_the_guns_of_a_flight_are_a_request_when_they_become_hers_in_a_fight():
    bridge = await playing(gun_used=False)
    foe = enemy("a", distance=100)
    await run(bridge, 2, 40, foe, mode="flight", capabilities=Capabilities())
    guns = Capabilities(fire=True)
    assert bridge.forces() == [] and heard(bridge) == ["Fight started: Small Stubby."]
    await run(bridge, 40, 80, foe, mode="flight", capabilities=guns)
    [force] = bridge.forces()
    assert force["query"] == ("2B is in a flight unit, and you run its guns now. They fire where "
                              "Vedal steers. The gun is off. Your order?")
    assert len(heard(bridge)) == 1


@pytest.mark.parametrize("gun_used", [False, True])
async def test_the_guns_of_a_flight_invite_her_only_when_no_question_will_follow(gun_used):
    bridge = await playing(gun_used=gun_used)
    flight = dict(mode="flight", capabilities=Capabilities(fire=True))
    await run(bridge, 2, 6, **flight)
    [guns] = [silent for text, silent in bridge.sent() if "you run its guns now" in text]
    await run(bridge, 6, 9, enemy("a", distance=100), **flight)
    assert (guns, len(bridge.forces())) == ((False, 0) if gun_used else (True, 1))


async def test_a_flight_tells_of_its_guns_before_the_status_card_can():
    bridge = Bridge(human="Vedal")
    await run(bridge, 0, 4, mode="flight", capabilities=Capabilities(fire=True))
    assert not any(text.startswith("Pod status.") for text in heard(bridge))
    assert sum("you run its guns now" in text for text in heard(bridge)) == 1


async def test_what_a_remembered_request_has_shown_is_not_told_again():
    bridge = await playing(gun_used=False)
    a, b = enemy("a", distance=100), enemy("b", name="Flyer", distance=100)
    await run(bridge, 2, 40, a, mode="flight", capabilities=Capabilities())
    # The second one has come, and the update about it still waits.
    await run(bridge, 40, 40.5, a, b, mode="flight", capabilities=Capabilities())
    await run(bridge, 40.5, 80, a, b, mode="flight", capabilities=Capabilities(fire=True))
    [force] = bridge.forces()
    assert "Flyer" in force["state"] and "Flyer" not in force["query"]
    assert heard(bridge) == ["Fight started: Small Stubby."]


async def test_the_request_when_the_guns_become_hers_names_each_hostile_once():
    bridge = await playing(gun_used=False)
    flight = dict(mode="flight", capabilities=Capabilities())
    foes = [enemy("a", distance=100), enemy("c", name="Small Biped", distance=100)]
    await run(bridge, 2, 10, foes[0], **flight)
    await run(bridge, 10, 31, *foes, **flight)
    foes.append(enemy("b", name="Flyer", distance=100))
    await run(bridge, 31, 32.5, *foes, **flight)
    before = heard(bridge)
    # The update about the last one is due in the same snapshot.
    flight = dict(mode="flight", capabilities=Capabilities(fire=True))
    await bridge.step(33.5, enemies=foes, **flight)
    await run(bridge, 34, 60, *foes, **flight)
    [force] = bridge.forces()
    assert "Flyer" in force["state"] and heard(bridge) == before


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
        ("9S", "9S started hacking.", "9S finished hacking."),
        ("2B", "2B is in a hacking minigame.", "2B's hacking minigame is over."),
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
    await run(bridge, 4, 8, player="9S", mode="controlling", controlled=machine,
              hack=Hack(id=1, machine="m", outcome="controlled"))
    hit = machine.model_copy(update={"hp": 800})
    away = dict(player="9S", mode="controlling", controlled=hit, capabilities=Capabilities())
    await bridge.step(8, **away)
    status = (await bridge.act("pod_status", {}))["message"]
    assert "Vedal controls Small Biped: 800/3200 HP." in status
    assert "The gun and programs are on hold: Vedal is controlling a machine." in status
    await bridge.step(8.5, **away)
    held = await bridge.act("pod_program", {"program": "Laser"})
    assert held["success"] and "Vedal is controlling a machine" in held["message"]
    await run(bridge, 9, 12, player="9S")
    assert [text for text in heard(bridge) if "steers" in text] == [
        "9S now steers Small Biped (level 12) by remote control. The machine has 3200/3200 HP "
        "and takes the damage in 9S's place. The Pod can do nothing until that ends.",
        "9S no longer steers Small Biped.",
    ]


async def test_a_machine_that_the_story_hands_out_is_no_remote_control():
    bridge = await playing()
    machine = HackedMachine(id="m", name="Small Stubby", level=1, hp=100, max_hp=100)
    await run(bridge, 2, 5, player="9S", mode="controlling", controlled=machine)
    await run(bridge, 5, 8, player="9S")
    assert [text for text in heard(bridge) if "Small Stubby" in text] == [
        "Vedal controls Small Stubby now instead of 9S. The Pod can do nothing until that ends.",
        "Vedal no longer controls Small Stubby.",
    ]


async def test_she_is_told_when_the_human_steers_the_pod():
    bridge = await playing()
    down = dict(player="9S", pod_steered=True)
    await run(bridge, 2, 4, player="9S")
    # A moment of play before a cutscene is too early.
    await run(bridge, 4, 4.2, **down)
    await run(bridge, 4.2, 7, mode="cutscene", player="9S")
    assert not any("steers the Pod" in text for text in heard(bridge))
    await run(bridge, 7, 12, **down)
    assert [m for m in bridge.sent() if "steers the Pod" in m[0]] == [(
        "9S is down and can't move. Vedal steers the Pod now, and you still run its gun. "
        "The gun is off.", False)]


BULLETS = Capabilities(fire=True, independent_target=True, intercept=True)


# Enemy bullets ------------------------------------------------------------------

async def test_an_update_leaves_the_shooter_out_when_it_says_nothing_new():
    bridge = await playing()
    foes = [enemy("a"), enemy("b", name="Small Flyer")]
    await run(bridge, 2, 12, *foes, last_hit=LastHit(seq=1),
              incoming=Incoming(interceptable=3, shooter="b"))
    await run(bridge, 12, 13, *foes, player_hp=400, last_hit=LastHit(seq=2, by="b"))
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
async def test_the_end_of_a_fight_says_what_the_target_bullets_did(shots, told):
    bridge = await playing()
    foe = enemy("a")
    # What an earlier fight added to the counter is not told again.
    before = dict(capabilities=BULLETS, pod_feedback=PodFeedback(intercept_shots=40))
    after = dict(capabilities=BULLETS, pod_feedback=PodFeedback(intercept_shots=40 + shots))
    await run(bridge, 1, 6, foe, **before)
    assert (await bridge.act("pod_target", {"target": "bullets"}))["success"]
    await run(bridge, 6, 14, foe, **after)
    await run(bridge, 14, 29, **after)
    assert heard(bridge)[-1] == f"Fight over. {told}"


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
        "Fight started: Small Stubby.",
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
    assert heard(bridge)[-1] == "Fight started: Small Stubby."


@pytest.mark.parametrize("left, mode, told_after", [
    ([], "world", 5), ([BOSS], "world", 13), ([], "flight", 13)])
async def test_the_end_of_a_long_fight_comes_soon_if_no_more_are_likely(left, mode, told_after):
    bridge = await playing()
    await run(bridge, 0, 2, mode=mode)
    await run(bridge, 2, 40, enemy("a"), *left, mode=mode)
    dead = dict(kills=[Kill(id="a", by="neuro")], mode=mode)
    await run(bridge, 40, 40 + told_after, **dead)
    assert not any("Fight over" in text for text in heard(bridge))
    await run(bridge, 40 + told_after, 41 + told_after, **dead)
    assert heard(bridge)[-1].startswith("Fight over after 38 s.")


@pytest.mark.parametrize("later", [
    dict(mode="cutscene"),
    dict(mode="loading", player_hp=None, player_max_hp=None, player="", scene="player-2"),
    dict(mode="hacking"),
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


async def test_a_short_reconnect_while_the_end_is_held_back_hides_no_danger():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 14)
    await bridge.reconnect()
    await run(bridge, 15, 16)
    await run(bridge, 16, 18, player_hp=100)
    assert any("2B is in danger: 100/1000 HP" in text for text in heard(bridge))


async def test_a_death_while_the_end_is_held_back_is_told_at_once_with_the_kills():
    bridge = await playing()
    await run(bridge, 2, 6, enemy("a"))
    await run(bridge, 6, 11, kills=[Kill(id="a", by="neuro")])
    await bridge.step(11, player_hp=0, mode="dead")
    assert bridge.sent()[1:] == [("2B has fallen! Your Pod destroyed Small Stubby.", False)]
    await run(bridge, 11.5, 30, player_hp=0, mode="dead")
    assert len(heard(bridge)) == 2
