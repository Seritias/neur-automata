"""Peaceful creatures: hers to name, never a rule's to pick, and told by kind."""

import sys

import pytest
from helpers import Bridge, enemy, scene

from neur_automata import cli
from neur_automata.context import Narrator
from neur_automata.controller import Controller
from neur_automata.models import RULES
from neur_automata.world import WorldTracker


def calm(identifier, name="Moose", **fields):
    values = dict(name=name, kind="wildlife", hostile=False, distance=20)
    return enemy(identifier, **{**values, **fields})


def news(bridge):
    return [text for text in bridge.socket.contexts() if text.startswith("Not hostile nearby")]


async def test_a_named_peaceful_creature_becomes_the_target_and_she_hears_what_it_is():
    bridge = Bridge()
    foe, moose, idle = enemy("foe"), calm("m"), enemy("i", name="Biped", hostile=None)
    await bridge.step(0, enemies=[foe, moose, idle])
    for target, alias in (("moose", "Moose [moose-1]"), ("biped-1", "Biped [biped-1]")):
        result = await bridge.act("pod_target", {"target": target})
        assert result["success"]
        assert result["message"].startswith(
            "The target is not hostile. Shooting it may start a fight. "
            f"Gun on, target: {alias}, then rule: nearest."
        )
    result = await bridge.act("pod_target", {"target": "small stubby"})
    assert "not hostile" not in result["message"]


async def test_the_gun_shoots_the_peaceful_creature_she_named_until_she_sets_a_rule():
    bridge = Bridge()
    foe, moose = enemy("foe", distance=30), calm("m", distance=5)
    await bridge.step(0, enemies=[foe, moose])
    for rule in RULES:
        await bridge.act("pod_target", {"target": rule})
        await bridge.step(bridge.now + 0.1, enemies=[foe, moose], human_target="m")
        assert bridge.gateway.controls[-1].target == (None if rule == "bullets" else "foe")
    await bridge.act("pod_target", {"target": "moose-1"})
    # It stays the target though it is still not hostile.
    for _ in range(3):
        await bridge.step(bridge.now + 1, enemies=[foe, moose])
        control = bridge.gateway.controls[-1]
        assert (control.target, control.fire) == ("m", True)
    await bridge.act("pod_target", {"target": "nearest"})
    await bridge.step(bridge.now + 1, enemies=[foe, moose])
    assert bridge.gateway.controls[-1].target == "foe"


def named(controller_options, text, *rows):
    tracker = WorldTracker()
    snapshot = scene(*rows)
    tracker.update(snapshot, 0)
    for row in rows:
        tracker.aliases.alias(row)
    controller = Controller(label=tracker.aliases.label, resolve=tracker.aliases.candidates,
                            **controller_options)
    controller.observe(snapshot, 0)
    return controller, controller.execute("pod_target", {"target": text}, snapshot)


def test_a_name_takes_a_hostile_before_a_nearer_peaceful_one():
    near, far = calm("p", "Small Stubby", distance=3), enemy("h", distance=40)
    controller, outcome = named({}, "small stubby", near, far)
    assert outcome.success and controller.focus == "h"
    second = calm("q", "Small Stubby", distance=9)
    controller, outcome = named({}, "small stubby", second, near)
    assert controller.focus == "p"
    assert outcome.message.startswith(
        "Small Stubby [small-stubby-2] is the nearest of 2 with that name. The target is not"
    )


def test_an_ally_is_refused_by_id_and_by_name():
    ally = enemy("a", hostile=False, ally=True)
    for text in ("small-stubby-1", "small stubby"):
        controller, outcome = named({}, text, ally)
        assert not outcome.success and controller.focus is None and not controller.gun_on


async def test_without_provoke_peaceful_creatures_are_refused_and_not_mentioned():
    bridge = Bridge(provoke=False)
    for second in range(5):
        await bridge.step(second, enemies=[calm("m")])
    assert news(bridge) == []
    result = await bridge.act("pod_target", {"target": "moose"})
    assert not result["success"] and "Moose is peaceful." in result["message"]
    [target] = [a for a in bridge.session.registered if a["name"] == "pod_target"]
    assert "can be given in the same way" not in target["description"]


async def test_a_kind_is_told_once_for_the_group_and_again_after_it_was_gone_for_a_while():
    bridge = Bridge()
    herd = [calm("a", level=12), calm("b", distance=60, level=14)]
    late = calm("c", distance=10, level=12)
    await bridge.step(0, enemies=[calm("a", distance=60)])
    assert news(bridge) == []  # too far off to be worth a line
    await bridge.step(1, enemies=herd)
    assert news(bridge) == ["Not hostile nearby: 2 Moose (levels 12 to 14)."]
    for second in range(2, 900, 5):
        await bridge.step(second, enemies=[*herd, late])
    await bridge.step(900)
    await bridge.step(1100, enemies=herd)
    assert len(news(bridge)) == 1
    await bridge.step(1101)
    await bridge.step(1500, enemies=herd)
    assert len(news(bridge)) == 2
    messages = [m["data"] for m in bridge.socket.commands("context")]
    assert all(m["silent"] for m in messages if m["message"].startswith("Not hostile"))


async def test_a_crowd_of_kinds_is_spread_over_lines_that_are_apart():
    bridge = Bridge()
    village = [calm(str(i), f"Kind {'ABCDEF'[i]}", kind="machine", distance=5 + i)
               for i in range(6)]
    for second in range(100):
        await bridge.step(second, enemies=village)
    assert news(bridge) == [
        "Not hostile nearby: Kind A, Kind B, Kind C, Kind D.",
        "Not hostile nearby: Kind E, Kind F.",
    ]


@pytest.mark.parametrize("creature", [
    enemy("idle", name="Biped", hostile=None),  # it attacks once it notices the android
    enemy("ally", hostile=False, ally=True),
    calm("wall", visible=False),
])
async def test_creatures_that_get_no_line(creature):
    bridge = Bridge()
    for second in range(5):
        await bridge.step(second, enemies=[creature])
    assert news(bridge) == []


async def test_peaceful_creatures_wait_for_the_end_of_a_fight():
    bridge = Bridge()
    for second in range(10):
        await bridge.step(second, enemies=[enemy("foe"), calm("m")])
    assert news(bridge) == []
    for second in range(10, 20):
        await bridge.step(second, enemies=[calm("m")])
    assert news(bridge) == ["Not hostile nearby: Moose."]


def test_a_line_that_was_not_sent_is_due_again():
    tracker = WorldTracker()
    controller, narrator = Controller(), Narrator(tracker)
    snapshot = scene(calm("m"))
    controller.observe(snapshot, 0)

    def due(now):
        return [m for m in narrator.messages(snapshot, controller, now)
                if m.text.startswith("Not hostile")]

    assert due(0)
    [message] = due(1)
    narrator.context_sent(message, 1)
    assert due(2) == due(100) == []
    # A new connection can be a model that has heard nothing.
    narrator.reset_connection()
    assert due(101)


@pytest.mark.parametrize("flags, provoke", [([], True), (["--no-provoke"], False)])
def test_the_bridge_command_allows_peaceful_targets_unless_told_not_to(
        monkeypatch, flags, provoke):
    seen = []

    async def bridge(args):
        seen.append(args.provoke)

    monkeypatch.setattr(cli, "bridge", bridge)
    monkeypatch.setattr(sys, "argv", ["neur-automata", "bridge", *flags])
    cli.main()
    assert seen == [provoke]
