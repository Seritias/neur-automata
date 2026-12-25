import asyncio
import contextlib
import json
import re
import time

import pytest
from helpers import FULL, SHARED, GatewayStub, SocketStub, enemy, scene, wait_for

from neur_automata.force_scheduler import ForceScheduler
from neur_automata.models import Capabilities, Incoming, PodFeedback
from neur_automata.neuro import ADAPTER_GONE_SECONDS, NeuroSession, actions
from neur_automata.world import PlayerHurt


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


ALL = ["pod_target", "pod_fire", "pod_program", "pod_status", "pod_light", "pod_stand_by"]


def test_action_set_follows_capabilities_and_provoke():
    names = [a["name"] for a in actions(Capabilities())]
    assert names == ["pod_stand_by"]
    names = [a["name"] for a in actions(SHARED, provoke=True)]
    assert names == ["pod_fire", "pod_status", "pod_stand_by"]
    full = Capabilities(fire=True, independent_target=True, program=True, light=True)
    names = [a["name"] for a in actions(full)]
    assert names == ALL
    names = [a["name"] for a in actions(full, provoke=True)]
    assert names == [
        "pod_target", "pod_fire", "pod_program", "pod_status", "pod_engage", "pod_light",
        "pod_stand_by",
    ]
    assert next(a for a in actions(full) if a["name"] == "pod_target")["schema"] == {
        "type": "object",
        "properties": {"target": {"type": "string"}},
        "required": ["target"],
        "additionalProperties": False,
    }
    # Randy gets the rules and the IDs she has been shown, and nothing free-form.
    randy = actions(full, provoke=True, randy=True, target_ids=["b-1", "a-1"])
    target = next(a for a in randy if a["name"] == "pod_target")
    assert target["schema"]["properties"]["target"] == {
        "type": "string",
        "enum": ["attackers", "locked", "nearest", "weakest", "a-1", "b-1"],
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
        "pod_target": False, "pod_fire": False, "pod_engage": False, "pod_light": False
    }


async def test_actions_register_once_and_survive_pauses_and_conversations():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [ALL]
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
        assert run.registrations() == [["pod_fire", "pod_status", "pod_stand_by"]]
        run.show(scene(mode="flight", capabilities=Capabilities(fire=True, program=True),
                       program_name="Missile burst", program_aimed=False))
        await wait_for(lambda: len(run.registrations()) == 2)
        assert run.registrations()[-1] == ["pod_program"]
        assert [a["name"] for a in run.session.registered] == [
            "pod_fire", "pod_program", "pod_status", "pod_stand_by"
        ]


async def test_closing_the_game_unregisters_actions():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        run.show(None)
        run.session.last_seen = time.monotonic() - ADAPTER_GONE_SECONDS
        await wait_for(lambda: run.socket.commands("actions/unregister"))
        assert run.session.registered == []


async def test_the_gun_is_claimed_and_silent_right_after_she_connects():
    async with Running(scene(enemy("a"))) as run:
        await wait_for(lambda: run.gateway.controls)
        await asyncio.sleep(0.3)
        # From the first control on, the human's fire button does nothing.
        assert all(c.takeover and c.claim_fire and not c.fire for c in run.gateway.controls)
        assert "Gun off, target: nearest." in run.socket.contexts()[-1]
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        assert run.socket.result("on")["message"] == "Gun on. Target: nearest."
        await run.socket.act("off", "pod_fire", {"on": False})
        await wait_for(lambda: not run.gateway.controls[-1].fire)
        assert run.gateway.controls[-1].claim_fire


async def test_nothing_asks_her_to_choose_at_game_start_or_in_a_big_fight():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        boss = enemy("boss", name="Engels", hp=30000, max_hp=30000, boss=True)
        run.show(scene(boss, *(enemy(f"e{i}") for i in range(5))))
        await wait_for(lambda: run.session.tracker.in_combat)
        await asyncio.sleep(0.5)
        assert run.socket.commands("actions/force") == []
        assert not any("Combat status" in text for text in run.socket.contexts())


async def test_neuro_targets_use_friendly_ids():
    async with Running(scene(enemy("e-1021e00"), enemy("e-1022200", distance=30))) as run:
        await wait_for(lambda: run.socket.contexts())
        assert "Small Stubby [small-stubby-2]" in run.socket.contexts()[-1]
        await run.socket.act("one", "pod_target", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("one"))
        assert run.socket.result("one")["success"]
        assert "Target: Small Stubby [small-stubby-2]." in run.socket.result("one")["message"]
        await wait_for(lambda: run.session.controller.aim == "e-1022200")
        await run.socket.act("bad", "pod_target", {"target": "small-stubby-7"})
        await wait_for(lambda: run.socket.result("bad"))
        message = run.socket.result("bad")["message"]
        assert not run.socket.result("bad")["success"]
        assert "Valid targets: Small Stubby [small-stubby-1], Small Stubby [small-stubby-2]" in (
            message
        )


async def test_neuro_can_name_a_target_loosely():
    rows = (enemy("e-1", distance=30), enemy("e-2"), enemy("g-1", name="Goliath Biped"))
    async with Running(scene(*rows)) as run:
        await wait_for(lambda: run.socket.contexts())
        await run.socket.act("biped", "pod_target", {"target": "the Goliath Biped"})
        await wait_for(lambda: run.socket.result("biped"))
        assert run.socket.result("biped")["success"]
        await wait_for(lambda: run.session.controller.aim == "g-1")
        await run.socket.act("stubby", "pod_target", {"target": "Small Stubby 1"})
        await wait_for(lambda: run.socket.result("stubby"))
        assert run.socket.result("stubby")["success"]
        await wait_for(lambda: run.session.controller.aim == "e-1")
        # A name that fits several takes the nearest, and the result says which.
        await run.socket.act("vague", "pod_target", {"target": "small stubby"})
        await wait_for(lambda: run.socket.result("vague"))
        assert run.socket.result("vague")["message"].startswith(
            "Target: Small Stubby [small-stubby-2], the nearest of 2 with that name."
        )
        await wait_for(lambda: run.session.controller.aim == "e-2")


def test_the_rescue_request_waits_for_spacing_expires_and_stays_pending_until_answered():
    danger = [PlayerHurt(150, 1000, True)]
    scheduler = ForceScheduler()
    scheduler.observe([PlayerHurt(450, 1000, False)], 0, support_ready=True)
    scheduler.observe(danger, 0, support_ready=False)
    assert not scheduler.due(0)
    scheduler.succeeded(10)
    scheduler.observe(danger, 11, support_ready=True)
    assert not scheduler.due(11)  # 2 s clear of her last action
    assert scheduler.due(12.5)
    scheduler.observe(danger, 30, support_ready=True)
    assert not scheduler.due(45)  # too late to be useful
    assert scheduler.trigger is None
    scheduler.observe(danger, 50, support_ready=True)
    scheduler.sending(50)
    scheduler.observe(danger, 60, support_ready=True)
    assert not scheduler.due(60)  # still unanswered
    scheduler.succeeded(61)
    scheduler.observe(danger, 70, support_ready=True)
    assert scheduler.due(70)


async def test_randy_target_enums_only_list_ids_neuro_was_shown():
    crowd = [enemy(f"e{i}", distance=i + 1) for i in range(10)]
    async with Running(scene(), randy=True) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [ALL]
        first = run.socket.commands("actions/register")[0]["data"]["actions"][0]
        assert first["schema"]["properties"]["target"]["enum"] == [
            "attackers", "locked", "nearest", "weakest"
        ]
        run.show(scene(*crowd))
        await wait_for(lambda: len(run.registrations()) == 2)
        target = run.socket.commands("actions/register")[-1]["data"]["actions"][0]
        assert target["name"] == "pod_target"
        enum = target["schema"]["properties"]["target"]["enum"][4:]
        assert enum == [f"small-stubby-{i}" for i in range(1, 7)]
        context = run.socket.contexts()[-1]
        assert all(f"[{alias}]" in context for alias in enum)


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


RULE_NAMES = ["attackers", "locked", "nearest", "weakest"]


@pytest.mark.parametrize("state", ["on foot", "flight", "F8", "shared aim"])
async def test_every_target_randy_is_offered_is_accepted(state):
    fields = {
        "on foot": {"human_target": "boar"},
        "flight": {"mode": "flight", "capabilities": Capabilities(fire=True, program=True)},
        "F8": {"human_override": True},
        "shared aim": {"capabilities": SHARED},
    }[state]
    first = scene(*creatures(), **(fields if state == "on foot" else {}))
    async with Running(first, randy=True, provoke=True) as run:
        if state != "on foot":
            run.show(scene(*creatures(), **fields))
            await asyncio.sleep(0.25)
        # The status lists every creature here.
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: run.socket.result("status"))
        status = run.socket.result("status")["message"]
        assert "Small Stubby [small-stubby-1]" in status and "- Small Flyer: " in status
        await asyncio.sleep(0.25)
        if state == "on foot":
            # The boar only because the human has locked it; never the idle machine.
            assert offered(run, "pod_target") == [
                *RULE_NAMES, "biped-1", "boar-1", "small-stubby-1",
            ]
            # Not the machine on the android's side.
            assert offered(run, "pod_engage") == [
                "biped-1", "boar-1", "medium-biped-1", "small-stubby-1",
            ]
        else:
            assert offered(run, "pod_target") == RULE_NAMES
            assert offered(run, "pod_engage") is None
        for name in ("pod_target", "pod_engage"):
            for value in offered(run, name) or ():
                await run.socket.act(f"{name} {value}", name, {"target": value})
                await wait_for(lambda name=name, value=value: run.socket.result(f"{name} {value}"))
                result = run.socket.result(f"{name} {value}")
                assert result["success"], result["message"]


async def test_every_id_under_hostiles_in_the_status_is_accepted():
    rows = (
        enemy("foe", distance=5),
        enemy("wall", name="Biped", distance=8, visible=False),
        enemy("phase", name="Flyer", distance=9, targetable=False),
        enemy("boss", name="Engels", distance=150, boss=True, hostile=False),
        enemy("idle", name="Medium Biped", hostile=None, distance=12),
    )
    async with Running(scene(*rows)) as run:
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: run.socket.result("status"))
        status = run.socket.result("status")["message"]
        listed = status[status.index("Hostiles:"):status.index("Not hostile:")]
        ids = re.findall(r"\[([a-z0-9-]+)\]", listed)
        assert ids == ["small-stubby-1", "biped-1", "flyer-1", "engels-1"]
        # A creature no action takes is listed without an ID.
        assert "- Medium Biped: 400/400 HP, 12 m, not fighting" in status
        for alias in ids:
            await run.socket.act(alias, "pod_target", {"target": alias})
            await wait_for(lambda alias=alias: run.socket.result(alias))
            assert run.socket.result(alias)["success"], run.socket.result(alias)["message"]
        assert run.socket.result("biped-1")["message"] == (
            "Target: Biped [biped-1]. When it is gone, the rule applies again: nearest. "
            "The Pod can't hit it right now. Until it can, the rule applies. The gun is off."
        )
        # The boss the game marks passive stays her target.
        await asyncio.sleep(0.3)
        assert run.session.controller.focus == "boss"
        assert not any("stopped fighting" in text for text in run.socket.contexts())


async def test_a_reload_ends_a_picked_enemy_and_says_so():
    async with Running(scene(enemy("a"))) as run:
        await run.socket.act("pick", "pod_target", {"target": "small-stubby-1"})
        await wait_for(lambda: run.socket.result("pick"))
        assert run.socket.result("pick")["success"]
        run.show(scene(enemy("z", name="Moose"), scene="player-2"))
        told = "Your target Small Stubby is no longer here. The rule applies again: nearest."
        await wait_for(lambda: any(told in text for text in run.socket.contexts()))
        assert run.session.controller.focus is None
        # The old enemy got no ID in the new scene.
        assert run.session.tracker.aliases.candidates("small-stubby-1") == []


async def test_the_reconnect_line_names_a_picked_enemy_only_while_it_is_there():
    async with Running(scene(enemy("a"), enemy("b", distance=20))) as run:
        await run.socket.act("pick", "pod_target", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("pick"))
        await run.session.release()
        await run.session.greet(run.socket)
        assert run.socket.contexts()[-1].endswith(
            "The Pod reconnected. Your setting is kept: gun off, target: "
            "Small Stubby [small-stubby-2], then nearest."
        )
        # It died while she was away: the line names what holds, the rule.
        await run.session.release()
        run.show(scene(enemy("a")))
        await run.session.greet(run.socket)
        assert run.socket.contexts()[-1].endswith(
            "The Pod reconnected. Your setting is kept: gun off, target: nearest."
        )


async def test_the_reconnect_line_names_a_picked_enemy_during_a_cutscene():
    async with Running(scene(enemy("a"), enemy("b", distance=20))) as run:
        await run.socket.act("pick", "pod_target", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("pick"))
        await run.session.release()
        # A cutscene shows no enemies, and the pick holds through it.
        run.show(scene(mode="cutscene"))
        await run.session.greet(run.socket)
        assert run.session.controller.focus == "b"
        assert run.socket.contexts()[-1].endswith(
            "The Pod reconnected. Your setting is kept: gun off, target: "
            "Small Stubby [small-stubby-2], then nearest."
        )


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
        await run.socket.act("rule", "pod_target", {"target": "weakest"})
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls and run.gateway.controls[-1].fire)
        await run.session.release()
        assert not run.gateway.controls[-1].takeover
        assert (run.session.controller.rule, run.session.controller.gun_on) == ("weakest", True)
        run.session.connected = True
        await wait_for(lambda: run.gateway.controls[-1].fire)


async def test_actions_are_rejected_clearly_without_game_state():
    async with Running(None) as run:
        await run.socket.act("x", "pod_fire", {"on": True})
        await wait_for(lambda: run.socket.result("x"))
        assert run.socket.result("x") == {
            "id": "x", "success": False, "message": "The game is not running right now."
        }
        # Standing by does nothing, so it needs no game.
        await run.socket.act("wait", "pod_stand_by")
        await wait_for(lambda: run.socket.result("wait"))
        assert run.socket.result("wait")["success"]


async def test_stand_by_does_nothing_and_answers_in_one_line():
    async with Running(scene(enemy("a"))) as run:
        await wait_for(lambda: run.gateway.controls)
        before = run.session.controller.revision
        for identifier, data in (("bare", None), ("empty", {})):
            await run.socket.act(identifier, "pod_stand_by", data)
            await wait_for(lambda identifier=identifier: run.socket.result(identifier))
            assert run.socket.result(identifier) == {
                "id": identifier, "success": True, "message": "Standing by."
            }
        await run.socket.act("extra", "pod_stand_by", {"seconds": 5})
        await wait_for(lambda: run.socket.result("extra"))
        assert run.socket.result("extra") == {
            "id": "extra", "success": False, "message": "pod_stand_by takes no parameters."
        }
        control = run.gateway.controls[-1]
        assert run.session.controller.revision == before and not control.fire


async def test_deeply_nested_action_data_is_rejected_not_fatal():
    async with Running(scene()) as run:
        await run.socket.incoming.put(json.dumps({"command": "action", "data": {
            "id": "deep", "name": "pod_target", "data": "[" * 5000
        }}))
        await wait_for(lambda: run.socket.result("deep"))
        assert not run.socket.result("deep")["success"]
        await run.socket.act("after", "pod_fire", {"on": False})
        await wait_for(lambda: run.socket.result("after"))


async def test_malformed_action_data_names_the_expected_shape():
    async with Running(scene()) as run:
        await wait_for(lambda: run.session.registered)
        for name, data in (("pod_target", "{target: nearest}"), ("pod_fire", "null"),
                           ("pod_light", "true"), ("pod_status", "{"), ("pod_stand_by", "[")):
            await run.socket.incoming.put(json.dumps({"command": "action", "data": {
                "id": name, "name": name, "data": data
            }}))
            await wait_for(lambda name=name: run.socket.result(name))
        messages = [
            run.socket.result(n)["message"]
            for n in ("pod_target", "pod_fire", "pod_light", "pod_status", "pod_stand_by")
        ]
    assert messages == [
        'Invalid action data. pod_target needs {"target": "<target>"}.',
        'Invalid action data. pod_fire needs {"on": true | false}.',
        'Invalid action data. pod_light needs {"on": true | false}.',
        "Invalid action data. pod_status takes no parameters.",
        "Invalid action data. pod_stand_by takes no parameters.",
    ]



async def test_status_reports_the_surroundings_and_her_setting_and_discloses_ids():
    moose = enemy("m", name="Moose", kind="wildlife", hostile=None, distance=30)
    far = enemy("b", distance=25, hp=90)
    async with Running(scene(enemy("a"), far, moose, objective="Board the flight units", pod="A"),
                       randy=True, provoke=True) as run:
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
            "Gun off, target: nearest.",
            "Selected Pod: A (gatling gun).",
            "Pod program: Laser, ready.",
        ]
        assert {"m", "a", "b"} <= run.session.narrator.disclosed_ids(run.gateway.fresh)
        await run.socket.act("one", "pod_target", {"target": "small-stubby-2"})
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        await run.socket.act("again", "pod_status")
        await wait_for(lambda: run.socket.result("again"))
        assert "Gun on, target: Small Stubby [small-stubby-2], then nearest." in (
            run.socket.result("again")["message"]
        )
        await run.socket.act("args", "pod_status", {"full": True})
        await wait_for(lambda: run.socket.result("args"))
        assert run.socket.result("args")["message"] == "pod_status takes no parameters."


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
        await wait_for(lambda: run.session.registered)
        run.show(scene(enemy("a"), player_hp=150, program_name="Repair", program_aimed=False))
        await wait_for(lambda: run.socket.commands("actions/force"))
        [force] = [f["data"] for f in run.socket.commands("actions/force")]
        assert force["action_names"] == ["pod_program", "pod_stand_by"]
        assert force["query"] == "2B is in danger (150/1000 HP) and the Pod's Repair is ready."
        assert force["priority"] == "medium" and force["ephemeral_context"]
        assert "Gun off, target: nearest." in force["state"]
        # The light is no answer; standing by is.
        await run.socket.act("light", "pod_light", {"on": True})
        await wait_for(lambda: run.socket.result("light"))
        assert run.session.force_scheduler.pending
        await run.socket.act("no", "pod_stand_by")
        await wait_for(lambda: run.socket.result("no"))
        assert not run.session.force_scheduler.pending


async def test_a_rescue_request_is_dropped_once_the_program_is_used_or_out_of_reach():
    async with Running(scene(program_name="Repair", program_aimed=False)) as run:
        await wait_for(lambda: run.session.registered)
        for snapshot in (
            scene(enemy("a"), player_hp=150, program_name="Repair", program_ready=False),
            scene(enemy("a"), player_hp=150, program_name="Repair", human_override=True),
            scene(enemy("a"), player_hp=150, program_name="Laser"),
        ):
            run.session.force_scheduler.trigger = 0.0
            await run.session.force(run.socket, snapshot, 0.0)
            assert run.socket.commands("actions/force") == []
            assert run.session.force_scheduler.trigger is None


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


INTERCEPT = FULL.model_copy(update={"intercept": True})
VOLLEY = Incoming(interceptable=6, unstoppable=2, shooter="e-1")


async def fight(run, rule):
    """A fight with the gun on and this rule."""
    await wait_for(lambda: run.session.registered)
    await run.socket.act("rule", "pod_target", {"target": rule})
    await run.socket.act("on", "pod_fire", {"on": True})
    await wait_for(lambda: run.socket.result("on"))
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


async def test_a_barrage_is_told_with_what_her_setting_does_about_it_and_forces_nothing():
    async with Running(scene(capabilities=INTERCEPT)) as run:
        await fight(run, "nearest")
        await under_fire(run, 2, until=lambda: any("incoming" in m for m in loud(run)))
        await under_fire(run, 0.5)
        assert loud(run)[-1] == (
            "Small Stubby [small-stubby-1] is firing a barrage at 2B: 8 shots incoming, 2 your "
            "Pod can't stop. With the gun on and the target attackers, your Pod shoots down "
            "the rest."
        )
        assert run.socket.commands("actions/force") == []
    async with Running(scene(capabilities=INTERCEPT)) as run:
        await fight(run, "attackers")
        await under_fire(run, 2, until=lambda: any("incoming" in m for m in loud(run)))
        assert loud(run)[-1] == (
            "Small Stubby [small-stubby-1] is firing a barrage at 2B: 8 shots incoming, 2 your "
            "Pod can't stop. Your Pod is shooting down the rest."
        )
    async with Running(scene()) as run:
        await fight(run, "nearest")
        await under_fire(run, 1.5)
        assert not any("incoming" in m for m in run.socket.contexts())
