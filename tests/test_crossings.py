"""One thing that happens in the middle of another, told as what it is."""

import json

import pytest
from helpers import Bridge, enemy, line
from test_outcome import BIPED, FIRED, STUBBY, launched, then, told

from neur_automata.force_scheduler import Force
from neur_automata.models import Dialogue, DialogueChoice, Kill, Notice, PodFeedback, PodState

GOLIATH = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000, boss=True)
RADIO = "We need more data. " * 20


async def playing() -> Bridge:
    bridge = Bridge(human="Vedal")
    await bridge.step(0)
    await bridge.step(1)
    bridge.socket.messages.clear()
    return bridge


async def fired(moment: dict) -> Bridge:
    """She asks for the Laser, and `moment` is the snapshot that says that it has fired."""
    bridge = Bridge(human="Vedal")
    ready = dict(pod="A", pods=[PodState(pod="A", program="Laser", cooldown_left=0.0, ready=True)])
    for tick in range(4):
        await bridge.step(tick, enemies=[BIPED, STUBBY], **ready)
    assert (await bridge.act("pod_program", {"program": "Laser"}))["success"]
    await bridge.step(4, enemies=[BIPED, STUBBY], **ready)
    assert bridge.gateway.controls[-1].program_nonce == 1
    bridge.fields = dict(
        pod="A", pod_feedback=FIRED,
        pods=[PodState(pod="A", program="Laser", cooldown_left=9.0, ready=False)],
    )
    bridge.now, bridge.start = 4.1, len(bridge.sent())
    await bridge.step(4.1, **{**bridge.fields, **moment})
    return bridge


@pytest.mark.parametrize("moment", [
    {"enemies": [BIPED.model_copy(update={"hp": 2}), STUBBY]},
    {"enemies": [STUBBY], "kills": [Kill(id="a", by="human")]},
], ids=["about to fall", "destroyed"])
async def test_a_laser_whose_target_falls_as_it_fires_is_still_followed(moment):
    bridge = await fired(moment)
    await then(bridge, 6, STUBBY, kills=[Kill(id="a", by="human")])
    assert any("Laser" in text and "Medium Biped" in text for text in told(bridge)), told(bridge)
    # The one that has fired is not asked for a second time.
    assert {control.program_nonce for control in bridge.gateway.controls} <= {0, 1}


async def test_a_laser_that_fires_as_a_pause_begins_is_told_as_fired():
    bridge = await fired({"enemies": [BIPED, STUBBY], "mode": "paused"})
    await then(bridge, 6, BIPED, STUBBY)
    assert any("did not hit Medium Biped" in text for text in told(bridge)), told(bridge)


async def test_a_boss_invites_a_reaction_right_after_a_pat():
    bridge = await playing()
    await bridge.step(2, player_action="pat")
    for tick in range(3, 8):
        await bridge.step(tick, enemies=[GOLIATH])
    assert [silent for text, silent in bridge.sent() if "Goliath Biped" in text][:1] == [False]


async def test_a_quest_taken_in_a_fight_leaves_the_fight_its_updates():
    bridge = await playing()
    foes = [enemy("a"), enemy("b")]
    quest = [Notice(id="qst-1", text='"Find It" accepted.')]
    for tick in range(4, 40):
        more = [enemy("c", name="Small Biped")] if tick >= 20 else []
        await bridge.step(tick / 2, enemies=foes + more, quests=quest if tick >= 8 else [])
    texts = [text for text, _ in bridge.sent()]
    assert any("Find It" in text for text in texts)
    assert any(text.startswith("More hostiles: Small Biped") for text in texts), texts


@pytest.mark.parametrize("at, moment", [
    (2, dict(mode="loading", player_hp=None, player_max_hp=None)),
    (2, dict(mode="dead", player_hp=0)),
    (14, {}),
], ids=["load", "death", "away"])
async def test_a_radio_call_ends_with_what_cuts_it_off(at, moment):
    bridge = Bridge(human="Vedal")
    await bridge.step(0, line("say-1", RADIO))
    await bridge.step(at, line("say-1", RADIO), **moment)
    for later in range(1, 6):
        await bridge.step(at + later, line("say-2", "Behind you!"), enemies=[enemy("a")])
    assert ("started", "game-1:say-2") not in bridge.speech()


async def test_a_radio_call_does_not_go_on_in_another_game():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, line("say-1", RADIO), enemies=[])
    for at in range(2, 6):
        await bridge.step(at, line("say-1", "Behind you!"), enemies=[enemy("a")], session="game-2")
    assert ("started", "game-2:say-1") not in bridge.speech()


async def test_a_return_after_a_death_waits_for_the_end_of_a_cutscene():
    bridge = await playing()
    await bridge.step(2, location="City Ruins", player_level=9)
    await bridge.step(3, player_hp=0, mode="dead", player_level=9)
    await bridge.step(4, player_hp=None, player_max_hp=None, mode="loading")
    for at in range(5, 9):
        await bridge.step(at, player_hp=600, player_max_hp=None, mode="cutscene", player_level=9,
                          scene="player-2", location="City Ruins")
    for at in range(9, 14):
        await bridge.step(at, player_hp=600, player_max_hp=600, player_level=9,
                          scene="player-2", location="City Ruins")
    back = [text for text, _ in bridge.sent() if "back in action" in text]
    assert len(back) == 1 and "the maximum HP is 600 now, not 1000" in back[0], back


async def test_her_peaceful_target_that_the_human_destroys_is_destroyed():
    bridge = await playing()
    calm = enemy("m", name="Small Biped", hostile=False)
    await bridge.step(2, enemies=[calm])
    assert (await bridge.act("pod_target", {"target": "small-biped-1"}))["success"]
    await bridge.act("pod_fire", {"on": False})
    for tick in range(5, 9):
        await bridge.step(tick / 2, enemies=[calm])
    for tick in range(9, 24):
        await bridge.step(tick / 2, kills=[Kill(id="m", by="human")])
    texts = " ".join(text for text, _ in bridge.sent())
    assert "Your target Small Biped was destroyed." in texts and "out of reach" not in texts


async def test_a_new_machine_with_the_id_of_a_dead_one_starts_afresh():
    bridge = await playing()
    await bridge.step(2, enemies=[enemy("a", hp=500, max_hp=500)])
    await bridge.act("pod_fire", {"on": True})
    firing = PodFeedback(firing=True)
    for tick in range(5, 28):
        await bridge.step(tick / 2, enemies=[enemy("a", hp=500, max_hp=500)], pod_feedback=firing)
    assert any("shots don't hurt" in text for text, _ in bridge.sent())
    for tick in range(28, 36):
        await bridge.step(tick / 2, kills=[Kill(id="a", by="human")])
    for tick in range(36, 40):
        await bridge.step(tick / 2, enemies=[enemy("a", hp=200, max_hp=200)])
    assert not any("takes damage now" in text for text, _ in bridge.sent())


async def test_a_choice_after_a_load_comes_without_the_talk_from_before_it():
    bridge = Bridge(human="Vedal")
    old = Dialogue(id="npc-1", speaker="Anemone", text="You again?")
    await bridge.step(0, old, mode="menu")
    await bridge.step(1, old, mode="loading", player_hp=None, player_max_hp=None)
    asked = Dialogue(id="npc-2", speaker="Pascal", text="Will you help?")
    choice = DialogueChoice(menu=1, question="Will you help?", options=["Yes", "No"], cursor=0,
                            hold="held",
                            confirm_delay=0.0)
    for at in range(2, 6):
        await bridge.step(at, asked, mode="menu", scene="player-2", choice=choice)
    force, = bridge.forces()
    assert "You again?" not in json.dumps(force)


async def test_the_count_of_another_game_process_is_no_recovery():
    bridge = await playing()
    for at in range(2, 6):
        await bridge.step(at, session="game-2", bodies_recovered=1)
    assert not any("old body" in text for text, _ in bridge.sent())


async def test_a_request_that_a_choice_replaced_can_still_be_answered_with_stand_by():
    bridge = await launched(BIPED, program="Laser")
    scheduler = bridge.session.force_scheduler
    scheduler.sending(Force("critical", "?", "high", False, ("pod_heal", "pod_stand_by")), 33)
    await bridge.step(33.1, enemies=[BIPED], **bridge.fields)
    choice = DialogueChoice(menu=1, question="Help?", options=["Yes", "No"], cursor=0, hold="held",
                            confirm_delay=0.0)
    await bridge.step(33.2, enemies=[BIPED], choice=choice, **bridge.fields)
    assert bridge.forces()[-1]["action_names"] == ["choose"]
    assert "pod_stand_by" in {action["name"] for action in bridge.session.registered}
    assert (await bridge.act("pod_stand_by"))["success"]
    await bridge.step(33.3, enemies=[BIPED], choice=choice, **bridge.fields)
    assert "pod_stand_by" not in {action["name"] for action in bridge.session.registered}
