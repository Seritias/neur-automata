"""Neuro flies the hacking minigame: when she is asked, and what becomes of her list."""

import asyncio

import pytest
from helpers import Bridge as PlainBridge

from neur_automata import cli
from neur_automata.models import HackBoard
from neur_automata.neuro_text import phrase

GUARDS_THEN_CORE = ["attack infantry far", "attack core close"]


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
                           enemies=enemies(core=1, infantry=2), flyable=True)
        self.mode = "hacking"
        self.player = "9S"

    async def play(self, seconds: float = 0.1, **changes):
        """Let the board run on. A change stays until the next one."""
        self.fields.update(changes)
        for _ in range(round(seconds * 10)):
            board = None
            if self.mode == "hacking":
                board = HackBoard.model_validate({**self.fields, **self.flight()})
            await self.step(self.now + 0.1, mode=self.mode, player=self.player, hack_board=board)

    def flight(self) -> dict:
        """What the adapter says about the list it was given last."""
        orders = self.gateway.controls[-1].hack if self.gateway.controls else None
        if orders is None or self.fields.get("taken"):
            return {"flown_by": "human"}
        here = {enemy["kind"] for enemy in self.fields["enemies"]}
        entry = next((i for i, e in enumerate(orders.list) if e.target in here), None)
        return {"flown_by": "neuro", "orders": orders.orders, "entry": entry}

    async def order(self, *entries) -> dict:
        """Neuro sends a list, given here as the bridge writes it out for her."""
        return await self.act("hack_orders", {"orders": [
            dict(zip(("do", "target", "distance"), entry.split(), strict=False))
            if isinstance(entry, str) else entry for entry in entries
        ]})

    @property
    def sent_orders(self):
        return self.gateway.controls[-1].hack

    @property
    def flying(self) -> list[str]:
        """The list that the adapter has."""
        return [" ".join(filter(None, (e.do, e.target, getattr(e, "distance", ""))))
                for e in self.sent_orders.list]

    def offered(self) -> bool:
        return any(action["name"] == "hack_orders" for action in self.session.registered)


async def at_the_board(**options) -> Bridge:
    bridge = Bridge(**options)
    await bridge.play(0.3)
    return bridge


async def test_she_is_asked_when_a_board_starts_and_her_list_reaches_the_adapter():
    bridge = await at_the_board()
    force, = bridge.forces()
    assert force["action_names"] == ["hack_orders"] and force["priority"] == "high"
    assert "infantry (2)" in force["state"]
    # The ship is hers before she has answered, without orders.
    assert bridge.sent_orders.number == 1 and bridge.flying == []

    assert (await bridge.order(*GUARDS_THEN_CORE, "move north"))["success"]
    before = bridge.sent_orders.orders
    await bridge.play(3)
    assert bridge.flying == [*GUARDS_THEN_CORE, "move north"]
    assert bridge.sent_orders.orders != before
    assert len(bridge.forces()) == 1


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


async def test_the_switch_leaves_every_hack_to_the_human(monkeypatch):
    bridge = await at_the_board(hack_pilot=False)
    assert not bridge.offered() and bridge.forces() == [] and bridge.sent_orders is None
    await bridge.reconnect()
    assert "hack_orders" not in bridge.socket.contexts()[0]

    options = {}

    class Session:
        def __init__(self, *_, **given):
            options.update(given)

        async def run(self):
            pass

    monkeypatch.setattr(cli, "NeuroSession", Session)
    for flags, wanted in ((["--no-hack-pilot"], False), ([], True)):
        monkeypatch.setattr("sys.argv", ["neur-automata", "bridge", "--port", "0", *flags])
        await cli_main()
        assert options["hack_pilot"] is wanted


async def cli_main():

    await asyncio.to_thread(cli.main)


async def test_a_board_stays_hers_between_two_waves():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(2, flyable=False, enemies=[dict(id=1, kind="core", x=0.0, z=5.0, open=False)])
    assert bridge.offered() and bridge.flying == GUARDS_THEN_CORE
    assert len(bridge.forces()) == 1  # nothing can be attacked, so there is nothing to ask


async def test_what_the_ship_cannot_do_is_left_out_and_the_rest_counts():
    bridge = await at_the_board()
    result = await bridge.order("attack core-1 far", "attack infantry far", 7, "move up")
    assert result["success"]
    assert all(entry in result["message"] for entry in ("attack core-1 far", "7", "move up"))
    await bridge.play()
    assert bridge.flying == ["attack infantry far"]

    # The schema asks for a distance in every entry.
    result = await bridge.order("move north close", "attack turret")
    await bridge.play()
    assert "attack turret" in result["message"] and bridge.flying == ["move north"]

    # Eight count.
    result = await bridge.order(*["attack turret far"] * 8, "move north")
    await bridge.play()
    assert "move north" in result["message"] and bridge.flying == ["attack turret far"] * 8


@pytest.mark.parametrize("data", [{"orders": [{"do": "land"}]}, {"orders": []}, {"orders": 3}, {}])
async def test_an_answer_without_an_order_changes_nothing_and_she_is_asked_afresh(data):
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(2)
    result = await bridge.act("hack_orders", data)
    # A failure would repeat the old question, about a board that has moved on.
    assert result["success"]
    await bridge.play(2)
    assert bridge.flying == GUARDS_THEN_CORE and len(bridge.forces()) == 2


async def test_another_kind_of_guard_is_a_new_question_but_only_one_at_a_time():
    bridge = await at_the_board()
    await bridge.play(3, enemies=enemies(core=1, infantry=6, turret=1))
    assert len(bridge.forces()) == 1  # the first one is still open
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(2)
    assert len(bridge.forces()) == 2 and "turret (1)" in bridge.forces()[-1]["state"]
    assert bridge.forces()[-1]["priority"] == "medium"  # the ship has orders meanwhile
    await bridge.order(*GUARDS_THEN_CORE)
    # Her list means all infantry, so more of it changes nothing.
    await bridge.play(10, enemies=enemies(core=1, infantry=9, turret=2))
    assert len(bridge.forces()) == 2


async def test_she_is_asked_when_nothing_of_her_list_is_on_the_board():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    await bridge.play(2)
    assert len(bridge.forces()) == 1
    await bridge.play(1, enemies=enemies(core=1))
    assert len(bridge.forces()) == 2


async def test_she_is_told_when_her_shots_do_nothing():
    bridge = await at_the_board()
    await bridge.order("attack core close")
    await bridge.play(5, no_damage_for=5.0)
    assert len(bridge.forces()) == 1
    await bridge.play(2, no_damage_for=6.2)
    assert len(bridge.forces()) == 2 and "6 s" in bridge.forces()[-1]["state"]
    await bridge.order("attack core close")
    await bridge.play(4)
    assert len(bridge.forces()) == 2
    await bridge.play(4)
    assert len(bridge.forces()) == 3


async def test_a_question_waits_for_the_end_of_what_she_is_saying_while_the_ship_has_orders():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    bridge.session.hear_speech({"isFinal": False})
    await bridge.play(3, enemies=enemies(core=1, infantry=2, armoured=1))
    assert len(bridge.forces()) == 1
    bridge.session.hear_speech({"isFinal": True})
    await bridge.play(0.2)
    assert len(bridge.forces()) == 2

    # Without anything to do, the ship cannot wait that long.
    await bridge.order("attack infantry far")
    bridge.session.hear_speech({"isFinal": False})
    await bridge.play(2, enemies=enemies(core=1))
    assert len(bridge.forces()) == 3


async def test_her_list_goes_along_to_the_next_board_without_its_moves():
    bridge = await at_the_board()
    await bridge.order("move north", *GUARDS_THEN_CORE)
    await bridge.play(2)
    orders = bridge.sent_orders.orders
    await bridge.play(0.3, number=2)
    assert bridge.sent_orders.number == 2 and bridge.sent_orders.orders > orders
    assert bridge.flying == GUARDS_THEN_CORE


async def test_a_board_that_her_list_covers_is_told_and_not_asked_about():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(3, number=2)
    assert len(bridge.forces()) == 1 and bridge.offered()
    told = [text for text in bridge.socket.contexts() if "infantry (2)" in text]
    assert len(told) == 1 and "attack infantry far" in told[0]
    # Her list names no turret.
    await bridge.play(1, number=3, enemies=enemies(core=1, infantry=2, turret=1))
    assert len(bridge.forces()) == 2


async def test_a_board_that_opens_with_every_enemy_shielded_is_a_question_only_without_a_list():
    closed = [dict(id=1, kind="core", x=0.0, z=5.0, open=False)]
    bridge = Bridge()
    await bridge.play(0.3, enemies=closed)
    assert len(bridge.forces()) == 1

    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(3, number=2)
    assert bridge.flying == GUARDS_THEN_CORE
    assert len(bridge.forces()) == 1


async def test_a_lone_open_core_is_no_question_when_her_list_has_it():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    bridge.mode = "world"
    await bridge.play(10)
    assert not bridge.offered() and bridge.sent_orders is None
    bridge.mode = "hacking"
    await bridge.play(3, number=2, enemies=enemies(core=1))
    assert bridge.flying == GUARDS_THEN_CORE and len(bridge.forces()) == 1

    await bridge.order("attack infantry far")
    await bridge.play(3, number=3)
    assert len(bridge.forces()) >= 2


async def test_the_question_ends_with_its_board_and_the_late_answer_is_for_the_next_one():
    bridge = await at_the_board()
    await bridge.play(0.3, number=2)
    commands = [m["command"] for m in bridge.socket.messages]
    # Taking the action back is what ends a request.
    assert commands[-3:] == ["actions/unregister", "actions/register", "actions/force"]
    assert len(bridge.forces()) == 2

    bridge.mode = "world"
    await bridge.play(3)
    assert not bridge.offered()
    result = await bridge.order(*GUARDS_THEN_CORE)
    assert result["success"]
    bridge.mode = "hacking"
    await bridge.play(0.2, number=3)
    assert bridge.flying == GUARDS_THEN_CORE


async def test_a_question_that_gets_no_answer_is_asked_again():
    bridge = await at_the_board()
    await bridge.play(19)
    assert len(bridge.forces()) == 1
    await bridge.play(2)
    assert len(bridge.forces()) == 2


async def test_a_later_question_that_gets_no_answer_is_asked_again():
    """The ship flies on by her list, which leaves out what has arrived."""
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(2, enemies=enemies(core=1, infantry=2, armoured=1))
    assert len(bridge.forces()) == 2
    await bridge.play(21)
    assert len(bridge.forces()) == 3


async def test_an_answer_that_cannot_be_read_is_asked_for_again_at_once():
    bridge = await at_the_board()
    broken = {"name": "hack_orders", "data": '{"orders": [{"do": "attack"'}
    assert "Invalid" in bridge.session.act("broken", broken)["message"]
    await bridge.play(2)
    assert len(bridge.forces()) == 2


async def test_a_list_right_after_one_that_does_not_count_is_not_asked_for_again():
    bridge = await at_the_board()
    await bridge.order()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(3)
    assert bridge.flying == GUARDS_THEN_CORE and len(bridge.forces()) == 1


async def test_the_question_of_the_next_hack_waits_for_the_end_of_what_she_is_saying():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    bridge.mode = "world"
    await bridge.play(5)
    bridge.session.hear_speech({"isFinal": False})
    bridge.mode = "hacking"
    await bridge.play(1, number=2, enemies=enemies(core=1, infantry=2, turret=1))
    assert bridge.flying == GUARDS_THEN_CORE and len(bridge.forces()) == 1
    bridge.session.hear_speech({"isFinal": True})
    await bridge.play(0.2)
    assert len(bridge.forces()) == 2


async def test_she_hears_that_a_hack_has_started_before_she_is_asked_about_it():
    bridge = Bridge()
    bridge.mode = "world"
    await bridge.play(2)
    bridge.mode = "hacking"
    await bridge.play(0.1)
    started = phrase("context.hacking_entered", player="9S")
    told = [message["command"] if message["command"] == "actions/force"
            else message.get("data", {}).get("message") for message in bridge.socket.messages]
    assert told.index(started) < told.index("actions/force")


async def test_nothing_is_asked_when_only_missiles_are_left_and_the_ship_stays_hers():
    bridge = await at_the_board()
    await bridge.order("attack infantry far")
    missile = dict(id=9, kind="missile", x=1.0, z=1.0, open=True)
    await bridge.play(3, enemies=[missile], flyable=False)
    assert len(bridge.forces()) == 1
    assert bridge.offered() and bridge.sent_orders.number == 1

    # Another wave is a question, and the missile is not in it: no order can name it.
    await bridge.play(0.3, enemies=[missile, *enemies(core=1, turret=2)], flyable=True)
    assert len(bridge.forces()) == 2
    assert "missile" not in bridge.forces()[-1]["state"]


async def test_a_pause_asks_nothing_and_forgets_nothing():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    bridge.mode = "paused"
    await bridge.play(5)
    assert bridge.flying == GUARDS_THEN_CORE
    bridge.mode = "hacking"
    await bridge.play(3)
    assert len(bridge.forces()) == 1 and bridge.flying == GUARDS_THEN_CORE


async def test_f8_gives_the_human_the_ship_for_the_rest_of_the_hack():
    bridge = await at_the_board()
    await bridge.play(0.3, taken=True)
    assert not bridge.offered() and bridge.sent_orders is None
    assert sum("F8" in text for text, _ in bridge.sent()) == 1
    # She was still deciding. Her list is there for the next hack.
    assert "Vedal" in (await bridge.order(*GUARDS_THEN_CORE))["message"]
    await bridge.play(3)
    assert bridge.sent_orders is None and len(bridge.forces()) == 1
    await bridge.play(0.2, number=2, taken=False)
    assert bridge.flying == GUARDS_THEN_CORE


async def test_the_ship_is_the_humans_while_neuro_is_away_and_her_list_stays():
    bridge = await at_the_board()
    await bridge.order(*GUARDS_THEN_CORE)
    await bridge.play(1)
    await bridge.session.release()
    assert bridge.sent_orders is None
    await bridge.reconnect()
    await bridge.play(0.3)
    assert bridge.flying == GUARDS_THEN_CORE
    assert any("attack infantry far" in text for text in bridge.socket.contexts())


async def test_a_bridge_that_starts_in_the_middle_of_a_hack_begins_with_an_empty_list():
    """The adapter still has a list of the bridge before it, which this one does not know."""
    bridge = Bridge()
    bridge.fields.update(orders=4, entry=0, flown_by="human")
    await bridge.play(0.3)
    assert bridge.sent_orders.orders == 0 and bridge.flying == []
    assert len(bridge.forces()) == 1


async def test_a_dialogue_choice_goes_before_a_question_about_the_board():
    """What becomes of the machine is asked once the board has gone."""
    bridge = await at_the_board()
    bridge.mode = "world"
    choice = dict(kind="hack", menu=1, options=["Detonate"], cursor=None, confirm_delay=0.0,
                  hold="free")
    await bridge.step(bridge.now + 0.1, mode="menu", player="9S", choice=choice)
    assert not bridge.offered()
    assert bridge.forces()[-1]["action_names"] == ["choose"]
