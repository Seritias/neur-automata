"""pod_taunt: when it is refused, the silent gun, what she hears after it, and the pat."""

import pytest
from helpers import Bridge, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Capabilities, PodFeedback


def answer(status, reason="", nonce=1):
    return PodFeedback(taunt_nonce=nonce, taunt_status=status, taunt_reason=reason)


def taunting(*enemies, provoke=True, **fields):
    """A controller whose taunt was accepted and is on its way."""
    controller = Controller(human="Vedal", provoke=provoke)
    snapshot = scene(*enemies, **fields)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_taunt", {}, snapshot)
    assert outcome.success, outcome.message
    return controller, snapshot


@pytest.mark.parametrize("enemies, fields, message", [
    ([enemy("a", distance=18)], {}, "No hostile is within 17 m."),
    ([enemy("a"), enemy("b", hostile=False, distance=16)], {},
     "Small Stubby is within 17 m and is not hostile. A taunt would reach it too."),
    ([enemy("a", taunt_left=9.2), enemy("b", taunt_left=4.1)], {},
     "Everything within 17 m is taunted already, for 5 s more."),
    ([enemy("a")], dict(capabilities=Capabilities(fire=True)), "The Pod light is unavailable."),
])
def test_a_taunt_that_cannot_work_is_refused_with_the_reason(enemies, fields, message):
    controller = Controller(provoke=False)
    snapshot = scene(*enemies, **fields)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_taunt", {}, snapshot)
    assert not outcome.success
    assert outcome.message == message
    assert controller.control(snapshot, True).taunt_nonce == 0


# Refusals -------------------------------------------------------------------


def test_a_second_taunt_waits_for_the_first():
    controller, snapshot = taunting(enemy("a"))
    assert controller.execute("pod_taunt", {}, snapshot).message == (
        "Can't use this now: a taunt is already on its way.")


def test_the_gun_is_silent_until_the_taunt_is_answered():
    controller = Controller()
    before = scene(enemy("a"))
    controller.observe(before, 0)
    controller.execute("pod_target", {"target": "locked"}, before)
    assert controller.control(before, True).fire
    controller.execute("pod_taunt", {}, before)
    for feedback in (PodFeedback(), answer("queued")):
        snapshot = scene(enemy("a"), pod_feedback=feedback)
        assert controller.observe(snapshot, 1) == []
        control = controller.control(snapshot, True)
        assert (control.fire, control.taunt_nonce) == (False, 1)
    done = scene(enemy("a"), pod_feedback=answer("activated"))
    controller.observe(done, 3)
    control = controller.control(done, True)
    assert (control.fire, control.taunt_nonce) == (True, 0)


@pytest.mark.parametrize("picked, enemies, target", [
    # Hers comes before a nearer one, the nearest hostile before a calm creature.
    ("b", [enemy("a", distance=4), enemy("b", distance=12)], "b"),
    (None, [enemy("m", distance=3, hostile=False), enemy("b", distance=12), enemy("a")], "a"),
    # Scenery only when nothing else is there.
    (None, [enemy("s", distance=3, lockable=False), enemy("a")], "a"),
    (None, [enemy("s", distance=3, lockable=False)], "s"),
    # Hers is too far away, or her taunt on it still runs.
    ("b", [enemy("a", distance=8), enemy("b", distance=18)], "a"),
    ("b", [enemy("a", distance=8), enemy("b", distance=4, taunt_left=6.0)], "a"),
    # A calm one only when she picked it.
    ("m", [enemy("a"), enemy("m", distance=12, hostile=False)], "m"),
    (None, [enemy("m", hostile=False)], None),
])
def test_the_light_points_at_her_target_or_the_nearest_hostile(picked, enemies, target):
    controller = Controller()
    snapshot = scene(*enemies)
    controller.observe(snapshot, 0)
    if picked:
        assert controller.execute("pod_target", {"target": picked}, snapshot).success
    assert controller.control(snapshot, True).taunt_target is None
    assert controller.execute("pod_taunt", {}, snapshot).success
    control = controller.control(snapshot, True)
    assert (control.taunt_target, control.fire) == (target, False)


# What she hears -------------------------------------------------------------


async def told(*steps, before=None):
    """The messages after an accepted pod_taunt. A step is (enemies, more fields)."""
    bridge = Bridge(human="Vedal")
    before = before or [enemy("a"), enemy("b"), enemy("c", name="Medium Biped")]
    for at in (0, 1, 2):
        await bridge.step(at, enemies=before)
    result = await bridge.act("pod_taunt")
    assert result["success"], result
    start = len(bridge.sent())
    for at, (enemies, fields) in enumerate(steps):
        await bridge.step(3 + at / 5, enemies=enemies, **fields)
    return bridge.sent(start)


def taunted(identifier, left=15.0, factor=1.5, **fields):
    return enemy(identifier, taunt_left=left, taunt_multiplier=factor, **fields)


async def test_flashes_that_taunted_nothing_say_why():
    before = [enemy("a", distance=15.7, hostile=None)]
    distances = (16.0, 21.2)
    reason = "Small Stubby went out of reach."
    def at(distance):
        return [row.model_copy(update={"distance": distance}) for row in before]

    sent = await told(
        (at(distances[0]), dict(pod_feedback=answer("queued"))),
        *[(at(distances[1]), dict(pod_feedback=answer("activated")))] * 8, before=before)
    [line] = [text for text, _ in sent if "taunted nothing" in text]
    assert line == "The flashes taunted nothing." + (f" {reason}" if reason else "")


async def test_flashes_in_vain_do_not_say_that_the_light_missed_the_one_it_pointed_at():
    before = [enemy("a", distance=5), enemy("b", name="Medium Biped", distance=9)]
    sent = await told(*[(before, dict(pod_feedback=answer("activated")))] * 8, before=before)
    [line] = [text for text, _ in sent if "taunted nothing" in text]
    assert line == "The flashes taunted nothing. The light did not fall on Medium Biped."


async def test_a_taunt_that_ran_before_is_not_counted():
    running = [taunted("a", 6.0), enemy("b")]
    # With the Taunt Up chip the description's 50% is too low.
    after = [taunted("a", 4.0), taunted("b", factor=1.8)]
    sent = await told((after, dict(pod_feedback=answer("activated"))), before=running)
    line = "Taunted 1: Small Stubby. For 15 s it deals and takes 80% more damage."
    assert any(line in text for text, _ in sent), sent


def test_a_calm_creature_that_comes_near_stops_the_flashes():
    controller, _ = taunting(enemy("a"), provoke=False)
    snapshot = scene(enemy("a"), enemy("m", kind="wildlife", hostile=False),
                     pod_feedback=answer("queued"))
    [ended] = controller.observe(snapshot, 1)
    assert (ended.taken, ended.reason) == ((), "not_hostile")
    assert controller.control(snapshot, True).taunt_nonce == 0


async def test_a_taunt_of_a_closed_game_is_not_told_in_the_next_one():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, enemies=[enemy("a")])
    assert (await bridge.act("pod_taunt"))["success"]
    await bridge.step(1, enemies=[enemy("a")])
    await bridge.step(20, gone=True)
    start = len(bridge.sent())
    for at in range(3):
        await bridge.step(600 + at, session="next", enemies=[enemy("a")])
    assert not [text for text, _ in bridge.sent(start) if "taunt" in text]


# Calm creatures -------------------------------------------------------------


async def test_she_hears_which_calm_creatures_turned_hostile():
    def moose(hostile):
        return enemy("m", name="Moose", kind="wildlife", hostile=hostile, taunt_left=None)

    done = dict(pod_feedback=answer("activated"))
    biped = dict(name="Medium Biped")
    # The animal shows its anger a moment after the flashes.
    sent = await told(
        ([taunted("a"), taunted("b", **biped), moose(False)], done),
        ([taunted("a", 14.8), taunted("b", 14.8, **biped), moose(True)], done),
        ([taunted("a", 14.6), taunted("b", 14.6, **biped), moose(True)], done),
        before=[enemy("a"), enemy("b", hostile=False, **biped), moose(False)],
    )
    lines = [text for text, _ in sent if "aunt" in text]
    assert len(lines) == 1 and (
        "Taunted 2: Small Stubby, Medium Biped. "
        "The taunt turned Medium Biped, Moose hostile."
    ) in lines[0]


async def test_a_machine_that_notices_the_android_by_itself_was_not_turned():
    answered = answer("activated")
    line = "The flashes taunted nothing."
    done = dict(pod_feedback=answered)
    sent = await told(*[([enemy("b")], done)] * 3, before=[enemy("b", hostile=False)])
    assert any(line in text for text, _ in sent), sent
    assert not any("turned" in text for text, _ in sent)


# The pat --------------------------------------------------------------------


async def test_a_pat_is_told_once_and_loud():
    bridge = Bridge(human="Vedal")
    await bridge.step(0)
    for at in range(1, 7):
        await bridge.step(at, player_action="pat")
    # A short break in it is still the same pat.
    await bridge.step(7)
    await bridge.step(8, player_action="pat")
    pats = [silent for text, silent in bridge.sent() if "Vedal is patting the Pod." in text]
    assert pats == [False]
    # A minute has room for one loud line of this kind.
    for at in (20, 80):
        await bridge.step(at)
        await bridge.step(at + 1, player_action="pat")
    pats = [silent for text, silent in bridge.sent() if "Vedal is patting the Pod." in text]
    assert pats == [False, True, False]
