import asyncio
import contextlib
import json
import time

from helpers import FULL, SHARED, GatewayStub, SocketStub, enemy, scene, wait_for

from neur_automata.force_scheduler import ForceScheduler
from neur_automata.models import Capabilities, Incoming, PodFeedback
from neur_automata.neuro import ADAPTER_GONE_SECONDS, NeuroSession, actions
from neur_automata.world import Barrage, EncounterStarted, Reinforcements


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


def test_action_set_follows_capabilities_and_provoke():
    names = [a["name"] for a in actions(Capabilities())]
    assert names == []
    names = [a["name"] for a in actions(SHARED, provoke=True)]
    assert names == ["pod_order", "pod_scan"]
    full = Capabilities(fire=True, independent_target=True, program=True, light=True)
    names = [a["name"] for a in actions(full)]
    assert names == ["pod_order", "pod_focus", "pod_program", "pod_scan", "pod_light"]
    names = [a["name"] for a in actions(full, provoke=True)]
    assert names == [
        "pod_order", "pod_focus", "pod_program", "pod_scan", "pod_engage", "pod_light"
    ]
    randy = actions(full, provoke=True, randy=True, focus_ids=["b-1", "a-1"])
    focus = next(a for a in randy if a["name"] == "pod_focus")
    assert focus["schema"] == {
        "type": "object",
        "properties": {"target": {"type": "string", "enum": ["a-1", "b-1"]}},
        "required": ["target"],
        "additionalProperties": False,
    }
    assert "pod_engage" not in [a["name"] for a in randy]


def test_every_action_with_parameters_rejects_unknown_fields():
    full = Capabilities(fire=True, independent_target=True, program=True, light=True)
    schemas = {
        a["name"]: a["schema"].get("additionalProperties")
        for a in actions(full, provoke=True)
        if "schema" in a
    }
    assert schemas == {
        "pod_order": False, "pod_focus": False, "pod_engage": False, "pod_light": False
    }


async def test_actions_register_once_and_survive_pauses_and_conversations():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [
            ["pod_order", "pod_focus", "pod_program", "pod_scan", "pod_light"]
        ]
        for mode in ("paused", "menu", "world", "loading", "world"):
            last = scene(mode=mode, capabilities=Capabilities())
            run.show(last)
            await asyncio.sleep(0.12)
        await wait_for(lambda: run.gateway.controls[-1].based_on_seq == last.seq)
        assert len(run.registrations()) == 1
        assert run.socket.commands("actions/unregister") == []


async def test_a_flight_section_registers_the_missile_burst():
    async with Running(scene(capabilities=SHARED)) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [["pod_order", "pod_scan"]]
        run.show(scene(mode="flight", capabilities=Capabilities(fire=True, program=True),
                       program_name="Missile burst", program_aimed=False))
        await wait_for(lambda: len(run.registrations()) == 2)
        assert run.registrations()[-1] == ["pod_program"]
        assert [a["name"] for a in run.session.registered] == [
            "pod_order", "pod_program", "pod_scan"
        ]


async def test_closing_the_game_unregisters_actions():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        run.show(None)
        run.session.last_seen = time.monotonic() - ADAPTER_GONE_SECONDS
        await wait_for(lambda: run.socket.commands("actions/unregister"))
        assert run.session.registered == []


async def test_neuro_targets_use_friendly_ids():
    async with Running(scene(enemy("e-1021e00"), enemy("e-1022200", distance=30))) as run:
        await wait_for(lambda: run.socket.contexts())
        assert "Small Stubby [small-stubby-2]" in run.socket.contexts()[-1]
        await run.socket.act("focus", "pod_focus", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("focus"))
        assert run.socket.result("focus")["success"]
        assert "Focusing Small Stubby [small-stubby-2]" in run.socket.result("focus")["message"]
        await wait_for(lambda: run.gateway.controls[-1].target == "e-1022200")
        await run.socket.act("bad", "pod_focus", {"target": "small-stubby-7"})
        await wait_for(lambda: run.socket.result("bad"))
        message = run.socket.result("bad")["message"]
        assert not run.socket.result("bad")["success"]
        assert "Valid targets: Small Stubby [small-stubby-1], Small Stubby [small-stubby-2]" in (
            message
        )


async def test_neuro_can_name_a_target_loosely():
    rows = (enemy("e-1"), enemy("e-2", distance=30), enemy("g-1", name="Goliath Biped"))
    async with Running(scene(*rows)) as run:
        await wait_for(lambda: run.socket.contexts())
        await run.socket.act("biped", "pod_focus", {"target": "the Goliath Biped"})
        await wait_for(lambda: run.socket.result("biped"))
        assert run.socket.result("biped")["success"]
        await wait_for(lambda: run.gateway.controls[-1].target == "g-1")
        await run.socket.act("stubby", "pod_focus", {"target": "Small Stubby 2"})
        await wait_for(lambda: run.socket.result("stubby"))
        assert run.socket.result("stubby")["success"]
        await run.socket.act("vague", "pod_focus", {"target": "small stubby"})
        await wait_for(lambda: run.socket.result("vague"))
        assert not run.socket.result("vague")["success"]


async def test_neuro_is_asked_for_an_order_at_game_start_and_later_fights_stay_quiet():
    async with Running(scene()) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        [force] = run.socket.commands("actions/force")
        assert "The game is running" in force["data"]["query"]
        # Nothing to focus, and the Laser has no target.
        assert force["data"]["action_names"] == ["pod_order"]
        assert force["data"]["ephemeral_context"] and force["data"]["priority"] == "low"
        await run.socket.act("answer", "pod_order", {"order": "protect"})
        await wait_for(lambda: run.socket.result("answer"))
        assert not run.session.force_scheduler.pending
        run.session.force_scheduler.last_action -= 60
        run.show(scene(enemy("a")))
        await wait_for(lambda: run.session.tracker.in_combat)
        await asyncio.sleep(0.3)
        assert len(run.socket.commands("actions/force")) == 1


async def test_first_fight_asks_again_when_there_is_still_no_order():
    async with Running(scene()) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        await run.socket.act("scan", "pod_scan")  # a look around is not an answer
        await wait_for(lambda: run.socket.result("scan"))
        run.session.force_scheduler.last_force -= 300
        run.show(scene(enemy("a")))
        await wait_for(lambda: run.session.tracker.in_combat)
        await asyncio.sleep(0.3)
        # The start request still waits for her answer; a second one would queue behind it.
        assert len(run.socket.commands("actions/force")) == 1
        run.show(None)
        run.session.last_seen = time.monotonic() - ADAPTER_GONE_SECONDS
        await wait_for(lambda: run.socket.commands("actions/unregister"))
        run.session.force_scheduler.last_force -= 300
        run.show(scene(enemy("a"), session="game-2"))
        await wait_for(lambda: len(run.socket.commands("actions/force")) == 2)
        force = run.socket.commands("actions/force")[-1]
        assert "no orders yet" in force["data"]["query"]
        assert "Small Stubby [small-stubby-1]" in force["data"]["state"]
        # Without an order the Laser still has no target; a focus would give it one.
        assert force["data"]["action_names"] == ["pod_order", "pod_focus"]


async def test_a_program_that_aims_itself_is_offered_without_hostiles():
    async with Running(scene(program_name="Repair", program_aimed=False)) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        [force] = run.socket.commands("actions/force")
        assert force["data"]["action_names"] == ["pod_order", "pod_program"]
        assert force["data"]["query"].endswith("The Pod's Repair is ready to use too.")


async def test_a_big_flight_fight_asks_for_orders_and_the_missile_burst():
    flight = dict(mode="flight", capabilities=Capabilities(fire=True, program=True),
                  program_name="Missile burst", program_aimed=False, pod="A")
    async with Running(scene(), human="Vedal") as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        await run.socket.act("answer", "pod_order", {"order": "assist"})
        await wait_for(lambda: run.socket.result("answer"))
        run.session.force_scheduler.last_action -= 60
        run.session.force_scheduler.last_force -= 60
        while run.session.tracker.special_mode != "flight":
            run.show(scene(**flight))
            await asyncio.sleep(0.1)
        engels = enemy("e", name="Engels", hp=29923, max_hp=29923, distance=198, boss=True)
        run.show(scene(engels, **flight))
        await wait_for(lambda: len(run.socket.commands("actions/force")) == 2)
        force = run.socket.commands("actions/force")[-1]["data"]
        assert force["action_names"] == ["pod_order", "pod_program"]
        assert force["query"] == (
            "A big fight is starting. Keep or change the Pod's orders. "
            "The flight unit's Missile burst is ready to use too."
        )
        assert force["state"].splitlines()[-3:] == [
            "- Engels [engels-1]: 29923/29923 HP, 198 m, boss",
            "Your Pod order: assist. The flight unit fires where Vedal steers it.",
            "Pod program: Missile burst, ready.",
        ]


def test_notable_fights_ask_again_but_rarely():
    scheduler = ForceScheduler()
    small = EncounterStarted((enemy("a"),))
    boss = EncounterStarted((enemy("boss", hp=30000, max_hp=30000),))
    crowd = EncounterStarted(tuple(enemy(str(i)) for i in range(4)))
    scheduler.observe([small], 0, has_order=True)
    assert scheduler.due(0, in_combat=True) is None
    scheduler.observe([boss], 1, has_order=True)
    assert scheduler.due(1, in_combat=True) == "notable"
    scheduler.sending(1, "notable")
    scheduler.succeeded(2)
    scheduler.observe([crowd], 100, has_order=True)
    assert scheduler.due(100, in_combat=True) is None
    scheduler.observe([crowd], 200, has_order=True)
    assert scheduler.due(200, in_combat=True) == "notable"


def test_a_fight_that_grows_notable_asks_once():
    scheduler = ForceScheduler()
    scheduler.observe([EncounterStarted((enemy("a"), enemy("b")))], 0, has_order=True)
    scheduler.observe([Reinforcements((enemy("c"),))], 1, has_order=True)
    assert scheduler.due(1, in_combat=True) is None
    scheduler.observe([Reinforcements((enemy("d"),))], 2, has_order=True)
    assert scheduler.due(2, in_combat=True) == "notable"
    scheduler.sending(2, "notable")
    scheduler.succeeded(3)
    scheduler.observe([Reinforcements((enemy("e"),))], 400, has_order=True)
    assert scheduler.due(400, in_combat=True) is None  # this fight already asked
    scheduler.observe([EncounterStarted((enemy("f"),))], 500, has_order=True)
    scheduler.observe([Reinforcements((enemy("boss", hp=30000, max_hp=30000),))], 501,
                      has_order=True)
    assert scheduler.due(501, in_combat=True) == "notable"


def test_a_boss_fight_asks_even_right_after_a_set_piece_machine():
    scheduler = ForceScheduler()
    set_piece = enemy("e-1020800", name="Engels", hp=29923, max_hp=29923, distance=80)
    boss = enemy("e-116c700", name="Engels", hp=26327, max_hp=26327, distance=90, boss=True)
    scheduler.observe([EncounterStarted((set_piece,))], 0, has_order=True)
    assert scheduler.due(0, in_combat=True) == "notable"
    scheduler.sending(0, "notable")
    scheduler.succeeded(10)
    scheduler.observe([EncounterStarted((boss,))], 15, has_order=True)
    assert scheduler.due(15, in_combat=True) is None  # still 8 s from her last action
    assert scheduler.due(18, in_combat=True) == "notable"
    scheduler.sending(18, "notable")
    scheduler.succeeded(30)
    # The same boss again, after a pause briefly emptied the rows.
    scheduler.observe([EncounterStarted((boss,))], 60, has_order=True)
    assert scheduler.due(60, in_combat=True) is None


def test_triggers_wait_for_spacing_expire_and_a_force_stays_pending_until_answered():
    scheduler = ForceScheduler()
    scheduler.succeeded(0)
    scheduler.observe([EncounterStarted((enemy("a"),))], 1, has_order=False)
    assert scheduler.due(1, in_combat=True) is None
    assert scheduler.due(8.5, in_combat=True) == "first"
    scheduler.observe([EncounterStarted((enemy("a"),))], 9, has_order=False)
    assert scheduler.due(9, in_combat=False) is None
    assert scheduler.trigger is None
    scheduler.observe([EncounterStarted((enemy("a"),))], 30, has_order=False)
    assert scheduler.due(45, in_combat=True) is None  # too late to be useful
    scheduler.observe([EncounterStarted((enemy("a"),))], 50, has_order=False)
    scheduler.sending(50, "first")
    scheduler.observe([EncounterStarted((enemy("a"),))], 60, has_order=False)
    assert scheduler.due(60, in_combat=True) is None
    scheduler.observe([EncounterStarted((enemy("a"),))], 300, has_order=False)
    assert scheduler.due(300, in_combat=True) is None  # still unanswered
    scheduler.succeeded(301)
    scheduler.observe([EncounterStarted((enemy("a"),))], 310, has_order=False)
    assert scheduler.due(310, in_combat=True) == "first"


async def test_randy_target_enums_only_list_ids_neuro_was_shown():
    crowd = [enemy(f"e{i}", distance=i + 1) for i in range(10)]
    async with Running(scene(), randy=True) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [["pod_order", "pod_program", "pod_scan", "pod_light"]]
        run.show(scene(*crowd))
        await wait_for(lambda: len(run.registrations()) == 2)
        focus = run.socket.commands("actions/register")[-1]["data"]["actions"][0]
        enum = focus["schema"]["properties"]["target"]["enum"]
        assert enum == [f"small-stubby-{i}" for i in range(1, 7)]
        context = run.socket.contexts()[-1]
        assert all(f"[{alias}]" in context for alias in enum)


async def test_failed_event_send_is_retried_once_after_reconnect():
    async with Running(scene()) as run:
        run.socket.fail_when = lambda text: text.startswith("Combat!")
        run.show(scene(enemy("a")))
        await wait_for(lambda: all(task.done() for task in run.tasks[:1]))
        socket = SocketStub()
        run.socket = socket
        run.session.narrator.reset_connection()
        run.tasks = [asyncio.create_task(run.session.tick(socket))]
        await wait_for(lambda: any(t.startswith("Combat!") for t in socket.contexts()))
        await asyncio.sleep(0.3)
        assert sum(t.startswith("Combat!") for t in socket.contexts()) == 1


async def test_program_result_reaches_neuro_once():
    snapshot = scene(enemy("a"))
    async with Running(snapshot) as run:
        await run.socket.act("order", "pod_order", {"order": "nearest"})
        await run.socket.act("laser", "pod_program")
        await wait_for(lambda: run.socket.result("laser"))
        assert run.socket.result("laser")["success"]
        await wait_for(lambda: run.gateway.controls[-1].program_nonce == 1)
        run.show(scene(enemy("a"), pod_feedback=PodFeedback(
            program_nonce=1, program_status="activated"
        )))
        await wait_for(lambda: any("Laser fired at" in t for t in run.socket.contexts()))
        await asyncio.sleep(0.3)
        run.show(scene(enemy("a"), pod_feedback=PodFeedback(
            program_nonce=1, program_status="activated"
        )))
        await asyncio.sleep(0.3)
        assert sum("Laser fired at" in t for t in run.socket.contexts()) == 1
        assert run.gateway.controls[-1].program_nonce == 0


async def test_neuro_disconnect_hands_the_pod_back_and_reconnect_resumes():
    async with Running(scene(enemy("a"))) as run:
        await run.socket.act("order", "pod_order", {"order": "nearest"})
        await wait_for(lambda: run.gateway.controls and run.gateway.controls[-1].fire)
        await run.session.release()
        assert not run.gateway.controls[-1].takeover
        assert run.session.controller.strategy == "nearest"
        run.session.connected = True
        await wait_for(lambda: run.gateway.controls[-1].fire)


async def test_actions_are_rejected_clearly_without_game_state():
    async with Running(None) as run:
        await run.socket.act("x", "pod_order", {"order": "hold"})
        await wait_for(lambda: run.socket.result("x"))
        assert run.socket.result("x") == {
            "id": "x", "success": False, "message": "The game is not running right now."
        }


async def test_using_the_light_does_not_answer_the_start_request():
    async with Running(scene()) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        await run.socket.act("light", "pod_light", {"on": True})
        await wait_for(lambda: run.socket.result("light"))
        assert run.socket.result("light")["success"]
        assert run.session.force_scheduler.pending
        await run.socket.act("order", "pod_order", {"order": "assist"})
        await wait_for(lambda: run.socket.result("order"))
        assert not run.session.force_scheduler.pending


async def test_deeply_nested_action_data_is_rejected_not_fatal():
    async with Running(scene()) as run:
        await run.socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "deep", "name": "pod_order", "data": "[" * 5000
        }}))
        await wait_for(lambda: run.socket.result("deep"))
        assert not run.socket.result("deep")["success"]
        await run.socket.act("after", "pod_order", {"order": "hold"})
        await wait_for(lambda: run.socket.result("after"))


async def test_malformed_action_data_names_the_expected_shape():
    async with Running(scene()) as run:
        await wait_for(lambda: run.session.registered)
        for name, data in (("pod_order", "{order: hold}"), ("pod_focus", "null"),
                           ("pod_light", "true"), ("pod_scan", "{")):
            await run.socket.incoming.put(json.dumps({"command": "action", "data": {
                "id": name, "name": name, "data": data
            }}))
            await wait_for(lambda name=name: run.socket.result(name))
        messages = [run.socket.result(n)["message"]
                    for n in ("pod_order", "pod_focus", "pod_light", "pod_scan")]
    assert messages == [
        'Invalid action data. pod_order needs {"order": '
        '"hold" | "assist" | "nearest" | "protect" | "weakest"}.',
        'Invalid action data. pod_focus needs {"target": "<target>"}.',
        'Invalid action data. pod_light needs {"on": true | false}.',
        "Invalid action data. pod_scan takes no parameters.",
    ]



async def test_scan_reports_the_surroundings_and_discloses_their_ids():
    moose = enemy("m", name="Moose", kind="wildlife", hostile=None, distance=30)
    async with Running(scene(enemy("a"), moose, objective="Board the flight units"),
                       randy=True, provoke=True) as run:
        await run.socket.act("scan", "pod_scan")
        await wait_for(lambda: run.socket.result("scan"))
        result = run.socket.result("scan")
        assert result["success"]
        assert "Objective: Board the flight units" in result["message"]
        assert "Moose [moose-1]" in result["message"]
        assert "Small Stubby [small-stubby-1]" in result["message"]
        assert {"m", "a"} <= run.session.narrator.disclosed_ids(run.gateway.fresh)



def test_operator_is_warned_once_when_the_adapter_cannot_hook(caplog):
    session = NeuroSession(GatewayStub(None), "unused")
    event = {"type": "event", "kind": "native_state", "session": "s1",
             "data": {"hooks": {"input": False}, "settings": {"pod_control": True}}}
    with caplog.at_level("WARNING"):
        session.check_adapter(event)
        session.check_adapter(event)
    assert sum("could not hook" in r.message for r in caplog.records) == 1


async def test_critical_danger_with_a_ready_repair_asks_neuro_to_use_it():
    calm = scene(program_name="Repair", program_aimed=False)
    async with Running(calm) as run:
        await run.socket.act("order", "pod_order", {"order": "protect"})
        await wait_for(lambda: run.socket.result("order"))
        run.session.force_scheduler.last_action -= 10
        run.session.force_scheduler.last_force -= 10
        run.show(scene(enemy("a"), player_hp=150, program_name="Repair", program_aimed=False))
        await wait_for(lambda: any(
            f["data"]["priority"] == "medium" for f in run.socket.commands("actions/force")
        ))
        force = run.socket.commands("actions/force")[-1]["data"]
        assert force["action_names"] == ["pod_order", "pod_program"]
        assert "Repair is ready" in force["query"] and "150/1000 HP" in force["query"]


async def test_a_rescue_request_is_dropped_once_the_program_is_used_or_out_of_reach():
    async with Running(scene(program_name="Repair", program_aimed=False)) as run:
        await wait_for(lambda: run.session.registered)
        for snapshot in (
            scene(enemy("a"), player_hp=150, program_name="Repair", program_ready=False),
            scene(enemy("a"), player_hp=150, program_name="Repair", human_override=True),
            scene(enemy("a"), player_hp=150, program_name="Laser"),
        ):
            before = len(run.socket.commands("actions/force"))
            run.session.force_scheduler.trigger = (0.0, "rescue")
            await run.session.force(run.socket, snapshot, 0.0, "rescue")
            assert len(run.socket.commands("actions/force")) == before
            assert run.session.force_scheduler.trigger is None


async def test_a_scan_during_the_opening_cutscene_keeps_the_start_request():
    async with Running(scene(mode="cutscene")) as run:
        await wait_for(lambda: run.socket.contexts())
        await run.socket.act("scan", "pod_scan")
        await wait_for(lambda: run.socket.result("scan"))
        assert not run.socket.commands("actions/force")
        run.show(scene())
        await wait_for(lambda: run.socket.commands("actions/force"))
        assert run.socket.commands("actions/force")[-1]["data"]["action_names"] == ["pod_order"]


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


async def test_the_laser_is_not_offered_when_the_pod_cannot_aim_independently():
    async with Running(scene(capabilities=Capabilities(fire=True, program=True),
                               program_name="Laser", program_aimed=True)) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        assert run.socket.commands("actions/force")[-1]["data"]["action_names"] == ["pod_order"]


async def test_a_program_is_not_offered_while_vedal_has_the_pod():
    taken = scene(program_name="Repair", program_aimed=False, human_override=True)
    async with Running(taken) as run:
        await wait_for(lambda: run.socket.commands("actions/force"))
        [force] = run.socket.commands("actions/force")
        assert force["data"]["action_names"] == ["pod_order"]


INTERCEPT = FULL.model_copy(update={"intercept": True})
VOLLEY = Incoming(interceptable=6, unstoppable=2, shooter="e-1")


async def ordered_fight(run, order):
    await wait_for(lambda: run.socket.commands("actions/force"))
    await run.socket.act("answer", "pod_order", {"order": order})
    await wait_for(lambda: run.socket.result("answer"))
    run.session.force_scheduler.last_action -= 60
    run.session.force_scheduler.last_force -= 60
    run.show(scene(enemy("e-1"), capabilities=run.gateway.fresh.capabilities))
    await wait_for(lambda: run.session.tracker.in_combat)


async def under_fire(run, seconds, until=lambda: False):
    for _ in range(int(seconds * 10)):
        if until():
            return
        run.show(scene(enemy("e-1"), capabilities=run.gateway.fresh.capabilities,
                       incoming=VOLLEY))
        await asyncio.sleep(0.1)


def loud(run):
    return [m["data"]["message"] for m in run.socket.commands("context")
            if not m["data"]["silent"]]


async def test_a_barrage_asks_neuro_once_whether_to_protect():
    async with Running(scene(capabilities=INTERCEPT)) as run:
        await ordered_fight(run, "nearest")
        await under_fire(run, 2, until=lambda: len(run.socket.commands("actions/force")) == 2)
        force = run.socket.commands("actions/force")[-1]["data"]
        assert force["query"] == (
            "A barrage of enemy shots is heading at the android. On the protect order your "
            "Pod shoots down the ones it can. Switch to protect, or keep your current orders. "
            "The Pod's Laser is ready to use too."
        )
        assert force["action_names"] == ["pod_order", "pod_focus", "pod_program"]
        assert force["priority"] == "low"
        assert loud(run)[-1] == (
            "Small Stubby [small-stubby-1] is firing a barrage at 2B: 8 shots incoming, 2 your "
            "Pod can't stop. Ordering protect would have your Pod shoot down the rest."
        )
        await run.socket.act("keep", "pod_order", {"order": "nearest"})
        await wait_for(lambda: run.socket.result("keep"))
        run.session.force_scheduler.last_action -= 60
        await under_fire(run, 1)
        assert len(run.socket.commands("actions/force")) == 2


async def test_no_barrage_request_on_protect_or_without_interception():
    async with Running(scene(capabilities=INTERCEPT)) as run:
        await ordered_fight(run, "protect")
        await under_fire(run, 2, until=lambda: any("incoming" in m for m in loud(run)))
        await under_fire(run, 0.5)
        assert loud(run)[-1] == (
            "Small Stubby [small-stubby-1] is firing a barrage at 2B: 8 shots incoming, 2 your "
            "Pod can't stop. Your Pod is shooting down the rest."
        )
        assert len(run.socket.commands("actions/force")) == 1
    async with Running(scene()) as run:
        await ordered_fight(run, "nearest")
        await under_fire(run, 1.5)
        assert not any("incoming" in m for m in run.socket.contexts())
        assert len(run.socket.commands("actions/force")) == 1


def test_a_barrage_asks_once_per_fight_and_rarely():
    scheduler = ForceScheduler()
    barrage = Barrage(8, 0)
    scheduler.observe([EncounterStarted((enemy("a"),))], 0, has_order=True)
    scheduler.observe([barrage], 1, has_order=True, shoots_down_fire=True)
    assert scheduler.due(1, in_combat=True) is None  # protect already shoots them down
    scheduler.observe([barrage], 2, has_order=True)
    assert scheduler.due(2, in_combat=True) == "barrage"
    scheduler.sending(2, "barrage")
    scheduler.succeeded(3)
    scheduler.observe([barrage], 40, has_order=True)
    assert scheduler.due(40, in_combat=True) is None  # this fight already asked
    scheduler.observe([EncounterStarted((enemy("b"),)), barrage], 100, has_order=True)
    assert scheduler.due(100, in_combat=True) is None  # too soon after the last one
    scheduler.observe([EncounterStarted((enemy("c"),)), barrage], 200, has_order=True)
    assert scheduler.due(200, in_combat=True) == "barrage"
    # A fight that already asks for her first order keeps that request.
    fresh = ForceScheduler()
    fresh.observe([EncounterStarted((enemy("a"),)), barrage], 0, has_order=False)
    assert fresh.due(9, in_combat=True) == "first"
