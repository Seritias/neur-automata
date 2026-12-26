"""pod_heal: which item it uses, when it is refused, and that a request counts once."""

import json

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.context import MESSAGE_LIMIT
from neur_automata.controller import Controller
from neur_automata.healing import SETTLED_SNAPSHOTS, UNANSWERED_SECONDS
from neur_automata.models import Capabilities, Control, PodFeedback, PodState, RecoveryItems
from neur_automata.neuro import HEAL_RESULT_SECONDS
from neur_automata.simulator import Simulator

HEAL = FULL.model_copy(update={"heal": True})
USED = "Small Recovery used on 2B: from 400 to 650/1000 HP. Left in stock: 2 small, 1 large."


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

    async def heal(self, **data) -> dict | None:
        """The result, None while it waits for the game's answer."""
        return await self.bridge.act("pod_heal", data)

    async def use(self, nonce=1, **answer) -> dict:
        """One item from the request to the result."""
        assert await self.heal() is None
        await self.run(0.2, **self.after(nonce - 1))
        await self.run(0.1, **{**self.after(nonce), **answer})
        return self.bridge.result()

    @staticmethod
    def after(uses: int) -> dict:
        return answered(uses, heal_left=3 - uses) | stock(3 - uses, large=1) if uses else {}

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
    assert await play.heal(**args) is None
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
    (dict(capabilities=FULL), "Recovery items cannot be used right now, "
                               "so this request is dropped."),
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


@pytest.mark.parametrize("mode", ["menu", "paused", "cutscene", "hacking", "controlling"])
async def test_an_item_asked_for_while_play_is_held_is_used_when_it_goes_on(mode):
    play = await playing()
    await play.run(0.2, mode=mode, **AWAY)
    result = await play.heal(item="large")
    assert result["success"]
    assert "The Large Recovery is used as soon as play goes on." in result["message"]
    await play.run(20, mode=mode, **AWAY)
    assert play.asked() == []
    # The game may still keep its items closed for a moment.
    await play.run(1, capabilities=FULL)
    await play.run(1)
    assert play.asked() == [(1, "large")]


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


async def test_an_item_asked_for_at_full_hp_does_not_wait_for_the_end_of_a_hold():
    play = await playing()
    await play.run(0.2, mode="paused", player_hp=1000, **AWAY)
    result = await play.heal(item="small")
    assert not result["success"] and "2B is at full HP." in result["message"]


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
    assert result["message"].startswith("Recovery items cannot be used right now")
    await play.run(1, **LOCKED)
    status = (await play.bridge.act("pod_status", {}))["message"]
    assert "Recovery items: 3 small, 1 large. None can be used right now." in status
    await play.run(1)
    assert play.offered() == ["small", "large"]
    await play.heal()
    await play.run(0.1)
    assert play.asked() == [(1, "small")]


@pytest.mark.parametrize("gap", [dict(mode="hacking", capabilities=Capabilities()),
                                 dict(mode="loading", capabilities=Capabilities())])
async def test_time_out_of_play_does_not_count_as_locked(gap):
    play = await playing()
    await play.run(4, **LOCKED)
    await play.run(20, **gap)
    await play.run(4, **LOCKED)
    assert play.offered() == ["small", "large"]


async def test_a_death_offers_no_item_before_play_goes_on():
    play = await playing()
    await play.run(16, **LOCKED)
    assert play.offered() is None
    await play.run(3, mode="dead", capabilities=Capabilities())
    await play.run(3, mode="loading", capabilities=Capabilities())
    assert play.offered() is None
    await play.run(1, **LOCKED)
    assert play.offered() == ["small", "large"]


async def test_an_empty_item_is_the_smallest_one():
    play = await playing()
    await play.heal(item="")
    await play.run(0.1)
    assert play.asked() == [(1, "small")]


async def test_a_gap_in_the_snapshots_does_not_count_as_locked():
    play = await playing()
    await play.run(4, **LOCKED)
    await play.bridge.step(play.tenths / 10, gone=True)
    play.tenths += 90  # nine seconds, after which the game still counts as running
    await play.run(4, **LOCKED)
    assert play.offered() == ["small", "large"]


async def test_a_new_connection_of_the_game_ends_the_lock():
    play = await playing()
    await play.run(16, **LOCKED)
    assert play.offered() is None
    await play.run(1, **LOCKED, session="game-2")
    assert play.offered() == ["small", "large"]


async def test_a_closed_game_ends_the_lock():
    play = await playing()
    await play.run(16, **LOCKED)
    play.tenths += 110  # longer than it takes to call the game closed
    await play.bridge.step(play.tenths / 10, gone=True)
    assert not play.bridge.session.controller.healing.locked


async def test_no_item_waits_for_the_end_of_a_flight():
    play = await playing()
    await play.run(1, mode="flight", capabilities=FULL)
    await play.run(0.2, mode="paused", **AWAY)
    result = await play.heal(item="small")
    assert not result["success"]
    assert "Recovery items cannot be used right now" in result["message"]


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


async def test_the_result_says_what_the_item_did():
    play = await playing()
    result = await play.use()
    assert result["success"] and result["message"] == USED
    # The answer stays in the feedback of every later snapshot, and she is told once.
    assert "Recovery" not in await play.run(5, **play.after(1))
    assert not play.asking() and play.asked() == [(1, "small")]


async def test_the_stock_is_the_only_limit():
    play = await playing()
    for nonce in (1, 2):
        assert (await play.use(nonce))["success"]
    assert play.asked() == [(1, "small"), (2, "small")]


@pytest.mark.parametrize("sizes, line", [
    (stock(medium=2, large=1), "Left in stock: 2 medium, 1 large."),
    (stock(), "No recovery item is left in stock."),
])
@pytest.mark.parametrize("late", [0, 1])  # the answer can come with the stock before the use
async def test_what_is_left_counts_every_size(sizes, line, late):
    play = await playing(**{**sizes, "recovery_by_size": sizes["recovery_by_size"].model_copy(
        update=dict(small=1))})
    await play.heal(item="small")
    left = sizes["recovery_by_size"].model_copy(update=dict(small=late))
    await play.run(0.2, **{**sizes, "recovery_by_size": left}, **answered(heal_left=0))
    assert f"from 400 to 650/1000 HP. {line}" in play.bridge.result()["message"]


async def test_the_result_goes_out_before_the_new_sizes_are_registered():
    play = await playing(**stock(small=1, large=1))
    await play.heal()
    seen = len(play.bridge.socket.messages)
    await play.run(0.1, **answered(heal_left=0), **stock(large=1))
    commands = [m["command"] for m in play.bridge.socket.messages[seen:]]
    assert commands.index("action/result") < commands.index("actions/unregister")


async def test_a_second_request_before_she_heard_of_the_first_uses_nothing():
    play = await playing()
    await play.heal()
    second = await play.heal(item="large")
    assert not second["success"] and "still on its way" in second["message"]
    # The game has answered, and the bridge learns of it with her request.
    await play.run(0.2)
    play.bridge.gateway.fresh = scene(**{**HURT, **play.after(1)})
    third = await play.heal()
    assert not third["success"] and "still on its way" in third["message"]
    await play.run(0.3, **play.after(1))
    assert USED in play.bridge.result(back=2)["message"]
    assert play.asked() == [(1, "small")]


async def test_the_same_action_sent_again_uses_one_item():
    play = await playing()
    await play.heal()
    play.bridge.acts -= 1  # the same id
    assert await play.heal() is None
    await play.run(0.2)
    await play.run(0.3, **play.after(1))
    assert play.asked() == [(1, "small")]
    assert len(play.bridge.socket.commands("action/result")) == 1


@pytest.mark.parametrize("code, why", [
    ("game_refused", "the game refused it"),
    ("full_hp", "2B was at full HP"),
    ("out_of_stock", "none was left in stock"),
    ("a_new_code", "a_new_code"),
])
async def test_a_use_that_did_not_happen_is_a_failure_that_says_why(code, why):
    play = await playing()
    await play.heal()
    await play.run(0.2)
    heard = await play.run(1, **rejected(code))
    result = play.bridge.result()
    assert not result["success"] and "Recovery" not in heard
    assert result["message"].startswith(f"Small Recovery was not used: {why}.")
    assert await play.heal() is None


async def test_a_pause_before_the_request_is_sent_drops_it():
    play = await playing()
    await play.heal()
    await play.run(1, mode="menu", capabilities=Capabilities())
    assert "Small Recovery was not used:" in play.bridge.result()["message"]
    await play.run(1)
    assert play.asked() == []
    assert await play.heal() is None


async def test_a_sent_request_stays_open_until_the_adapter_can_no_longer_act_on_it():
    play = await playing()
    await play.heal()
    await play.run(HEAL_RESULT_SECONDS + 0.2)
    # She does not wait for the game any longer.
    assert play.bridge.result()["success"]
    assert play.bridge.result()["message"].startswith("Using a Small Recovery on 2B.")
    await play.run(UNANSWERED_SECONDS - HEAL_RESULT_SECONDS)
    # Taken back, but the last control with it may still be acted on.
    assert not play.asking()
    assert not (await play.heal())["success"]
    heard = await play.run(SETTLED_SNAPSHOTS / 10 + 0.5)
    assert heard.count("Small Recovery was not used: the game did not respond.") == 1
    assert await play.heal() is None
    await play.run(0.2)
    assert play.asked() == [(1, "small"), (2, "small")]


async def test_the_result_does_not_wait_for_a_game_that_stopped_sending():
    play = await playing()
    await play.heal()
    await play.bridge.step(play.tenths / 10 + HEAL_RESULT_SECONDS, gone=True)
    assert "Using a Small Recovery" in play.bridge.result()["message"]


async def test_an_answer_that_arrives_after_the_request_was_taken_back_counts():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.run(0.3, mode="paused", capabilities=Capabilities())
    await play.run(3, **play.after(1))
    assert USED in play.bridge.result()["message"]


async def test_a_use_that_began_and_was_never_finished_is_told():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    heard = await play.run(6, **answered(heal_status="sent"))
    assert heard.count("The game did not say whether the Small Recovery was used.") == 1


async def test_a_request_is_not_repeated_on_a_new_connection_of_the_adapter():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.run(2, session="game-2")
    assert ("The game did not say whether the Small Recovery was used."
            in play.bridge.result()["message"])
    assert play.asked() == [(1, "small")] and not play.asking()


async def test_a_request_is_not_carried_into_another_area():
    play = await playing()
    await play.heal()
    await play.run(0.3, scene="0x2002")
    assert play.asked() == []
    assert "Small Recovery was not used" in play.bridge.result()["message"]


async def test_a_request_of_a_closed_game_is_forgotten():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.bridge.step(20, gone=True)
    play.tenths = 6000
    text = await play.run(1, session="next")
    assert "Recovery" not in text, text
    assert await play.heal() is None


async def test_a_request_is_not_repeated_when_neuro_reconnects():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.bridge.reconnect()
    assert not play.asking()
    heard = await play.run(1, **play.after(1))
    assert heard.count(USED) == 1  # the result went with the connection
    assert play.asked() == [(1, "small")]


# What she reads -------------------------------------------------------------


async def test_the_status_names_the_items():
    play = await playing()
    assert "Recovery items: 3 small, 1 large. pod_heal is ready." in (
        await play.bridge.act("pod_status"))["message"]
    await play.heal()
    await play.run(0.2)
    text = (await play.bridge.act("pod_status"))["message"]
    assert "Recovery items: 3 small, 1 large.\n" in text  # one is on its way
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


async def test_a_heal_that_did_not_happen_still_answers_the_critical_moment():
    # A failure would make the SDK repeat the whole request.
    play = Play()
    low = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
    await play.run(2, **low)
    assert len(play.bridge.forces()) == 1
    await play.heal()
    await play.run(0.2, **low)
    await play.run(0.2, **low, **rejected("game_refused"))
    result = play.bridge.result()
    assert result["success"] and "the game refused it" in result["message"]
    # Nothing was settled, so she is asked again after the usual minute.
    await play.run(56, **low, **rejected("game_refused"))
    assert len(play.bridge.forces()) == 1
    await play.run(4, **low, **rejected("game_refused"))
    assert len(play.bridge.forces()) == 2


async def test_an_answer_that_is_refused_does_not_settle_the_critical_moment():
    play = Play()
    low = dict(enemies=[enemy("a", attacking_player=True)], player_hp=200)
    await play.run(2, **low)
    await play.run(0.1, **low, capabilities=FULL)
    assert "cannot be used right now" in (await play.heal())["message"]
    await play.run(61, **low)
    assert len(play.bridge.forces()) == 2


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
        "Small Recovery used on 2B: from 720 to 970/1000 HP. "
        "Left in stock: 2 small, 1 medium, 1 large.")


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


# What the human uses --------------------------------------------------------


THEIRS = dict(pod_feedback=PodFeedback(controlled=True))


@pytest.mark.parametrize("mode", ["world", "paused"])
async def test_an_item_the_human_uses_is_told_once(mode):
    play = await playing(**THEIRS)
    told = await play.run(1, **THEIRS, mode=mode, player_hp=650, **stock(small=2, large=1))
    assert told == "Vedal used Small Recovery on 2B: from 400 to 650/1000 HP."
    assert await play.run(2, **THEIRS, player_hp=650, **stock(small=2, large=1)) == ""


@pytest.mark.parametrize("lag", [0, 1])
async def test_an_item_of_hers_is_not_told_as_the_humans(lag):
    play = await playing(**THEIRS)
    assert await play.heal() is None
    used = PodFeedback(controlled=True, heal_nonce=1, heal_status="activated",
                       heal_hp_before=400, heal_hp_after=650, heal_left=2)
    fields = dict(pod_feedback=used)
    told = await play.run(0.1 * lag, **fields)  # the stock and the HP can come later
    told += await play.run(2, **fields, player_hp=650, **stock(small=2, large=1))
    assert told == "" and play.bridge.result()["message"] == USED


@pytest.mark.parametrize("before, after", [
    (THEIRS, stock(small=2, large=1)),  # sold or thrown away
    (THEIRS, dict(player_hp=650, **stock(small=4, large=1))),  # one more, and some HP back
    (THEIRS, dict(player_hp=1000, scene="player-2", **stock(small=2, large=1))),  # a load
    # The Auto-Use Item chip works, also when a pause follows or she loses the Pod.
    ({}, dict(player_hp=650, **stock(small=2, large=1))),
    ({}, dict(player_hp=650, mode="paused", **THEIRS, **stock(small=2, large=1))),
    (THEIRS, dict(player_hp=650, pod_feedback=PodFeedback(), **stock(small=2, large=1))),
    (THEIRS, dict(player_hp=650, mode="menu", **stock(small=2, large=1))),
])
async def test_other_changes_of_the_stock_are_not_told_as_the_humans(before, after):
    play = await playing(**before)
    assert "Vedal used" not in await play.run(2, **{**before, **after})


async def test_an_item_that_was_used_while_neuro_was_away_is_nobodys():
    play = await playing(**THEIRS)
    await play.bridge.reconnect()
    play.tenths += 20
    fields = dict(player_hp=650, **stock(small=2, large=1))
    assert "Vedal used" not in await play.run(2, **THEIRS, **fields)
