"""pod_taunt: when it is refused, the silent gun, what she hears after it, and the pat."""

import pytest
from helpers import Bridge, enemy, scene

from neur_automata.controller import Controller
from neur_automata.models import Capabilities, PodFeedback
from neur_automata.neuro import actions
from neur_automata.simulator import Simulator
from neur_automata.world import Loadout, TauntEnded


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


# Refusals -------------------------------------------------------------------


@pytest.mark.parametrize("enemies, fields, message", [
    ([], {}, "No hostile is within 17 m."),
    ([enemy("a", distance=18)], {}, "No hostile is within 17 m."),
    ([enemy("a", hp=0)], {}, "No hostile is within 17 m."),
    ([enemy("a"), enemy("b", hostile=False, distance=16)], {},
     "Small Stubby is within 17 m and is not hostile. A taunt would reach it too."),
    ([enemy("a"), enemy("m", name="Moose", kind="wildlife", hostile=False)], {},
     "Moose is within 17 m and is not hostile. A taunt would reach it too."),
    ([enemy("a", taunt_left=9.2), enemy("b", taunt_left=4.1)], {},
     "Everything within 17 m is taunted already, for 5 s more."),
    ([enemy("a")], dict(capabilities=Capabilities(fire=True)), "The Pod light is unavailable."),
    ([enemy("a")], dict(mode="menu"), None),
])
def test_a_taunt_that_cannot_work_is_refused_with_the_reason(enemies, fields, message):
    controller = Controller(provoke=False)
    snapshot = scene(*enemies, **fields)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_taunt", {}, snapshot)
    assert not outcome.success
    assert message is None or outcome.message == message
    assert controller.control(snapshot, True).taunt_nonce == 0


def test_creatures_out_of_reach_do_not_matter():
    taunting(enemy("a", taunt_left=3.0), enemy("b"), enemy("c", hostile=False, distance=17.5))


def test_a_second_taunt_waits_for_the_first():
    controller, snapshot = taunting(enemy("a"))
    assert controller.execute("pod_taunt", {}, snapshot).message == (
        "A taunt is already on its way, so this request is dropped.")


# The request ----------------------------------------------------------------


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


def test_the_light_she_sets_during_the_flashes_is_sent():
    controller, snapshot = taunting(enemy("a"))
    controller.execute("pod_light", {"on": True}, snapshot)
    control = controller.control(snapshot, True)
    assert (control.light, control.taunt_nonce) == (True, 1)


def test_the_next_taunt_has_a_new_number():
    controller, _ = taunting(enemy("a"))
    done = scene(enemy("a"), pod_feedback=answer("activated"))
    controller.observe(done, 3)
    assert controller.execute("pod_taunt", {}, done).success
    assert controller.control(done, True).taunt_nonce == 2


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


@pytest.mark.parametrize("after, line", [
    ([taunted("a", 14.8), taunted("b"), taunted("c", name="Medium Biped")],
     "Taunted 3: 2 Small Stubby, Medium Biped. "
     "For 15 s they deal and take 50% more damage."),
    ([enemy("a"), taunted("b", factor=1.8), enemy("c", name="Medium Biped")],
     "Taunted 1: Small Stubby. For 15 s it deals and takes 80% more damage."),
    ([enemy("a"), enemy("b"), enemy("c", name="Medium Biped")],
     "The flashes taunted nothing."),
])
async def test_one_line_after_the_flashes_says_whom_it_took(after, line):
    sent = await told(
        (after, dict(pod_feedback=answer("queued"))),
        (after, dict(pod_feedback=answer("activated"))),
        (after, dict(pod_feedback=answer("activated"))),
    )
    lines = [(text, silent) for text, silent in sent if "aunt" in text]
    assert len(lines) == 1 and line in lines[0][0] and not lines[0][1], sent


@pytest.mark.parametrize("before, distances, reason", [
    ([enemy("a", distance=15.7, hostile=None)], (16.0, 21.2),
     "Small Stubby went out of reach."),
    ([enemy("a"), enemy("b")], (9.0, 8.0), "The light did not fall on 2 Small Stubby."),
    # The game says nothing about the taunt of an animal.
    ([enemy("m", kind="wildlife", hostile=False, taunt_left=None)], (9.0, 8.0), None),
])
async def test_flashes_that_taunted_nothing_say_why(before, distances, reason):
    def at(distance):
        return [row.model_copy(update={"distance": distance}) for row in before]

    sent = await told(
        (at(distances[0]), dict(pod_feedback=answer("queued"))),
        *[(at(distances[1]), dict(pod_feedback=answer("activated")))] * 8, before=before)
    [line] = [text for text, _ in sent if "taunted nothing" in text]
    assert line == "The flashes taunted nothing." + (f" {reason}" if reason else "")


def test_the_result_names_who_is_in_reach():
    rows = [enemy(f"e{i}", distance=10 + i, hostile=None if i else True) for i in range(5)]
    controller = Controller()
    snapshot = scene(*rows, enemy("far", distance=18))
    controller.observe(snapshot, 0)
    message = controller.execute("pod_taunt", {}, snapshot).message
    assert ("In reach: Small Stubby (10 m), Small Stubby (11 m, not hostile), "
            "Small Stubby (12 m, not hostile), 2 more.") in message


@pytest.mark.parametrize("before, distances, reason", [
    ([enemy("a", distance=15.7, hostile=None)], (16.0, 21.2),
     "Small Stubby went out of reach."),
    ([enemy("a"), enemy("b")], (9.0, 8.0), "The light did not fall on 2 Small Stubby."),
    # The game says nothing about the taunt of an animal.
    ([enemy("m", kind="wildlife", hostile=False, taunt_left=None)], (9.0, 8.0), None),
])
async def test_flashes_that_taunted_nothing_say_why(before, distances, reason):
    def at(distance):
        return [row.model_copy(update={"distance": distance}) for row in before]

    sent = await told(
        (at(distances[0]), dict(pod_feedback=answer("queued"))),
        *[(at(distances[1]), dict(pod_feedback=answer("activated")))] * 8, before=before)
    [line] = [text for text, _ in sent if "taunted nothing" in text]
    assert line == "The flashes taunted nothing." + (f" {reason}" if reason else "")


def test_the_result_names_who_is_in_reach():
    rows = [enemy(f"e{i}", distance=10 + i, hostile=None if i else True) for i in range(5)]
    controller = Controller()
    snapshot = scene(*rows, enemy("far", distance=18))
    controller.observe(snapshot, 0)
    message = controller.execute("pod_taunt", {}, snapshot).message
    assert ("In reach: Small Stubby (10 m), Small Stubby (11 m, not hostile), "
            "Small Stubby (12 m, not hostile), 2 more.") in message


async def test_a_taunt_that_ran_before_is_not_counted():
    running = [taunted("a", 6.0), enemy("b")]
    after = [taunted("a", 4.0), taunted("b")]
    sent = await told((after, dict(pod_feedback=answer("activated"))), before=running)
    assert any("Taunted 1: Small Stubby." in text for text, _ in sent), sent


@pytest.mark.parametrize("steps, reason", [
    ([dict(pod_feedback=answer("rejected", "light_blocked"))], "the game kept the light off"),
    ([dict(pod_feedback=answer("rejected", "ownership_lost"))],
     "the game paused or the Pod was unavailable"),
])
async def test_a_taunt_that_failed_says_why(steps, reason):
    sent = await told(*[([enemy("a")], fields) for fields in steps])
    assert any(f"The Pod did not taunt: {reason}." in text for text, _ in sent), sent


def test_a_calm_creature_that_comes_near_stops_the_flashes():
    controller, _ = taunting(enemy("a"), provoke=False)
    snapshot = scene(enemy("a"), enemy("m", kind="wildlife", hostile=False),
                     pod_feedback=answer("queued"))
    [ended] = controller.observe(snapshot, 1)
    assert (ended.taken, ended.reason) == ((), "not_hostile")
    assert controller.control(snapshot, True).taunt_nonce == 0


def test_boarding_a_flight_unit_ends_a_taunt_and_leaves_its_gun_alone():
    controller, _ = taunting(enemy("a"))
    controller.execute("pod_target", {"target": "locked"}, scene(enemy("a")))
    flight = scene(enemy("a"), mode="flight",
                   capabilities=Capabilities(fire=True, independent_target=True))
    [ended] = controller.observe(flight, 1)
    assert ended.reason == "ownership_lost"
    control = controller.control(flight, True)
    assert (control.fire, control.taunt_nonce) == (True, 0)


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


def test_a_taunt_without_an_answer_ends():
    controller, _ = taunting(enemy("a"))
    assert controller.observe(scene(enemy("a")), 1) == []
    [ended] = controller.observe(scene(enemy("a")), 20)
    assert ended.reason == "no_activation"
    assert controller.taunt_refusal(scene(enemy("a"))) is None


async def test_the_status_shows_a_taunted_hostile_with_the_seconds_left():
    bridge = Bridge()
    await bridge.step(0, enemies=[taunted("a", 8.3), enemy("b")])
    message = (await bridge.act("pod_status"))["message"]
    assert message.count("taunted for 9 s more") == 1


# Calm creatures -------------------------------------------------------------


@pytest.mark.parametrize("enemies", [
    [enemy("a"), enemy("m", kind="wildlife", hostile=False)],
    [enemy("b", hostile=False)],
    [enemy("m", kind="wildlife", hostile=False)],
    [enemy("a", taunt_left=9.0), enemy("b", hostile=False)],
])
def test_calm_creatures_can_be_taunted(enemies):
    controller = Controller()
    snapshot = scene(*enemies)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_taunt", {}, snapshot)
    assert outcome.success, outcome.message
    # One more that comes near does not stop the flashes.
    more = scene(*enemies, enemy("n", kind="wildlife", hostile=False))
    assert controller.observe(more, 1) == []
    assert controller.control(more, True).taunt_nonce == 1


ALLY = enemy("f", name="Medium Biped", hostile=False, ally=True)


@pytest.mark.parametrize("enemies", [[], [ALLY]])
def test_there_must_be_something_to_taunt(enemies):
    controller = Controller()
    snapshot = scene(*enemies)
    controller.observe(snapshot, 0)
    outcome = controller.execute("pod_taunt", {}, snapshot)
    assert (outcome.success, outcome.message) == (
        False, "No machine or animal to taunt is within 17 m.")


@pytest.mark.parametrize("provoke", [True, False])
def test_an_ally_does_not_stop_a_taunt(provoke):
    controller, snapshot = taunting(enemy("a"), ALLY, provoke=provoke)
    assert controller.observe(snapshot, 1) == []
    assert controller.control(snapshot, True).taunt_nonce == 1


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
        "Taunted 2: Small Stubby, Medium Biped. For 15 s they deal and take 50% more damage. "
        "The taunt turned Medium Biped, Moose hostile."
    ) in lines[0]


@pytest.mark.parametrize("answered, line", [
    (answer("activated"), "The flashes taunted nothing."),
    (answer("rejected", "light_blocked"), "The Pod did not taunt: the game kept the light off."),
])
async def test_a_machine_that_notices_the_android_by_itself_was_not_turned(answered, line):
    done = dict(pod_feedback=answered)
    sent = await told(*[([enemy("b")], done)] * 3, before=[enemy("b", hostile=False)])
    assert any(line in text for text, _ in sent), sent
    assert not any("turned" in text for text, _ in sent)


async def test_a_taunted_creature_that_comes_into_the_snapshot_is_not_counted():
    done = dict(pod_feedback=answer("activated"))
    sent = await told(([enemy("a"), taunted("b", 9.0)], done), before=[enemy("a")])
    assert any("taunted nothing" in text for text, _ in sent), sent


async def test_a_creature_that_stays_calm_is_not_said_to_have_turned():
    calm = [enemy("m", name="Moose", kind="wildlife", hostile=False, taunt_left=None)]
    done = dict(pod_feedback=answer("activated"))
    sent = await told(*[(calm, done)] * 8, before=calm)
    assert [text for text, _ in sent if "taunted nothing" in text], sent
    assert not any("turned" in text for text, _ in sent)


def test_the_action_says_what_happens_to_calm_creatures():
    def described(provoke):
        full = Capabilities(fire=True, independent_target=True, light=True)
        return next(a["description"] for a in actions(full, Loadout(), provoke=provoke)
                    if a["name"] == "pod_taunt")

    assert "turns hostile" in described(True) and "refused" not in described(True)
    assert "It is refused while a peaceful machine" in described(False)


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


# The simulator --------------------------------------------------------------


def test_the_simulator_taunts_what_is_in_reach_and_then_fires_again():
    simulator = Simulator(scene="mob")
    simulator.start_scene()
    controller = Controller()
    now, asked, silent, ended = 0.0, False, False, []
    while not ended:
        now += 0.05
        assert now < 40
        simulator.received_at = now
        simulator.step(0.05, now)
        simulator.advance_scene()
        snapshot = simulator.snapshot()
        ended = [e for e in controller.observe(snapshot, now) if isinstance(e, TauntEnded)]
        if not asked and controller.taunt_refusal(snapshot) is None:
            controller.execute("pod_target", {"target": "locked"}, snapshot)
            asked = controller.execute("pod_taunt", {}, snapshot).success
        simulator.command = controller.control(snapshot, True)
        silent |= asked and not simulator.command.fire
    assert silent and simulator.command.fire
    assert ended[0].taken and not ended[0].reason
    assert {e.taunt_multiplier for e in ended[0].taken} == {1.5}
