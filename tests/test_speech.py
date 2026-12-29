import asyncio
import contextlib
import json

import pytest
from helpers import Bridge, GatewayStub, enemy, line, scene, wait_for

from neur_automata.models import Dialogue
from neur_automata.neuro import ADAPTER_GONE_SECONDS, NeuroSession
from neur_automata.speech import REPLY

ROUTE = "Let's check the route ahead."
# Long enough to still be playing after anything a test does within 30 seconds.
SPEECH = "We need more data. " * 25


async def test_a_spoken_line_is_started_once_and_ended_when_its_time_has_passed():
    bridge = Bridge()
    said = line("say-1", ROUTE)
    await bridge.step(0, said)
    [started] = bridge.socket.commands("speech/started")
    assert started["data"] == {
        "id": "game-1:say-1",
        "speaker": "9S",
        "text": ROUTE,
        "expected_duration_ms": 2820,
        "reply": "maybe",
    }
    assert REPLY == "maybe"
    # The adapter keeps a line in the snapshot long after it was spoken.
    await bridge.step(2.8, said)
    assert bridge.speech() == [("started", "game-1:say-1")]
    await bridge.step(2.9, said)
    await bridge.step(60, said)
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]
    assert not any(ROUTE in text for text in bridge.socket.contexts())


async def replies(*steps):
    """The reply that each line asks for: (time, line) or (time, line, mode)."""
    bridge = Bridge()
    for at, said, *mode in steps:
        while at - bridge.now > 5:  # the game goes on in between
            await bridge.step(bridge.now + 5)
        await bridge.step(at, *([said] if said else []), mode=mode[0] if mode else "world")
    return [m["data"]["reply"] for m in bridge.socket.commands("speech/started")]


async def test_text_that_flashes_by_in_a_cutscene_is_not_started_line_by_line():
    async def started(window, speakers=("Pod 042",) * 4):
        bridge = Bridge()
        # The last of them stays for longer, and what comes after it is said.
        for n, (at, who) in enumerate(zip((0, 1.5, 1.8, 2.1), speakers, strict=True)):
            await bridge.step(at, line(f"{window}-{n}", f"Alert {n}.", who), mode="cutscene")
        await bridge.step(6, line(f"{window}-4", "Large enemy group.", "Pod 042"), mode="cutscene")
        return [m["data"]["id"][-1] for m in bridge.socket.commands("speech/started")]

    assert await started("sub") == ["0", "1", "4"]
    # Two who talk over each other, and the radio.
    assert await started("sub", ("2B", "9S", "2B", "9S")) == ["0", "1", "2", "3", "4"]
    assert await started("say") == ["0", "1", "2", "3", "4"]


async def test_words_she_has_heard_from_the_same_speaker_wait_for_no_reply():
    greeting = "I see you're taking good care of your weapons."
    first, again = (line(f"npc-{n}", greeting, "Masamune") for n in (1, 2))
    assert await replies((0, first), (60, again)) == ["maybe", "never"]
    assert await replies((0, first), (60, line("npc-2", greeting, "Pascal"))) == ["maybe"] * 2
    # After a load the game tells its story again, and it is no background noise.
    for mode in ("loading", "dead"):
        assert await replies((0, first), (30, None, mode), (60, again)) == ["maybe"] * 2


async def test_a_bark_does_not_take_the_reply_from_the_dialogue_before_it():
    comment = line("say-1", "Who the heck is the Forest King?")
    shout = line("say-2", "All hail the king!", "Machine Lifeform")
    assert await replies((0, comment), (3, shout)) == ["maybe", "maybe"]
    assert await replies((0, comment), (30, shout)) == ["maybe", "never"]
    # "Understood." ends many a radio call.
    call = [(0, line("say-1", "Understood.", "2B")), (60, line("say-2", ROUTE)),
            (63, line("say-3", "Understood.", "2B"))]
    assert await replies(*call) == ["maybe"] * 3
    page = line("say-2", ROUTE).model_copy(update={"more": True})
    assert await replies(call[0], (60, page), call[2]) == ["maybe", "never", "maybe"]


async def test_an_open_line_ends_when_the_game_closes():
    bridge = Bridge()
    await bridge.step(0, line("say-1", SPEECH))
    await bridge.step(1, gone=True)
    await bridge.step(ADAPTER_GONE_SECONDS - 0.5, gone=True)
    assert bridge.speech() == [("started", "game-1:say-1")]
    await bridge.step(ADAPTER_GONE_SECONDS, gone=True)
    await bridge.step(ADAPTER_GONE_SECONDS + 60, gone=True)
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]
    assert "The game has closed." in bridge.socket.contexts()


async def test_the_clock_ends_a_line_while_the_game_state_is_missing():
    bridge = Bridge()
    await bridge.step(0, line("say-1", ROUTE))
    await bridge.step(3, gone=True)
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]


async def test_what_was_said_while_she_was_away_is_not_told_as_if_it_were_said_now():
    bridge = Bridge()
    said = [line(f"say-{n}", f"Line {n}.") for n in range(20)]
    # The game runs for ten minutes before she connects.
    await bridge.step(600, *said[:8], line("sub-90", "NieR:Automata", "telo"))
    assert bridge.speech() == []
    assert not any("Game dialogue" in text for text in bridge.socket.contexts())
    await bridge.step(601, *said[:9])
    assert bridge.speech() == [("started", "game-1:say-8")]
    # Her connection drops, first for a few seconds and then for minutes.
    await bridge.reconnect()
    await bridge.step(605, *said[:10])
    assert bridge.speech() == [("started", "game-1:say-9")]
    await bridge.reconnect()
    await bridge.step(900, *said[:19])
    await bridge.step(901, *said)
    assert bridge.speech() == [("started", "game-1:say-19")]


async def test_text_nobody_speaks_still_arrives_as_context():
    bridge = Bridge()
    chosen = Dialogue(id="cho-2", speaker="", text="Help her recover her memories.", choice=True)
    await bridge.step(0, line("sub-1", "NieR:Automata", "telo"), chosen, line("nov-3", "Fog.", ""))
    assert bridge.speech() == []
    assert (
        'Game dialogue:\n"NieR:Automata"\nChosen: "Help her recover her memories."\n"Fog."'
        in bridge.socket.contexts()
    )


@pytest.mark.parametrize("asker, question, option, told", [
    ("Pascal", "Can we help you?", "No, not really.", '9S chose: "No, not really."'),
    # 9S sets 2B up while the human plays 9S. The answers are hers.
    ("9S", "How does this look?", "Okay", 'Chosen: "Okay"'),
    ("", "Do you want to save?", "Yes", 'Chosen: "Yes"'),
    ("Pod 042", "Select unit to support.", "Support A2.", 'Chosen: "Support A2."'),
])
async def test_an_answer_has_a_name_only_when_it_is_the_players(asker, question, option, told):
    bridge = Bridge()
    lines = [
        Dialogue(id="npc-1", speaker=asker, text=question),
        Dialogue(id="npc-2", speaker="", text=question),  # again, over the options
        Dialogue(id="cho-3", speaker="", text=option, choice=True, menu=1),
    ]
    await bridge.step(0, *lines, player="9S")
    assert told in "\n".join(bridge.socket.contexts()).split("\n")


async def test_pages_of_random_symbols_are_left_out():
    noise = "￥￡×＝◎￠￠＄￥？￥＞＄≒◎◎￠△＆＄÷□￡□≒◇＠＊±＄＄！"
    bridge = Bridge()
    await bridge.step(
        0, line("npc-1", noise, "Pod 042"), line("npc-2", noise, ""),
        line("npc-3", "......", "Pod 153"), line("npc-4", "¢% □◆!", "Machine"),
    )
    await bridge.step(5)
    said = [m["data"]["text"] for m in bridge.socket.commands("speech/started")]
    assert said == ["......", "¢% □◆!"]
    assert not any(noise in text for text in bridge.socket.contexts())


async def test_the_talk_of_a_whole_fight_is_no_call_that_began_before_it():
    def spoken(bridge):
        return [key for what, key in bridge.speech() if what == "started"]

    talk = [line(f"say-{n}", f"You will all fall, number {n}.") for n in range(40)]
    bridge = Bridge()
    await bridge.step(0, talk[0])
    for now in range(1, 90):
        await bridge.step(now, *talk[:1 + now // 3], enemies=[enemy("a")])
    assert len(spoken(bridge)) == 15  # 45 s
    # A line that comes while a fight is paused is speech, but opens no call.
    bridge = Bridge()
    await bridge.step(0, enemies=[enemy("a")])
    await bridge.step(1, enemies=[enemy("a")])
    await bridge.step(2, talk[0], mode="paused", enemies=[enemy("a")])
    for now in range(3, 30):
        await bridge.step(now, *talk[:1 + now // 3], enemies=[enemy("a")])
    assert spoken(bridge) == ["game-1:say-0"]


async def test_a_shout_that_repeats_in_a_fight_is_told_once_in_five_minutes():
    bridge = Bridge()
    lines = [line(f"say-{n}", text) for n, text in enumerate(["No more!", "Stay back!"] * 100)]
    for now in range(380):
        await bridge.step(now, *lines[max(0, now // 2 - 5):now // 2 + 1], enemies=[enemy("a")])
    told = "".join(text for text in bridge.socket.contexts() if "Game dialogue" in text)
    assert told.count("No more!") == told.count("Stay back!") == 2


async def test_stopping_the_bridge_ends_the_open_line():
    from websockets.asyncio.server import serve

    received = []

    async def handler(socket):
        with contextlib.suppress(Exception):
            async for raw in socket:
                received.append(json.loads(raw)["command"])

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        gateway = GatewayStub(scene(dialogue=[line("say-1", SPEECH)]))
        task = asyncio.create_task(NeuroSession(gateway, f"ws://127.0.0.1:{port}").run())
        await wait_for(lambda: "speech/started" in received)
        task.cancel()
        [outcome] = await asyncio.gather(task, return_exceptions=True)
        await wait_for(lambda: "speech/ended" in received)
    assert isinstance(outcome, asyncio.CancelledError)
