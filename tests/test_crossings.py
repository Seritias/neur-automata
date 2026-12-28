"""One thing that happens in the middle of another, told as what it is."""

import json

from helpers import Bridge, enemy, line
from test_outcome import BIPED, FIRED, STUBBY, then, told

from neur_automata.models import (
    Dialogue,
    DialogueChoice,
    Incoming,
    Kill,
    PodFeedback,
    PodState,
)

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


async def test_a_laser_whose_target_falls_as_it_fires_is_still_followed():
    moment = {"enemies": [STUBBY], "kills": [Kill(id="a", by="human")]}
    bridge = await fired(moment)
    await then(bridge, 6, STUBBY, kills=[Kill(id="a", by="human")])
    assert any("Laser" in text and "Medium Biped" in text for text in told(bridge)), told(bridge)
    # The one that has fired is not asked for a second time.
    assert {control.program_nonce for control in bridge.gateway.controls} <= {0, 1}


async def test_a_radio_call_ends_with_what_cuts_it_off():
    at = 2
    moment = dict(mode="loading", player_hp=None, player_max_hp=None)
    bridge = Bridge(human="Vedal")
    await bridge.step(0, line("say-1", RADIO))
    await bridge.step(at, line("say-1", RADIO), **moment)
    for later in range(1, 6):
        await bridge.step(at + later, line("say-2", "Behind you!"), enemies=[enemy("a")])
    assert ("started", "game-1:say-2") not in bridge.speech()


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
    boss = enemy("a", hp=500, max_hp=500, boss=True)
    await bridge.step(2, enemies=[boss])
    await bridge.act("pod_fire", {"on": True})
    firing = PodFeedback(firing=True)
    for tick in range(5, 28):
        await bridge.step(tick / 2, enemies=[boss], pod_feedback=firing)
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


async def test_a_hack_in_a_fight_has_a_board_of_its_own_and_leaves_the_fight_as_it_was():
    bridge = await playing()
    pods = dict(pod="A", pods=[PodState(pod="A", program="Repair", ready=True, cooldown_left=0.0)])
    near, far = enemy("a", distance=12), enemy("a", distance=70)
    city, park = dict(room=0x100, area=10), dict(room=0x130, area=55)
    for tick in range(2, 8):
        await bridge.step(tick, enemies=[near], player_hp=150, **pods, **city)
    assert len(bridge.forces()) == 1
    await bridge.act("pod_stand_by")
    await bridge.step(8, enemies=[near], player_hp=1000, **pods, **city)
    for tick in range(9, 15):  # the game lists and measures from the board
        await bridge.step(tick, mode="hacking", enemies=[far], player_hp=1000,
                          incoming=Incoming(interceptable=2), **park)
    status = (await bridge.act("pod_status"))["message"]
    assert " 12 m" in status and " 70 m" not in status and "bullets" not in status
    for tick in range(15, 19):
        await bridge.step(tick, enemies=[near], player_hp=150, **pods, **city)
    assert len(bridge.forces()) == 2  # less than a minute after the first
    assert not any("Amusement Park" in text for text in bridge.socket.contexts())
