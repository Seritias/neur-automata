"""self_destruct: one at most for a request, the cooldown, and whose doing it was."""

import time

import pytest
from helpers import FULL, Bridge, enemy, scene

from neur_automata.models import Control, LastHit, PodFeedback
from neur_automata.self_destruct import ANSWER_SECONDS, COOLDOWN_SECONDS
from neur_automata.simulator import COUNTDOWN_SECONDS, Simulator
from neur_automata.world import EncounterEnded, PlayerHurt, WorldTracker

CAN = FULL.model_copy(update={"self_destruct": True})
READY = dict(capabilities=CAN, self_destruct_enabled=True, player_action="")


def answer(status, nonce=1, reason=""):
    return PodFeedback(self_destruct_nonce=nonce, self_destruct_status=status,
                       self_destruct_reason=reason)


class Game(Bridge):
    """The bridge with an android that can self-destruct."""

    def __init__(self):
        super().__init__(human="Vedal")

    async def play(self, at, **fields):
        await self.step(at, **{**READY, **fields})

    def sent_nonce(self):
        return self.gateway.controls[-1].self_destruct_nonce

    def said(self, text):
        return [(message, silent) for message, silent in self.sent() if text in message]

    def registered(self):
        return {action["name"]: action for action in self.session.registered}


async def started():
    game = Game()
    await game.play(0)
    result = await game.act("self_destruct")
    assert result["success"]
    await game.play(0.1)
    return game


async def gone_off():
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    await game.play(2.2, player_action="self_destruct_final", player_hp=1,
                    pod_feedback=answer("activated"))
    return game


# The action ------------------------------------------------------------------


@pytest.mark.parametrize("fields, offered", [
    ({}, True),
    ({"self_destruct_enabled": False}, False),
    ({"self_destruct_enabled": False, "player": "A2"}, True),
    ({"capabilities": FULL}, False),
    ({"mode": "flight"}, False),
    ({"room": 0x550}, False),  # the Bunker, where the explosion ends the game
    ({"room": None, "area": 155}, False),
    ({"room": 0x100, "area": 155}, True),  # the area can still be the last one
    ({"capabilities": CAN.model_copy(update={"fire": False})}, False),
])
async def test_it_is_offered_while_the_game_allows_it(fields, offered):
    game = Game()
    await game.play(0, **fields)
    assert ("self_destruct" in game.registered()) is offered


async def test_as_a2_the_action_is_berserk_mode():
    game = Game()
    await game.play(0)
    assert "2B explodes" in game.registered()["self_destruct"]["description"]
    await game.play(1, player="A2", self_destruct_enabled=False)
    assert "berserk mode" in game.registered()["self_destruct"]["description"]
    assert "Berserk mode" in (await game.act("self_destruct"))["message"]


@pytest.mark.parametrize("fields, reason", [
    ({"self_destruct_enabled": False}, "switched off in the game's settings"),
    ({"player_hp": 1}, "2B is on 1 HP"),
    ({"mode": "paused"}, "the game is paused"),
    ({"mode": "flight"}, "flight unit"),
    ({"player_action": "self_destruct"}, "already running"),
    ({"player": "A2", "berserk": True}, "already in berserk mode"),
    ({"room": 0x550}, "would end the game"),
])
async def test_a_refusal_names_the_reason_and_asks_the_game_for_nothing(fields, reason):
    game = Game()
    await game.play(0, **fields)
    result = await game.act("self_destruct")
    assert not result["success"] and reason in result["message"]
    await game.play(0.1)
    assert game.sent_nonce() == 0


async def test_it_takes_no_parameters():
    game = Game()
    await game.play(0)
    assert not (await game.act("self_destruct", {"now": True}))["success"]


# One request -----------------------------------------------------------------


async def test_a_request_is_sent_until_the_answer_and_a_second_one_is_refused():
    game = await started()
    assert game.sent_nonce() == 1
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    assert game.sent_nonce() == 1
    assert "already running" in (await game.act("self_destruct"))["message"]
    await game.play(2.2, player_action="self_destruct_final", player_hp=1,
                    pod_feedback=answer("activated"))
    assert game.sent_nonce() == 0


async def test_the_cooldown_starts_when_it_goes_off_and_gives_the_seconds_left():
    game = await gone_off()
    await game.play(2.2 + COOLDOWN_SECONDS - 5.5, player_hp=900)
    result = await game.act("self_destruct")
    assert not result["success"] and "6 s left" in result["message"]
    await game.play(2.2 + COOLDOWN_SECONDS)
    assert (await game.act("self_destruct"))["success"]
    await game.play(2.3 + COOLDOWN_SECONDS)
    assert game.sent_nonce() == 2


async def test_one_that_did_not_go_off_is_told_and_has_no_cooldown():
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    await game.play(1.5, pod_feedback=answer("rejected", reason="interrupted"))
    assert len(game.said("did not go off: the countdown was interrupted")) == 1
    await game.play(1.6, pod_feedback=answer("rejected", reason="interrupted"))
    assert game.sent_nonce() == 0 and len(game.said("did not go off")) == 1
    assert (await game.act("self_destruct"))["success"]


async def test_a_pause_withdraws_it_for_good():
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    await game.play(1.2, mode="paused", pod_feedback=answer("countdown"))
    await game.play(1.4, player_action="self_destruct", pod_feedback=answer("countdown"))
    assert game.sent_nonce() == 0
    await game.play(1.6, pod_feedback=answer("rejected", reason="ownership_lost"))
    assert len(game.said("did not go off: the game paused")) == 1


@pytest.mark.parametrize("fresh", [True, False])
async def test_a_disconnect_withdraws_it_and_a_reconnect_does_not_start_it_again(fresh):
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    if not fresh:
        game.gateway.fresh = None
    await game.reconnect()
    await game.play(1.5, pod_feedback=answer("countdown"))
    assert game.sent_nonce() == 0
    await game.play(1.6, pod_feedback=answer("rejected", reason="ownership_lost"))
    assert len(game.said("did not go off")) == 1


async def test_it_can_go_off_after_a_disconnect_and_then_the_cooldown_runs():
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer("countdown"))
    await game.reconnect()
    await game.play(2.2, player_action="self_destruct_final", player_hp=1,
                    pod_feedback=answer("activated"))
    await game.play(10)
    assert "s left" in (await game.act("self_destruct"))["message"]
    assert not game.said("did not go off")


@pytest.mark.parametrize("status, off", [("countdown", False), ("committed", True)])
async def test_a_restarted_adapter_does_not_get_the_request_again(status, off):
    game = await started()
    await game.play(1, player_action="self_destruct", pod_feedback=answer(status))
    await game.play(5, session="game-2")
    assert game.sent_nonce() == 0
    assert bool(game.said("did not go off")) is not off
    assert (await game.act("self_destruct"))["success"] is not off


@pytest.mark.parametrize("change", [
    {"room": 0x550}, {"self_destruct_enabled": False}, {"scene": "player-2"},
])
async def test_it_is_withdrawn_when_the_android_is_somewhere_else(change):
    game = await started()
    assert game.sent_nonce() == 1
    await game.play(0.2, **change)
    assert game.sent_nonce() == 0


async def test_one_the_adapter_never_took_up_does_not_stand_in_the_way():
    game = await started()
    await game.play(0.2, mode="paused")
    for tenth in range(30):
        await game.play(1 + tenth / 10)
    assert len(game.said("did not go off: the game paused")) == 1
    assert (await game.act("self_destruct"))["success"]


async def test_a_request_without_an_answer_is_given_up():
    game = await started()
    for second in range(1, int(ANSWER_SECONDS) + 2):
        await game.play(second)
    assert game.sent_nonce() == 0 and len(game.said("the game did not respond")) == 1


# Whose doing it was ----------------------------------------------------------


async def test_the_humans_is_told_once_and_loud():
    game = Game()
    await game.play(0)
    for at in (1, 1.3, 1.6, 1.9, 2.5):
        await game.play(at, player_action="self_destruct")
    await game.play(3, player_action="self_destruct_final", player_hp=1)
    assert [silent for _, silent in game.said("Vedal is setting off 2B's self-destruct")] == [False]
    # The next one is news again.
    await game.play(9)
    await game.play(10, player_action="self_destruct")
    await game.play(10.6, player_action="self_destruct")
    assert len(game.said("Vedal is setting off")) == 2


async def test_a_short_press_of_both_sticks_is_no_news():
    game = Game()
    await game.play(0)
    await game.play(1, player_action="self_destruct")
    await game.play(1.3, player_action="self_destruct")
    await game.play(1.6)
    assert not game.said("setting off")


async def test_her_own_is_not_told_as_the_humans():
    game = await gone_off()
    await game.play(3, player_action="self_destruct_final", player_hp=1,
                    pod_feedback=answer("activated"))
    assert not game.said("Vedal is setting off")
    # One of the human's after it is.
    await game.play(9, pod_feedback=answer("activated"))
    await game.play(10, player_action="self_destruct", pod_feedback=answer("activated"))
    await game.play(10.6, player_action="self_destruct", pod_feedback=answer("activated"))
    assert len(game.said("Vedal is setting off")) == 1


async def test_her_own_is_known_when_the_countdown_was_never_seen():
    game = await started()
    await game.play(0.2, player_action="self_destruct", pod_feedback=answer("queued"))
    await game.play(2.2, player_action="self_destruct_final", player_hp=1,
                    pod_feedback=answer("activated"))
    assert not game.said("Vedal is setting off")


def fight(*later):
    """The events of a fight whose snapshots after the first are `later`, then calm."""
    tracker, events = WorldTracker(), []
    foe = enemy("a", attacking_player=True)
    snapshots = [scene(foe, last_hit=LastHit(seq=0)), *(scene(foe, **f) for f in later)]
    for at, snapshot in enumerate(snapshots):
        events += tracker.update(snapshot, at / 5)
    for at in range(30):
        events += tracker.update(
            scene(player=snapshots[-1].player, player_hp=snapshots[-1].player_hp,
                  last_hit=snapshots[-1].last_hit), len(snapshots) / 5 + at / 5)
    hurt = [event.by and event.by.id for event in events if isinstance(event, PlayerHurt)]
    end = next(event for event in events if isinstance(event, EncounterEnded))
    return hurt, end.damage, end.self_damage


def test_the_explosion_is_not_a_hit_of_a_hostile():
    hit = LastHit(seq=1, by="a")
    assert fight(
        dict(player_hp=900, last_hit=hit),
        dict(player_hp=1, last_hit=hit, player_action="self_destruct_final"),
    ) == ([None], 100, 899)
    # Without a self-destruct the same loss is the hostile's.
    assert fight(
        dict(player_hp=900, last_hit=hit), dict(player_hp=1, last_hit=hit),
    ) == (["a"], 999, 0)


def test_the_drain_of_berserk_mode_is_not_a_hit_but_a_hit_in_it_is():
    a2 = dict(player="A2", berserk=True)
    assert fight(
        dict(a2, player_hp=900, last_hit=LastHit(seq=0)),
        dict(a2, player_hp=450, last_hit=LastHit(seq=0)),
        dict(a2, player_hp=400, last_hit=LastHit(seq=1, by="a")),
    ) == ([None], 50, 550)


async def test_the_end_of_the_fight_tells_the_two_losses_apart():
    game = Game()
    foe = enemy("a", attacking_player=True)
    await game.play(0, enemies=[foe], last_hit=LastHit(seq=0))
    await game.play(0.5, enemies=[foe], player_hp=900, last_hit=LastHit(seq=1, by="a"))
    for tenth in range(10, 100, 5):
        await game.play(tenth / 10, player_hp=1, last_hit=LastHit(seq=1, by="a"),
                        player_action="self_destruct_final" if tenth < 20 else "")
    assert game.said("took 100 damage, lost 899 HP to the self-destruct and has 1/1000 HP")


# The simulator ---------------------------------------------------------------


def commanded(simulator, now, nonce):
    simulator.received_at = now
    simulator.command = Control(session=simulator.session, based_on_seq=0, revision=0,
                                takeover=True, self_destruct_nonce=nonce)
    simulator.step(0.1, now)
    return simulator.snapshot()


def test_the_simulator_counts_down_and_explodes_once():
    simulator, now = Simulator(), time.monotonic()
    first = commanded(simulator, now, 1)
    assert first.player_action == "self_destruct" and first.player_hp > 1
    after = commanded(simulator, now + COUNTDOWN_SECONDS, 1)
    assert after.player_action == "self_destruct_final" and after.player_hp == 1
    assert after.pod_feedback.self_destruct_status == "activated"
    # Those close to the android are hit, and the others are not.
    assert [e.hp for e in after.enemies if e.id in ("machine-1", "machine-2")] == [0, 1000]
    simulator.player["player_hp"] = 500
    assert commanded(simulator, now + 60, 1).player_hp == 500


def test_the_simulator_cancels_the_countdown_when_the_request_ends():
    simulator, now = Simulator(), time.monotonic()
    commanded(simulator, now, 1)
    let_go = commanded(simulator, now + 1, 0)
    assert let_go.player_action == "" and let_go.pod_feedback.self_destruct_status == "rejected"
    assert commanded(simulator, now + COUNTDOWN_SECONDS + 1, 1).player_hp > 1
