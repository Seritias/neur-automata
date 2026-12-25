"""Several Pods: choosing one, firing the program of any, and charging."""

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.context import MESSAGE_LIMIT, Narrator
from neur_automata.controller import SWITCH_GRACE_SECONDS, Controller
from neur_automata.models import Capabilities, Control, PodFeedback, PodState
from neur_automata.neuro import ADAPTER_GONE_SECONDS, actions
from neur_automata.neuro_text import TEXT
from neur_automata.simulator import CHARGE_SECONDS, COOLDOWN_SECONDS, Simulator
from neur_automata.world import Loadout, WorldTracker, loadout

CARD_LIMIT = 700


def pod(name, program, left=0.0, **fields):
    return PodState(pod=name, program=program, cooldown_left=left,
                    **{"ready": left == 0 and bool(program), **fields})


def carrying(*pods, selected="A"):
    """The snapshot fields for these Pods."""
    active = next(row for row in pods if row.pod == selected)
    return dict(pods=list(pods), pod=selected, program_name=active.program,
                program_ready=active.ready, program_aimed=active.program == "Laser")


THREE = carrying(pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Bomb"))


def started(*enemies, **fields):
    controller = Controller(human="Vedal")
    snapshot = scene(*enemies, **{**THREE, **fields})
    controller.observe(snapshot, 0)
    return controller, snapshot


def fired(controller, snapshot, **args):
    outcome = controller.execute("pod_program", args, snapshot)
    return outcome, controller.control(snapshot, True)


# The program ----------------------------------------------------------------


def test_a_program_on_another_pod_is_requested_from_that_pod():
    controller, snapshot = started(enemy("a"))
    outcome, control = fired(controller, snapshot, program="P Shield")
    assert outcome.success and outcome.message == (
        "Firing the P Shield from Pod B. Pod B becomes the selected Pod."
    )
    assert (control.program_nonce, control.program_pod, control.program) == (1, "B", "P Shield")
    # The switch is part of the request, not a second one.
    assert control.switch_nonce == 0 and control.program_charge == 0


@pytest.mark.parametrize("selected, left, expected", [
    ("A", (0, 0), "A"), ("C", (0, 0), "C"), ("A", (5, 0), "C"), ("C", (0, 5), "A"),
    ("B", (0, 5), "A"),
])
def test_two_pods_with_the_same_program(selected, left, expected):
    controller, snapshot = started(**carrying(
        pod("A", "Repair", left[0]), pod("B", "Bomb"), pod("C", "Repair", left[1]),
        selected=selected))
    outcome, control = fired(controller, snapshot, program="Repair")
    assert outcome.success and control.program_pod == expected


def test_a_program_is_refused_while_every_pod_with_it_cools_down():
    controller, snapshot = started(**carrying(
        pod("A", "Repair", 12.2), pod("B", "Bomb"), pod("C", "Repair", 17.1)))
    outcome, control = fired(controller, snapshot, program="Repair")
    assert (outcome.success, control.program_nonce) == (False, 0)
    assert outcome.message == "The Repair is cooling down, 13 s left, so this request is dropped."
    assert controller.ready_programs(snapshot) == ["Bomb"]


def cooling(left, *enemies, **fields):
    """The snapshot with this much left of the Laser's cooldown."""
    return scene(*enemies, **{
        **carrying(pod("A", "Laser", left), pod("B", "P Shield"), pod("C", "Bomb")), **fields})


def test_a_program_that_is_nearly_ready_fires_once_it_is():
    controller, _ = started(enemy("a"))
    outcome, control = fired(controller, cooling(6.4, enemy("a")), program="Laser", charge=1)
    assert outcome.success and outcome.message == "The Laser is ready in 7 s and fires then."
    assert control.program_nonce == 0
    controller.observe(cooling(0.1, enemy("a")), 6.3)
    assert controller.control(cooling(0.1, enemy("a")), True).program_nonce == 0
    for now in (6.4, 6.5):  # once
        controller.observe(cooling(0, enemy("a")), now)
        control = controller.control(cooling(0, enemy("a")), True)
        assert (control.program_nonce, control.program, control.program_charge) == (1, "Laser", 1)


def test_another_program_can_fire_while_one_waits():
    controller, _ = started(enemy("a"))
    fired(controller, cooling(5, enemy("a")), program="Laser")
    outcome, control = fired(controller, cooling(4, enemy("a")), program="Bomb")
    assert outcome.success and control.program == "Bomb"
    done = PodFeedback(program_nonce=1, program_status="activated")
    after = cooling(0, enemy("a"), pod_feedback=done)
    controller.program_observed(after, 1)
    controller.observe(after, 5)
    assert controller.control(after, True).program == "Laser"


@pytest.mark.parametrize("mode", ["paused", "menu", "cutscene", "hacking"])
def test_a_program_asked_for_while_play_is_held_fires_when_it_goes_on(mode):
    controller, _ = started(enemy("a"))
    held = cooling(0, mode=mode, capabilities=Capabilities())
    outcome, control = fired(controller, held, program="Laser")
    assert outcome.success and outcome.message.endswith(
        "The Laser fires as soon as play goes on and it is ready.")
    controller.observe(held, 60)
    assert controller.control(held, True).program_nonce == 0
    # Its target can come back a moment later than play does.
    controller.observe(cooling(0), 61)
    controller.observe(cooling(0, enemy("a")), 62)
    assert controller.control(cooling(0, enemy("a")), True).program == "Laser"


@pytest.mark.parametrize("lost", [
    dict(mode="dead", player_hp=0), dict(mode="loading"), dict(scene="elsewhere")])
def test_a_death_or_a_load_drops_a_program_that_waits(lost):
    controller, _ = started(enemy("a"))
    assert fired(controller, cooling(5, enemy("a")), program="Laser")[0].success
    after = cooling(3, enemy("a"), **lost)
    controller.observe(after, 1)
    assert controller.program_observed(after, 1) is None
    after = cooling(0, enemy("a"), scene=after.scene)
    controller.observe(after, 6)
    assert controller.control(after, True).program_nonce == 0


@pytest.mark.parametrize("now, after, reason", [
    (3, scene(enemy("a"), **carrying(pod("A", "Bomb"))), "it is no longer available"),
    (11, cooling(2, enemy("a")), "it was not ready"),
    (11, cooling(0), "no hostile was in range"),
    (11, cooling(0, enemy("a"), capabilities=Capabilities(program=True)),
     "the Pod could not fire a program at that moment"),
])
def test_she_hears_why_a_waiting_program_did_not_fire(now, after, reason):
    controller, _ = started(enemy("a"))
    assert fired(controller, cooling(5, enemy("a")), program="Laser")[0].success
    controller.observe(after, now)
    assert controller.program_observed(after, now) == f"Laser did not fire: {reason}."
    controller.observe(cooling(0, enemy("a")), now + 1)
    assert controller.program_observed(after, now + 1) is None
    assert not controller.program_requested


def test_a_hold_does_not_count_for_a_program_that_waits():
    controller, _ = started(enemy("a"))
    assert fired(controller, cooling(5, enemy("a")), program="Laser")[0].success
    held = cooling(5, mode="cutscene", capabilities=Capabilities())
    controller.observe(held, 1)
    controller.observe(held, 60)
    controller.observe(cooling(0, enemy("a")), 61)
    assert controller.control(cooling(0, enemy("a")), True).program == "Laser"


def test_a_hold_does_not_make_a_long_cooldown_wait():
    controller, _ = started(enemy("a"))
    held = cooling(55, mode="paused", capabilities=Capabilities())
    outcome, _ = fired(controller, held, program="Laser")
    assert not outcome.success
    assert outcome.message == "The Laser is cooling down, 55 s left, so this request is dropped."


def test_a_program_asked_for_in_a_hold_of_a_flight_is_the_flight_units():
    controller, _ = started(enemy("a"))
    flight = scene(mode="flight", program_name="Missile burst", program_ready=True,
                   program_aimed=False, capabilities=Capabilities(fire=True, program=True))
    controller.observe(flight, 1)
    held = cooling(0, mode="paused", capabilities=Capabilities())
    controller.observe(held, 2)
    assert not fired(controller, held, program="Bomb")[0].success
    assert fired(controller, held)[0].success
    controller.observe(flight, 3)
    assert controller.control(flight, True).program == "Missile burst"


@pytest.mark.parametrize("stalled", [False, True])
async def test_a_disconnect_drops_what_waits(stalled):
    bridge = Bridge(human="Vedal")
    for now in (0, 1):
        await bridge.step(now, enemies=[enemy("a")], **carrying(pod("A", "Laser", 5)))
    assert (await bridge.act("pod_program", {"program": "Laser"}))["success"]
    if stalled:  # no snapshot for 1.5 s
        bridge.gateway.fresh = None
    await bridge.reconnect()
    for now in (6, 7):
        await bridge.step(now, enemies=[enemy("a")], **carrying(pod("A", "Laser")))
    assert bridge.gateway.controls[-1].program_nonce == 0


def lines(controller, snapshot, now):
    return list(iter(lambda: controller.program_observed(snapshot, now), None))


def test_she_hears_of_every_program_that_did_not_fire():
    controller, _ = started(enemy("a"))
    held = cooling(0, mode="hacking", capabilities=Capabilities())
    for program in ("Laser", "Bomb"):
        assert fired(controller, held, program=program)[0].success
    after = scene(enemy("a"), **carrying(pod("A", "Slow")))
    controller.observe(after, 1)
    assert lines(controller, after, 1) == [
        "Laser did not fire: it is no longer available.",
        "Bomb did not fire: it is no longer available.",
    ]


def test_programs_that_wait_together_fire_one_after_the_other():
    controller, _ = started(enemy("a"))
    held = cooling(0, mode="paused", capabilities=Capabilities())
    fired(controller, held, program="Laser", charge=2)
    fired(controller, held, program="Bomb")
    ready = cooling(0, enemy("a"))
    # The charge takes longer than the Bomb would wait by itself.
    for tenths in range(1, 80):
        controller.observe(ready, tenths / 10)
        controller.sending(controller.control(ready, True))
    assert controller.program_name == "Laser" and lines(controller, ready, 8) == []
    done = PodFeedback(program_nonce=1, program_status="activated", program_charge=2)
    after = cooling(20, enemy("a"), pod_feedback=done)
    controller.observe(after, 8)
    assert controller.program_observed(after, 8) is None
    controller.observe(after, 8.1)
    assert controller.control(after, True).program == "Bomb"


def test_the_next_program_waits_for_the_answer_about_one_that_was_taken_back():
    controller, _ = started(enemy("a"))
    assert fired(controller, scene(enemy("a"), **carrying(
        pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Bomb", 2))), program="Bomb")[0].success
    ready = scene(enemy("a"), **THREE)
    # The Laser goes first. Its target dies as the Bomb gets ready.
    _, control = fired(controller, scene(enemy("a"), **carrying(
        pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Bomb", 2))), program="Laser")
    controller.sending(control)
    alone = scene(**THREE)
    controller.observe(alone, 2)
    assert controller.control(alone, True).program_nonce == 0
    lost = dict(program_status="rejected", program_reason="target_lost")
    answered = scene(**THREE, pod_feedback=PodFeedback(program_nonce=1, **lost))
    controller.observe(answered, 2.1)
    assert controller.program_observed(answered, 2.1) == "Laser did not fire: the target was lost."
    controller.observe(ready, 2.2)
    assert controller.control(ready, True).program == "Bomb"


REFUSED = dict(program_status="rejected", program_reason="no_activation")


def test_a_program_the_game_did_not_take_is_told_at_once():
    # The adapter has waited for the game already.
    controller, snapshot = started(enemy("a"))
    fired(controller, snapshot, program="Laser", charge=1)
    after = scene(enemy("a"), **THREE, pod_feedback=PodFeedback(program_nonce=1, **REFUSED))
    controller.observe(after, 5.2)
    assert controller.program_observed(after, 5.2) == (
        "Laser did not fire: the game did not respond."
    )
    assert controller.control(after, True).program_nonce == 0


def test_she_reads_why_a_program_was_taken_back():
    controller, snapshot = started(enemy("a"))
    _, control = fired(controller, snapshot, program="Laser")
    controller.sending(control)
    alone = scene(**THREE)
    controller.observe(alone, 0.4)
    assert controller.control(alone, True).program_nonce == 0
    # The adapter only sees that the order no longer holds the request.
    changed = dict(program_status="rejected", program_reason="order_changed")
    after = scene(**THREE, pod_feedback=PodFeedback(program_nonce=1, **changed))
    controller.observe(after, 0.5)
    assert controller.program_observed(after, 0.5) == "Laser did not fire: the target was lost."
    # Another target from her is a changed setting.
    controller, snapshot = started(enemy("a"), enemy("b", distance=20))
    _, control = fired(controller, snapshot, program="Laser")
    controller.sending(control)
    assert controller.execute("pod_target", {"target": "b"}, snapshot).success
    after = scene(enemy("a"), enemy("b", distance=20), **THREE,
                  pod_feedback=PodFeedback(program_nonce=1, **changed))
    controller.observe(after, 0.5)
    assert controller.program_observed(after, 0.5) == (
        "Laser did not fire: the target changed before it fired."
    )


@pytest.mark.parametrize("mode", ["paused", "menu", "cutscene", "hacking"])
@pytest.mark.parametrize("sent, answer", [
    (False, ""), (True, "ownership_lost"), (True, "order_changed")])
def test_a_program_that_a_hold_interrupts_is_asked_for_again(mode, sent, answer):
    controller, _ = started(enemy("a"))
    one_cools = scene(enemy("a"), **carrying(
        pod("A", "Laser"), pod("B", "P Shield", 2), pod("C", "Bomb")))
    _, control = fired(controller, one_cools, program="Bomb", charge=2)
    assert control.program_charge == 1
    if sent:
        controller.sending(control)
    held = cooling(0, mode=mode, capabilities=Capabilities())
    for now in (2, 60):
        controller.observe(held, now)
        assert controller.control(held, True).program_nonce == 0
    ready = scene(enemy("a"), **THREE)
    if sent:
        # The adapter has not said yet that the first one is over.
        controller.observe(ready, 61)
        assert controller.control(ready, True).program_nonce == 0
    over = dict(program_nonce=1, program_status="rejected", program_reason=answer)
    after = scene(enemy("a"), **THREE, **(dict(pod_feedback=PodFeedback(**over)) if sent else {}))
    controller.observe(after, 61.1)
    assert lines(controller, after, 61.1) == []
    controller.observe(after, 61.2)
    control = controller.control(after, True)
    # With the charge she wanted, not the one that the Pods allowed the first time.
    assert (control.program_nonce, control.program, control.program_charge) == (2, "Bomb", 2)


def test_a_program_that_fired_just_before_the_hold_is_not_asked_for_again():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb")[1])
    done = PodFeedback(program_nonce=1, program_status="activated")
    held = cooling(0, mode="paused", capabilities=Capabilities(), pod_feedback=done)
    controller.observe(held, 1)
    assert lines(controller, held, 1) == []
    for now in (2, 3):
        controller.observe(snapshot, now)
        assert controller.control(snapshot, True).program_nonce == 0


def test_the_adapter_can_notice_a_hold_before_a_snapshot_shows_it():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb")[1])
    lost = PodFeedback(
        program_nonce=1, program_status="rejected", program_reason="ownership_lost")
    after = scene(enemy("a"), **THREE, pod_feedback=lost)
    controller.observe(after, 1)
    assert lines(controller, after, 1) == []
    controller.observe(after, 1.1)
    assert controller.control(after, True).program_nonce == 2


def test_an_interrupted_program_is_forgotten_when_neuro_disconnects():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb")[1])
    controller.observe(cooling(0, mode="paused", capabilities=Capabilities()), 1)
    controller.forget_due()
    lost = PodFeedback(
        program_nonce=1, program_status="rejected", program_reason="order_changed")
    after = scene(enemy("a"), **THREE, pod_feedback=lost)
    for now in (2, 3):
        controller.observe(after, now)
        lines(controller, after, now)
        assert controller.control(after, True).program_nonce == 0


def rejected(nonce, reason):
    return dict(pod_feedback=PodFeedback(
        program_nonce=nonce, program_status="rejected", program_reason=reason))


def step(controller, now, **fields):
    """One pass of the bridge: what she reads, and the control that goes to the adapter."""
    snapshot = scene(**{"enemies": [enemy("a")], **THREE, **fields})
    controller.observe(snapshot, now)
    read = lines(controller, snapshot, now)
    control = controller.control(snapshot, True)
    controller.sending(control)
    return read, control


@pytest.mark.parametrize("pauses", [False, True])
def test_a_program_that_is_interrupted_again_and_again_ends_with_a_line(pauses):
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb", charge=2)[1])
    read, nonces, now = [], {1}, 0.0
    for _ in range(100):
        now += 0.1
        nonce = max(nonces)
        if pauses:
            step(controller, now, mode="paused", capabilities=Capabilities())
            now += 0.1
        told, control = step(controller, now, **rejected(nonce, "ownership_lost"))
        read += told
        nonces |= {control.program_nonce}
    assert nonces == {0, 1, 2, 3, 4}  # asked for again three times
    assert read == ["Bomb did not fire: the game paused or the Pod was unavailable."]


def test_a_program_the_adapter_never_looked_at_is_asked_for_again_after_a_hold():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb", charge=2)[1])
    for now in (0.1, 30):
        step(controller, now, mode="paused", capabilities=Capabilities())
    asked = {}
    for tenth in range(301, 320):
        read, control = step(controller, tenth / 10)
        assert read == []
        asked[control.program_nonce] = control.program_charge
    assert asked == {0: 0, 2: 2}


def test_a_program_the_adapter_never_looked_at_is_reported():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Laser")[1])
    read = []
    for tenth in range(1, 30):
        read += step(controller, tenth / 10, enemies=[])[0]
    assert read == ["Laser did not fire: the target was lost."]


async def test_a_program_is_not_asked_for_again_after_neuro_was_away():
    bridge = Bridge(human="Vedal")
    play = dict(**THREE, capabilities=FULL)
    await bridge.step(0, **play)
    assert (await bridge.act("pod_program", {"program": "Bomb"}))["success"]
    await bridge.step(0.1, **play)
    nonce = bridge.gateway.controls[-1].program_nonce
    assert nonce
    bridge.gateway.fresh = None  # the game stutters as she disconnects
    await bridge.reconnect()
    for tenth in range(20, 50):
        await bridge.step(tenth / 10, **play, **rejected(nonce, "ownership_lost"))
        assert bridge.gateway.controls[-1].program_nonce == 0


def test_a_request_right_after_one_was_taken_back_waits_for_the_answer():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Laser")[1])
    alone = scene(**THREE)
    controller.observe(alone, 0.4)
    outcome, control = fired(controller, alone, program="Bomb", charge=1)
    assert outcome.success and outcome.message.startswith("Firing the Bomb from Pod C.")
    assert control.program_nonce == 0
    changed = PodFeedback(program_nonce=1, program_status="rejected",
                          program_reason="order_changed")
    after = scene(**THREE, pod_feedback=changed)
    controller.observe(after, 0.5)
    assert lines(controller, after, 0.5) == ["Laser did not fire: the target was lost."]
    controller.observe(after, 0.6)
    control = controller.control(after, True)
    assert (control.program_nonce, control.program, control.program_charge) == (2, "Bomb", 1)


@pytest.mark.parametrize("args, message", [
    ({}, "Give program as one of these: Laser, P Shield, Bomb."),
    ({"program": "Repair"}, "Give program as one of these: Laser, P Shield, Bomb."),
    ({"program": 3}, "Give program as one of these: Laser, P Shield, Bomb."),
    ({"program": "Bomb", "target": "x"}, "Give program as one of these: Laser, P Shield, Bomb."),
    ({"program": "Bomb", "charge": 3}, "Give charge as 0, 1 or 2."),
    ({"program": "Bomb", "charge": True}, "Give charge as 0, 1 or 2."),
])
def test_wrong_parameters_are_refused(args, message):
    controller, snapshot = started()
    outcome, control = fired(controller, snapshot, **args)
    assert (outcome.success, outcome.message, control.program_nonce) == (False, message, 0)


def test_the_only_program_needs_no_name():
    controller, snapshot = started(**carrying(pod("A", ""), pod("B", "Repair")))
    outcome, control = fired(controller, snapshot)
    assert outcome.success and (control.program_pod, control.program) == ("B", "Repair")


@pytest.mark.parametrize("change", [
    # The menu gives Pod B another program, moves the program to another Pod, or the
    # android boards a flight unit, where the button fires the missile burst.
    carrying(pod("A", "Laser"), pod("B", "Slow"), pod("C", "Bomb")),
    carrying(pod("A", "P Shield"), pod("B", "Laser"), pod("C", "Bomb")),
    dict(mode="flight", program_name="Missile burst", program_ready=True, program_aimed=False,
         capabilities=Capabilities(fire=True, program=True)),
])
@pytest.mark.parametrize("sent", [False, True])
def test_no_other_program_fires_in_place_of_the_one_she_named(change, sent):
    controller, snapshot = started()
    _, control = fired(controller, snapshot, program="P Shield")
    if sent:
        controller.sending(control)
    later = scene(**{**THREE, **change})
    controller.observe(later, 1)
    assert controller.control(later, True).program_nonce == 0
    line = controller.program_observed(later)
    # The adapter answers for a request that it was given.
    assert line == (None if sent else "P Shield did not fire: it is no longer available.")


def test_another_selected_pod_does_not_change_the_request():
    controller, snapshot = started()
    fired(controller, snapshot, program="P Shield")
    later = scene(**{**THREE, "pod": "C", "program_name": "Bomb"})
    controller.observe(later, 1)
    control = controller.control(later, True)
    assert (control.program_nonce, control.program_pod, control.program) == (1, "B", "P Shield")


def test_a_second_program_waits_for_the_first():
    controller, snapshot = started()
    fired(controller, snapshot, program="P Shield")
    outcome, control = fired(controller, snapshot, program="Bomb")
    assert not outcome.success and control.program == "P Shield"
    assert outcome.message == "The P Shield is still on its way. One program at a time."


# The charge -----------------------------------------------------------------


@pytest.mark.parametrize("asked, left, level, words", [
    (1, (0, 0), 1, "charges with one more Pod first, for about 2 s"),
    (2, (0, 0), 2, "charges with two more Pods first, for about 4 s"),
    (2, (0, 9), 1, "charges with one more Pod first"),
    (2, (9, 9), 0, "No other Pod is off cooldown"),
])
def test_a_charge_takes_the_pods_that_are_off_cooldown(asked, left, level, words):
    controller, snapshot = started(**carrying(
        pod("A", "Repair"), pod("B", "Bomb", left[0]), pod("C", "Slow", left[1])))
    outcome, control = fired(controller, snapshot, program="Repair", charge=asked)
    assert outcome.success and words in outcome.message and control.program_charge == level


def test_the_scanner_fires_without_a_charge():
    controller, snapshot = started(**carrying(pod("A", "Scanner"), pod("B", "Bomb")))
    outcome, control = fired(controller, snapshot, program="Scanner", charge=1)
    assert outcome.success and "without a charge" in outcome.message
    assert control.program_charge == 0


@pytest.mark.parametrize("charge", [0, 2])
def test_a_new_target_takes_a_charged_laser_along_and_drops_an_uncharged_one(charge):
    # No snapshot has said yet that the adapter has begun: it may have.
    controller, snapshot = started(enemy("a", distance=5), enemy("b", distance=9))
    outcome, control = fired(controller, snapshot, program="Laser", charge=charge)
    assert outcome.success and control.target == "a"
    controller.sending(control)
    assert controller.execute("pod_target", {"target": "b"}, snapshot).success
    control = controller.control(snapshot, True)
    assert (control.target, control.program_nonce) == ("b", int(charge > 0))
    # Without any target it still goes off, at where the last one was.
    alone = snapshot.model_copy(update={"enemies": []})
    controller.observe(alone, 1)
    assert controller.control(alone, True).program_nonce == int(charge > 0)


# Which programs she can aim -------------------------------------------------


def test_a_laser_that_cannot_be_aimed_is_not_offered():
    controller, snapshot = started(
        enemy("a"), capabilities=FULL.model_copy(update={"laser": False}))
    offered = {a["name"]: a for a in actions(FULL, loadout(snapshot))}
    programs = offered["pod_program"]["schema"]["properties"]["program"]["enum"]
    assert programs == ["P Shield", "Bomb"]
    assert not fired(controller, snapshot, program="Laser")[0].success


def test_the_laser_is_aimed_from_a_pod_whose_gun_is_not():
    shared = FULL.model_copy(update={"independent_target": False})
    controller, snapshot = started(enemy("a"), capabilities=shared, pod="B")
    assert controller.control(snapshot, True).target is None
    outcome, control = fired(controller, snapshot, program="Laser")
    assert outcome.success and (control.program_pod, control.target) == ("A", "a")


# The switch -----------------------------------------------------------------


def answered(controller, status, reason="", selected="A", at=1.0):
    snapshot = scene(**{**THREE, "pod": selected}, pod_feedback=PodFeedback(
        switch_nonce=controller.switch_nonce, switch_status=status, switch_reason=reason))
    controller.observe(snapshot, at)
    return snapshot


def test_a_switch_is_requested_until_the_game_has_done_it():
    controller, snapshot = started()
    outcome = controller.execute("pod_switch", {"pod": "c"}, snapshot)
    assert outcome.success and outcome.message == (
        "Selecting Pod C (missile launcher). You hear back only if the game does not switch.")
    for status in ("idle", "queued"):
        control = controller.control(answered(controller, status), True)
        assert (control.switch_nonce, control.switch_pod) == (1, "C")
    done = answered(controller, "activated", selected="C")
    assert controller.control(done, True).switch_nonce == 0
    assert controller.switch_observed() is None and controller.pod_by_neuro


def test_a_switch_the_game_refuses_is_reported_once():
    controller, snapshot = started()
    controller.execute("pod_switch", {"pod": "B"}, snapshot)
    refused = answered(controller, "rejected", "switch_failed")
    assert controller.control(refused, True).switch_nonce == 0
    assert controller.switch_observed() == (
        "Pod B was not selected: the game did not switch Pods, which it refuses while Vedal "
        "holds lock-on and in some story scenes.")
    assert controller.switch_observed() is None


def test_a_switch_to_the_selected_pod_succeeds_and_says_so():
    controller, snapshot = started()
    outcome = controller.execute("pod_switch", {"pod": "A"}, snapshot)
    assert outcome.success and outcome.message == (
        "Pod A (gatling gun) is already the selected Pod.")
    assert controller.control(snapshot, True).switch_nonce == 0


def test_a_switch_is_refused_for_a_pod_that_is_not_there():
    controller, snapshot = started(**carrying(pod("A", "Laser"), pod("B", "Bomb")))
    for args in ({"pod": "C"}, {}, {"pod": None}, {"pod": "B", "x": 1}):
        outcome = controller.execute("pod_switch", args, snapshot)
        assert (outcome.success, outcome.message) == (False, "Give pod as one of these: A, B.")
    controller, alone = started(**carrying(pod("A", "Laser")))
    assert not controller.execute("pod_switch", {"pod": "A"}, alone).success


def test_a_switch_that_a_pause_interrupts_is_asked_for_again():
    controller, snapshot = started()
    controller.execute("pod_switch", {"pod": "B"}, snapshot)
    controller.control(snapshot, True)
    paused = scene(**THREE, mode="paused")
    controller.observe(paused, 1)
    assert controller.control(paused, True).switch_nonce == 0
    controller.observe(snapshot, 2)
    control = controller.control(snapshot, True)
    assert (control.switch_nonce, control.switch_pod) == (2, "B")
    assert controller.switch_observed() is None


@pytest.mark.parametrize("mode", ["paused", "menu", "cutscene", "hacking"])
def test_a_switch_asked_for_while_play_is_held_waits_for_play(mode):
    controller, snapshot = started()
    held = scene(**THREE, mode=mode, capabilities=Capabilities())
    controller.observe(held, 1)
    outcome = controller.execute("pod_switch", {"pod": "B"}, held)
    assert outcome.success
    assert outcome.message.endswith("Pod B (laser beam) is selected as soon as play goes on.")
    assert controller.control(held, True).switch_nonce == 0
    controller.observe(snapshot, 2)
    assert controller.control(snapshot, True).switch_pod == "B"


def waiting_switch(target=None, wanted="B"):
    """A controller with a pod_switch from a pause, and the scene as it is in play."""
    controller, playing = started(enemy("a"))
    paused = scene(enemy("a"), **THREE, mode="paused")
    if target:
        controller.execute("pod_target", {"target": target}, playing)
    controller.observe(paused, 1)
    assert controller.execute("pod_switch", {"pod": wanted}, paused).success
    return controller, playing


@pytest.mark.parametrize("target", [None, "bullets"])
@pytest.mark.parametrize("lost", [dict(mode="loading"), dict(mode="dead"), dict(scene="0x2002")])
def test_a_load_or_a_death_drops_a_switch_that_waits(lost, target):
    controller, playing = waiting_switch(target)
    controller.observe(scene(enemy("a"), **{**THREE, "mode": "paused", **lost}), 2)
    after = scene(enemy("a"), **THREE, scene=lost.get("scene", playing.scene))
    controller.observe(after, 3)
    assert controller.control(after, True).switch_nonce == 0
    assert controller.switch_observed() is None


@pytest.mark.parametrize("target", [None, "bullets"])
@pytest.mark.parametrize("stalled", [False, True])
async def test_a_disconnect_drops_a_switch_that_waits(stalled, target):
    bridge = Bridge()
    await bridge.step(0, **THREE)
    if target:
        await bridge.act("pod_target", {"target": target})
    await bridge.step(1, **THREE, mode="paused")
    assert (await bridge.act("pod_switch", {"pod": "B"}))["success"]
    if stalled:  # no fresh snapshot, so no last control either
        bridge.gateway.fresh = None
    await bridge.reconnect()
    await bridge.step(2, **THREE)
    assert bridge.gateway.controls[-1].switch_nonce == 0


def test_a_load_keeps_the_pod_that_the_rule_bullets_needs():
    fields = carrying(pod("A", "Laser"), pod("B", "P Shield"), selected="B")
    controller, playing = started(enemy("a"), **fields)
    controller.observe(scene(enemy("a"), **fields, mode="paused"), 1)
    controller.execute("pod_target", {"target": "bullets"},
                       scene(enemy("a"), **fields, mode="paused"))
    controller.observe(scene(**fields, mode="loading"), 2)
    controller.observe(playing, 3)
    assert controller.control(playing, True).switch_pod == "A"


def test_a_switch_that_waits_is_given_up_in_a_flight_unit():
    controller, playing = waiting_switch()
    flight = scene(mode="flight")
    controller.observe(flight, 2)
    controller.control(flight, True)
    assert controller.switch_observed() == "Pod B was not selected: it is no longer available."
    controller.observe(playing, 3)
    assert controller.control(playing, True).switch_nonce == 0


def test_a_switch_that_waits_is_told_when_only_one_pod_is_left():
    controller, _ = waiting_switch()
    alone = scene(enemy("a"), **carrying(pod("A", "Laser")))
    controller.observe(alone, 2)
    assert controller.control(alone, True).switch_nonce == 0
    assert controller.switch_observed() == (
        "Pod B was not selected: the android no longer carries it."
    )


def test_another_rule_does_not_drop_a_switch_that_waits():
    fields = {**THREE, "pod": "B"}
    controller, playing = started(enemy("a"), **fields)
    paused = scene(enemy("a"), **fields, mode="paused")
    controller.observe(paused, 1)
    controller.execute("pod_target", {"target": "bullets"}, paused)
    controller.execute("pod_switch", {"pod": "A"}, paused)
    controller.execute("pod_target", {"target": "locked"}, paused)
    controller.observe(playing, 2)
    assert controller.control(playing, True).switch_pod == "A"


def test_a_switch_is_refused_while_the_game_loads():
    controller, _ = started()
    loading = scene(**THREE, mode="loading")
    controller.observe(loading, 1)
    outcome = controller.execute("pod_switch", {"pod": "B"}, loading)
    assert (outcome.success, outcome.message) == (False, "Not now: the game is loading.")


def test_the_rule_bullets_selects_the_pod_that_can_shoot_them():
    fields = carrying(pod("A", "Laser"), pod("B", "P Shield"), selected="B")
    controller, snapshot = started(enemy("a"), **fields)
    outcome = controller.execute("pod_target", {"target": "bullets"}, snapshot)
    assert outcome.success and outcome.message.endswith("Pod A becomes the selected Pod.")
    assert controller.control(snapshot, True).switch_pod == "A"
    assert "Only Pod A" not in Narrator(WorldTracker()).gun_line(snapshot, controller)
    # With Pod A selected there is nothing to switch.
    controller, snapshot = started(enemy("a"))
    controller.execute("pod_target", {"target": "bullets"}, snapshot)
    assert controller.control(snapshot, True).switch_nonce == 0


def test_the_rule_bullets_gets_its_pod_after_a_pause_and_after_an_earlier_request():
    fields = carrying(pod("A", "Laser"), pod("B", "P Shield"), selected="B")
    controller, playing = started(enemy("a"), **fields)
    paused = scene(enemy("a"), **fields, mode="paused")
    controller.observe(paused, 1)
    outcome = controller.execute("pod_target", {"target": "bullets"}, paused)
    assert outcome.message.endswith("Pod A becomes the selected Pod.")
    assert controller.control(paused, True).switch_nonce == 0
    controller.observe(playing, 2)
    assert controller.control(playing, True).switch_pod == "A"

    for name, args in (("pod_switch", {"pod": "B"}), ("pod_program", {"program": "P Shield"})):
        controller, playing = started(enemy("a"))
        controller.execute(name, args, playing)
        outcome = controller.execute("pod_target", {"target": "bullets"}, playing)
        assert outcome.message.endswith("Pod A becomes the selected Pod.")
        assert controller.control(playing, True).switch_pod == "A"

    # A later choice of hers stands.
    controller.execute("pod_target", {"target": "bullets"}, playing)
    controller.execute("pod_switch", {"pod": "C"}, playing)
    assert controller.control(playing, True).switch_pod == "C"


def test_the_gun_line_says_when_the_selected_pod_cannot_shoot_bullets():
    controller, snapshot = started(enemy("a"))
    controller.execute("pod_target", {"target": "bullets"}, snapshot)
    other = scene(enemy("a"), **{**THREE, "pod": "C"})
    controller.observe(other, 1)
    line = Narrator(WorldTracker()).gun_line(other, controller)
    assert line == "Gun on, rule: bullets. Only Pod A can shoot bullets down."


def test_the_games_own_switch_after_hers_is_not_hers():
    controller, snapshot = started()
    fired(controller, snapshot, program="P Shield")
    done = PodFeedback(program_nonce=1, program_status="activated")
    now = scene(**{**THREE, "pod": "B"}, pod_feedback=done)
    controller.observe(now, 1)
    controller.program_observed(now)
    assert controller.pod_by_neuro
    controller.observe(scene(**{**THREE, "pod": "C"}, pod_feedback=done), 1.2)
    assert not controller.pod_by_neuro
    # A request that has long been answered does not claim a later switch.
    controller.execute("pod_switch", {"pod": "A"}, now)
    answered(controller, "activated", selected="C", at=2)
    controller.observe(scene(**{**THREE, "pod": "C"}), 2 + 2 * SWITCH_GRACE_SECONDS)
    controller.observe(scene(**{**THREE, "pod": "A"}), 3 + 2 * SWITCH_GRACE_SECONDS)
    assert not controller.pod_by_neuro


# Registration ---------------------------------------------------------------


def registered(carried, **options):
    return {a["name"]: a for a in actions(FULL, carried, human="Vedal", **options)}


def test_the_actions_offer_what_the_android_carries():
    offered = registered(loadout(scene(**THREE)))
    program, switch = offered["pod_program"], offered["pod_switch"]
    assert program["schema"]["properties"] == {
        "program": {"type": "string", "enum": ["Laser", "P Shield", "Bomb"]},
        "charge": {"type": "integer", "enum": [0, 1, 2]},
    }
    assert program["schema"]["required"] == ["program"]
    assert switch["schema"]["properties"]["pod"]["enum"] == ["A", "B", "C"]
    assert "- P Shield (Pod B): " in program["description"]
    assert "Vedal's lock-on target" in program["description"]
    assert "A (gatling gun), B (laser beam), C (missile launcher)" in switch["description"]
    # Only what is equipped is described.
    assert "Scanner" not in program["description"]


def test_one_pod_has_neither_a_switch_nor_a_charge():
    offered = registered(loadout(scene(**carrying(pod("A", "Laser")))))
    assert "pod_switch" not in offered
    assert list(offered["pod_program"]["schema"]["properties"]) == ["program"]
    assert offered["pod_program"]["schema"]["required"] == []


def test_two_pods_with_one_program_are_one_choice():
    offered = registered(loadout(scene(**carrying(pod("A", "Repair"), pod("C", "Repair")))))
    schema = offered["pod_program"]["schema"]
    assert schema["properties"]["program"]["enum"] == ["Repair"] and schema["required"] == []
    assert schema["properties"]["charge"]["enum"] == [0, 1]
    assert "- Repair (Pod A, C): " in offered["pod_program"]["description"]


def test_no_program_and_flight():
    empty = loadout(scene(**carrying(pod("A", ""), pod("B", ""))))
    assert "pod_program" not in registered(empty) and "pod_switch" in registered(empty)
    flight = registered(Loadout(flight=True))
    assert "schema" not in flight["pod_program"] and "pod_switch" not in flight


@pytest.mark.parametrize("program", ["Mirage", "Wave", "Wire", "Missile"])
def test_a_program_that_moves_the_android_says_so(program):
    assert "Moves the android." in TEXT[f"actions.program.{program}"]


async def test_a_new_loadout_registers_the_program_action_again():
    bridge = Bridge(human="Vedal")
    fresh = dict(capabilities=FULL)

    def last(command="actions/register"):
        return bridge.socket.commands(command)[-1]["data"]["actions"]

    await bridge.step(0, **THREE, **fresh)
    before = len(bridge.socket.commands("actions/register"))
    # Nothing changes with a cooldown, another selected Pod or a menu.
    await bridge.step(1, **{**THREE, **carrying(
        pod("A", "Laser", 9), pod("B", "P Shield"), pod("C", "Bomb"), selected="B")}, **fresh)
    await bridge.step(2, mode="menu", capabilities=Capabilities(dialogue=True), pods=None)
    assert len(bridge.socket.commands("actions/register")) == before
    await bridge.step(3, **carrying(pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Slow")),
                      **fresh)
    assert [a["name"] for a in last()] == ["pod_program"]
    assert last()[0]["schema"]["properties"]["program"]["enum"] == ["Laser", "P Shield", "Slow"]
    await bridge.step(4, **carrying(pod("A", "Laser")), **fresh)
    names = [a["name"] for a in bridge.session.registered]
    assert "pod_program" in names and "pod_switch" not in names


# What she is told -----------------------------------------------------------


async def told(bridge, start, end, **fields):
    """The messages that arrive while the game stays like this."""
    seen = len(bridge.sent())
    for tenth in range(int(start * 10), int(end * 10)):
        await bridge.step(tenth / 10, **fields)
    return "\n".join(text for text, _ in bridge.sent(seen))


async def test_the_status_and_the_card_list_every_pod():
    bridge = Bridge(human="Vedal")
    fields = carrying(pod("A", "Laser"), pod("B", "P Shield", 11.4), pod("C", ""), selected="B")
    await told(bridge, 0, 2, **fields)
    lines = [
        "Selected Pod: B (laser beam), P Shield ready in 12 s.",
        "Pod A (gatling gun), Laser ready.",
        "Pod C (missile launcher), no program.",
    ]
    assert "\n".join(lines) in (await bridge.act("pod_status"))["message"]
    card = next(text for text, _ in bridge.sent() if text.startswith("Pod status."))
    assert " ".join(lines) in card and len(card) < CARD_LIMIT


async def test_the_longest_card_with_three_pods_stays_short():
    bridge = Bridge(human="Vedal")
    long = enemy("a", name="Medium Biped Goliath Construction", hostile=False)
    fields = dict(enemies=[long], **carrying(
        pod("A", "P Shield", 120), pod("B", "M Shield", 120), pod("C", "Scanner", 120)))
    await bridge.step(0, **fields)
    assert (await bridge.act(
        "pod_target", {"target": "medium-biped-goliath-construction-1"}))["success"]
    bridge.session.narrator.card_at = -1e9  # the last one was long ago
    bridge.session.narrator.card_actions = ()
    await bridge.step(1, **fields)
    card = next(text for text, _ in bridge.sent() if "Your actions:" in text)
    assert card.count("ready in 120 s") == 3 and card.endswith("pod_light.")
    assert "pod_switch" in card and len(card) < CARD_LIMIT


async def test_a_crowd_does_not_push_out_the_lines_about_the_pods():
    bridge = Bridge(human="Vedal")
    crowd = [enemy(f"e{i}", name=f"Medium Biped Number {i}", distance=i + 1) for i in range(30)]
    await bridge.step(0, enemies=crowd, objective="x" * 170, **THREE)
    message = (await bridge.act("pod_status"))["message"]
    assert "Pod C (missile launcher), Bomb ready." in message and len(message) <= MESSAGE_LIMIT


async def test_a_result_during_a_program_says_what_else_is_ready():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, enemies=[enemy("a")], **THREE)
    result = await bridge.act("pod_program", {"program": "Laser"})
    assert result["success"] and result["message"] == (
        "Firing the Laser from Pod A at Small Stubby [small-stubby-1]."
    )
    assert (await bridge.act("pod_light", {"on": True}))["message"] == (
        "Pod light on. Gun off, rule: locked. "
        "Other programs: P Shield ready (Pod B), Bomb ready (Pod C)."
    )


async def test_programs_that_come_back_are_named_with_their_pod():
    bridge = Bridge(human="Vedal")
    fight = dict(enemies=[enemy("a", attacking_player=True)])
    cooling = carrying(pod("A", "Laser", 9), pod("B", "P Shield", 9), pod("C", "Bomb"))
    await told(bridge, 0, 10, **fight, **cooling)
    text = await told(bridge, 10, 18, **fight, **THREE)
    assert text == "Ready again: Laser (Pod A), P Shield (Pod B)."


async def test_a_switch_of_the_game_is_told_as_the_games_and_hers_is_not():
    bridge = Bridge(human="Vedal")
    await told(bridge, 0, 3, **THREE)
    assert (await bridge.act("pod_switch", {"pod": "B"}))["success"]
    done = PodFeedback(switch_nonce=1, switch_status="activated")
    assert await told(bridge, 3, 8, **{**THREE, "pod": "B"}, pod_feedback=done) == ""
    # Back to the Pod that was out before hers.
    text = await told(bridge, 8, 13, **THREE, pod_feedback=done)
    assert text == "The game switched Pods. The selected Pod is now Pod A (gatling gun)."


async def test_a_switch_and_a_program_that_switches_back_are_both_hers():
    bridge = Bridge(human="Vedal")
    fight = dict(enemies=[enemy("a")])
    await told(bridge, 0, 3, **fight, **THREE)
    assert (await bridge.act("pod_switch", {"pod": "C"}))["success"]
    assert (await bridge.act("pod_program", {"program": "Laser"}))["success"]
    seen = len(bridge.sent())
    switched = dict(switch_nonce=1, switch_status="activated", program_nonce=1)
    await told(bridge, 3, 4, **fight, **{**THREE, "pod": "C"},
               pod_feedback=PodFeedback(**switched, program_status="queued"))
    await told(bridge, 4, 8, **fight, **THREE,
               pod_feedback=PodFeedback(**switched, program_status="activated"))
    assert not any("switched Pods" in text for text, _ in bridge.sent(seen))


async def test_a_pod_that_only_waited_for_a_charge_is_not_ready_again():
    bridge = Bridge(human="Vedal")
    fight = dict(enemies=[enemy("a", attacking_player=True)])
    await told(bridge, 0, 10, **fight, **THREE)
    busy = carrying(*(pod(row.pod, row.program, ready=False) for row in THREE["pods"]))
    assert await told(bridge, 10, 14, **fight, **busy) == ""
    assert await told(bridge, 14, 20, **fight, **THREE) == ""


async def test_the_pods_of_a_closed_game_are_forgotten():
    bridge = Bridge(human="Vedal")
    await told(bridge, 0, 2, **THREE)
    await bridge.step(2 + ADAPTER_GONE_SECONDS, gone=True)
    # The next game's first snapshot does not know its Pod's program yet.
    unread = PodState(pod="A", program=None, cooldown_left=None, ready=False)
    await bridge.step(20 + ADAPTER_GONE_SECONDS, pods=[unread], pod="A")
    names = [action["name"] for action in bridge.session.registered]
    assert "pod_fire" in names and "pod_switch" not in names


async def test_a_switch_that_fails_is_told():
    bridge = Bridge(human="Vedal")
    await told(bridge, 0, 3, **THREE)
    await bridge.act("pod_switch", {"pod": "B"})
    refused = PodFeedback(switch_nonce=1, switch_status="rejected", switch_reason="switch_failed")
    assert (await told(bridge, 3, 6, **THREE, pod_feedback=refused)).startswith(
        "Pod B was not selected: ")


async def test_a_critical_moment_offers_a_program_on_any_pod():
    bridge = Bridge(human="Vedal")
    fields = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
    fields |= carrying(pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Repair"))
    for tenth in range(20):
        await bridge.step(tenth / 10, **fields)
    force = bridge.forces()[0]
    assert "Ready to use: P Shield, Repair." in force["query"]
    assert force["action_names"] == ["pod_program", "pod_stand_by"]


# The simulator --------------------------------------------------------------


class Game:
    """The simulator on a clock the test sets."""

    def __init__(self, monkeypatch, loadout):
        self.now = 100.0
        monkeypatch.setattr("neur_automata.simulator.time.monotonic", lambda: self.now)
        self.simulator = Simulator()
        self.simulator.loadout = loadout
        self.revision = 0

    def send(self, seconds=0.1, **fields):
        for _ in range(round(seconds * 10)):
            snapshot = self.simulator.snapshot()
            self.revision += 1
            assert self.simulator.apply(Control(
                session=snapshot.session, based_on_seq=snapshot.seq, revision=self.revision,
                takeover=True, target="machine-2", **fields))
            self.now += 0.1
            self.simulator.step(0.1, self.now)
        return self.simulator.snapshot()


def test_the_simulator_charges_over_time_and_cools_every_pod_that_took_part(monkeypatch):
    game = Game(monkeypatch, {"A": "Laser", "B": "Slow", "C": "Bomb"})
    request = dict(program_nonce=1, program_pod="C", program="Bomb", program_charge=1)
    charging = game.send(CHARGE_SECONDS / 2, **request)
    assert charging.pod == "C" and charging.pod_feedback.program_status == "charging"
    assert not any(row.ready for row in charging.pods)
    done = game.send(CHARGE_SECONDS, **request)
    assert (done.pod_feedback.program_status, done.pod_feedback.program_charge) == ("activated", 1)
    left = {row.pod: row.cooldown_left for row in done.pods}
    assert left["A"] == left["C"] > COOLDOWN_SECONDS and left["B"] == 0
    assert game.simulator.programs == 1


def test_the_simulator_switches_refuses_and_switches_by_itself(monkeypatch):
    game = Game(monkeypatch, {"A": "Laser", "B": "P Shield", "C": "Repair"})
    assert game.send(switch_nonce=1, switch_pod="C").pod == "C"
    game.simulator.refuses_switches = True
    refused = game.send(switch_nonce=2, switch_pod="A")
    assert refused.pod == "C" and refused.pod_feedback.switch_reason == "switch_failed"
    game.simulator.refuses_switches = False
    hp = refused.player_hp
    healed = game.send(program_nonce=1, program_pod="C", program="Repair")
    # The Pod is put away after a Repair, and another one comes out.
    assert healed.player_hp > hp and healed.pod == "A"
    wrong = game.send(program_nonce=2, program_pod="B", program="Slow")
    assert wrong.pod_feedback.program_reason == "program_changed"
