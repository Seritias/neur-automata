"""Neuro flies the hacking minigame: when she is asked, and what becomes of her order."""

import asyncio

import pytest
from helpers import Bridge as PlainBridge
from helpers import enemy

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
                      and (order.do != "attack" or order.target in here)), None)
        return {"flown_by": "neuro", "orders": orders.orders, "entry": entry}

    async def order(self, written: str) -> dict:
        """Neuro's order: "attack infantry far" or "move north"."""
        do, *rest = written.split()
        fields = ("target", "tactic") if do == "attack" else ("place",)
        return await self.act(f"hack_{do}", dict(zip(fields, rest, strict=True)))

    @property
    def sent_orders(self):
        return self.gateway.controls[-1].hack

    @property
    def flying(self) -> str:
        """The order that the adapter has."""
        return "; ".join(" ".join(filter(None, (e.do, e.target, getattr(e, "tactic", ""))))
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


@pytest.mark.parametrize(
    "fields", [{"flyable": False}, {"taken": True}, {"stage": "aef"}, None])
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


@pytest.mark.parametrize("name, data", [
    ("hack_attack", {"target": "tank", "tactic": "far"}), ("hack_attack", {"target": "core"}),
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


async def test_an_order_for_a_kind_that_has_gone_meanwhile_is_not_taken():
    bridge = await at_the_board()
    await bridge.order("attack core close")
    result = await bridge.order("attack turret far")
    assert result["success"] and "turret" in result["message"]
    await bridge.play(0.2)
    assert bridge.flying == "attack core close" and len(bridge.forces()) == 2


async def test_blocks_can_be_named_only_while_nothing_else_can_be_hurt():
    blocks = [dict(id=number, kind="block", x=0.0, z=float(number), open=True)
              for number in range(11, 16)]
    guarded = enemies(core=1, infantry=4) + blocks
    refused = phrase("results.hack_orders.blocks") + phrase(
        "results.hack_orders.open", targets="infantry")
    bridge = Bridge()
    await bridge.play(1, enemies=CLOSED + blocks)
    assert bridge.offered()["hack_attack"]["target"]["enum"] == ["block", "core"]
    # A guard comes into the open before she has answered.
    await bridge.play(0.2, enemies=guarded)
    assert (await bridge.order("attack block close"))["message"] == refused
    await bridge.play(0.2)
    assert bridge.flying == "" and len(bridge.forces()) == 2  # asked again at once

    # The same while the ship carries out that order.
    bridge = Bridge()
    await bridge.play(1, enemies=CLOSED + blocks)
    await bridge.order("attack block close")
    await bridge.play(1.5)
    asked = len(bridge.forces())
    await bridge.play(0.2, enemies=guarded)
    assert len(bridge.forces()) == asked + 1 and bridge.flying == "attack block close"
    assert bridge.offered()["hack_attack"]["target"]["enum"] == ["core", "infantry"]
    assert (await bridge.order("attack infantry close"))["success"]


@pytest.mark.parametrize("change", [
    {"enemies": enemies(core=1, infantry=2, turret=1)},
    {"enemies": enemies(infantry=4) + enemies(core=1)}, {"lives": 2}])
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


async def test_with_her_target_alone_on_the_board_only_time_brings_the_next_question():
    """Most of these hacks are over before she could answer."""
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(core=1))
    await bridge.play(1, lives=2)  # while she decides
    await bridge.order("attack core far")
    await bridge.play(3)
    await bridge.play(1.5, lives=1)
    assert len(bridge.forces()) == 1 and bridge.flying == "attack core far"
    await bridge.play(1)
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


async def test_without_an_order_she_is_asked_although_nothing_can_be_hurt():
    """On long boards the next enemies come only when the ship flies on."""
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(0.5, enemies=CLOSED)
    assert len(bridge.forces()) == 1  # the shield may be about to fall
    await bridge.play(1.5)
    assert len(bridge.forces()) == 2
    await bridge.order("attack core far")
    await bridge.play(10)
    assert len(bridge.forces()) == 2
    await bridge.play(0.2, no_damage_for=3.0)
    assert phrase("forces.hack_orders.shield", target="core") in bridge.forces()[-1]["state"]


async def test_she_is_asked_for_the_next_order_while_the_last_few_are_left():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(core=1, infantry=5, turret=1))
    await bridge.order("attack infantry far")
    await bridge.play(2)
    assert len(bridge.forces()) == 1
    await bridge.play(0.2, enemies=enemies(core=1, infantry=3, turret=1))
    assert len(bridge.forces()) == 2 and bridge.forces()[-1]["priority"] == "medium"
    assert bridge.forces()[-1]["query"] == phrase("forces.hack_orders.after")

    assert "attack infantry, far" in (await bridge.order("attack turret close"))["message"]
    await bridge.play(2, enemies=enemies(core=1, infantry=2, turret=1))
    assert bridge.flying == "attack infantry far; attack turret close"
    assert len(bridge.forces()) == 2
    await bridge.play(0.5, enemies=enemies(core=1, turret=1))
    assert bridge.flying == "attack turret close"


@pytest.mark.parametrize("core_shielded, told", [
    (False, True),
    (True, False),  # an attack on the core would wait
])
async def test_the_question_says_when_an_answer_replaces_both_of_her_orders(
        core_shielded, told):
    rows = enemies(core=1, infantry=3, turret=1)
    rows[0]["open"] = not core_shielded
    bridge = Bridge()
    await bridge.play(0.3, enemies=rows)
    await bridge.order("attack infantry far")
    await bridge.play(2)
    await bridge.order("attack turret close")
    await bridge.play(2.5, lives=2)
    force = bridge.forces()[-1]
    assert "After that: attack turret, close." in force["state"]
    assert force["query"].endswith(phrase("forces.hack_orders.replaces")) == told


async def test_her_answer_replaces_an_order_that_leads_to_nothing():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(core=1, armoured=2, turret=1))
    await bridge.order("attack armoured far")
    await bridge.play(2, no_damage_for=3.0)
    assert bridge.forces()[-1]["query"] == phrase("forces.hack_orders.query")
    assert phrase("forces.hack_orders.no_damage", target="armoured", seconds=3) in (
        bridge.forces()[-1]["state"])
    await bridge.order("attack turret close")
    await bridge.play(0.1)
    assert bridge.flying == "attack turret close"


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


@pytest.mark.parametrize("end", [
    dict(enemies=[]), dict(enemies=enemies(block=2)), dict(lives=0)])
async def test_the_ship_is_the_humans_from_the_end_of_the_fight_until_another_core_comes(end):
    """In one hack of the story the ship has to fly on after the last core, to a place that
    is on no board."""
    bridge = await at_the_board()
    await bridge.play(0.2, **end)
    assert (await bridge.order("move south"))["message"] == phrase("results.hack_orders.over")
    await bridge.play(2)
    assert bridge.sent_orders is None and len(bridge.forces()) == 1

    await bridge.play(0.3, enemies=enemies(core=1), lives=3)
    assert bridge.sent_orders and len(bridge.forces()) == 2


async def test_she_is_asked_again_when_her_answer_comes_while_the_game_stutters():
    bridge = await at_the_board()
    bridge.gateway.fresh = None
    await bridge.order("attack infantry far")
    await bridge.play(1.5)
    assert len(bridge.forces()) == 2


async def test_a_question_that_gets_no_answer_is_asked_again():
    bridge = await at_the_board()
    await bridge.play(19)
    assert len(bridge.forces()) == 1
    await bridge.play(2)
    assert len(bridge.forces()) == 2


async def test_a_pause_asks_nothing_and_forgets_nothing():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    bridge.mode = "paused"
    for board in (True, False):
        bridge.board = board
        await bridge.play(5)
        assert len(bridge.forces()) == 1
    result = await bridge.order("attack infantry far")
    assert result["message"] == "The ship follows this order now. The game is paused."
    bridge.mode, bridge.board = "hacking", True
    await bridge.play(0.3)
    assert bridge.flying == "attack infantry far"


async def test_f8_gives_the_human_the_ship_until_it_is_pressed_again():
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
    # Given back between two boards. She is asked at once.
    bridge.board = False
    await bridge.play(0.5, taken=False)
    bridge.board = True
    await bridge.play(0.3, number=3)
    assert bridge.offered() and len(bridge.forces()) == 2
    assert sum("F8" in text for text, _ in bridge.sent()) == 2
    # Given back on the same board, with nothing left of her order.
    await bridge.order("attack infantry far")
    await bridge.play(1, taken=True)
    await bridge.play(0.3, taken=False, enemies=enemies(core=1))
    assert phrase("forces.hack_orders.order_done") in bridge.forces()[-1]["state"]
    assert sum("F8" in text for text, _ in bridge.sent()) == 4
    await bridge.play(0.3, taken=True)

    # 9S also hacks from a machine that he steers.
    for number, before, told in ((4, "world", 5), (5, "controlling", 6)):
        bridge.mode = before
        await bridge.play(3)
        bridge.mode = "hacking"
        asked = len(bridge.forces())
        await bridge.play(0.2, number=number, taken=False)
        assert bridge.offered() and len(bridge.forces()) == asked + 1
        assert sum("F8" in text for text, _ in bridge.sent()) == told  # the hack ended, not F8
        await bridge.play(0.3, taken=True)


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


def walk(*sides: str, first: int = 0, **fields) -> dict:
    """The ways that lead on, each with an ID of its own."""
    return dict(ways=[dict(id=first + i, side=side) for i, side in enumerate(sides)], **fields)


async def in_the_network() -> Bridge:
    bridge = Bridge()
    await bridge.play(1.3, stage="ab5", enemies=[], time_left=None, walk=walk("north", "south"))
    return bridge


async def test_an_answer_goes_by_the_ways_that_the_question_was_about():
    bridge = await in_the_network()
    force, = bridge.forces()
    assert force["action_names"] == ["hack_move"] and "north, south" in force["state"]
    await bridge.act("hack_move", {"place": "north"})
    await bridge.play(3)
    assert bridge.sent_orders.list[0].way == 0 and len(bridge.forces()) == 1

    # A fork comes into sight. By the time she answers the ship is past it.
    await bridge.play(0.3, walk=walk("north", "west", "south", first=10, fork=dict(x=0.0, z=9.0)))
    assert len(bridge.forces()) == 2 and "9 m north" in bridge.forces()[-1]["state"]
    await bridge.play(0.3, walk=walk("west", "east", first=20))
    await bridge.act("hack_move", {"place": "west"})
    await bridge.play(0.3)
    assert bridge.sent_orders.list[0].way == 11
    await bridge.play(3, walk=walk("south", first=30, fork=dict(x=0.0, z=9.0)))
    assert "dead end" in bridge.forces()[-1]["state"]


async def test_a_node_is_named_and_opened_and_no_question_comes_while_a_text_is_open():
    bridge = await in_the_network()
    await bridge.act("hack_move", {"place": "north"})
    nodes = [dict(id=700, x=3.0, z=0.0), dict(id=600, x=0.0, z=4.0)]
    await bridge.play(1.5, walk=walk("north", "south", nodes=nodes))
    assert bridge.offered()["hack_open"]["node"]["enum"] == ["node-1", "node-2"]
    await bridge.act("hack_open", {"node": "node-2"})
    await bridge.play(1.5)
    assert bridge.sent_orders.list[0].node == 600 and len(bridge.forces()) == 2

    bridge.arrived = bridge.sent_orders.orders
    await bridge.play(5, walk=walk("north", "south", nodes=nodes[:1], opened=1, text_open=True))
    assert len(bridge.forces()) == 2
    assert phrase("context.hack_walk.opened", node="node-2") in bridge.socket.contexts()
    # The game stands still while a document is open. Then comes a window with what was found.
    bridge.board = False
    await bridge.play(5, walk=walk("north", "south", nodes=nodes[:1], opened=1))
    bridge.board = True
    await bridge.play(1)
    assert len(bridge.forces()) == 2
    await bridge.play(1)
    assert len(bridge.forces()) == 3
    assert bridge.offered()["hack_open"]["node"]["enum"] == ["node-1"]

    # The game shows for some seconds that the time is up.
    await bridge.play(0.3, time_left=0.4)
    await bridge.play(8, time_left=0.0)
    assert len(bridge.forces()) == 3 and not bridge.offered()
    assert bridge.socket.contexts().count(phrase("context.hack_walk.time_up")) == 1


async def test_where_a_node_waits_farther_in_is_no_dead_end():
    states = []
    for here in (True, False):
        bridge = Bridge()
        arm = dict(ways=[dict(id=0, side="east", state="flown", metres=8.0)], node_here=here,
                   nodes=[dict(id=600, x=-5.0 if here else 20.0, z=0.0)])
        await bridge.play(1.3, stage="ac8", enemies=[], time_left=None, walk=arm)
        states.append(bridge.forces()[-1]["state"])
    assert states[0].startswith("Ways from here: east") and "node-1" in states[0]
    assert states[1].startswith("This is a dead end. Ways from here: east")


async def test_she_is_asked_again_with_only_a_shielded_core_in_sight():
    bridge = Bridge()
    ways = walk("north", "west", "south")
    await bridge.play(1.3, stage="aea", enemies=CLOSED, time_left=None, walk=ways)
    await bridge.order("attack core far")
    await bridge.play(6)
    assert len(bridge.forces()) == 2
    guards = phrase("forces.hack_walk.guards")
    assert guards in bridge.forces()[-1]["state"]
    await bridge.order("attack core far")
    await bridge.play(10, walk=ways | dict(text_open=True))
    assert len(bridge.forces()) == 2

    # The human flies out of sight of it and gives the ship back. She is asked at once.
    await bridge.play(1, taken=True, enemies=[], walk=ways)
    await bridge.play(0.4, taken=False)
    assert len(bridge.forces()) == 3 and bridge.forces()[-1]["priority"] == "high"
    await bridge.act("hack_move", {"place": "north"})
    # An action stays while the question that offers it is open.
    await bridge.play(1.5, enemies=enemies(infantry=1))
    assert bridge.forces()[-1]["action_names"] == ["hack_attack", "hack_move"]
    await bridge.play(0.3, enemies=[])
    assert len(bridge.forces()) == 4 and "hack_attack" in bridge.offered()


async def test_in_a_fight_with_ways_she_can_attack_or_fly_on():
    bridge = Bridge()
    core = dict(id=1, kind="core", x=0.0, z=3.0, open=False)
    ways = walk("north", "west", "south", cores=True)
    await bridge.play(1.3, stage="aea", enemies=[core], time_left=None, walk=ways)
    assert phrase("context.hack_walk.fight") in bridge.socket.contexts()
    assert bridge.forces()[-1]["action_names"] == ["hack_attack", "hack_move"]
    await bridge.act("hack_move", {"place": "west"})
    await bridge.play(0.3)
    assert bridge.sent_orders.list[0].way == 1

    infantry = dict(id=2, kind="infantry", x=-9.0, z=0.0, open=True)
    await bridge.play(1.5, enemies=[core, infantry])
    assert len(bridge.forces()) == 2 and "Ways from here" in bridge.forces()[-1]["state"]
    await bridge.order("attack infantry far")
    await bridge.play(0.3)
    assert bridge.flying == "attack infantry far"
    asked = len(bridge.forces())
    await bridge.play(1.5, lives=0)
    assert len(bridge.forces()) == asked  # the ship starts again in a moment

    # Nobody is in the picture any more, so she decides where to go. The order stands until then.
    await bridge.play(1.5, lives=3, enemies=[])
    assert bridge.forces()[-1]["action_names"] == ["hack_move"]
    assert bridge.flying == "attack infantry far"
    # The ship is destroyed and put back. The attack goes on where there is one of the kind, and
    # she is asked at once.
    bridge.board = False
    await bridge.play(0.2)
    bridge.board = True
    asked = len(bridge.forces())
    await bridge.play(0.4, number=2, lives=3, enemies=[core, infantry])
    assert phrase("context.hack_walk.restarted") in bridge.socket.contexts()
    assert bridge.sent_orders.number == 2 and bridge.flying == "attack infantry far"
    assert "Your order now: attack infantry, far." in bridge.forces()[asked]["state"]
    await bridge.play(0.3, number=3, enemies=[])
    assert bridge.sent_orders.number == 3 and bridge.flying == ""
    # She has been away, and the core is out of the picture.
    await bridge.reconnect()
    await bridge.play(1.3)
    assert phrase("context.hack_walk.fight") in bridge.socket.contexts()


async def test_shut_in_with_enemies_she_moves_within_the_room_and_not_along_a_way():
    bridge = Bridge()
    ways = walk("north", "south")
    await bridge.play(1.3, stage="aba", enemies=[], time_left=None, walk=ways)
    blocked = dict(ways=[way | dict(state="blocked") for way in ways["ways"]], shut=True)
    await bridge.play(0.2, enemies=enemies(infantry=2), walk=blocked | dict(arena=True))
    # An answer to the question from before would now mean a part of the room.
    await bridge.order("move north")
    assert bridge.sent_orders.list == []
    await bridge.play(1.5)
    assert len(bridge.offered()["hack_move"]["place"]["enum"]) == 9
    await bridge.order("move north")
    await bridge.play(0.1)
    assert bridge.flying == "move north"

    # The room is won, and the ways are still blocked. She can only open the node.
    await bridge.play(1.5, enemies=[], walk=blocked | dict(nodes=[dict(id=5, x=1.0, z=1.0)]))
    assert bridge.forces()[-1]["action_names"] == ["hack_open"]


async def test_a_node_can_lead_to_an_arena_and_back():
    bridge = Bridge()
    nodes = [dict(id=700, x=3.0, z=0.0), dict(id=600, x=0.0, z=4.0)]
    ring = dict(stage="ab6", enemies=[], time_left=None)
    await bridge.play(1.5, **ring, walk=walk("north", "south", nodes=nodes))
    await bridge.act("hack_open", {"node": "node-1"})
    told = len(bridge.socket.contexts())
    bridge.board = False  # the picture fades
    await bridge.play(0.3)
    assert (await bridge.act("hack_open", {"node": "node-2"}))["message"] == phrase(
        "results.hack_walk.not_now")
    bridge.board = True
    for board in range(2, 4):  # the fight, and once more after the ship is destroyed
        core = dict(id=1, kind="core", x=0.0, z=3.0, open=True)
        await bridge.play(1.5, number=board, walk=None, enemies=[core])
        assert "hack_attack" in bridge.forces()[-1]["action_names"]
    # The fight is lost, and the ship is back at the node, which waits again under its name.
    await bridge.order("attack core close")
    await bridge.play(0.5, enemies=[], lives=0)
    await bridge.play(1.7, number=4, lives=3, **ring, walk=walk("north", "south", nodes=nodes))
    assert phrase("context.hack_walk.won") not in bridge.socket.contexts()
    assert bridge.offered()["hack_open"]["node"]["enum"] == ["node-1", "node-2"]
    assert bridge.sent_orders.list == []
    await bridge.play(1.5, number=5, walk=None, enemies=[core])
    await bridge.play(0.5, enemies=[])
    bridge.board = False
    await bridge.play(1)
    bridge.board = True
    # Back at the node, which is open now. The other one keeps its name.
    await bridge.play(1.7, number=6, **ring, walk=walk("north", "south", nodes=nodes[1:]))
    assert bridge.offered()["hack_open"]["node"]["enum"] == ["node-2"]
    lines = [*(phrase(f"context.hack_walk.{name}")
               for name in ("arena_first", "restarted", "restarted", "won")),
             phrase("context.hack_walk.opened", node="node-1")]
    assert [text for text in bridge.socket.contexts()[told:] if text in lines] == lines

    # The bridge connects again in an arena.
    await bridge.play(0.3, number=7, walk=None, enemies=[core])
    await bridge.reconnect()
    await bridge.play(1.5)
    await bridge.play(1.7, number=8, **ring, walk=walk("north", "south"))
    assert phrase("context.hack_walk.rules") in bridge.socket.contexts()


async def test_hacks_that_follow_each_other_end_with_their_result_and_have_one_set_of_rules(
    monkeypatch,
):
    monkeypatch.setattr("neur_automata.hacks.RULES_SECONDS", 300)
    bridge = await at_the_board()
    bridge.player = "2B"
    core, over = enemies(core=1), []
    for number, end in enumerate((
        dict(lives=1, enemies=[]),
        dict(lives=0),
        dict(time_left=0.0),
        dict(),  # left
    ), 2):
        bridge.mode = "world"
        await bridge.play(3)
        over.append(bridge.socket.contexts()[-1])
        bridge.mode = "hacking"
        await bridge.play(1, number=number, lives=3, time_left=9.0, enemies=core)
        await bridge.play(0.2, **end)
    bridge.mode = "world"
    await bridge.play(3)
    over.append(bridge.socket.contexts()[-1])
    assert [text.splitlines()[0] for text in over[1:]] == [
        "The hacking minigame is won.",
        "The hacking minigame is lost: the ship was destroyed.",
        "The hacking minigame is lost: the time was up.",
        "2B's hacking minigame is over.",
    ]
    assert bridge.socket.contexts().count(RULES) == 1
    bridge.mode = "hacking"
    await bridge.play(300, number=9)
    bridge.mode = "world"
    await bridge.play(3)
    bridge.mode = "hacking"
    await bridge.play(1, number=10)
    assert bridge.socket.contexts().count(RULES) == 2


async def test_a_hack_that_replaces_the_idle_question_does_not_bring_it_back_a_minute_later():
    bridge = Bridge()

    async def fight(until):
        for at in range(round(bridge.now) + 1, until):
            await bridge.step(at, player="9S", enemies=[enemy("a")])

    await fight(330)
    for start in (400, 500):  # she answers nothing
        bridge.now = float(round(bridge.now))
        await bridge.play(2, number=start)
        await fight(start)
    idle = [force for force in bridge.forces() if "The fight has run" in force["query"]]
    # Early, because she has never had the gun on, and five minutes later.
    assert [force["query"].split()[-4] for force in idle] == ["10", "310"]
