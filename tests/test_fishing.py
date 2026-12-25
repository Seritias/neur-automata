"""Fishing: the line the human casts, and reel_in, which waits for a bite."""

import pytest
from helpers import Bridge

from neur_automata.models import FishingLine, Notice, PodFeedback
from neur_automata.scenes import TICK
from neur_automata.scenes import Fishing as FishingScene
from neur_automata.simulator import Simulator


def line(phase, catch=None):
    return FishingLine(phase=phase, catch=catch)


def answered(nonce, status, reason=""):
    return PodFeedback(reel_nonce=nonce, reel_status=status, reel_reason=reason)


async def play(bridge, *steps):
    """Steps of 0.1 s; returns what Neuro read during them, and whether each was silent."""
    start = len(bridge.sent())
    for fields in steps:
        await bridge.step(round(bridge.now + TICK, 3), **fields)
    return bridge.sent(start)


async def seated(**options):
    """A bridge in the game, past its first messages, with the android on the chair."""
    bridge = Bridge(human="Vedal", idle_check=False, **options)
    await play(bridge, {}, dict(fishing=line("seated")))
    return bridge


def offered(bridge):
    return "reel_in" in [action["name"] for action in bridge.session.registered]


async def test_reel_in_is_offered_only_while_the_android_fishes():
    bridge = Bridge(human="Vedal")
    await play(bridge, {})
    assert not offered(bridge)
    result = await bridge.act("reel_in")
    assert (result["success"], result["message"]) == (False, "2B is not fishing.")
    await play(bridge, dict(fishing=line("seated")))
    assert offered(bridge)
    await play(bridge, dict(mode="paused"))
    assert offered(bridge)
    await play(bridge, {})
    assert not offered(bridge)


async def test_a_request_stands_until_the_adapter_has_reeled_in():
    bridge = await seated()
    told = await play(bridge, dict(fishing=line("out")))
    assert told == [("Vedal is fishing, with your Pod as the lure. The line is out.", False)]
    result = await bridge.act("reel_in", {})
    assert result["success"] and result["message"] == "You reel in at the next bite."
    # Asked again while it waits, it is still the one request.
    assert (await bridge.act("reel_in"))["success"]
    await play(bridge, dict(fishing=line("out")), dict(mode="paused"),
               dict(fishing=line("bite")))
    assert [c.reel_nonce for c in bridge.gateway.controls[-3:]] == [1, 0, 1]
    done = answered(1, "activated")
    assert await play(
        bridge,
        dict(fishing=line("hooked"), pod_feedback=done),
        dict(fishing=line("hooked", "fish"), pod_feedback=done),
    ) == []
    assert bridge.gateway.controls[-1].reel_nonce == 0
    bridge.now += 60  # the first cast had this minute's loud line
    told = await play(
        bridge,
        dict(fishing=line("landed", "fish"), pod_feedback=done,
             pickups=[Notice(id="p-1", text="Killifish obtained.")]),
        dict(fishing=line("seated"), pod_feedback=done,
             pickups=[Notice(id="p-1", text="Killifish obtained.")]),
    )
    assert told == [("You reeled in: Killifish.", False)]
    # The next request is a new one.
    await bridge.act("reel_in")
    await play(bridge, dict(fishing=line("seated"), pod_feedback=done))
    assert bridge.gateway.controls[-1].reel_nonce == 2


async def test_what_the_human_reels_in_is_the_humans():
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")))
    await bridge.act("reel_in")
    old = [Notice(id="p-1", text="Iron Ore obtained.")]
    await play(bridge, dict(fishing=line("bite"), pickups=old))
    taken = answered(1, "rejected", "human_reeled")
    told = await play(
        bridge,
        dict(fishing=line("hooked"), pod_feedback=taken, pickups=old),
        dict(fishing=line("landed"), pod_feedback=taken,
             pickups=[*old, Notice(id="p-2", text="Carp obtained.")]),
    )
    assert told == [("Vedal reeled in: Carp.", True)]
    assert bridge.gateway.controls[-1].reel_nonce == 0


async def test_a_catch_without_a_pickup_line_is_named_when_it_is_in():
    for catch, name in (("pod_b", "Pod B"), ("iron_pipe", "Iron Pipe"), ("fish", "a fish")):
        bridge = await seated()
        await play(bridge, dict(fishing=line("out")))
        assert await play(bridge, *[dict(fishing=line("hooked", catch))] * 5) == []
        told = await play(bridge, *[dict(fishing=line("landed", catch))] * 15,
                          *[dict(fishing=line("seated"))] * 35)
        assert told == [(f"Vedal reeled in: {name}.", True)]


HIT = {}  # the android is off the chair


@pytest.mark.parametrize("cut", [
    [HIT] * 35, [dict(mode="dead")] * 5 + [dict(mode="loading")] * 35,
])
async def test_a_catch_that_was_cut_off_is_not_announced(cut):
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")))
    told = await play(bridge, *[dict(fishing=line("hooked", "fish"))] * 10, *cut)
    assert not any("reeled in" in text for text, _ in told)


@pytest.mark.parametrize("ended", [
    answered(1, "activated"), answered(1, "rejected", "human_reeled"),
])
async def test_she_hears_when_the_line_of_her_request_is_cut_off(ended):
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")))
    await bridge.act("reel_in")
    told = await play(bridge, *[dict(fishing=line("hooked"), pod_feedback=ended)] * 5,
                      *[dict(pod_feedback=ended)] * 35)
    assert told == [("You did not reel in: 2B stopped fishing.", True)]


@pytest.mark.parametrize("cut", [
    [dict(mode="paused"), dict(mode="loading", scene=""), dict(scene="player-2")],
    [HIT],
    # The snapshots from the cut to the next cast are missing.
    [dict(scene="player-2", fishing=line("seated"))],
])
async def test_the_humans_next_catch_is_not_hers(cut):
    bridge = await seated()
    done = answered(1, "activated")
    await play(bridge, dict(fishing=line("out")))
    await bridge.act("reel_in")
    await play(bridge, dict(fishing=line("hooked"), pod_feedback=done), *cut)
    after = dict(pod_feedback=done, scene=cut[-1].get("scene", "player-1"))
    told = await play(
        bridge, *[dict(fishing=line(phase), **after) for phase in ("seated", "out", "hooked")],
        dict(fishing=line("landed", "fish"),
             pickups=[Notice(id="p-1", text="Carp obtained.")], **after),
    )
    assert told[-1] == ("Vedal reeled in: Carp.", True)


async def test_only_an_item_that_comes_with_the_landing_is_the_catch():
    bridge = await seated()
    rows = [Notice(id=f"p-{n}", text=f"{item} obtained.")
            for n, item in enumerate(("Iron Ore", "1,200 G", "Carp", "50 G"))]
    await play(bridge, dict(fishing=line("out")))
    told = await play(
        bridge, dict(fishing=line("hooked")), dict(fishing=line("hooked"), pickups=rows[:1]),
        dict(fishing=line("landed", "fish"), pickups=rows[:2]),
        dict(fishing=line("landed", "fish"), pickups=rows),
    )
    assert told == [("Vedal reeled in: Carp.", True)]


async def test_a_missed_bite_and_an_empty_line_are_told_silently():
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")), dict(fishing=line("bite")))
    told = await play(bridge, *[dict(fishing=line("spent"))] * 3)
    assert told == [("Something bit and got away. Nothing more bites on this line.", True)]
    result = await bridge.act("reel_in")
    assert result["message"] == "Nothing more bites on this line, so it comes in empty."
    done = answered(1, "activated")
    told = await play(bridge, *[dict(fishing=line("returning"), pod_feedback=done)] * 3)
    assert told == [("You reeled in the line. Nothing was on it.", True)]
    # An empty line of the human's is no news, and neither is a second loud cast.
    assert await play(
        bridge, dict(fishing=line("seated")), dict(fishing=line("out")),
        dict(fishing=line("returning")), dict(fishing=line("seated")),
    ) == [("Vedal has cast the line again.", True)]


async def test_she_hears_once_when_the_android_gets_up_before_a_bite():
    bridge = await seated()
    result = await bridge.act("reel_in")
    assert result["message"] == (
        "No line is out right now. You reel in at the first bite on the next one.")
    told = await play(bridge, {}, dict(pod_feedback=answered(1, "rejected", "not_fishing")), {})
    assert told == [("You did not reel in: 2B stopped fishing.", True)]


async def test_a_press_the_game_ignores_is_reported():
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")))
    await bridge.act("reel_in")
    ignored = answered(1, "rejected", "no_activation")
    told = await play(bridge, *[dict(fishing=line("out"), pod_feedback=ignored)] * 2)
    assert told == [("You did not reel in: the game did not respond.", True)]


async def test_a_request_ends_with_her_connection():
    bridge = await seated()
    await bridge.act("reel_in")
    await bridge.reconnect()
    told = await play(bridge, dict(fishing=line("seated")), {})
    assert bridge.gateway.controls[-1].reel_nonce == 0
    assert not any("did not reel in" in text for text, _ in told)


async def test_pod_status_says_where_the_line_is():
    bridge = await seated()
    await play(bridge, dict(fishing=line("out")))
    await bridge.act("reel_in")
    status = (await bridge.act("pod_status"))["message"]
    assert "2B is fishing. The line is out. You reel in at the next bite." in status


async def test_the_fishing_scene_with_and_without_her():
    for asks, expected in (
        (False, ["Vedal reeled in: Killifish."]),
        (True, ["You reeled in: Killifish."] * 3),
    ):
        bridge = Bridge(human="Vedal", idle_check=False)
        simulator = Simulator(scene="fishing")
        simulator.start_scene()
        while not simulator.scene.done:
            simulator.step(TICK, simulator.received_at)
            simulator.advance_scene()
            bridge.gateway.fresh = simulator.snapshot()
            bridge.now = simulator.scene.t
            await bridge.session.step(bridge.socket)
            fishing = bridge.gateway.fresh.fishing
            if asks and fishing and fishing.phase == "out":
                await bridge.act("reel_in")
            assert simulator.apply(bridge.gateway.controls[-1])
        assert [t for t, _ in bridge.sent() if " reeled in: " in t] == expected
    assert isinstance(simulator.scene, FishingScene)
