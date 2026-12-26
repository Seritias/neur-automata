"""Neuro flies the hacking minigame: when she is asked, and what becomes of her order."""

import asyncio

import pytest
from helpers import Bridge as PlainBridge

from neur_automata import cli
from neur_automata.models import HackBoard
from neur_automata.neuro_text import phrase

RULES = phrase("context.hack_orders.rules")
CLOSED = [dict(id=1, kind="core", x=0.0, z=5.0, open=False)]


def enemies(**kinds: int) -> list[dict]:
    """So many of each kind. A core is shielded while there are others."""
    rows = []
    for kind, count in kinds.items():
        for number in range(count):
            rows.append(dict(id=len(rows) + 1, kind=kind.replace("_", "-"), x=1.0, z=4.0 + number,
                             open=kind != "core" or len(kinds) == 1))
    return rows


class Bridge(PlainBridge):
    """The bridge and an adapter that carries out what the control messages say."""

    def __init__(self, **options):
        super().__init__(human="Vedal", **options)
        self.fields = dict(number=1, ship=dict(x=0.0, z=0.0), lives=3, time_left=20.0,
                           enemies=enemies(core=1, infantry=4), flyable=True)
        self.mode = "hacking"
        self.player = "9S"
        self.board = True  # false for the moments between two boards
        self.arrived = None  # the move that the ship has made

    async def play(self, seconds: float = 0.1, **changes):
        """Let the board run on. A change stays until the next one."""
        self.fields.update(changes)
        for _ in range(round(seconds * 10)):
            board = None
            if self.mode in ("hacking", "paused") and self.board:
                board = HackBoard.model_validate({**self.fields, **self.flight()})
            await self.step(self.now + 0.1, mode=self.mode, player=self.player, hack_board=board)

    def flight(self) -> dict:
        """What the adapter says about the order it was given last."""
        orders = self.gateway.controls[-1].hack if self.gateway.controls else None
        if orders is None or self.fields.get("taken"):
            return {"flown_by": "human"}
        here = {enemy["kind"] for enemy in self.fields["enemies"]}
        entry = next((i for i, order in enumerate(orders.list) if orders.orders != self.arrived
                      and (order.do == "move" or order.target in here)), None)
        return {"flown_by": "neuro", "orders": orders.orders, "entry": entry}

    async def order(self, written: str) -> dict:
        """Neuro's order: "attack infantry far" or "move north"."""
        do, *rest = written.split()
        fields = ("target", "distance") if do == "attack" else ("place",)
        return await self.act(f"hack_{do}", dict(zip(fields, rest, strict=True)))

    @property
    def sent_orders(self):
        return self.gateway.controls[-1].hack

    @property
    def flying(self) -> str:
        """The order that the adapter has."""
        return "; ".join(" ".join(filter(None, (e.do, e.target, getattr(e, "distance", ""))))
                         for e in self.sent_orders.list)

    def offered(self) -> dict[str, dict]:
        """What each of the two actions takes."""
        return {action["name"]: action["schema"]["properties"]
                for action in self.session.registered if action["name"].startswith("hack_")}


async def at_the_board(**options) -> Bridge:
    bridge = Bridge(**options)
    await bridge.play(0.3)
    return bridge


async def test_she_is_asked_when_a_board_starts_and_her_order_reaches_the_adapter():
    bridge = await at_the_board()
    force, = bridge.forces()
    assert force["action_names"] == ["hack_attack", "hack_move"] and force["priority"] == "high"
    assert "infantry (4)" in force["state"]
    # She can name only what is there.
    assert bridge.offered()["hack_attack"]["target"]["enum"] == ["core", "infantry"]
    # The ship is hers before she has answered, without an order.
    assert bridge.sent_orders.number == 1 and bridge.flying == ""

    before = bridge.sent_orders.orders
    assert (await bridge.order("attack infantry far"))["success"]
    await bridge.play(3)
    assert bridge.flying == "attack infantry far"
    assert bridge.sent_orders.orders != before
    assert len(bridge.forces()) == 1


async def test_a_new_order_replaces_the_one_before():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play()
    await bridge.order("move northeast")
    await bridge.play()
    assert bridge.flying == "move northeast"


@pytest.mark.parametrize(
    "fields", [{"flyable": False}, {"taken": True}, {"stage": "ab6"}, None])
async def test_a_board_that_is_not_hers_is_left_alone(fields):
    """Nothing can be attacked, the human has the ship, it is a hack of the story with a
    way to find, or the adapter knows no boards."""
    bridge = Bridge()
    if fields is None:
        for at in range(1, 20):
            await bridge.step(at / 10, mode="hacking", player="9S")
    else:
        await bridge.play(2, **fields)
    assert not bridge.offered() and bridge.forces() == [] and bridge.sent_orders is None
    assert RULES not in bridge.socket.contexts()


async def test_the_switch_leaves_every_hack_to_the_human(monkeypatch):
    bridge = await at_the_board(hack_pilot=False)
    assert not bridge.offered() and bridge.forces() == [] and bridge.sent_orders is None
    await bridge.reconnect()
    assert "hack_attack" not in bridge.socket.contexts()[0]

    options = {}

    class Session:
        def __init__(self, *_, **given):
            options.update(given)

        async def run(self):
            pass

    monkeypatch.setattr(cli, "NeuroSession", Session)
    for flags, wanted in ((["--no-hack-pilot"], False), ([], True)):
        monkeypatch.setattr("sys.argv", ["neur-automata", "bridge", "--port", "0", *flags])
        await asyncio.to_thread(cli.main)
        assert options["hack_pilot"] is wanted


async def test_she_hears_the_rules_once_in_each_hack_before_she_is_asked():
    bridge = Bridge()
    bridge.mode = "world"
    await bridge.play(2)
    bridge.mode = "hacking"
    await bridge.play(0.3)
    told = [message["command"] if message["command"] == "actions/force"
            else message.get("data", {}).get("message") for message in bridge.socket.messages]
    started = phrase("context.hacking_entered", player="9S")
    assert told.index(started) < told.index(RULES) < told.index("actions/force")

    # The next board of this hack follows after a moment without one.
    bridge.board = False
    await bridge.play(1)
    bridge.board = True
    await bridge.play(1, number=2)
    assert bridge.socket.contexts().count(RULES) == 1

    bridge.mode = "world"
    await bridge.play(3)
    bridge.mode = "hacking"
    await bridge.play(1, number=3)
    assert bridge.socket.contexts().count(RULES) == 2


async def test_a_board_stays_hers_between_two_waves():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(8, flyable=False, enemies=CLOSED)
    assert bridge.offered() and bridge.sent_orders.number == 1
    assert len(bridge.forces()) == 1  # nothing can be attacked, so there is nothing to decide


@pytest.mark.parametrize("name, data", [
    ("hack_attack", {"target": "tank", "distance": "far"}), ("hack_attack", {"target": "core"}),
    ("hack_move", {"place": "up"}), ("hack_move", {})])
async def test_an_answer_that_is_no_order_changes_nothing_and_she_is_asked_afresh(name, data):
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(2)
    result = await bridge.act(name, data)
    # A failure would repeat the old question, about a board that has moved on.
    assert result["success"] and "Invalid" in result["message"]
    await bridge.play(2)
    assert bridge.flying == "attack infantry far" and len(bridge.forces()) == 2


async def test_an_answer_that_cannot_be_read_is_asked_for_again_at_once():
    bridge = await at_the_board()
    broken = {"name": "hack_attack", "data": '{"target": "core"'}
    assert "Invalid" in bridge.session.act("broken", broken)["message"]
    await bridge.play(2)
    assert len(bridge.forces()) == 2


async def test_an_order_for_a_kind_that_has_gone_meanwhile_is_not_taken():
    bridge = await at_the_board()
    await bridge.order("attack core close")
    result = await bridge.order("attack turret far")
    assert result["success"] and "turret" in result["message"]
    await bridge.play(0.2)
    assert bridge.flying == "attack core close" and len(bridge.forces()) == 2


@pytest.mark.parametrize("change", [
    {"enemies": enemies(core=1, infantry=2, turret=1)}, {"enemies": enemies(core=1)}, {"lives": 2}])
async def test_what_changes_the_situation_is_a_new_question(change):
    """A new kind of enemy, a shield that falls, a life that is gone."""
    bridge = await at_the_board()
    await bridge.order("attack core close")
    await bridge.play(2)
    assert len(bridge.forces()) == 1
    await bridge.play(1, **change)
    assert len(bridge.forces()) == 2
    assert phrase("forces.hack_orders.order", order="attack core, close") \
        in bridge.forces()[-1]["state"]


async def test_more_of_the_same_is_no_change_but_she_is_asked_again_after_a_while():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(4.5, enemies=enemies(core=1, infantry=9))
    assert len(bridge.forces()) == 1
    await bridge.play(1)
    assert len(bridge.forces()) == 2
    # One question at a time, even when she takes long.
    await bridge.play(10)
    assert len(bridge.forces()) == 2


async def test_she_is_asked_at_once_when_her_order_is_done():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(2)
    await bridge.play(0.2, enemies=enemies(core=1))
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "high"
    assert phrase("forces.hack_orders.order_done") in bridge.forces()[-1]["state"]

    await bridge.order("move north")
    await bridge.play(0.5)
    bridge.arrived = bridge.sent_orders.orders
    await bridge.play(0.8)
    assert len(bridge.forces()) == 3 and bridge.forces()[-1]["priority"] == "high"


async def test_she_is_asked_for_the_next_order_while_the_last_few_are_left():
    bridge = await at_the_board()
    await bridge.play(0.1, enemies=enemies(core=1, infantry=5))
    await bridge.order("attack infantry far")
    await bridge.play(2)
    assert len(bridge.forces()) == 1
    await bridge.play(0.2, enemies=enemies(core=1, infantry=2))
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "medium"

    # The core is still shielded, so the ship destroys the infantry first.
    assert "attack infantry, far" in (await bridge.order("attack core close"))["message"]
    await bridge.play(2, enemies=enemies(core=1, infantry=1))
    assert bridge.flying == "attack infantry far; attack core close"
    assert len(bridge.forces()) == 2
    await bridge.play(0.5, enemies=enemies(core=1))
    assert bridge.flying == "attack core close"


async def test_she_is_asked_for_the_next_order_once_during_a_move():
    bridge = await at_the_board()
    await bridge.order("move north")
    await bridge.play(1.5)
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "medium"
    await bridge.order("move north")  # it holds, so there is no hurry
    await bridge.play(3)
    assert len(bridge.forces()) == 2
    await bridge.order("move south")
    await bridge.play(1.5)
    assert len(bridge.forces()) == 3


async def test_an_order_for_what_the_ship_can_hurt_does_not_wait():
    bridge = await at_the_board()
    await bridge.play(0.1, enemies=enemies(core=1, infantry=5, turret=1))
    await bridge.order("attack infantry far")
    await bridge.order("attack core close")
    await bridge.order("attack turret close")
    await bridge.play()
    assert bridge.flying == "attack turret close"


async def test_she_is_asked_when_what_comes_next_is_still_shielded():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(core=1, infantry=5, turret=1))
    await bridge.order("attack infantry far")
    await bridge.order("attack core close")
    await bridge.play(1.5)
    await bridge.play(0.3, enemies=enemies(core=1, turret=1))
    assert bridge.flying == "attack core close"
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "high"


async def test_she_is_told_when_her_shots_do_nothing():
    bridge = await at_the_board()
    await bridge.order("attack core close")
    await bridge.play(6, no_damage_for=6.2)
    assert "6 s" in bridge.forces()[-1]["state"]


async def test_a_routine_question_waits_for_the_end_of_what_she_is_saying():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    bridge.session.hear_speech({"isFinal": False})
    await bridge.play(7)
    assert len(bridge.forces()) == 1
    bridge.session.hear_speech({"isFinal": True})
    await bridge.play(0.2)
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "medium"


@pytest.mark.parametrize("order, change", [
    ("attack infantry far", dict(enemies=enemies(core=1, infantry=2, armoured=1))),
    ("attack infantry far", dict(lives=2)),
    ("attack infantry far", dict(enemies=enemies(core=1))),
    ("attack core far", {})])
async def test_an_urgent_question_does_not_wait_for_that(order, change):
    """Something has changed, the order is done, or its target cannot be hurt."""
    bridge = await at_the_board()
    await bridge.order(order)
    bridge.session.hear_speech({"isFinal": False})
    await bridge.play(5.5, **change)
    assert len(bridge.forces()) >= 2 and bridge.forces()[1]["priority"] == "high"


@pytest.mark.parametrize("speech_ends", [False, True])
async def test_a_question_that_waits_for_her_speech_gives_way_to_an_urgent_one(speech_ends):
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    bridge.session.hear_speech({"isFinal": False})
    await bridge.play(1.5, enemies=enemies(core=1, infantry=2))
    assert [force["priority"] for force in bridge.forces()] == ["high", "medium"]
    if speech_ends:  # then she is about to answer
        bridge.session.hear_speech({"isFinal": True})
        await bridge.play(0.2)
        bridge.session.hear_speech({"isFinal": False})
    await bridge.play(1, enemies=enemies(core=1))
    assert len(bridge.forces()) == (2 if speech_ends else 3)
    if not speech_ends:
        assert bridge.forces()[-1]["priority"] == "high"
        assert phrase("forces.hack_orders.order_done") in bridge.forces()[-1]["state"]
        assert bridge.offered()


async def test_an_order_ends_with_its_board():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(2)
    orders = bridge.sent_orders.orders
    await bridge.play(0.3, number=2)
    assert bridge.sent_orders.number == 2 and bridge.sent_orders.orders > orders
    assert bridge.flying == "" and len(bridge.forces()) == 2


async def test_the_question_ends_with_its_board_and_a_late_answer_counts_for_nothing():
    bridge = await at_the_board()
    await bridge.play(0.3, number=2)
    commands = [m["command"] for m in bridge.socket.messages]
    # Taking the actions back is what ends a request.
    assert commands[-3:] == ["actions/unregister", "actions/register", "actions/force"]
    assert len(bridge.forces()) == 2

    bridge.mode = "world"
    await bridge.play(3)
    assert not bridge.offered() and bridge.sent_orders is None
    assert (await bridge.order("attack infantry far"))["message"] == phrase(
        "results.hack_orders.over")
    bridge.mode = "hacking"
    await bridge.play(0.2, number=3)
    assert bridge.flying == "" and len(bridge.forces()) == 3


async def test_an_answer_to_the_board_before_does_not_delay_the_question_of_this_one():
    bridge = await at_the_board()
    await bridge.play(0.1, number=2)
    assert len(bridge.forces()) == 1
    assert (await bridge.order("attack infantry far"))["success"]
    await bridge.play(0.2)
    assert len(bridge.forces()) == 2


async def test_she_is_asked_again_when_her_answer_comes_while_the_game_stutters():
    bridge = await at_the_board()
    bridge.gateway.fresh = None
    await bridge.order("attack infantry far")
    await bridge.play(1.5)
    assert len(bridge.forces()) == 2


async def test_the_first_question_waits_a_moment_for_the_enemies_that_arrive():
    bridge = Bridge()
    await bridge.play(0.5, enemies=CLOSED)
    assert bridge.forces() == [] and bridge.sent_orders.number == 1
    await bridge.play(0.2, enemies=enemies(core=1, infantry=2))
    assert "infantry (2)" in bridge.forces()[0]["state"]


async def test_a_board_with_every_enemy_shielded_is_a_question_only_without_an_order():
    bridge = Bridge()
    await bridge.play(1.3, enemies=CLOSED)
    assert len(bridge.forces()) == 1
    await bridge.order("move south")
    await bridge.play(1)
    bridge.arrived = bridge.sent_orders.orders
    await bridge.play(8)
    assert len(bridge.forces()) == 1


async def test_a_question_that_gets_no_answer_is_asked_again():
    bridge = await at_the_board()
    await bridge.play(19)
    assert len(bridge.forces()) == 1
    await bridge.play(2)
    assert len(bridge.forces()) == 2


async def test_nothing_is_asked_when_only_missiles_are_left_and_the_ship_stays_hers():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    missile = dict(id=9, kind="missile", x=1.0, z=1.0, open=True)
    await bridge.play(3, enemies=[missile], flyable=False)
    assert len(bridge.forces()) == 1
    assert list(bridge.offered()) == ["hack_move"] and bridge.sent_orders.number == 1

    # Another wave is a question, and the missile is not in it: no order can name it.
    await bridge.play(0.3, enemies=[missile, *enemies(core=1, turret=2)], flyable=True)
    assert len(bridge.forces()) == 2
    assert "missile" not in bridge.forces()[-1]["state"]


async def test_a_pause_asks_nothing_and_forgets_nothing():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    bridge.mode = "paused"
    for board in (True, False):
        bridge.board = board
        await bridge.play(5)
        assert len(bridge.forces()) == 1
    bridge.mode, bridge.board = "hacking", True
    await bridge.play(0.3)
    assert bridge.flying == "attack infantry far"


async def test_f8_gives_the_human_the_ship_for_the_rest_of_the_hack():
    bridge = await at_the_board()
    await bridge.play(0.3, taken=True)
    assert not bridge.offered() and bridge.sent_orders is None
    # She was still deciding.
    assert (await bridge.order("attack core far"))["message"] == phrase(
        "results.hack_orders.taken", Human="Vedal")
    # The next board of this hack follows after a moment without one.
    bridge.board = False
    await bridge.play(1)
    bridge.board = True
    await bridge.play(3, number=2)
    assert bridge.sent_orders is None and len(bridge.forces()) == 1
    assert sum("F8" in text for text, _ in bridge.sent()) == 1

    bridge.mode = "world"
    await bridge.play(3)
    bridge.mode = "hacking"
    await bridge.play(0.2, number=3, taken=False)
    assert bridge.offered() and len(bridge.forces()) == 2


async def test_the_ship_is_the_humans_while_neuro_is_away():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(1)
    await bridge.session.release()
    assert bridge.sent_orders is None
    await bridge.reconnect()
    await bridge.play(0.3)
    assert bridge.sent_orders.number == 1
    assert RULES in bridge.socket.contexts() and len(bridge.forces()) == 1


async def test_a_dialogue_choice_goes_before_a_question_about_the_board():
    """What becomes of the machine is asked once the board has gone."""
    bridge = await at_the_board()
    bridge.mode = "world"
    choice = dict(kind="hack", menu=1, options=["Detonate"], cursor=None, confirm_delay=0.0,
                  hold="free")
    await bridge.step(bridge.now + 0.1, mode="menu", player="9S", choice=choice)
    assert not bridge.offered()
    assert bridge.forces()[-1]["action_names"] == ["choose"]
