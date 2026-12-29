"""partner_stance: the combat style of the android who fights beside the player."""


import pytest
from helpers import Bridge

from neur_automata.models import STANCES, Dialogue, Partner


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
            if "no longer applies" in line or "was changed to" in line]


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


async def test_a_style_that_applies_already_is_not_told_as_a_change():
    bridge = Bridge()
    await play(bridge, 0, 3, partner=mate("Balanced"))
    await bridge.step(4, partner=mate("Balanced"), mode="paused")
    outcome = act(bridge, stance="Balanced")
    assert (outcome.success, outcome.message) == (
        True, "9S's combat style already is Balanced.")
    assert "already" not in act(bridge, stance="Passive").message
    assert "already" not in act(bridge, stance="Balanced").message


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


async def test_it_is_suspended_outside_play_and_comes_back():
    mode = "menu"
    bridge = await commanded()
    await play(bridge, 4, 8, mode=mode, partner=mate())
    assert stance(bridge) is None
    outcome = act(bridge, stance="Aggressive")
    assert outcome.success and "does not apply yet" in outcome.message
    await bridge.step(9, partner=mate())
    assert stance(bridge) == "Aggressive" and not told(bridge)


async def test_it_holds_while_9s_steers_a_machine_and_where_the_pod_cannot_fire():
    bridge = await commanded(player="9S")
    await bridge.step(4, mode="controlling", partner=mate(), player="9S")
    assert stance(bridge) == "Passive" and not bridge.gateway.controls[-1].takeover
    assert "yet" not in act(bridge, stance="Cautious").message
    await bridge.step(5, partner=mate(), player="9S", capabilities={"fire": False})
    assert stance(bridge) == "Cautious" and not bridge.gateway.controls[-1].takeover


async def test_the_human_can_pick_the_style_that_the_setting_has_already():
    bridge = await commanded()
    picks = [Dialogue(id=f"pick-{number}", speaker="", text=text, choice=True)
             for number, text in enumerate(("Cautious", "Balanced"))]
    await bridge.step(4, *picks, mode="menu", partner=mate())
    await play(bridge, 5, 9, partner=mate())
    assert stance(bridge) is None
    assert told(bridge) == ["9S's combat style was changed to Balanced in the game."]
    # The game still lists both when she sets one again.
    await bridge.step(10, *picks, partner=mate())
    assert act(bridge, stance="Passive").success
    await bridge.step(11, *picks, partner=mate())
    await bridge.step(12, *picks, partner=mate())
    assert stance(bridge) == "Passive" and len(told(bridge)) == 1


async def test_one_that_she_sets_after_the_humans_pick_holds():
    bridge = await commanded()
    pick = Dialogue(id="pick", speaker="", text="Cautious", choice=True)
    await bridge.step(4, pick, mode="menu", partner=mate())
    await bridge.step(4.5, pick, mode="menu", partner=mate("Cautious"))
    assert act(bridge, stance="Aggressive").success
    await play(bridge, 5, 9, partner=mate("Cautious"))
    assert stance(bridge) == "Aggressive" and len(told(bridge)) == 1
    # Another choice of the human's still ends hers.
    await bridge.step(10, mode="paused", partner=mate("Balanced"))
    await play(bridge, 11, 16, partner=mate("Balanced"))
    assert stance(bridge) is None and len(told(bridge)) == 2


async def test_a_changed_setting_ends_hers_and_is_told_once():
    bridge = await commanded()
    # The human goes through the values in the menu and stops at one.
    for at, setting in enumerate(("Balanced", "Close-range", "Long-range"), start=4):
        await bridge.step(at, mode="paused", partner=mate(setting))
        assert not told(bridge)
    await bridge.step(7, partner=mate("Long-range"))
    assert stance(bridge) is None
    await play(bridge, 7.5, 12, partner=mate("Long-range"))
    assert told(bridge) == ["9S's combat style was changed to Long-range in the game."]
    assert act(bridge, stance="Passive").success  # she may set one again
    await play(bridge, 12.5, 16, partner=mate("Long-range"))
    assert stance(bridge) == "Passive" and len(told(bridge)) == 1


@pytest.mark.parametrize("load", [
    {"mode": "loading", "scene": "player-1"}, {"mode": "world", "scene": "player-2"},
])
async def test_a_setting_changed_just_before_a_load_ends_hers(load):
    bridge = await commanded(scene="player-1")
    await bridge.step(4, mode="menu", partner=mate("Aggressive"), scene="player-1")
    await bridge.step(5, **load)
    await play(bridge, 6, 12, partner=mate("Aggressive"), scene=load["scene"])
    assert stance(bridge) is None
    assert told(bridge) == ["9S's combat style was changed to Aggressive in the game."]


async def test_a2_has_no_partner_whatever_the_game_still_lists():
    bridge = await commanded(player="2B")
    await play(bridge, 4, 6, mode="cutscene", partner=mate(), player="A2")
    assert not act(bridge, stance="Aggressive").success
    await play(bridge, 6.5, 10, partner=mate(), player="A2")
    assert offered(bridge) is None and told(bridge) == []
    assert "Partner:" not in (await bridge.act("pod_status"))["message"]


@pytest.mark.parametrize("player, line", [
    ("2B", "9S is no longer here. The combat style you set no longer applies."),
    ("9S", "The combat style you set for 9S no longer applies."),
])
async def test_the_style_ends_when_the_partner_leaves_or_is_played(player, line):
    bridge = await commanded(player="2B")
    await play(bridge, 4, 10, player=player)
    assert told(bridge) == [line]


async def test_a_partner_whose_style_the_adapter_leaves_out_has_no_action():
    """That is how the adapter reports one in a flight unit beside a player on foot."""
    bridge = Bridge()
    await play(bridge, 0, 5, partner=mate(setting=None))
    assert offered(bridge) is None
    await bridge.step(6, partner=mate())
    assert offered(bridge)
