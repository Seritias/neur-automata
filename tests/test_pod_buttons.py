"""What she hears when the human presses the Pod buttons that are hers."""

import pytest
from helpers import Bridge, enemy

from neur_automata.models import FishingLine, LostPresses, PodFeedback, PodState
from neur_automata.scenes import SCENES
from neur_automata.simulator import Simulator

ONE = "Vedal pressed the Pod program button. No program fired."
FIRE = "Vedal pressed the Pod fire button while your gun is off."


def many(count):
    return f"Vedal pressed the Pod program button {count} times. No program fired."


class Game:
    """A bridge that sees a snapshot every tenth of a second, and a human with buttons."""

    def __init__(self, **fields):
        self.bridge = Bridge(human="Vedal")
        self.fields = fields
        self.program = self.fire = 0
        self.now = 0.0

    async def play(self, seconds, *, program=(), fire=(), **fields):
        """Play on. The presses are given in seconds from now."""
        start = round(self.now * 10)
        for tick in range(1, round(seconds * 10) + 1):
            self.program += sum(round(at * 10) == tick for at in program)
            self.fire += sum(round(at * 10) == tick for at in fire)
            self.now = (start + tick) / 10
            await self.bridge.step(self.now, **{
                "lost_presses": LostPresses(program=self.program, fire=self.fire),
                **self.fields, **fields,
            })

    def told(self):
        return [(text, silent) for text, silent in self.bridge.sent() if "button" in text
                and text.startswith("Vedal pressed")]


async def game(seconds=1.0, **fields):
    playing = Game(**fields)
    await playing.play(seconds)
    return playing


# The program button ---------------------------------------------------------


async def test_a_press_is_told_a_second_later_and_she_may_react():
    playing = await game()
    await playing.play(0.9, program=[0.1])
    assert playing.told() == []
    await playing.play(0.5)
    assert playing.told() == [(ONE, False)]


async def test_a_burst_is_one_line_with_the_count():
    playing = await game()
    await playing.play(4, program=[0.1, 0.4, 0.8, 1.2])
    assert playing.told() == [(many(4), False)]


async def test_hammering_does_not_put_the_line_off_and_gives_no_second_one():
    playing = await game()
    await playing.play(3, program=[at / 5 for at in range(1, 15)])
    assert len(playing.told()) == 1
    await playing.play(25, program=[at / 2 for at in range(1, 50)])
    assert len(playing.told()) == 1


async def test_a_press_after_the_quiet_time_is_told_again_and_silent_within_the_minute():
    playing = await game()
    await playing.play(33, program=[0.1, 20])
    await playing.play(33, program=[0.1])
    await playing.play(33, program=[0.1])
    # Presses from the quiet time are not added to a later line.
    assert playing.told() == [(ONE, False), (ONE, True), (ONE, False)]


async def test_a_press_leaves_the_other_loud_message_for_the_rest():
    playing = await game()
    await playing.play(3, program=[0.1])
    boss = enemy("b", name="Goliath Biped", hp=9000, max_hp=9000, boss=True)
    await playing.play(3, enemies=[boss])
    assert any("Goliath" in text and not silent for text, silent in playing.bridge.sent())


async def test_a_program_she_fires_is_her_answer():
    playing = await game(enemies=[enemy("a")])
    await playing.play(0.5, program=[0.3])
    assert (await playing.bridge.act("pod_program"))["success"]
    fired = PodFeedback(program_nonce=1, program_status="activated")
    # The human still hammers while it goes off.
    await playing.play(4, program=[0.2, 1, 2, 3], pod_feedback=fired)
    await playing.play(5, pod_feedback=fired)
    assert playing.told() == []
    # Later it is a new request.
    await playing.play(3, program=[0.5], pod_feedback=fired)
    assert playing.told() == [(ONE, False)]


async def test_a_program_that_waits_for_its_cooldown_is_an_answer_too():
    cooling = [PodState(pod="A", program="Laser", cooldown_left=8.0, ready=False)]
    playing = await game(enemies=[enemy("a")], pods=cooling, pod="A", program_ready=False)
    result = await playing.bridge.act("pod_program")
    assert "ready in 8 s" in result["message"], result
    await playing.play(4, program=[0.5, 2])
    assert playing.told() == []


async def test_the_button_belongs_to_the_line_while_the_android_fishes():
    playing = await game(fishing=FishingLine(phase="out"))
    await playing.play(3, program=[0.1, 0.5])
    assert playing.told() == []


async def test_nothing_fires_by_itself():
    playing = await game(enemies=[enemy("a")])
    await playing.play(8, program=[0.1, 0.5], fire=[0.2])
    assert len(playing.told()) == 2
    assert not any(c.program_nonce or c.fire for c in playing.bridge.gateway.controls)


# The fire button ------------------------------------------------------------


async def test_the_fire_button_is_told_once_in_a_fight_and_silent():
    playing = await game(enemies=[enemy("a")])
    await playing.play(80, fire=range(1, 80))
    assert playing.told() == [(FIRE, True)]


async def test_the_fire_button_is_no_news_with_her_gun_on():
    playing = await game(enemies=[enemy("a")])
    await playing.bridge.act("pod_fire", {"on": True})
    await playing.play(10, fire=range(1, 10))
    await playing.bridge.act("pod_fire", {"on": False})
    await playing.play(10)  # a press from before is not told now
    assert playing.told() == []


async def test_a_gun_she_switches_on_soon_after_the_press_is_her_answer():
    playing = await game(enemies=[enemy("a")])
    await playing.play(2, fire=[0.5])
    await playing.bridge.act("pod_target", {"target": "nearest"})
    await playing.play(5)
    assert playing.told() == []


async def test_the_fire_button_is_no_news_without_a_fight():
    playing = await game()
    await playing.play(20, fire=range(1, 20))
    assert playing.told() == []


async def test_fights_that_follow_each_other_closely_share_a_line():
    playing = await game()
    for _ in range(3):
        await playing.play(8, fire=range(1, 8), enemies=[enemy("a")])
        await playing.play(12)
    assert len(playing.told()) == 1
    await playing.play(20)
    await playing.play(8, fire=range(1, 8), enemies=[enemy("a")])
    assert len(playing.told()) == 2


# The count ------------------------------------------------------------------


async def test_an_older_adapter_reports_no_presses():
    playing = await game(enemies=[enemy("a")])
    await playing.play(10, program=[0.1], fire=[0.1], lost_presses=None)
    assert playing.told() == []


@pytest.mark.parametrize("again", ["the bridge", "the game", "Neuro"])
async def test_presses_from_before_a_connection_are_not_told(again):
    playing = Game(enemies=[enemy("a")])
    playing.program = playing.fire = 7
    await playing.play(5)
    if again == "Neuro":
        await playing.play(0.3, program=[0.2])
        await playing.bridge.reconnect()
        playing.program += 3
    elif again == "the game":
        playing.program = playing.fire = 2
        playing.fields["session"] = "game-2"
    await playing.play(5)
    assert playing.told() == []


# The simulator --------------------------------------------------------------


async def test_a_press_after_a_reconnect_is_told_although_she_fired_a_program_long_ago():
    playing = await game(enemies=[enemy("a")])
    assert (await playing.bridge.act("pod_program"))["success"]
    done = dict(pod_feedback=PodFeedback(program_nonce=1, program_status="activated"))
    await playing.play(40, **done)
    await playing.bridge.reconnect()
    await playing.play(4, program=[2.0], **done)
    assert len(playing.told()) == 1


async def test_the_simulated_human_presses_the_buttons():
    simulator = Simulator(scene="buttons")
    simulator.start_scene()
    bridge = Bridge(human="Vedal")
    now = 0.0
    while not simulator.scene.done:
        now += 0.1
        simulator.received_at = now
        simulator.step(0.1, now)
        simulator.advance_scene()
        bridge.now, bridge.gateway.fresh = now, simulator.snapshot()
        await bridge.session.step(bridge.socket)
        simulator.command = bridge.gateway.controls[-1]
    told = [line for line in bridge.sent() if line[0].startswith("Vedal pressed")]
    assert told == [(ONE, False), (FIRE, True), (many(5), True)]


def test_a_simulated_press_without_a_lease_is_not_reported():
    simulator = Simulator(scene="buttons")
    simulator.start_scene()
    simulator.press("program")
    assert simulator.snapshot().lost_presses == LostPresses(program=0, fire=0)
    assert "buttons" in SCENES
