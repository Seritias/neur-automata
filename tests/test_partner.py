"""partner_stance: the combat style of the android who fights beside the player."""

import time

import pytest
from helpers import Bridge, enemy, scene

from neur_automata.models import STANCES, Control, Partner
from neur_automata.simulator import Simulator


def mate(setting="Balanced", name="9S"):
    return Partner(name=name, hp=820, max_hp=1100, stance_setting=setting)


async def play(bridge, start, end, **fields):
    """Play from `start` to `end`, a snapshot every half second."""
    for tick in range(round((end - start) * 2) + 1):
        await bridge.step(start + tick / 2, **fields)


def act(bridge, **args):
    return bridge.session.controller.execute("partner_stance", args, bridge.gateway.fresh)


def stance(bridge):
    """What the last control gave the adapter."""
    return bridge.gateway.controls[-1].partner_stance


def offered(bridge):
    return next((a for a in bridge.session.registered if a["name"] == "partner_stance"), None)


def told(bridge):
    return [line for text in bridge.socket.contexts() for line in text.splitlines()
            if "no longer applies" in line]


async def commanded(wanted="Passive", **fields):
    bridge = Bridge(human="Vedal")
    await play(bridge, 0, 3, partner=mate(), **fields)
    assert act(bridge, stance=wanted).success
    await bridge.step(3.5, partner=mate(), **fields)
    assert stance(bridge) == wanted
    return bridge


async def test_the_action_is_there_while_a_partner_is():
    bridge = Bridge()
    await play(bridge, 0, 3)
    assert offered(bridge) is None and not act(bridge, stance="Passive").success
    await bridge.step(4, partner=mate())
    action = offered(bridge)
    assert action["schema"]["properties"]["stance"]["enum"] == list(STANCES)
    assert "9S" in action["description"]
    # A cutscene can hide the partner for any time, and in play one gap is no goodbye.
    await play(bridge, 5, 15, mode="cutscene")
    await play(bridge, 15.5, 16.5)
    assert offered(bridge) == action
    await play(bridge, 17, 18)
    assert offered(bridge) is None


@pytest.mark.parametrize("fields", [{}, {"mode": "paused"}, {"mode": "flight"}])
async def test_a_style_that_applies_already_is_not_told_as_a_change(fields):
    bridge = Bridge()
    await play(bridge, 0, 3, partner=mate("Balanced"))
    await bridge.step(4, partner=mate("Balanced"), **fields)
    outcome = act(bridge, stance="Balanced")
    assert (outcome.success, outcome.message) == (
        True, "9S's combat style already is Balanced.")
    assert "already" not in act(bridge, stance="Passive").message
    assert "already" not in act(bridge, stance="Balanced").message


async def test_an_adapter_that_cannot_set_it_gets_no_action():
    bridge = Bridge()
    await play(bridge, 0, 3, partner=Partner(name="9S", hp=1, max_hp=2))
    assert offered(bridge) is None


async def test_every_offered_stance_reaches_the_adapter():
    bridge = Bridge()
    await bridge.step(0, partner=mate())
    assert stance(bridge) is None  # the setting stands until she sets one
    results = set()
    # mate() has Balanced, so that one comes last here: it is told as a change only then.
    for wanted in reversed(STANCES):
        outcome = act(bridge, stance=wanted.upper())
        assert outcome.success and outcome.message.startswith("9S ")
        results.add(outcome.message)
        await bridge.step(1, partner=mate())
        assert stance(bridge) == wanted
    assert len(results) == len(STANCES)


@pytest.mark.parametrize("args", [
    {}, {"stance": "Berserk"}, {"stance": 5}, {"stance": "Passive", "who": "9S"},
])
async def test_wrong_parameters_are_refused(args):
    bridge = await commanded("Cautious")
    outcome = act(bridge, **args)
    assert not outcome.success and all(name in outcome.message for name in STANCES)
    await bridge.step(4, partner=mate())
    assert stance(bridge) == "Cautious"


async def test_the_status_and_the_card_name_the_stance():
    bridge = Bridge()
    await bridge.step(0, partner=mate("Cautious"))
    session = bridge.session
    line = session.status(bridge.gateway.fresh).message.splitlines()[1]
    assert line == "Partner: 9S, 820/1100 HP, combat style Cautious."
    act(bridge, stance="Long-range")
    line = session.status(bridge.gateway.fresh).message.splitlines()[1]
    assert line.endswith("combat style Long-range.")
    await bridge.reconnect()
    await bridge.step(1, partner=mate("Cautious"))
    assert "9S's combat style: Long-range." in bridge.socket.contexts()[-1]


@pytest.mark.parametrize("mode", ["paused", "menu", "cutscene", "hacking", "controlling"])
async def test_it_is_suspended_outside_play_and_comes_back(mode):
    bridge = await commanded()
    await play(bridge, 4, 8, mode=mode, partner=mate())
    assert stance(bridge) is None
    outcome = act(bridge, stance="Aggressive")
    assert outcome.success and "does not apply yet" in outcome.message
    await bridge.step(9, partner=mate())
    assert stance(bridge) == "Aggressive" and not told(bridge)


async def test_neuro_leaving_hands_it_back_and_her_return_resumes_it():
    bridge = await commanded()
    await bridge.reconnect()
    assert stance(bridge) is None
    await bridge.step(4, partner=mate())
    assert stance(bridge) == "Passive"


async def test_a_changed_setting_ends_hers_and_is_told_once():
    bridge = await commanded()
    # The human goes through the values in the menu and stops at one.
    for at, setting in enumerate(("Balanced", "Close-range", "Long-range"), start=4):
        await bridge.step(at, mode="paused", partner=mate(setting))
        assert not told(bridge)
    await bridge.step(7, partner=mate("Long-range"))
    assert stance(bridge) is None
    await play(bridge, 7.5, 12, partner=mate("Long-range"))
    assert told(bridge) == [
        "9S's combat style was changed to Long-range in the game. "
        "The one you set no longer applies."
    ]
    assert act(bridge, stance="Passive").success  # she may set one again
    await play(bridge, 12.5, 16, partner=mate("Long-range"))
    assert stance(bridge) == "Passive" and len(told(bridge)) == 1


@pytest.mark.parametrize("load", [
    {"mode": "loading", "scene": "player-1"}, {"mode": "loading", "scene": "player-2"},
    {"mode": "cutscene", "scene": "player-2"}, {"mode": "world", "scene": "player-2"},
])
async def test_a_setting_changed_just_before_a_load_ends_hers(load):
    bridge = await commanded(scene="player-1")
    await bridge.step(4, mode="menu", partner=mate("Aggressive"), scene="player-1")
    await bridge.step(5, **load)
    await play(bridge, 6, 12, partner=mate("Aggressive"), scene=load["scene"])
    assert stance(bridge) is None
    assert told(bridge) == [
        "9S's combat style was changed to Aggressive in the game. "
        "The one you set no longer applies."
    ]


async def test_in_a_flight_unit_it_waits_for_the_ground():
    bridge = await commanded()
    await play(bridge, 4, 6, mode="flight", partner=mate())
    assert stance(bridge) is None and offered(bridge)
    outcome = act(bridge, stance="Aggressive")
    assert outcome.success
    assert "does not apply yet: 2B is in a flight unit." in outcome.message
    await bridge.step(7, partner=mate())
    assert stance(bridge) == "Aggressive" and not told(bridge)


async def test_a_changed_setting_is_no_news_while_she_has_set_nothing():
    bridge = Bridge()
    await bridge.step(0, partner=mate())
    await play(bridge, 1, 5, partner=mate("Aggressive"))
    assert not told(bridge)


@pytest.mark.parametrize("scenes", [("player-1", "player-2"), ("player-1", "player-1")])
async def test_another_save_with_another_setting_is_nobodys_choice(scenes):
    bridge = await commanded(scene=scenes[0])
    await play(bridge, 4, 6, mode="loading", scene=scenes[1])
    await play(bridge, 6.5, 10, partner=mate("Aggressive"), scene=scenes[1])
    assert stance(bridge) == "Passive" and not told(bridge)


@pytest.mark.parametrize("after", [{}, {"partner": mate(name="2B"), "player": "9S"}])
async def test_it_ends_when_the_partner_leaves(after):
    bridge = await commanded()
    await play(bridge, 4, 9, **after)
    assert stance(bridge) is None
    assert told(bridge) == ["9S is no longer here. The combat style you set no longer applies."]
    await play(bridge, 9.5, 12, partner=mate())
    assert stance(bridge) is None  # the next one starts with the setting


def test_setting_it_does_not_drop_a_pending_program():
    from neur_automata.controller import Controller

    controller = Controller()
    snapshot = scene(enemy("a"), partner=mate())
    controller.observe(snapshot, 0)
    assert controller.execute("pod_program", {}, snapshot).success
    before = controller.control(snapshot, True)
    assert controller.execute("partner_stance", {"stance": "Passive"}, snapshot).success
    after = controller.control(snapshot, True)
    assert (after.program_nonce, after.revision) == (before.program_nonce, before.revision)
    assert after.partner_stance == "Passive"


def test_the_simulated_partner_follows_the_lease():
    simulator = Simulator()
    assert simulator.snapshot().partner.stance_setting == simulator.stance == "Balanced"
    control = Control(session=simulator.session, based_on_seq=simulator.seq, revision=1,
                      takeover=True, partner_stance="Aggressive")
    assert simulator.apply(control)
    now = time.monotonic()
    simulator.step(0.1, now)
    assert simulator.stance == "Aggressive"
    assert simulator.snapshot().partner.stance_setting == "Balanced"  # the human's stays
    simulator.step(0.1, now + 2)
    assert simulator.stance == "Balanced"
