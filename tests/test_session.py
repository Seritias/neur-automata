import asyncio
import contextlib
import json
import re

import pytest
from helpers import FULL, SHARED, Bridge, GatewayStub, SocketStub, enemy, scene, wait_for

from neur_automata.choices import ChoiceDesk
from neur_automata.context import MESSAGE_LIMIT
from neur_automata.models import (
    Capabilities,
    DialogueChoice,
    Kill,
    ObjectiveMarker,
    PodState,
    RecoveryItems,
)
from neur_automata.neuro import NeuroSession, actions
from neur_automata.partner import PartnerStance
from neur_automata.world import Loadout


class Running:
    """A NeuroSession ticking and receiving against stubs."""

    def __init__(self, snapshot, **options):
        self.gateway = GatewayStub(snapshot)
        self.session = NeuroSession(self.gateway, "unused", **options)
        self.session.connected = True
        self.socket = SocketStub()
        self.tasks = []

    async def __aenter__(self):
        self.tasks = [
            asyncio.create_task(self.session.tick(self.socket)),
            asyncio.create_task(self.session.receive(self.socket)),
        ]
        await asyncio.sleep(0.15)
        return self

    async def __aexit__(self, *_):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def show(self, snapshot):
        self.gateway.fresh = snapshot

    def registrations(self):
        return [
            [action["name"] for action in m["data"]["actions"]]
            for m in self.socket.commands("actions/register")
        ]
ONE_POD = Loadout(("A",), (("A", "Laser"),))
ALL = ["pod_target", "pod_fire", "pod_program", "pod_status", "pod_taunt", "pod_light"]


def test_action_set_follows_capabilities():
    names = [a["name"] for a in actions(Capabilities(), Loadout())]
    assert names == []
    names = [a["name"] for a in actions(SHARED, Loadout())]
    assert names == ["pod_fire", "pod_status"]
    full = Capabilities(fire=True, independent_target=True, program=True, light=True)
    names = [a["name"] for a in actions(full, ONE_POD)]
    assert names == ALL
    # The descriptions name the human the way the intro does.
    described = {a["name"]: a["description"] for a in actions(full, ONE_POD, human="Vedal")}
    assert "what Vedal is locked onto" in described["pod_target"]
    assert next(a for a in actions(full, ONE_POD) if a["name"] == "pod_target")["schema"] == {
        "type": "object",
        "properties": {"target": {"type": "string"}},
        "required": ["target"],
    }
    # Randy gets the rules and the IDs she has been shown, and nothing free-form.
    randy = actions(full, ONE_POD, randy=True, target_ids=["b-1", "a-1"])
    target = next(a for a in randy if a["name"] == "pod_target")
    assert target["schema"]["properties"]["target"] == {
        "type": "string",
        "enum": ["locked", "bullets", "a-1", "b-1"],
    }


def test_schemas_use_only_keywords_the_specification_supports():
    def keywords(schema: dict) -> set[str]:
        found = set(schema)
        for field in schema.get("properties", {}).values():
            found |= keywords(field)
        return found

    full = Capabilities(
        fire=True, independent_target=True, program=True, light=True, heal=True, self_destruct=True
    )
    pods = Loadout(pods=("A", "B"), programs=(("A", "Laser"), ("B", "Repair")))
    partner = PartnerStance("Vedal")
    partner.partner = "9S"
    desk = ChoiceDesk("Vedal")
    desk.observe(scene(choice=DialogueChoice(
        menu=1, question="Go?", options=["Yes", "No"], cursor=0, confirm_delay=0, closes_in=None,
        hold="free",
    )), 0.0)
    offered = desk.actions() + actions(
        full, pods, healing=("small",), partner=partner.action()
    )
    schemas = {a["name"]: a["schema"] for a in offered if "schema" in a}
    assert set(schemas) == {
        "choose", "pod_target", "pod_fire", "pod_program", "pod_switch", "pod_heal", "pod_light",
        "partner_stance",
    }
    for schema in schemas.values():
        assert keywords(schema) <= {"type", "properties", "required", "enum"}
    # Randy makes up fields for a schema that requires none, unless it is closed.
    heal = next(
        a for a in actions(full, pods, healing=("small",), randy=True) if a["name"] == "pod_heal"
    )
    assert heal["schema"]["additionalProperties"] is False


async def test_a_flight_section_registers_the_missile_burst():
    async with Running(scene(capabilities=SHARED)) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [["pod_fire", "pod_status"]]
        run.show(scene(mode="flight", capabilities=Capabilities(fire=True, program=True),
                       program_name="Missile burst", program_aimed=False))
        await wait_for(lambda: len(run.registrations()) == 2)
        assert run.registrations()[-1] == ["pod_program"]
        assert [a["name"] for a in run.session.registered] == [
            "pod_fire", "pod_program", "pod_status"
        ]


async def test_the_pods_program_does_not_register_a_burst_the_flight_unit_lacks():
    def registered(run):
        return "pod_program" in [action["name"] for action in run.session.registered]

    async with Running(scene()) as run:
        await wait_for(lambda: registered(run))
        run.show(scene(mode="flight", capabilities=SHARED, program_name=""))
        await wait_for(lambda: not registered(run))
        # The story gives the burst back later in the same flight.
        run.show(scene(mode="flight", capabilities=Capabilities(fire=True, program=True),
                       program_name="Missile burst", program_aimed=False))
        await wait_for(lambda: registered(run))
        # The human loads another flight.
        run.show(scene(mode="flight", capabilities=SHARED, program_name=""))
        await wait_for(lambda: not registered(run))
        run.show(scene())
        await wait_for(lambda: any(
            "schema" in action for action in run.session.registered
            if action["name"] == "pod_program"
        ))


async def test_the_pod_is_hers_and_silent_right_after_she_connects():
    async with Running(scene(enemy("a"))) as run:
        await wait_for(lambda: run.gateway.controls)
        await asyncio.sleep(0.3)
        # From the first control on, the human's Pod buttons do nothing.
        assert all(c.takeover and not c.fire for c in run.gateway.controls)
        assert any("Gun off. " in text for text in run.socket.contexts())
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        assert run.socket.result("on")["message"] == "The gun is on now."
        await run.socket.act("off", "pod_fire", {"on": False})
        await wait_for(lambda: not run.gateway.controls[-1].fire)
        assert run.gateway.controls[-1].takeover


def creatures():
    """A hostile, one behind a wall, and three creatures that are not hostile."""
    return (
        enemy("foe", distance=5),
        enemy("wall", name="Biped", distance=8, visible=False),
        enemy("friend", name="Small Flyer", hostile=False, ally=True, distance=11),
        # An unclassified machine that has not noticed the android.
        enemy("idle", name="Medium Biped", hostile=None, distance=12),
        enemy("boar", name="Boar", kind="wildlife", hostile=None, distance=13),
    )


def offered(run, name):
    """The targets the registered action lists, or None when it is not registered."""
    action = next((a for a in run.session.registered if a["name"] == name), None)
    return action and action["schema"]["properties"]["target"]["enum"]


RULE_NAMES = ["locked", "bullets"]


@pytest.mark.parametrize("state", ["on foot", "flight", "shared aim"])
async def test_every_target_randy_is_offered_is_accepted(state):
    fields = {
        "on foot": {"human_target": "boar"},
        "flight": {"mode": "flight", "capabilities": Capabilities(fire=True, program=True)},
        "shared aim": {"capabilities": SHARED},
    }[state]
    first = scene(*creatures(), **(fields if state == "on foot" else {}))
    async with Running(first, randy=True) as run:
        if state != "on foot":
            run.show(scene(*creatures(), **fields))
            await asyncio.sleep(0.25)
        # The status lists every creature here, with an ID only where one can be picked.
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: run.socket.result("status"))
        status = run.socket.result("status")["message"]
        if state == "on foot":
            assert "Small Stubby [small-stubby-1]" in status
        else:
            assert "- Small Stubby: " in status
            assert not re.search(r"\[[a-z0-9-]+\]", status)
        assert "- Small Flyer: " in status
        await asyncio.sleep(0.25)
        if state == "on foot":
            # The boar only because the human has locked it; never the idle machine,
            # which she could name.
            assert offered(run, "pod_target") == [
                *RULE_NAMES, "biped-1", "boar-1", "small-stubby-1",
            ]
        else:
            assert offered(run, "pod_target") == (RULE_NAMES if state == "shared aim" else None)
        for value in offered(run, "pod_target") or ():
            await run.socket.act(value, "pod_target", {"target": value})
            await wait_for(lambda value=value: run.socket.result(value))
            result = run.socket.result(value)
            assert result["success"], result["message"]


async def test_every_id_under_hostiles_in_the_status_is_accepted():
    rows = (
        enemy("foe", distance=5),
        enemy("wall", name="Biped", distance=8, visible=False),
        enemy("phase", name="Flyer", distance=9, targetable=False),
        enemy("boss", name="Engels", distance=150, boss=True, hostile=False),
        enemy("idle", name="Medium Biped", hostile=None, distance=12),
    )
    async with Running(scene(*rows), provoke=False) as run:
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: run.socket.result("status"))
        status = run.socket.result("status")["message"]
        listed = status[status.index("Hostiles:"):status.index("Have not noticed 2B:")]
        ids = re.findall(r"\[([a-z0-9-]+)\]", listed)
        assert ids == ["small-stubby-1", "engels-1", "biped-1", "flyer-1"]
        # A creature no action takes is listed without an ID.
        assert "- Medium Biped: 400/400 HP, 12 m\n" in status
        for alias in ids:
            await run.socket.act(alias, "pod_target", {"target": alias})
            await wait_for(lambda alias=alias: run.socket.result(alias))
            assert run.socket.result(alias)["success"], run.socket.result(alias)["message"]
        assert run.socket.result("biped-1")["message"] == (
            "Biped [biped-1] is the target as soon as the Pod can hit it. Until then the gun "
            "shoots what Vedal locks onto, otherwise the nearest hostile."
        )
        # The boss the game marks passive stays her target.
        await asyncio.sleep(0.3)
        assert run.session.controller.focus == "phase"
        assert not any("stopped fighting" in text for text in run.socket.contexts())


async def test_an_action_during_a_pass_loses_nothing_that_happened_since():
    before = scene(enemy("a"), program_ready=False)
    async with Running(before) as run:
        await wait_for(lambda: any("Fight started" in t for t in run.socket.contexts()))
        # The bridge is in the middle of a pass over the old snapshot when a new one and
        # an action arrive.
        passing, go_on = asyncio.Event(), asyncio.Event()

        async def slow_send(control):
            passing.set()
            await go_on.wait()

        run.gateway.send = slow_send
        await passing.wait()
        hurt = dict(player_hp=200, program_ready=False)
        run.show(scene(enemy("a"), enemy("b", name="Small Biped"), **hurt))
        await run.socket.act("light", "pod_light", {"on": True})
        await asyncio.sleep(0.05)
        go_on.set()
        await wait_for(lambda: run.socket.result("light"))
        run.session.narrator.fight_told -= 10  # updates are five seconds apart
        await wait_for(lambda: any("200/1000" in t for t in run.socket.contexts()))
        assert "2B is in danger: 200/1000 HP! More hostiles: Small Biped." in run.socket.contexts()


async def test_a_new_connection_hears_who_is_played_where_and_the_objective():
    bridge = Bridge(human="Vedal")
    game = dict(player="A2", area=10, objective="Destroy the machine lifeforms.",
                objective_marker=ObjectiveMarker(distance=100, up=0))
    started = "The game is running: Vedal is playing A2 in City Ruins (1000/1000 HP)."

    def told():
        return [text for text in bridge.socket.contexts() if started in text]

    for at in (0.0, 0.1, 2.0):
        await bridge.step(at, **game)
    assert len(told()) == 1  # the first connection hears it from the start of the game
    await bridge.reconnect()
    # A pause shows who is played; the objective waits for its marker.
    await bridge.step(3.0, **{**game, "mode": "paused", "objective_marker": None})
    assert told() == [started]
    for at in (4.0, 4.1, 6.0, 8.0):
        await bridge.step(at, **game)
    assert len(told()) == 1
    objective = "Objective: Destroy the machine lifeforms. "
    objective += "The marker is about 100 m away."
    assert sum(objective in text for text in bridge.socket.contexts()) == 1


async def test_malformed_action_data_names_the_expected_shape():
    async with Running(scene()) as run:
        await wait_for(lambda: run.session.registered)
        for name, data in (("pod_target", "{rule: locked}"), ("pod_fire", "null"),
                           ("pod_light", "true"), ("pod_status", "{")):
            await run.socket.incoming.put(json.dumps({"command": "action", "data": {
                "id": name, "name": name, "data": data
            }}))
            await wait_for(lambda name=name: run.socket.result(name))
        messages = [
            run.socket.result(n)["message"]
            for n in ("pod_target", "pod_fire", "pod_light", "pod_status")
        ]
    assert messages == [
        'Invalid action data. pod_target needs {"target": "<target>"}.',
        'Invalid action data. pod_fire needs {"on": true | false}.',
        'Invalid action data. pod_light needs {"on": true | false}.',
        "Invalid action data. pod_status takes no parameters.",
    ]


async def test_half_an_emoji_that_a_result_repeats_can_be_sent():
    bridge, sent = Bridge(), []

    class Socket:
        async def send(self, raw):
            sent.append(raw.encode())

    await bridge.session.send(Socket(), "action/result", {"message": "\ud83e is not an option"})
    assert json.loads(sent[0])["data"]["message"] == "? is not an option"


@pytest.mark.parametrize("answered", [True, False])
async def test_a_request_that_a_lost_connection_ended_is_made_again_at_once(answered):
    bridge = Bridge()
    low = dict(enemies=[enemy("a")], player_hp=150, program_name="Repair", program_aimed=False)
    for at in range(3):
        await bridge.step(at, **low)
    assert len(bridge.forces()) == 1
    if answered:
        await bridge.act("pod_stand_by")
    await bridge.reconnect()
    for at in range(3, 6):
        await bridge.step(at, **low)
    assert len(bridge.forces()) == (0 if answered else 1)


async def test_status_reports_the_surroundings_and_her_setting_and_discloses_ids():
    moose = enemy("m", name="Moose", kind="wildlife", hostile=None, distance=30)
    far = enemy("b", distance=25, hp=90)
    async with Running(scene(enemy("a"), far, moose, objective="Board the flight units", pod="A"),
                       randy=True) as run:
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: run.socket.result("status"))
        result = run.socket.result("status")
        assert result["success"]
        assert "Objective: Board the flight units" in result["message"]
        assert "Moose [moose-1]" in result["message"]
        assert "- Small Stubby [small-stubby-1]: 400/400 HP, 10 m, your target" in (
            result["message"]
        )
        assert result["message"].splitlines()[-3:] == [
            "Gun off. Switched on, it shoots what Vedal locks onto, "
            "otherwise the nearest hostile.",
            "Selected Pod: A (gatling gun).",
            "Pod program: Laser, ready.",
        ]
        assert {"m", "a", "b"} <= run.session.narrator.disclosed_ids(run.gateway.fresh)
        await run.socket.act("one", "pod_target", {"target": "small-stubby-2"})
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        await run.socket.act("again", "pod_status")
        await wait_for(lambda: run.socket.result("again"))
        assert "Gun on, shooting Small Stubby [small-stubby-2], and after that what" in (
            run.socket.result("again")["message"]
        )


def test_operator_is_warned_once_when_the_adapter_cannot_hook(caplog):
    session = NeuroSession(GatewayStub(None), "unused")
    event = {"type": "event", "kind": "native_state", "session": "s1",
             "data": {"hooks": {"input": False}, "settings": {"pod_control": True}}}
    with caplog.at_level("WARNING"):
        session.check_adapter(event)
        session.check_adapter(event)
    assert sum("could not hook" in r.message for r in caplog.records) == 1


async def test_a_bug_that_fails_at_once_backs_off_instead_of_reconnecting_rapidly():
    from websockets.asyncio.server import serve

    connections = []

    async def handler(socket):
        connections.append(socket)
        with contextlib.suppress(Exception):
            async for _ in socket:
                pass

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        session = NeuroSession(GatewayStub(scene()), f"ws://127.0.0.1:{port}")

        async def broken_tick(ws):
            raise RuntimeError("bug")

        session.tick = broken_tick
        task = asyncio.create_task(session.run())
        await asyncio.sleep(3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    # Reconnects at 0, 0.5 and 1.5 s; the old fixed 0.5 s retry made about six.
    assert 2 <= len(connections) <= 3


async def test_an_adapter_socket_error_does_not_drop_neuro():
    from websockets.asyncio.server import serve

    connections = []
    received = []

    async def handler(socket):
        connections.append(socket)
        with contextlib.suppress(Exception):
            async for raw in socket:
                received.append(json.loads(raw)["command"])

    class BrokenAdapter(GatewayStub):
        async def send(self, control):
            raise OSError("adapter socket is gone")

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        session = NeuroSession(BrokenAdapter(scene()), f"ws://127.0.0.1:{port}")
        task = asyncio.create_task(session.run())
        await wait_for(lambda: "actions/register" in received)
        await asyncio.sleep(1)
        assert len(connections) == 1 and not task.done()
        task.cancel()
        [outcome] = await asyncio.gather(task, return_exceptions=True)
    assert isinstance(outcome, asyncio.CancelledError)


@pytest.mark.parametrize("taken_back", [False, True])
async def test_a_program_the_lost_adapter_never_answered_for_is_told_as_unknown(taken_back):
    bridge = Bridge()
    foes = [enemy("a"), enemy("b", name="Flyer", distance=12)]
    await bridge.step(0, enemies=foes)
    assert (await bridge.act("pod_program"))["success"]
    await bridge.step(0.1, enemies=foes)
    if taken_back:
        assert (await bridge.act("pod_target", {"target": "flyer-1"}))["success"]
    for tenth in range(2, 30):
        await bridge.step(tenth / 10, session="game-2", enemies=foes)
    lines = [text for text, _ in bridge.sent() if "Laser fired" in text]
    assert len(lines) == 1 and "The game did not say whether Laser fired." in lines[0]


async def test_an_android_without_a_pod_has_none_of_its_actions():
    def offered(bridge):
        return {action["name"] for action in bridge.session.registered}

    bridge = Bridge()
    await bridge.step(0)
    assert {"pod_fire", "pod_program"} <= offered(bridge)
    none = dict(pods=[], pod="", player="A2", program_name="", capabilities=Capabilities())
    await bridge.step(1, **none)
    assert "pod_fire" in offered(bridge)  # a load can take a moment to give it one
    await bridge.step(4, **none)
    assert offered(bridge) == set()
    await bridge.step(5)
    assert {"pod_fire", "pod_program"} <= offered(bridge)


async def test_an_open_request_keeps_its_action_registered():
    bridge = Bridge()
    can_heal = FULL.model_copy(update={"heal": True})
    low = dict(enemies=[enemy("a", attacking_player=True)], player_hp=150, capabilities=can_heal)

    def stock(small):
        return dict(recovery_items=small + 1,
                    recovery_by_size=RecoveryItems(small=small, medium=1, large=0, full=0))

    def taken_back():
        return [name for m in bridge.socket.commands("actions/unregister")
                for name in m["data"]["action_names"]]

    for tenth in range(20):
        await bridge.step(tenth / 10, **low, **stock(1))
    assert "pod_heal" in bridge.forces()[0]["action_names"]
    # What says no to a request comes and goes with it.
    assert "pod_stand_by" in {action["name"] for action in bridge.session.registered}
    await bridge.step(3, **low, **stock(0))  # the human uses the last small one
    assert "pod_heal" not in taken_back()
    assert (await bridge.act("pod_stand_by"))["success"]
    await bridge.step(3.1, **low, **stock(0))
    assert "pod_heal" in taken_back() and "pod_stand_by" in taken_back()


async def test_the_status_with_all_it_can_hold_stays_within_its_limit():
    bridge = Bridge(human="Vedal")
    pods = [PodState(pod=pod, program=program, ready=True, cooldown_left=0.0)
            for pod, program in zip("ABC", ("Laser", "P Shield", "Repair"), strict=True)]
    fields = dict(
        pods=pods, pod="A", objective="Word " * 40, kills=[Kill(id="gone", by="human")],
        enemies=[enemy(f"h{i}", name=f"Reverse-jointed Goliath {i}") for i in range(12)]
        + [enemy(f"c{i}", name=f"Peaceful Multi-tier Machine {i}", hostile=False)
           for i in range(3)],
    )
    await bridge.step(0, enemies=[enemy("gone", name="Reverse-jointed Goliath")])
    await bridge.step(1, **fields)
    message = (await bridge.act("pod_status"))["message"]
    assert len(message) <= MESSAGE_LIMIT and "Recently:" in message
    assert all(f"Pod {pod} (" in message for pod in "BC")


def carrying(**programs):
    return dict(pod="A", pods=[
        PodState(pod=pod, program=program, ready=True, cooldown_left=0.0)
        for pod, program in programs.items()])


@pytest.mark.parametrize("kit, told", [
    (False, [("Pod A has its first program now: Laser.", False)]), (True, []),
])
async def test_the_first_program_of_a_new_game_is_told_without_the_program_kit(kit, told):
    bridge = Bridge(program_kit=kit)
    for at in range(3):
        await bridge.step(at, **carrying(A=""))
    start = len(bridge.sent())
    for at in range(3, 9):
        await bridge.step(at, **carrying(A="Laser"))
    assert [message for message in bridge.sent(start) if "first program" in message[0]] == told


async def test_a_program_the_human_changes_in_the_menu_is_told_once():
    bridge = Bridge(human="Vedal")
    old, new = carrying(A="Laser", C="Bomb"), carrying(A="", C="Slow")
    await bridge.step(0, **old)
    start = len(bridge.sent())
    await bridge.step(1, mode="menu", **old)
    for at in range(2, 8):
        await bridge.step(at, **new)
    text = " ".join(text for text, _ in bridge.sent(start))
    assert text.count("Vedal put Slow on Pod C in place of Bomb.") == 1
    assert text.count("Vedal took Laser off Pod A.") == 1
    assert all(silent for _, silent in bridge.sent(start))


async def test_what_is_under_way_ends_when_the_human_plays_the_other_android():
    bridge = Bridge()
    controller = bridge.session.controller
    stock = RecoveryItems(small=0, medium=0, large=2, full=0)
    a2 = dict(player="A2", player_hp=200, recovery_by_size=stock, recovery_items=2,
              capabilities=FULL.model_copy(update={"heal": True, "self_destruct": True}))
    await bridge.step(0, **a2)
    healing = asyncio.create_task(bridge.act("pod_heal", {"item": "large"}))
    for _ in range(5):
        await asyncio.sleep(0)
    await healing
    assert (await bridge.act("berserk"))["success"]
    nines = a2 | dict(player="9S", player_hp=850, self_destruct_enabled=True)
    for at in (0.1, 0.2, 0.3, 0.4, 0.5):
        await bridge.step(at, **nines)
        control = controller.control(scene(**nines), True, at)
        assert not control.heal_nonce and not control.self_destruct_nonce
    told = " ".join(text for text, _ in bridge.sent())
    assert "Berserk mode did not start" in told and "self-destruct did not go off" not in told


async def test_she_hears_the_rule_of_an_arena_fight_and_her_gun_goes_off_once():
    bridge = Bridge()
    foe = enemy("a", distance=10)
    controller = bridge.session.controller
    await bridge.step(0, enemies=[foe])
    await bridge.act("pod_fire", {"on": True})
    start = len(bridge.sent())
    # The arena's script sets the rule before the fight, in a cutscene.
    await bridge.step(1, mode="cutscene")
    assert (await bridge.act("pod_program", {"program": "Laser"}))["success"]
    await bridge.step(2, mode="cutscene", trial="no_pod")
    told = [text for text, silent in bridge.sent(start) if not silent]
    assert "Laser did not fire: the Pod could not fire a program at that moment." in told[0]
    assert len(told) == 1
    assert '"Win without using your Pod."' in told[0] and "The gun is off now." in told[0]
    await bridge.step(10, trial="no_pod", enemies=[foe])
    assert not controller.control(scene(foe, trial="no_pod"), True, 10).fire
    assert "Win without using your Pod." in (await bridge.act("pod_status"))["message"]
    # What she does now is her own choice.
    await bridge.act("pod_fire", {"on": True})
    await bridge.step(12, trial="no_pod", enemies=[foe])
    assert controller.gun_on
    # The script takes the rule back when the android falls, wins or leaves, a load does too.
    await bridge.step(20, scene="player-2")
    assert "arena fight" not in (await bridge.act("pod_status"))["message"]
    await bridge.step(30, mode="cutscene", trial="no_pod")
    assert sum("Win without using" in text for text, _ in bridge.sent(start)) == 2


@pytest.mark.parametrize("away", [False, True])
async def test_her_settings_end_with_the_game_that_closed(away):
    bridge = Bridge()
    foe = enemy("a")
    for at in (0, 1, 2):
        await bridge.step(at, enemies=[foe])
    for name, args in (("pod_target", {"target": "bullets"}), ("pod_light", {"on": True})):
        assert (await bridge.act(name, args))["success"]
    if away:
        await bridge.session.release()
        bridge.now, bridge.gateway.fresh = 9000, scene(foe, session="next")
        await bridge.reconnect()
    else:
        await bridge.step(20, gone=True)
    start = len(bridge.sent())
    for tenth in range(1, 40):
        await bridge.step(9000 + tenth / 10, enemies=[foe], session="next")
    told = "\n".join(text for text, _ in bridge.sent(start))
    assert told.index("The game is running") < told.index("Pod status. Gun off.")
    control = bridge.gateway.controls[-1]
    assert not control.fire and not control.intercept and control.light is None


async def test_the_rule_of_an_arena_fight_is_told_again_to_a_neuro_that_has_just_connected():
    bridge = Bridge(human="Vedal")
    await bridge.step(1, trial="no_pod")
    await bridge.reconnect()
    for tick in range(4, 8):
        await bridge.step(tick / 2, trial="no_pod")
    assert sum("without using your Pod" in text for text, _ in bridge.sent()) == 1


async def test_the_light_goes_off_for_a_fight_in_the_dark():
    bridge = Bridge()
    await bridge.step(0, light_on=True)
    await bridge.step(2, mode="cutscene", light_on=True, trial="dark")
    assert "The light is off now." in bridge.sent()[-1][0]
    assert bridge.session.controller.light is False
    await bridge.act("pod_light", {"on": True})
    await bridge.step(4, light_on=True, trial="dark")
    assert bridge.session.controller.light is True


@pytest.mark.parametrize("name, args, done", [
    ("pod_program", {"program": "Laser", "reason": "It is ready."}, True),
    ("pod_program", {"program": " laser ", "charge": "0"}, True),
    ("pod_target", {"target": "Locked", "reason": "Vedal aims."}, True),
    ("pod_fire", {"on": "True", "why": 1}, True),
    ("pod_light", {"on": "off"}, True),
    ("pod_program", {"program": "Lasers"}, False),
    ("pod_target", {"rule": "locked"}, False),
    ("pod_fire", {"enabled": True}, False),
    ("pod_fire", {"on": "maybe"}, False),
])
async def test_an_order_that_is_clear_is_not_refused_for_its_form(name, args, done):
    bridge = Bridge(human="Vedal")
    await bridge.step(0)
    assert (await bridge.act(name, args))["success"] is done


async def test_no_pod_action_is_offered_on_the_title_screen_and_after_the_end_of_a_game():
    bridge = Bridge(human="Vedal")
    title = dict(mode="loading", player="", player_hp=None, player_max_hp=None)

    async def offered(start, end, **fields) -> bool:
        for at in range(start, end):
            await bridge.step(at, **fields)
        return bool(bridge.session.registered)

    assert await offered(0, 3)
    assert await offered(3, 8, **title)  # a load
    assert await offered(8, 10)
    assert not await offered(10, 25, **title)
    assert await offered(25, 28)
    assert await offered(28, 32, mode="dead", player_hp=0)
    assert not await offered(32, 36, mode="menu")  # the ending's text
    assert await offered(36, 38)
