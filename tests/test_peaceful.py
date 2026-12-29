"""Peaceful creatures: hers to name, never a rule's to pick, and told by kind."""


import sys

import pytest
from helpers import Bridge, enemy, scene
from test_context import Feed

from neur_automata import cli
from neur_automata.context import Narrator
from neur_automata.controller import Controller
from neur_automata.models import Dialogue
from neur_automata.world import WorldTracker


def calm(identifier, name="Moose", **fields):
    values = dict(name=name, kind="wildlife", hostile=False, distance=20)
    return enemy(identifier, **{**values, **fields})


def news(bridge):
    return [text for text in bridge.socket.contexts() if text.startswith("Not hostile nearby")]


async def test_creatures_nearby_wait_until_nobody_has_spoken_for_a_while():
    bridge = Bridge(human="Vedal")
    for at in range(20):
        talk = [Dialogue(id=f"npc-{min(at, 12) // 4}", speaker="Pascal", text="Ah, 2B.")]
        await bridge.step(at, *talk, enemies=[calm("m")])
        assert bool(news(bridge)) == (at >= 17)


async def test_without_provoke_peaceful_creatures_are_refused_and_not_mentioned():
    bridge = Bridge(provoke=False)
    for second in range(5):
        await bridge.step(second, enemies=[calm("m")])
    assert news(bridge) == []
    result = await bridge.act("pod_target", {"target": "moose"})
    assert not result["success"] and "Moose is peaceful." in result["message"]
    [target] = [a for a in bridge.session.registered if a["name"] == "pod_target"]
    assert "can be given in the same way" not in target["description"]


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


def marcher(identifier, **fields):
    return calm(identifier, "Small Biped", kind="machine", **fields)


def test_the_status_tells_machines_that_have_not_noticed_the_android_from_peaceful_ones():
    rows = [enemy("idle", name="Biped", hostile=None), marcher("a"),
            calm("m", hostile=None, distance=30)]
    text = Feed().narrator.status(scene(*rows), Controller())[0]
    idle, peaceful = text.split("Have not noticed 2B:\n")[1].split("\nNot hostile:\n")
    assert idle.startswith("- Biped") and "\n" not in idle
    assert [row[:7] for row in peaceful.splitlines()[:2]] == ["- Small", "- Moose"]
