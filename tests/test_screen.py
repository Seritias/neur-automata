"""The line the human sees in the game when Neuro changes the target or the gun."""

import re
import time

import pytest
from helpers import Bridge, enemy

from neur_automata import cli
from neur_automata.models import Control
from neur_automata.simulator import Simulator

BIPED = enemy("a", name="Medium Biped")
STUBBY = enemy("b", name="Small Stubby", distance=20.0)


class Screen(Bridge):
    """A bridge whose snapshots show the two machines, and the lines it asked for."""

    async def run(self, until: float, **fields):
        while self.now < until - 0.05:
            await self.step(round(self.now + 0.1, 1), **{"enemies": [BIPED, STUBBY], **fields})

    def lines(self) -> list[str]:
        return list({c.screen_nonce: c.screen_text
                     for c in self.gateway.controls if c.screen_nonce}.values())


async def playing(**options) -> Screen:
    bridge = Screen(**options)
    await bridge.run(1)
    return bridge


async def test_a_new_target_gives_one_line_without_an_id_or_the_gun():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "Medium Biped"})
    await bridge.run(10)
    assert bridge.lines() == ["Pod target: Medium Biped"]


async def test_the_line_is_offered_for_about_ten_seconds():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.run(20)
    offers = [c for c in bridge.gateway.controls if c.screen_nonce]
    assert 99 <= len(offers) <= 101
    assert {c.screen_nonce for c in offers} == {1}


async def test_the_gun_on_and_off_give_a_line_each():
    bridge = await playing()
    await bridge.act("pod_fire", {"on": True})
    await bridge.run(10)
    await bridge.act("pod_fire", {"on": True})  # nothing changes
    await bridge.run(20)
    await bridge.act("pod_fire", {"on": False})
    await bridge.run(30)
    assert bridge.lines() == ["Pod gun: on", "Pod gun: off"]


@pytest.mark.parametrize("first, second, line", [
    (("pod_target", {"target": "locked"}), ("pod_target", {"target": "bullets"}),
     "Pod target: enemy bullets"),
    (("pod_target", {"target": "bullets"}), ("pod_fire", {"on": False}), "Pod gun: off"),
    (("pod_fire", {"on": True}), ("pod_target", {"target": "Small Stubby"}),
     "Pod target: Small Stubby"),
])
async def test_two_changes_within_a_few_seconds_give_the_last_state(first, second, line):
    bridge = await playing()
    await bridge.act(*first)
    await bridge.run(2.5)
    await bridge.act(*second)
    await bridge.run(12)
    assert bridge.lines() == [line]


async def test_a_change_while_a_line_is_on_screen_waits_for_its_end():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.run(3.2)
    assert bridge.lines() == ["Pod target: enemy bullets"]
    await bridge.act("pod_fire", {"on": False})
    await bridge.run(6.8)
    assert len(bridge.lines()) == 1
    await bridge.run(12)
    assert bridge.lines()[1:] == ["Pod gun: off"]


async def test_what_the_game_changes_is_not_shown():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "Medium Biped"})
    await bridge.run(10)
    await bridge.run(20, enemies=[STUBBY])  # it is gone, and her rule picks the other one
    assert bridge.session.controller.focus is None
    assert len(bridge.lines()) == 1


async def test_a_target_that_dies_before_its_line_is_not_shown():
    bridge = await playing()
    await bridge.act("pod_fire", {"on": True})
    await bridge.run(10)
    await bridge.act("pod_target", {"target": "Medium Biped"})
    dead = BIPED.model_copy(update={"hp": 0})
    await bridge.run(20, enemies=[dead, STUBBY])
    assert bridge.lines() == ["Pod gun: on"]


async def test_a_line_that_is_due_outside_play_is_dropped():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.run(14, mode="cutscene")
    await bridge.run(20)
    assert bridge.lines() == []


async def test_a_line_that_a_cutscene_kept_off_the_screen_comes_after_it():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.run(8, mode="cutscene")
    assert bridge.lines() == []
    await bridge.run(9)
    assert bridge.lines() == ["Pod target: enemy bullets"]


@pytest.mark.parametrize("change", ["game", "hers"])
async def test_a_line_that_is_no_longer_true_is_taken_back(change):
    bridge = await playing()
    await bridge.act("pod_target", {"target": "Medium Biped"})
    await bridge.run(5)
    assert bridge.gateway.controls[-1].screen_text == "Pod target: Medium Biped"
    if change == "game":
        await bridge.run(5.1, enemies=[BIPED.model_copy(update={"hp": 0}), STUBBY])
    else:
        await bridge.act("pod_target", {"target": "bullets"})
        await bridge.run(5.1)
    assert not bridge.gateway.controls[-1].screen_nonce
    await bridge.run(20, enemies=[STUBBY])
    assert bridge.lines()[1:] == (["Pod target: enemy bullets"] if change == "hers" else [])


async def test_a_line_does_not_outlive_the_connection_to_the_game():
    bridge = await playing()
    await bridge.act("pod_target", {"target": "bullets"})
    await bridge.run(3.2)
    assert bridge.gateway.controls[-1].screen_nonce
    await bridge.step(3.3, session="game-2", enemies=[BIPED])
    assert not bridge.gateway.controls[-1].screen_nonce


async def test_a_name_is_reduced_to_what_the_game_can_draw():
    bridge = await playing()
    named = enemy("c", name="<b>Père\nNoël</b> " + "x" * 60)
    await bridge.step(1.1, enemies=[named])
    await bridge.act("pod_target", {"target": "c"})
    await bridge.run(5, enemies=[named])
    (line,) = bridge.lines()
    assert line.startswith("Pod target: bPere") and len(line) <= 80
    assert re.fullmatch(r"[ -;=?-~]+", line)
    Control(session="s", based_on_seq=0, revision=0, screen_nonce=1, screen_text=line)


@pytest.mark.parametrize("flags, expected", [([], 1), (["--no-screen-text"], 0)])
def test_the_screen_text_flag_reaches_the_bridge(monkeypatch, flags, expected):
    shown = []

    class Session(cli.NeuroSession):
        async def run(self):
            bridge = Screen()
            self.gateway, self.clock = bridge.gateway, lambda: bridge.now
            self.connected, bridge.session = True, self
            await bridge.run(1)
            await bridge.act("pod_fire", {"on": True})
            await bridge.run(6)
            shown.extend(bridge.lines())

    monkeypatch.setattr(cli, "NeuroSession", Session)
    monkeypatch.setattr("sys.argv", ["neur-automata", "bridge", "--port", "0", *flags])
    cli.main()
    assert len(shown) == expected


def test_the_simulator_shows_each_line_once():
    simulator = Simulator()
    for revision in range(2):
        assert simulator.apply(Control(
            session=simulator.session, based_on_seq=0, revision=revision, takeover=True,
            screen_nonce=1, screen_text="Pod gun: on",
        ))
        simulator.step(0.1, time.monotonic())
    assert simulator.screen == ["Pod gun: on"]
