"""pod_heal: which item it uses, when it is refused, and that a request counts once."""

import json

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.context import MESSAGE_LIMIT
from neur_automata.controller import Controller
from neur_automata.healing import COOLDOWN_SECONDS, SETTLED_SNAPSHOTS, UNANSWERED_SECONDS
from neur_automata.models import Capabilities, Control, PodFeedback, PodState, RecoveryItems
from neur_automata.simulator import Simulator

HEAL = FULL.model_copy(update={"heal": True})
USED = ("Small Recovery used on 2B: from 400 to 650/1000 HP. 2 left in stock. "
        "pod_heal is ready again in 60 s.")


def stock(small=0, medium=0, large=0, full=0) -> dict:
    sizes = dict(small=small, medium=medium, large=large, full=full)
    return dict(recovery_items=sum(sizes.values()), recovery_by_size=RecoveryItems(**sizes))


HURT = dict(capabilities=HEAL, player_hp=400, **stock(small=3, large=1))


def answered(nonce=1, **fields) -> dict:
    values = dict(heal_status="activated", heal_hp_before=400, heal_hp_after=650, heal_left=2)
    return dict(pod_feedback=PodFeedback(heal_nonce=nonce, **{**values, **fields}))


def rejected(reason, nonce=1) -> dict:
    return dict(pod_feedback=PodFeedback(
        heal_nonce=nonce, heal_status="rejected", heal_reason=reason))


class Play:
    """The bridge on a game that looks as told, ten snapshots a second."""

    def __init__(self):
        self.bridge = Bridge(human="Vedal")
        self.tenths = 0

    async def run(self, seconds: float, **fields) -> str:
        """The messages that arrive meanwhile."""
        seen = len(self.bridge.sent())
        for _ in range(round(seconds * 10)):
            await self.bridge.step(self.tenths / 10, **{**HURT, **fields})
            self.tenths += 1
        return "\n".join(text for text, _ in self.bridge.sent(seen))

    async def heal(self, **data) -> dict:
        return await self.bridge.act("pod_heal", data)

    def asked(self) -> list[tuple[int, str]]:
        """The requests the adapter was given, without the repeats."""
        return list(dict.fromkeys(
            (c.heal_nonce, c.heal_item) for c in self.bridge.gateway.controls if c.heal_nonce))

    def asking(self) -> bool:
        return bool(self.bridge.gateway.controls[-1].heal_nonce)

    def offered(self) -> list[str] | None:
        """The sizes of the last registration, None when pod_heal is not registered."""
        action = next((a for a in self.bridge.session.registered if a["name"] == "pod_heal"), None)
        return action and action["schema"]["properties"]["item"]["enum"]


async def playing(**fields) -> Play:
    play = Play()
    await play.run(1, **fields)
    return play


# The choice of the item -----------------------------------------------------


@pytest.mark.parametrize("args, items, used", [
    ({}, stock(small=3, large=1), "small"),
    ({}, stock(medium=1, full=2), "medium"),
    ({"item": "large"}, stock(small=3, large=1), "large"),
    ({"item": " Large Recovery"}, stock(small=3, large=1), "large"),
])
async def test_the_named_size_or_the_smallest_in_stock_is_requested(args, items, used):
    play = await playing(**items)
    assert (await play.heal(**args))["success"]
    await play.run(0.3, **items)
    assert play.asked() == [(1, used)]


@pytest.mark.parametrize("args", [
    {"item": "medium"}, {"item": "huge"}, {"item": 3}, {"item": ["small"]}, {"size": "small"},
])
async def test_a_size_that_is_not_in_stock_is_refused_with_the_ones_that_are(args):
    play = await playing()
    result = await play.heal(**args)
    assert not result["success"]
    assert "Give item as one of the sizes in stock: small, large." in result["message"]
    await play.run(0.3)
    assert play.asked() == []


@pytest.mark.parametrize("fields, why", [
    (dict(player_hp=1000), "2B is at full HP."),
    (stock(), "No recovery item is in stock."),
    (dict(capabilities=FULL), "Recovery items cannot be used right now."),
])
async def test_an_item_is_refused_when_it_cannot_help(fields, why):
    play = await playing()
    await play.run(0.2, **fields)
    result = await play.heal()
    assert not result["success"] and why in result["message"]


AWAY = dict(capabilities=Capabilities(dialogue=True), recovery_by_size=None)


@pytest.mark.parametrize("mode", ["loading", "dead"])
async def test_nothing_is_requested_during_a_load_or_after_a_death(mode):
    play = await playing()
    await play.run(0.2, mode=mode, **AWAY)
    assert not (await play.heal())["success"]
    await play.run(1)
    assert play.asked() == []


# An item that waits ---------------------------------------------------------


@pytest.mark.parametrize("mode", ["menu", "paused", "cutscene", "hacking"])
async def test_an_item_asked_for_while_play_is_held_is_used_when_it_goes_on(mode):
    play = await playing()
    await play.run(0.2, mode=mode, **AWAY)
    result = await play.heal(item="large")
    assert result["success"]
    assert ("The Large Recovery is used as soon as play goes on and pod_heal is ready."
            in result["message"])
    await play.run(20, mode=mode, **AWAY)
    assert play.asked() == []
    # The game may still keep its items closed for a moment.
    await play.run(1, capabilities=FULL)
    await play.run(1)
    assert play.asked() == [(1, "large")]


async def test_an_item_that_is_nearly_ready_is_used_once_it_is():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    after = answered() | stock(small=2, large=1)
    await play.run(COOLDOWN_SECONDS - 6, **after)
    result = await play.heal(item="large")
    assert result["success"] and "The Large Recovery is used then." in result["message"]
    await play.run(4, **after)
    assert play.asked() == [(1, "small")]
    await play.run(4, **after)
    assert play.asked() == [(1, "small"), (2, "large")]


@pytest.mark.parametrize("then, reason", [
    (dict(player_hp=1000), "2B was at full HP"),
    (stock(large=1), "none was left in stock"),
    (dict(capabilities=FULL), "the game did not allow items at that moment"),
])
async def test_she_hears_why_an_item_that_waited_was_not_used(then, reason):
    play = await playing()
    await play.run(0.2, mode="hacking", **AWAY)
    await play.heal(item="small")
    text = await play.run(6, **then)
    assert text.count(f"Small Recovery was not used: {reason}.") == 1
    await play.run(1)
    assert play.asked() == []


@pytest.mark.parametrize("used, fields, why", [
    (1, {}, "pod_heal is ready again in 59 s."),
    (0, dict(player_hp=1000), "2B is at full HP."),
])
async def test_a_hold_does_not_change_why_an_item_is_refused(used, fields, why):
    play = await playing()
    if used:
        await play.heal()
        await play.run(1.2, **answered())
    await play.run(0.2, mode="paused", **{**AWAY, **answered(), **fields})
    result = await play.heal(item="small")
    assert not result["success"] and why in result["message"]


LOCKED = dict(capabilities=FULL)


async def test_an_item_that_the_game_keeps_locked_is_not_offered():
    play = await playing()
    await play.run(14, **LOCKED)
    assert play.offered() == ["small", "large"]
    await play.run(2, **LOCKED)
    assert play.offered() is None
    held = dict(mode="hacking", capabilities=Capabilities())
    await play.run(5, **held)
    result = await play.heal()
    assert not result["success"]
    assert result["message"].startswith("Recovery items cannot be used right now.")
    await play.run(1, **LOCKED)
    status = (await play.bridge.act("pod_status", {}))["message"]
    assert "Recovery items: 3 small, 1 large. None can be used right now." in status
    await play.run(1)
    assert play.offered() == ["small", "large"]
    assert (await play.heal())["success"]


@pytest.mark.parametrize("gap", [dict(mode="hacking", capabilities=Capabilities()),
                                 dict(mode="loading", capabilities=Capabilities())])
async def test_time_out_of_play_does_not_count_as_locked(gap):
    play = await playing()
    await play.run(4, **LOCKED)
    await play.run(20, **gap)
    await play.run(4, **LOCKED)
    assert play.offered() == ["small", "large"]


async def test_an_empty_item_is_the_smallest_one():
    play = await playing()
    await play.heal(item="")
    await play.run(0.1)
    assert play.asked() == [(1, "small")]


async def test_the_last_item_of_a_size_does_not_hide_the_cooldown():
    play = await playing()
    await play.heal(item="large")
    await play.run(0.2)
    left = {**answered(), **stock(small=3)}
    await play.run(1, **left)
    result = await play.heal(item="large")
    assert not result["success"]
    assert result["message"].startswith("pod_heal is ready again in 60 s.")


async def test_no_item_waits_for_the_end_of_a_flight():
    play = await playing()
    await play.run(1, mode="flight", capabilities=FULL)
    await play.run(0.2, mode="paused", **AWAY)
    result = await play.heal(item="small")
    assert not result["success"]
    assert "Recovery items cannot be used right now." in result["message"]


async def test_full_hp_counts_once_the_cooldown_is_over():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    after = answered() | stock(small=2, large=1)
    await play.run(COOLDOWN_SECONDS - 6, **after)
    assert (await play.heal(item="large"))["success"]
    await play.run(3, **{**after, "player_hp": 1000})
    await play.run(5, **after)
    assert play.asked()[-1] == (2, "large")


@pytest.mark.parametrize("stalled", [False, True])
async def test_a_disconnect_drops_an_item_that_waits(stalled):
    play = await playing()
    await play.run(0.2, mode="paused", **AWAY)
    assert (await play.heal(item="large"))["success"]
    if stalled:  # no snapshot for 1.5 s
        play.bridge.gateway.fresh = None
    await play.bridge.reconnect()
    await play.run(1)
    assert play.asked() == []


@pytest.mark.parametrize("lost", [dict(mode="dead", player_hp=0), dict(scene="0x2002")])
async def test_a_death_or_a_load_drops_an_item_that_waits(lost):
    play = await playing()
    await play.run(0.2, mode="hacking", **AWAY)
    await play.heal(item="small")
    await play.run(0.5, **lost)
    text = await play.run(8, **{**lost, "mode": "world", "player_hp": 400})
    assert play.asked() == [] and "Recovery" not in text, text


# The item in stock ----------------------------------------------------------


async def test_the_registered_sizes_follow_the_stock():
    play = await playing()
    assert play.offered() == ["small", "large"]
    await play.run(1, **stock(small=1, medium=1, large=1))
    assert play.offered() == ["small", "medium", "large"]
    # A menu does not take the action away.
    await play.run(1, mode="menu", capabilities=Capabilities(), recovery_by_size=None)
    assert play.offered() is not None
    await play.run(1, **stock())
    assert play.offered() is None
    await play.run(1, **stock(full=1))
    assert play.offered() == ["full"]


# One request, one item ------------------------------------------------------


async def test_a_use_is_told_once_and_starts_the_cooldown():
    play = await playing()
    assert (await play.heal())["message"].startswith(
        "Small Recovery queued for 2B. You hear back what it did.")
    await play.run(0.2)
    assert play.asking()
    # The answer stays in the feedback of every later snapshot.
    after = answered() | stock(small=2, large=1)
    assert (await play.run(COOLDOWN_SECONDS - 10, **after)).count(USED) == 1
    assert not play.asking() and play.asked() == [(1, "small")]
    result = await play.heal()
    assert not result["success"] and "pod_heal is ready again in" in result["message"]
    await play.run(12, **after)
    assert (await play.heal())["success"]
    await play.run(0.2, **after)
    assert play.asked() == [(1, "small"), (2, "small")]


async def test_a_second_request_waits_for_the_first():
    play = await playing()
    assert (await play.heal())["success"]
    second = await play.heal(item="large")
    assert not second["success"] and "still on its way" in second["message"]
    await play.run(0.3)
    assert play.asked() == [(1, "small")]


@pytest.mark.parametrize("code, why", [
    ("game_refused", "the game refused it"),
    ("full_hp", "2B was at full HP"),
    ("out_of_stock", "none was left in stock"),
    ("a_new_code", "a_new_code"),
])
async def test_a_use_that_did_not_happen_is_told_and_starts_no_cooldown(code, why):
    play = await playing()
    await play.heal()
    await play.run(0.2)
    heard = await play.run(1, **rejected(code))
    assert heard.count(f"Small Recovery was not used: {why}.") == 1
    assert (await play.heal())["success"]


async def test_a_pause_before_the_request_is_sent_drops_it():
    play = await playing()
    await play.heal()
    heard = await play.run(1, mode="menu", capabilities=Capabilities())
    heard += await play.run(1)
    assert heard.count("Small Recovery was not used:") == 1
    assert play.asked() == []
    assert (await play.heal())["success"]


async def test_a_sent_request_stays_open_until_the_adapter_can_no_longer_act_on_it():
    play = await playing()
    await play.heal()
    await play.run(UNANSWERED_SECONDS + 0.2)
    # Taken back, but the last control with it may still be acted on.
    assert not play.asking()
    assert not (await play.heal())["success"]
    heard = await play.run(SETTLED_SNAPSHOTS / 10 + 0.5)
    assert "Small Recovery was not used: the game did not respond." in heard
    assert (await play.heal())["success"]
    await play.run(0.2)
    assert play.asked() == [(1, "small"), (2, "small")]


async def test_an_answer_that_arrives_after_the_request_was_taken_back_counts():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.run(0.3, mode="paused", capabilities=Capabilities())
    heard = await play.run(3, **answered(), **stock(small=2, large=1))
    assert USED in heard and "was not used" not in heard
    assert not (await play.heal())["success"]


async def test_a_use_that_began_and_was_never_finished_starts_the_cooldown():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    heard = await play.run(6, **answered(heal_status="sent"))
    assert "The game did not say whether the Small Recovery was used." in heard
    assert not (await play.heal())["success"]


async def test_a_request_is_not_repeated_on_a_new_connection_of_the_adapter():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    heard = await play.run(2, session="game-2")
    assert heard.count("The game did not say whether the Small Recovery was used.") == 1
    assert play.asked() == [(1, "small")] and not play.asking()
    # It may have been used, so the next one waits.
    result = await play.heal()
    assert not result["success"] and "ready again in" in result["message"]


async def test_a_request_is_not_carried_into_another_area():
    play = await playing()
    await play.heal()
    text = await play.run(0.3, scene="0x2002")
    assert play.asked() == [] and "Small Recovery was not used" in text, text


async def test_a_request_of_a_closed_game_is_forgotten():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.bridge.step(20, gone=True)
    play.tenths = 6000
    text = await play.run(1, session="next")
    assert "Recovery" not in text, text
    assert (await play.heal())["success"]


async def test_a_request_is_not_repeated_when_neuro_reconnects():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.bridge.reconnect()
    assert not play.asking()
    heard = await play.run(1, **answered())
    assert USED in heard
    assert play.asked() == [(1, "small")]
    assert not (await play.heal())["success"]


# What she reads -------------------------------------------------------------


async def test_the_status_names_the_items_and_the_cooldown():
    play = await playing()
    assert "Recovery items: 3 small, 1 large. pod_heal is ready." in (
        await play.bridge.act("pod_status"))["message"]
    await play.heal()
    await play.run(0.2)
    after = answered() | stock(small=2, large=1)
    await play.run(10.1, **after)
    text = (await play.bridge.act("pod_status"))["message"]
    assert "Recovery items: 2 small, 1 large. pod_heal is ready again in 50 s." in text
    await play.run(0.2, **answered(), **stock())
    assert "Recovery items: none." in (await play.bridge.act("pod_status"))["message"]


async def test_a_crowded_status_and_the_card_keep_the_items_within_their_limits():
    pods = [PodState(pod=name, program="Gravity", ready=True, cooldown_left=0) for name in "ABC"]
    crowd = [enemy(f"foe-{n}", name="Medium Biped with a long name", level=20) for n in range(40)]
    fields = dict(enemies=crowd, pods=pods, pod="A", **stock(98, 98, 98, 98))
    play = await playing(**fields)
    text = (await play.bridge.act("pod_status"))["message"]
    assert len(text) <= MESSAGE_LIMIT
    for line in ("Recovery items: 98 small", "Gun off", "Pod C"):
        assert line in text
    await play.bridge.reconnect()
    await play.run(1, **fields)
    card = next(text for text, _ in play.bridge.sent() if text.startswith("Pod status."))
    assert "pod_heal is ready." in card and len(card) < 700


@pytest.mark.parametrize("fields, offered", [
    ({}, True),
    (dict(capabilities=FULL), False),
    (stock(), False),
])
async def test_a_critical_moment_offers_the_items_that_would_be_accepted(fields, offered):
    play = Play()
    await play.run(2, enemies=[enemy("a", attacking_player=True)],
                   **{"player_hp": 200, **fields})
    if not offered:
        assert play.bridge.forces() == []
        return
    [force] = play.bridge.forces()
    assert "Ready to use: recovery items (small, large)." in force["query"]
    assert force["action_names"] == ["pod_heal", "pod_stand_by"]


async def test_a_critical_moment_during_the_cooldown_does_not_offer_the_items():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    foe = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
    await play.run(20, **answered(), **foe)
    assert play.bridge.forces() == []


# The simulator --------------------------------------------------------------


def test_the_simulator_uses_an_item_once_per_request(monkeypatch):
    now = 100.0
    monkeypatch.setattr("neur_automata.simulator.time.monotonic", lambda: now)
    simulator, controller = Simulator(), Controller(human="Vedal")
    controller.observe(simulator.snapshot(), now)
    assert controller.execute("pod_heal", {}, simulator.snapshot()).success
    control = controller.control(simulator.snapshot(), True)
    for revision in range(1, 6):
        assert simulator.apply(control.model_copy(update={"revision": revision}))
        simulator.step(0.1, now)
    after = simulator.snapshot()
    assert after.recovery_by_size == RecoveryItems(small=2, medium=1, large=1, full=0)
    assert (after.recovery_items, after.player_hp) == (4, 970)
    controller.observe(after, now)
    assert str(controller.healing.observed()) == (
        "Small Recovery used on 2B: from 720 to 970/1000 HP. 2 left in stock. "
        "pod_heal is ready again in 60 s.")


@pytest.mark.parametrize("item, hp, reason", [("full", 500, "out_of_stock"),
                                              ("small", 1000, "full_hp")])
def test_the_simulator_refuses_what_the_adapter_refuses(monkeypatch, item, hp, reason):
    now = 100.0
    monkeypatch.setattr("neur_automata.simulator.time.monotonic", lambda: now)
    simulator = Simulator()
    simulator.player["player_hp"] = hp
    before = simulator.snapshot()
    assert simulator.apply(Control(session=before.session, based_on_seq=before.seq, revision=1,
                                   takeover=True, heal_nonce=1, heal_item=item))
    simulator.step(0.1, now)
    after = simulator.snapshot()
    assert (after.pod_feedback.heal_status, after.pod_feedback.heal_reason) == ("rejected", reason)
    assert (after.player_hp, after.recovery_items) == (hp, before.recovery_items)


def test_the_new_fields_survive_the_wire():
    control = Control(session="s", based_on_seq=1, revision=1, takeover=True,
                      heal_nonce=4, heal_item="large")
    sent = json.loads(control.model_dump_json())
    assert (sent["heal_nonce"], sent["heal_item"]) == (4, "large")
    assert scene(**answered()).pod_feedback.heal_hp_after == 650


@pytest.mark.parametrize("left", [stock(), stock(large=1)])
async def test_the_next_healing_is_announced_only_while_an_item_is_left(left):
    bridge = Bridge(human="Vedal")
    play = dict(capabilities=HEAL, player_hp=400)
    await bridge.step(0, **play, **stock(small=1))
    await bridge.step(1, **play, **stock(small=1))
    await bridge.act("pod_heal", {"item": "small"})
    await bridge.step(1.1, **play, **stock(small=1))
    bridge.socket.messages.clear()
    await bridge.step(1.2, **{**play, "player_hp": 650}, **left, **answered(heal_left=0))
    line = next(text for text, _ in bridge.sent() if "used on" in text)
    assert line.endswith("0 left in stock." + (
        " pod_heal is ready again in 60 s." if left["recovery_items"] else ""))
