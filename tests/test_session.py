import asyncio
import contextlib
import json
import re
import time

import pytest
from helpers import FULL, SHARED, Bridge, GatewayStub, SocketStub, enemy, scene, wait_for

from neur_automata.choices import ChoiceDesk
from neur_automata.context import MESSAGE_LIMIT
from neur_automata.controller import FOCUS_GRACE_SECONDS
from neur_automata.models import (
    Capabilities,
    DialogueChoice,
    Notice,
    ObjectiveMarker,
    PodFeedback,
    PodState,
    RecoveryItems,
)
from neur_automata.neuro import ADAPTER_GONE_SECONDS, NeuroSession, actions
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
ALL = ["pod_target", "pod_fire", "pod_program", "pod_status", "pod_taunt", "pod_light",
       "pod_stand_by"]


def test_action_set_follows_capabilities():
    names = [a["name"] for a in actions(Capabilities(), Loadout())]
    assert names == ["pod_stand_by"]
    names = [a["name"] for a in actions(SHARED, Loadout())]
    assert names == ["pod_fire", "pod_status", "pod_stand_by"]
    full = Capabilities(fire=True, independent_target=True, program=True, light=True)
    names = [a["name"] for a in actions(full, ONE_POD)]
    assert names == ALL
    # The descriptions name the human the way the intro does.
    described = {a["name"]: a["description"] for a in actions(full, ONE_POD, human="Vedal")}
    assert "what Vedal is locked onto" in described["pod_target"]
    assert "While you are connected, Vedal's fire button does nothing." in described["pod_fire"]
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
        "enum": ["attackers", "bullets", "locked", "nearest", "weakest", "a-1", "b-1"],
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
        full, pods, healing=("small",), partner=partner.action(), fishing=True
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


async def test_the_pod_is_hers_and_silent_right_after_she_connects():
    async with Running(scene(enemy("a"))) as run:
        await wait_for(lambda: run.gateway.controls)
        await asyncio.sleep(0.3)
        # From the first control on, the human's Pod buttons do nothing.
        assert all(c.takeover and not c.fire for c in run.gateway.controls)
        assert any("Gun off, rule: nearest." in text for text in run.socket.contexts())
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        assert run.socket.result("on")["message"] == (
            "Gun on, rule: nearest, shooting Small Stubby [small-stubby-1]. "
            "Pod program: Laser, ready."
        )
        await run.socket.act("off", "pod_fire", {"on": False})
        await wait_for(lambda: not run.gateway.controls[-1].fire)
        assert run.gateway.controls[-1].takeover


async def test_nothing_asks_her_to_choose_at_game_start_or_in_a_big_fight():
    async with Running(scene()) as run:
        await wait_for(lambda: run.registrations())
        boss = enemy("boss", name="Engels", hp=30000, max_hp=30000, boss=True)
        run.show(scene(boss, *(enemy(f"e{i}") for i in range(5))))
        await wait_for(lambda: run.session.tracker.in_combat)
        await asyncio.sleep(0.5)
        assert run.socket.commands("actions/force") == []


async def test_neuro_targets_use_friendly_ids():
    async with Running(scene(enemy("e-1021e00"), enemy("e-1022200", distance=30))) as run:
        await wait_for(lambda: run.socket.contexts())
        await run.socket.act("one", "pod_target", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("one"))
        assert run.socket.result("one")["success"]
        assert "target: Small Stubby [small-stubby-2], then rule: nearest." in (
            run.socket.result("one")["message"]
        )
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
            "Small Stubby [small-stubby-2] is the nearest of 2 with that name."
        )
        await wait_for(lambda: run.session.controller.aim == "e-2")


async def test_randy_target_enums_only_list_ids_neuro_was_shown():
    crowd = [enemy(f"e{i}", distance=i + 1) for i in range(10)]
    async with Running(scene(), randy=True) as run:
        await wait_for(lambda: run.registrations())
        assert run.registrations() == [ALL]
        first = run.socket.commands("actions/register")[0]["data"]["actions"][0]
        assert first["schema"]["properties"]["target"]["enum"] == [
            "attackers", "bullets", "locked", "nearest", "weakest"
        ]
        run.show(scene(*crowd))
        await run.socket.act("status", "pod_status")
        await wait_for(lambda: len(run.registrations()) == 2)
        target = run.socket.commands("actions/register")[-1]["data"]["actions"][0]
        assert target["name"] == "pod_target"
        enum = target["schema"]["properties"]["target"]["enum"][len(RULE_NAMES):]
        assert enum == [f"small-stubby-{i}" for i in range(1, 9)]
        status = run.socket.result("status")["message"]
        assert all(f"[{alias}]" in status for alias in enum)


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


RULE_NAMES = ["attackers", "bullets", "locked", "nearest", "weakest"]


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
            assert offered(run, "pod_target") == RULE_NAMES
        for value in offered(run, "pod_target"):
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
            "The Pod can't hit it right now. Until it can, the rule applies. "
            "Gun on, target: Biped [biped-1], then rule: nearest, "
            "shooting Small Stubby [small-stubby-1]. Pod program: Laser, ready."
        )
        # The boss the game marks passive stays her target.
        await asyncio.sleep(0.3)
        assert run.session.controller.focus == "boss"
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


async def test_the_card_after_a_reconnect_names_a_picked_enemy_only_while_it_is_there():
    def cards(run):
        return [text for text in run.socket.contexts() if text.startswith("Pod status. ")]

    async with Running(scene(enemy("a"), enemy("b", distance=20))) as run:
        await wait_for(lambda: len(cards(run)) == 1)
        await run.socket.act("pick", "pod_target", {"target": "small-stubby-2"})
        await wait_for(lambda: run.socket.result("pick"))
        await run.session.release()
        await run.session.greet(run.socket)
        await wait_for(lambda: len(cards(run)) == 2)
        assert "target: Small Stubby [small-stubby-2], then rule: nearest." in cards(run)[-1]
        # It died while she was away: the card waits until that is certain and names the rule.
        await run.session.release()
        run.show(scene(enemy("a")))
        await run.session.greet(run.socket)
        await asyncio.sleep(0.2)
        assert len(cards(run)) == 2
        run.session.controller.focus_missing_since -= FOCUS_GRACE_SECONDS
        run.show(scene(enemy("a")))
        await wait_for(lambda: len(cards(run)) == 3)
        assert "Gun on, rule: nearest" in cards(run)[-1]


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
    objective = "Objective: Destroy the machine lifeforms (about 100 m)"
    assert sum(objective in text for text in bridge.socket.contexts()) == 1


async def test_failed_event_send_is_retried_once_after_reconnect():
    async with Running(scene()) as run:
        run.socket.fail_when = lambda text: text.startswith("Fight started")
        run.show(scene(enemy("a")))
        await wait_for(lambda: all(task.done() for task in run.tasks[:1]))
        socket = SocketStub()
        run.socket = socket
        run.session.narrator.reset_connection()
        run.tasks = [asyncio.create_task(run.session.tick(socket))]
        await wait_for(lambda: any("Fight started" in t for t in socket.contexts()))
        await asyncio.sleep(0.3)
        assert sum("Fight started" in t for t in socket.contexts()) == 1


async def test_a_program_that_did_not_fire_is_told_once():
    snapshot = scene(enemy("a"))
    async with Running(snapshot) as run:
        await run.socket.act("laser", "pod_program")
        await wait_for(lambda: run.socket.result("laser"))
        assert run.socket.result("laser")["success"]
        await wait_for(lambda: run.gateway.controls[-1].program_nonce == 1)
        run.show(scene(enemy("a"), pod_feedback=PodFeedback(
            program_nonce=1, program_status="rejected", program_reason="not_ready"
        )))
        await wait_for(lambda: "Laser did not fire: it was not ready." in run.socket.contexts())
        await asyncio.sleep(0.3)
        run.show(scene(enemy("a"), pod_feedback=PodFeedback(
            program_nonce=1, program_status="rejected", program_reason="not_ready"
        )))
        await asyncio.sleep(0.3)
        assert sum("did not fire" in t for t in run.socket.contexts()) == 1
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
                "id": identifier, "success": True,
                "message": "Standing by. Gun off, rule: nearest. Pod program: Laser, ready."
            }
        await run.socket.act("extra", "pod_stand_by", {"seconds": 5})
        await wait_for(lambda: run.socket.result("extra"))
        assert run.socket.result("extra") == {
            "id": "extra", "success": False,
            "message": "pod_stand_by takes no parameters. Gun off, rule: nearest. "
                       "Pod program: Laser, ready."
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
        for name, data in (("pod_target", "{rule: nearest}"), ("pod_fire", "null"),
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
            "Gun off, rule: nearest.",
            "Selected Pod: A (gatling gun).",
            "Pod program: Laser, ready.",
        ]
        assert {"m", "a", "b"} <= run.session.narrator.disclosed_ids(run.gateway.fresh)
        await run.socket.act("one", "pod_target", {"target": "small-stubby-2"})
        await run.socket.act("on", "pod_fire", {"on": True})
        await wait_for(lambda: run.gateway.controls[-1].fire)
        await run.socket.act("again", "pod_status")
        await wait_for(lambda: run.socket.result("again"))
        assert "Gun on, target: Small Stubby [small-stubby-2], then rule: nearest." in (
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


async def test_a_program_the_lost_adapter_never_answered_for_is_told_as_unknown():
    bridge = Bridge()
    await bridge.step(0, enemies=[enemy("a")])
    assert (await bridge.act("pod_program"))["success"]
    await bridge.step(0.1, enemies=[enemy("a")])
    for tenth in range(2, 30):
        await bridge.step(tenth / 10, session="game-2", enemies=[enemy("a")])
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
    assert offered(bridge) == {"pod_stand_by"}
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
    await bridge.step(3, **low, **stock(0))  # the human uses the last small one
    assert "pod_heal" not in taken_back()
    assert (await bridge.act("pod_stand_by"))["success"]
    await bridge.step(3.1, **low, **stock(0))
    assert "pod_heal" in taken_back()


async def test_what_the_human_does_with_the_pod_leaves_room_for_a_reaction_to_more():
    bridge = Bridge(human="Vedal")
    at = 0.0
    for action in ("", "pat", "", "pat", "", "self_destruct"):
        for _ in range(50):
            await bridge.step(at, player_action=action)
            at += 0.1
    loud = [text for text, silent in bridge.sent() if not silent]
    assert len(loud) == 2 and "patting" in loud[0] and "self-destruct" in loud[1], loud


async def test_the_status_with_all_it_can_hold_stays_within_its_limit():
    bridge = Bridge(human="Vedal")
    pods = [PodState(pod=pod, program=program, ready=True, cooldown_left=0.0)
            for pod, program in zip("ABC", ("Laser", "P Shield", "Repair"), strict=True)]
    fields = dict(
        pods=pods, pod="A", objective="Word " * 40,
        enemies=[enemy(f"h{i}", name=f"Reverse-jointed Goliath {i}") for i in range(12)]
        + [enemy(f"c{i}", name=f"Peaceful Multi-tier Machine {i}", hostile=False)
           for i in range(3)],
    )
    await bridge.step(0, **fields)
    names = [f"Rather Long Item Name {i}" for i in range(9)]
    for index in range(len(names) + 1):
        await bridge.step(1 + index, **fields, pickups=[
            Notice(id=f"p{i}", text=f"{name} obtained.") for i, name in enumerate(names[:index])])
    message = (await bridge.act("pod_status"))["message"]
    assert len(message) <= MESSAGE_LIMIT and "Recently:" in message
    assert all(program in message for program in ("P Shield", "Repair"))


def carrying(**programs):
    return dict(pod="A", pods=[
        PodState(pod=pod, program=program, ready=True, cooldown_left=0.0)
        for pod, program in programs.items()])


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


async def test_a_program_that_a_load_or_the_story_changes_is_not_the_humans_doing():
    old, new = carrying(A="Laser", C="Bomb"), carrying(A="Laser", C="Slow")
    for between in ((), ("menu", "loading"), ("menu", "cutscene")):
        bridge = Bridge(human="Vedal")
        await bridge.step(0, **old)
        for at, mode in enumerate(between, 1):
            await bridge.step(at, mode=mode)
        for at in range(3, 9):
            await bridge.step(at, **new)
        assert not any("Vedal put" in text for text, _ in bridge.sent()), between
