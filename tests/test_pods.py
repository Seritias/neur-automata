"""Several Pods: choosing one, firing the program of any, and charging."""

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.context import Narrator
from neur_automata.controller import SWITCH_GRACE_SECONDS, Controller
from neur_automata.models import Capabilities, PodFeedback, PodState
from neur_automata.neuro import actions
from neur_automata.world import WorldTracker, loadout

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
    controller = Controller(human="Vedal", program_kit=False)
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


def cooling(left, *enemies, **fields):
    """The snapshot with this much left of the Laser's cooldown."""
    return scene(*enemies, **{
        **carrying(pod("A", "Laser", left), pod("B", "P Shield"), pod("C", "Bomb")), **fields})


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


def test_a_death_or_a_load_drops_a_program_that_waits():
    lost = dict(mode="loading")
    controller, _ = started(enemy("a"))
    assert fired(controller, cooling(5, enemy("a")), program="Laser")[0].success
    after = cooling(3, enemy("a"), **lost)
    controller.observe(after, 1)
    # It waited, so she would go on expecting it.
    assert controller.program_observed(after, 1).message == (
        "Laser did not fire: the game loaded, or 2B went down.")
    assert controller.program_observed(after, 1) is None
    after = cooling(0, enemy("a"), scene=after.scene)
    controller.observe(after, 6)
    assert controller.control(after, True).program_nonce == 0


@pytest.mark.parametrize("chosen, line", [
    ("B", "Pod B was not selected: the game loaded, or 2B went down."),
    ("A", None),  # the one that the game selects after a load
])
def test_she_hears_that_a_pod_that_waited_is_not_selected_after_a_load(chosen, line):
    controller, _ = started(**THREE | dict(pod="C"))
    paused = scene(**THREE | dict(pod="C"), mode="paused")
    controller.observe(paused, 1)
    assert controller.execute("pod_switch", {"pod": chosen}, paused).success
    controller.observe(scene(**THREE, mode="loading"), 2)
    assert controller.switch_observed() == line
    after = scene(**THREE, scene="player-2")
    controller.observe(after, 3)
    assert controller.control(after, True).switch_nonce == 0


@pytest.mark.parametrize("now, after, reason", [
    (31, cooling(0), "no hostile came into the Pod's line of sight in time"),
    (11, cooling(0, enemy("a"), capabilities=Capabilities(program=True)),
     "the Pod could not fire a program at that moment"),
])
def test_she_hears_why_a_waiting_program_did_not_fire(now, after, reason):
    controller, _ = started(enemy("a"))
    assert fired(controller, cooling(5, enemy("a")), program="Laser")[0].success
    controller.observe(after, now)
    assert controller.program_observed(after, now).message == f"Laser did not fire: {reason}."
    controller.observe(cooling(0, enemy("a")), now + 1)
    assert controller.program_observed(after, now + 1) is None
    assert not controller.program_requested


def lines(controller, snapshot, now):
    return [failed.message for failed in iter(
        lambda: controller.program_observed(snapshot, now), None)]


@pytest.mark.parametrize("fields, reason", [
    (carrying(pod("A", "Slow")), "it is no longer available"),
    (THREE | dict(player="9S"), "the android changed before that"),
])
def test_she_hears_of_every_program_that_did_not_fire(fields, reason):
    controller, _ = started(enemy("a"))
    held = cooling(0, mode="hacking", capabilities=Capabilities())
    for program in ("Laser", "Bomb"):
        assert fired(controller, held, program=program)[0].success
    after = scene(enemy("a"), **fields)
    controller.observe(after, 1)
    assert lines(controller, after, 1) == [
        f"Laser did not fire: {reason}.", f"Bomb did not fire: {reason}."]


@pytest.mark.parametrize("left, again", [(0, " It is available again."), (9, "")])
async def test_a_program_that_ended_with_a_change_of_the_android_is_available_again(left, again):
    bridge = Bridge(human="Vedal")
    fields = dict(enemies=[enemy("a")], **THREE)
    await bridge.step(0, **fields)
    await bridge.step(1, mode="hacking", capabilities=Capabilities(), **fields)
    assert (await bridge.act("pod_program", {"program": "Hammer"}))["success"]
    pods = carrying(*(pod(name, "Laser", left) for name in "ABC"))
    await bridge.step(2, enemies=[enemy("a")], player="9S", **pods)
    told = "\n".join(bridge.socket.contexts()).splitlines()
    assert [line for line in told if "Hammer did not" in line] == [
        f"Hammer did not fire: the android changed before that.{again}"]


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


def test_a_program_that_is_interrupted_again_and_again_ends_with_a_line():
    controller, snapshot = started(enemy("a"))
    controller.sending(fired(controller, snapshot, program="Bomb", charge=2)[1])
    read, nonces, now = [], {1}, 0.0
    for _ in range(100):
        now += 0.1
        nonce = max(nonces)
        step(controller, now, mode="paused", capabilities=Capabilities())
        now += 0.1
        told, control = step(controller, now, **rejected(nonce, "ownership_lost"))
        read += told
        nonces |= {control.program_nonce}
    assert nonces == {0, 1, 2, 3, 4}  # asked for again three times
    assert read == ["Bomb did not fire: the game paused or the Pod was unavailable."]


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
    ({"program": "Bomb", "charge": True}, "Give charge as 0, 1 or 2."),
])
def test_wrong_parameters_are_refused(args, message):
    controller, snapshot = started()
    outcome, control = fired(controller, snapshot, **args)
    assert (outcome.success, outcome.message, control.program_nonce) == (False, message, 0)


def test_no_other_program_fires_in_place_of_the_one_she_named():
    change = carrying(pod("A", "P Shield"), pod("B", "Laser"), pod("C", "Bomb"))
    controller, snapshot = started()
    _, control = fired(controller, snapshot, program="P Shield")
    controller.sending(control)
    later = scene(**{**THREE, **change})
    controller.observe(later, 1)
    assert controller.control(later, True).program_nonce == 0
    # The adapter answers for a request that it was given.
    assert controller.program_observed(later) is None


def test_a_second_program_waits_for_the_first():
    controller, snapshot = started()
    fired(controller, snapshot, program="P Shield")
    outcome, control = fired(controller, snapshot, program="Bomb")
    assert not outcome.success and control.program == "P Shield"
    assert outcome.message == (
        "Can't use this now: the P Shield is still on its way. One program at a time.")


# The charge -----------------------------------------------------------------


@pytest.mark.parametrize("asked, left, level, words", [
    (2, (0, 9), 1, "Only one more Pod is ready, so it charges to level 1 first."),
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


# The switch -----------------------------------------------------------------


def answered(controller, status, reason="", selected="A", at=1.0):
    snapshot = scene(**{**THREE, "pod": selected}, pod_feedback=PodFeedback(
        switch_nonce=controller.switch_nonce, switch_status=status, switch_reason=reason))
    controller.observe(snapshot, at)
    return snapshot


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


def test_the_rule_bullets_gets_its_pod_after_a_pause_and_after_an_earlier_request():
    fields = carrying(pod("A", "Laser"), pod("B", "P Shield"), selected="B")
    controller, playing = started(enemy("a"), **fields)
    paused = scene(enemy("a"), **fields, mode="paused")
    controller.observe(paused, 1)
    outcome = controller.execute("pod_target", {"target": "bullets"}, paused)
    assert "Pod A becomes the selected Pod." in outcome.message
    assert controller.control(paused, True).switch_nonce == 0
    controller.observe(playing, 2)
    assert controller.control(playing, True).switch_pod == "A"

    for name, args in (("pod_switch", {"pod": "B"}), ("pod_program", {"program": "P Shield"})):
        controller, playing = started(enemy("a"))
        controller.execute(name, args, playing)
        outcome = controller.execute("pod_target", {"target": "bullets"}, playing)
        assert "Pod A becomes the selected Pod." in outcome.message
        assert controller.control(playing, True).switch_pod == "A"

    # Another android has a selected Pod of its own.
    controller, playing = started(enemy("a"))
    controller.execute("pod_target", {"target": "bullets"}, playing)
    other = scene(enemy("a"), **{**fields, "player": "9S"})
    controller.observe(other, 1)
    assert controller.control(other, True).switch_pod == "A"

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
    assert line == ("Gun on, shooting enemy bullets close to 2B and nothing else. "
                    "Only Pod A can shoot bullets down.")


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


def registered(carried, **options):
    return {a["name"]: a for a in actions(FULL, carried, human="Vedal", **options)}


def test_two_pods_with_one_program_are_one_choice():
    offered = registered(loadout(scene(**carrying(pod("A", "Repair"), pod("C", "Repair")))))
    schema = offered["pod_program"]["schema"]
    assert schema["properties"]["program"]["enum"] == ["Repair"] and schema["required"] == []
    assert schema["properties"]["charge"]["enum"] == [0, 1]
    assert "Repair (Pod A, C): " in offered["pod_program"]["description"]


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
        "Selected Pod: B (laser beam), pod program ready in 12 s.",
        "Pod A (gatling gun), pod program ready.",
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
    bridge.session.narrator.card = ""
    await bridge.step(1, **fields)
    *_, card = (text for text, _ in bridge.sent() if text.startswith("Pod status."))
    assert card.count("ready in 120 s") == 3 and len(card) < CARD_LIMIT


@pytest.mark.parametrize("kit, line", [
    (True, "Ready again: Pod A, Pod B."),
    (False, "Ready again: Laser (Pod A), P Shield (Pod B)."),
])
async def test_what_is_ready_again_is_the_pod_with_the_kit_and_its_program_without(kit, line):
    bridge = Bridge(human="Vedal", program_kit=kit)
    fight = dict(enemies=[enemy("a", attacking_player=True)])
    cooling = carrying(pod("A", "Laser", 9), pod("B", "P Shield", 9), pod("C", "Bomb"))
    await told(bridge, 0, 10, **fight, **cooling)
    text = await told(bridge, 10, 18, **fight, **THREE)
    assert text == line


async def test_a_pod_that_has_fired_again_is_not_told_as_ready():
    bridge = Bridge(human="Vedal", program_kit=True)
    fight = dict(enemies=[enemy("a", attacking_player=True)])
    await told(bridge, 0, 10, **fight, **carrying(pod("A", "Laser", 9), pod("B", "P Shield", 9)))
    both = carrying(pod("A", "Laser"), pod("B", "P Shield"))
    await told(bridge, 10, 11, **fight, **both)
    cooling = carrying(pod("A", "Laser", 9), pod("B", "P Shield"))
    assert await told(bridge, 11, 18, **fight, **cooling) == "Ready again: Pod B."


async def test_a_switch_of_the_game_is_told_as_the_games_and_hers_is_not():
    bridge = Bridge(human="Vedal")
    await told(bridge, 0, 3, **THREE)
    assert (await bridge.act("pod_switch", {"pod": "B"}))["success"]
    done = PodFeedback(switch_nonce=1, switch_status="activated")
    assert await told(bridge, 3, 8, **{**THREE, "pod": "B"}, pod_feedback=done) == ""
    # Back to the Pod that was out before hers.
    text = await told(bridge, 8, 13, **THREE, pod_feedback=done)
    assert text == "The selected Pod is now Pod A (gatling gun)."


async def test_a_switch_that_fails_is_told():
    bridge = Bridge(human="Vedal")
    await told(bridge, 0, 3, **THREE)
    await bridge.act("pod_switch", {"pod": "B"})
    refused = PodFeedback(switch_nonce=1, switch_status="rejected", switch_reason="switch_failed")
    assert (await told(bridge, 3, 6, **THREE, pod_feedback=refused)).startswith(
        "Pod B was not selected: ")


async def test_a_critical_moment_offers_a_program_on_any_pod():
    bridge = Bridge(human="Vedal", program_kit=False)
    fields = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
    fields |= carrying(pod("A", "Laser"), pod("B", "P Shield"), pod("C", "Repair"))
    for tenth in range(20):
        await bridge.step(tenth / 10, **fields)
    force = bridge.forces()[0]
    assert "Ready to use: P Shield, Repair." in force["query"]
    assert force["action_names"] == ["pod_program", "pod_stand_by"]


NO_POD = Capabilities(dialogue=True)


async def test_a_pod_that_the_game_keeps_locked_is_not_offered():
    bridge = Bridge(human="Vedal")

    async def offered(start, end, **fields) -> set[str]:
        for tenth in range(start * 10, end * 10):
            await bridge.step(tenth / 10, **{**THREE, **fields})
        return {action["name"] for action in bridge.session.registered}

    everything = await offered(0, 3)
    assert {"pod_target", "pod_fire", "pod_program", "pod_switch", "pod_status"} <= everything
    changes = len(bridge.socket.commands("actions/unregister"))
    told = len(bridge.sent())
    assert await offered(3, 17, capabilities=NO_POD) == everything
    assert await offered(17, 20) == everything  # a gap of 14 s is not worth a change
    assert await offered(20, 30, capabilities=NO_POD) == everything
    # A scene does not count, and does not start the count again.
    assert await offered(30, 60, mode="cutscene", capabilities=NO_POD) == everything
    assert await offered(60, 70, capabilities=NO_POD) == {"pod_status"}
    assert await offered(70, 90, mode="cutscene", capabilities=NO_POD) == {"pod_status"}
    assert await offered(90, 91) == everything
    assert len(bridge.socket.commands("actions/unregister")) == changes + 1
    assert bridge.sent(told) == []


@pytest.mark.parametrize("lock, stays", [("other", False), ("riding", True)])
async def test_programs_that_the_game_keeps_locked_are_not_offered(lock, stays):
    bridge = Bridge(human="Vedal")
    for tenth in range(200):
        await bridge.step(tenth / 10, **THREE, program_lock=lock if tenth > 20 else None)
    names = {action["name"] for action in bridge.session.registered}
    assert "pod_fire" in names and ("pod_program" in names) == stays


async def test_what_needs_the_pod_is_not_offered_while_it_is_locked():
    # From a recording: the game would take an item then, but the adapter takes no order.
    bridge = Bridge(human="Vedal")
    works = Capabilities(fire=True, heal=True, self_destruct=True)
    fields = dict(recovery_by_size=dict(small=1, medium=0, large=0, full=0), player_hp=500,
                  self_destruct_enabled=True)
    for tenth in range(200):
        locked = {"capabilities": works.model_copy(update={"fire": False})} if tenth > 20 else {}
        await bridge.step(tenth / 10, **{"capabilities": works, **fields, **locked})
        if tenth == 20:
            names = {action["name"] for action in bridge.session.registered}
            assert {"pod_heal", "self_destruct"} <= names
    assert {action["name"] for action in bridge.session.registered} == {"pod_status"}


async def test_an_open_question_keeps_all_its_actions_until_none_of_them_works():
    bridge = Bridge(human="Vedal")
    bridge.session.controller.gun_used = True  # no question about the gun
    fields = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200,
                  recovery_by_size=dict(small=1, medium=0, large=0, full=0),
                  capabilities=Capabilities(fire=True, program=True, heal=True),
                  **carrying(pod("A", "Repair")))

    async def offered(start, end, **more) -> set[str]:
        for tenth in range(start * 10, end * 10):
            await bridge.step(tenth / 10, **{**fields, **more})
        return {action["name"] for action in bridge.session.registered}

    await offered(0, 2)
    options = set(bridge.forces()[0]["action_names"])
    assert options == {"pod_program", "pod_heal", "pod_stand_by"}
    assert options <= await offered(2, 20, program_lock="other")
    # The last recovery item is gone too.
    empty = dict(small=0, medium=0, large=0, full=0)
    assert not options & await offered(20, 22, program_lock="other", recovery_by_size=empty)
    assert not bridge.session.force_scheduler.open(22)
