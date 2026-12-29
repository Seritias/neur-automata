"""pod_heal: which item it uses, when it is refused, and that a request counts once."""

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.healing import SETTLED_SNAPSHOTS, UNANSWERED_SECONDS
from neur_automata.models import Capabilities, PodFeedback, RecoveryItems
from neur_automata.neuro import HEAL_RESULT_SECONDS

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

    def __init__(self, **options):
        self.bridge = Bridge(human="Vedal", **options)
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


async def playing(neuro_heals: bool = False, **fields) -> Play:
    play = Play(neuro_heals=neuro_heals)
    await play.run(1, **fields)
    return play


# The choice of the item -----------------------------------------------------


async def test_a_size_that_is_not_in_stock_is_refused_with_the_ones_that_are():
    args = {"item": ["small"]}
    play = await playing()
    result = await play.heal(**args)
    assert not result["success"]
    assert "Give item as one of the sizes in stock: small, large." in result["message"]
    await play.run(0.3)
    assert play.asked() == []


@pytest.mark.parametrize("fields, why", [
    (dict(player_hp=1000), "2B is at full HP."),
    (stock(), "No recovery item is in stock."),
    (dict(capabilities=FULL), "Recovery items can't be used right now."),
])
async def test_an_item_is_refused_when_it_cannot_help(fields, why):
    play = await playing()
    await play.run(0.2, **fields)
    result = await play.heal()
    assert not result["success"] and why in result["message"]


AWAY = dict(capabilities=Capabilities(dialogue=True), recovery_by_size=None)


async def test_nothing_is_requested_during_a_load_or_after_a_death():
    mode = "dead"
    play = await playing()
    await play.run(0.2, mode=mode, **AWAY)
    assert not (await play.heal())["success"]
    await play.run(1)
    assert play.asked() == []


@pytest.mark.parametrize("mode", ["menu", "hacking"])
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


# An item that waits ---------------------------------------------------------


async def test_she_hears_why_an_item_that_waited_was_not_used():
    then = stock(large=1)
    reason = "none was left in stock"
    play = await playing()
    await play.run(0.2, mode="hacking", **AWAY)
    await play.heal(item="small")
    text = await play.run(6, **then)
    assert text.count(f"Small Recovery was not used: {reason}.") == 1
    await play.run(1)
    assert play.asked() == []


async def test_an_item_that_waits_is_not_replaced_by_another():
    play = await playing()
    await play.run(0.2, mode="paused", **AWAY)
    assert (await play.heal(item="small"))["success"]
    assert not (await play.heal(item="large"))["success"]
    await play.run(1)
    assert play.asked() == [(1, "small")]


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
    assert result["message"].startswith("Recovery items can't be used right now")
    await play.run(1, **LOCKED)
    status = (await play.bridge.act("pod_status", {}))["message"]
    assert "Recovery items: 3 small, 1 large. None can be used right now." in status
    await play.run(1)
    assert play.offered() == ["small", "large"]
    await play.heal()
    await play.run(0.1)
    assert play.asked() == [(1, "small")]


async def test_a_disconnect_drops_an_item_that_waits():
    play = await playing()
    await play.run(0.2, mode="paused", **AWAY)
    assert (await play.heal(item="large"))["success"]
    play.bridge.gateway.fresh = None  # no snapshot for 1.5 s
    await play.bridge.reconnect()
    await play.run(1)
    assert play.asked() == []


@pytest.mark.parametrize("lost, why", [
    (dict(mode="dead", player_hp=0), "the game loaded, or 2B went down"),
    (dict(scene="0x2002"), "the game loaded, or 2B went down"),
    (dict(player="9S"), "the android changed before that"),
])
async def test_she_hears_that_an_item_that_waited_ended_with_a_load_or_a_death(lost, why):
    play = await playing()
    await play.run(0.2, mode="hacking", **AWAY)
    await play.heal(item="small")
    text = await play.run(0.5, **lost)
    text += await play.run(8, **{**lost, "mode": "world", "player_hp": 400})
    assert play.asked() == []
    assert text.count(f"Small Recovery was not used: {why}.") == 1, text


async def test_the_stock_is_the_only_limit():
    play = await playing()
    for nonce in (1, 2):
        assert (await play.use(nonce))["success"]
    assert play.asked() == [(1, "small"), (2, "small")]


async def test_the_result_goes_out_before_the_new_sizes_are_registered():
    play = await playing(**stock(small=1, large=1))
    await play.heal()
    seen = len(play.bridge.socket.messages)
    await play.run(0.1, **answered(heal_left=0), **stock(large=1))
    commands = [m["command"] for m in play.bridge.socket.messages[seen:]]
    assert commands.index("action/result") < commands.index("actions/unregister")


# One request, one item ------------------------------------------------------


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


async def test_a_request_is_not_repeated_on_a_new_connection_of_the_adapter():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.run(2, session="game-2")
    assert ("The game did not say whether the Small Recovery was used."
            in play.bridge.result()["message"])
    assert play.asked() == [(1, "small")] and not play.asking()


async def test_a_request_of_a_closed_game_is_forgotten():
    play = await playing()
    await play.heal()
    await play.run(0.2)
    await play.bridge.step(20, gone=True)
    play.tenths = 6000
    text = await play.run(1, session="next")
    assert "Small Recovery" not in text, text
    assert await play.heal() is None


# What she reads -------------------------------------------------------------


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
    (THEIRS, dict(player_hp=1000, scene="player-2", **stock(small=2, large=1))),  # a load
    ({}, dict(player_hp=650, **stock(small=2, large=1))),  # the Auto-Use Item chip works
])
async def test_other_changes_of_the_stock_are_not_told_as_the_humans(before, after):
    play = await playing(**before)
    assert "Vedal used" not in await play.run(2, **{**before, **after})


async def test_with_neuro_heals_the_items_are_hers_in_a_fight_and_only_then():
    play = await playing(neuro_heals=True)
    controls = play.bridge.gateway.controls

    async def kept(seconds, *enemies, **fields) -> bool:
        await play.run(seconds, enemies=list(enemies), **fields)
        return controls[-1].keep_items

    foe = enemy("a", hostile=True)
    assert not await kept(1)
    assert await kept(1, foe)
    assert await kept(1, foe, mode="paused")
    assert not await kept(5)  # the fight is over
    # With nothing that pod_heal takes, nobody could heal.
    assert not await kept(1, foe, **stock())
    assert await kept(1, foe)
    await play.bridge.session.release()  # Neuro has gone
    assert not controls[-1].keep_items

    play = await playing()  # without the option
    await play.run(1, enemies=[foe])
    assert not play.bridge.gateway.controls[-1].keep_items


@pytest.mark.parametrize("fields", [
    dict(capabilities=HEAL.model_copy(update={"fire": False})),  # the Pod is gone
    dict(capabilities=FULL),  # the game takes no item of hers
    dict(mode="cutscene", capabilities=Capabilities()),
    dict(mode="hacking", capabilities=Capabilities()),
    dict(mode="controlling", capabilities=Capabilities()),
])
async def test_with_neuro_heals_the_human_can_heal_whenever_neuro_cannot(fields):
    play = await playing(neuro_heals=True)
    controls = play.bridge.gateway.controls
    foes = [enemy("a", hostile=True)]
    await play.run(1, enemies=foes)
    assert controls[-1].keep_items
    await play.run(0.1, enemies=foes, **fields)
    assert not controls[-1].keep_items
    await play.run(1, enemies=foes, mode="paused", capabilities=Capabilities())
    assert not controls[-1].keep_items
    await play.run(1, enemies=foes)
    assert controls[-1].keep_items
