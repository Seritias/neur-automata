import asyncio
import contextlib
import json

from helpers import Bridge, GatewayStub, SocketStub, enemy, line, scene, wait_for

from neur_automata.models import Dialogue, Notice
from neur_automata.neuro import ADAPTER_GONE_SECONDS, NeuroSession
from neur_automata.speech import REPLY, duration_ms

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


async def test_a_line_with_another_page_after_it_leaves_no_room_for_a_reply():
    bridge = Bridge()
    first = line("say-1", SPEECH).model_copy(update={"more": True})
    last = line("say-2", ROUTE)
    await bridge.step(0, first)
    await bridge.step(1, first, last)
    assert [m["data"]["reply"] for m in bridge.socket.commands("speech/started")] == [
        "never", "maybe"]


async def replies(*steps):
    """The reply that each line asks for: (time, line) or (time, line, mode)."""
    bridge = Bridge()
    for at, said, *mode in steps:
        while at - bridge.now > 5:  # the game goes on in between
            await bridge.step(bridge.now + 5)
        await bridge.step(at, *([said] if said else []), mode=mode[0] if mode else "world")
    return [m["data"]["reply"] for m in bridge.socket.commands("speech/started")]


async def test_a_nameless_machine_that_shouts_waits_for_no_reply():
    shout = "Don't give them a single inch!"
    assert await replies((0, line("say-1", shout, "Machine Lifeform"))) == ["never"]
    assert await replies((0, line("say-1", "All hail the king!", "n02"))) == ["never"]
    # A machine that speaks to the android, one with a name, and one that does not shout.
    for said in (line("npc-1", "Thank you for your support!", "Machine Lifeform"),
                 line("say-1", "Please help!", "Active Machine"),
                 line("say-1", "Sssss...cared...", "Machine Lifeform")):
        assert await replies((0, said)) == ["maybe"]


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


async def test_a_new_connection_has_heard_nothing():
    bridge = Bridge()
    await bridge.step(0, line("say-1", ROUTE))
    await bridge.reconnect()
    await bridge.step(9, line("say-2", ROUTE))
    [started] = bridge.socket.commands("speech/started")
    assert started["data"]["reply"] == "maybe"


def test_a_line_is_given_the_time_its_text_takes_to_say():
    assert duration_ms("2B!") == 1195
    assert duration_ms(ROUTE) == 2820
    assert duration_ms("x" * 2000) == 30_000


async def test_the_next_line_in_the_same_window_ends_the_one_before():
    bridge = Bridge()
    first, second = line("say-1", SPEECH), line("say-2", "Copy that.", "a2b")
    await bridge.step(0, first)
    await bridge.step(1, first, second)
    assert bridge.speech() == [
        ("started", "game-1:say-1"), ("ended", "game-1:say-1"), ("started", "game-1:say-2"),
    ]
    assert bridge.socket.commands("speech/started")[1]["data"]["speaker"] == "2B"
    await bridge.step(5, first, second)
    assert bridge.speech()[3:] == [("ended", "game-1:say-2")]


async def test_lines_in_different_windows_are_open_together():
    bridge = Bridge()
    radio, talk = line("say-1", SPEECH), line("npc-2", SPEECH, "Pascal")
    await bridge.step(0, radio)
    await bridge.step(1, radio, talk)
    assert bridge.speech() == [("started", "game-1:say-1"), ("started", "game-1:npc-2")]


async def test_several_new_lines_at_once_leave_only_the_last_one_open():
    bridge = Bridge()
    await bridge.step(0, line("say-1", "One."), line("say-2", "Two."), line("say-3", SPEECH))
    assert bridge.speech() == [
        ("started", "game-1:say-1"), ("ended", "game-1:say-1"),
        ("started", "game-1:say-2"), ("ended", "game-1:say-2"),
        ("started", "game-1:say-3"),
    ]


async def test_a_line_ends_when_the_game_leaves_the_mode_it_started_in():
    bridge = Bridge()
    asked = line("npc-1", SPEECH, "Pascal")
    await bridge.step(0, asked, mode="menu")
    await bridge.step(1, asked, mode="menu")
    assert bridge.speech() == [("started", "game-1:npc-1")]
    # The human closed the conversation.
    await bridge.step(1.1, asked, mode="world")
    assert bridge.speech()[1:] == [("ended", "game-1:npc-1")]


async def test_a_line_ends_when_it_leaves_the_snapshot():
    bridge = Bridge()
    await bridge.step(0, line("say-1", SPEECH))
    await bridge.step(1)
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]


async def test_a_line_from_a_game_process_that_was_replaced_ends():
    bridge = Bridge()
    await bridge.step(0, line("say-1", SPEECH))
    await bridge.step(1, line("say-1", "Hello again."), session="game-2")
    assert bridge.speech() == [
        ("started", "game-1:say-1"), ("ended", "game-1:say-1"), ("started", "game-2:say-1"),
    ]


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


async def test_a_reconnect_in_the_middle_of_a_line_neither_repeats_nor_ends_it():
    bridge = Bridge()
    said = line("say-1", SPEECH)
    await bridge.step(0, said)
    await bridge.reconnect()
    # The connection closing ended the line on Neuro's side.
    await bridge.step(1, said)
    await bridge.step(60, said)
    assert bridge.speech() == []
    await bridge.step(61, said, line("say-2", "Copy that."))
    assert bridge.speech() == [("started", "game-1:say-2")]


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


async def test_a_line_that_waits_when_the_adapter_goes_away_does_not_come_before_a_new_one():
    bridge = Bridge()
    foe = enemy("a")
    await bridge.step(0, line("say-1", "First."), enemies=[foe])
    await bridge.step(1, line("say-1", "First."), line("say-2", "Waits."), enemies=[foe])
    for now in range(2, 40):
        await bridge.step(now, gone=True)
    bridge.gateway.connected_at = 40
    await bridge.step(40, line("say-9", "Just said."), session="game-2")
    assert bridge.speech() == [("started", "game-2:say-9")]
    assert not any("Waits." in text for text in bridge.socket.contexts())


async def test_a_line_whose_send_failed_is_told_after_the_reconnect():
    class Failing(SocketStub):
        async def send(self, raw):
            if json.loads(raw)["command"] == "speech/started":
                raise ConnectionError("simulated send failure")
            await super().send(raw)

    bridge = Bridge()
    bridge.socket = Failing()
    said = line("say-1", ROUTE)
    with contextlib.suppress(ConnectionError):
        await bridge.step(0, said)
    await bridge.reconnect()
    await bridge.step(1, said)
    await bridge.step(4, said)
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]


async def test_a_line_that_is_spoken_again_gets_a_new_id():
    bridge = Bridge()
    await bridge.step(0, line("say-1", ROUTE))
    await bridge.step(9, line("say-1", ROUTE), line("say-7", ROUTE))
    await bridge.step(18, line("say-1", ROUTE), session="game-2")
    started = bridge.socket.commands("speech/started")
    assert [m["data"]["text"] for m in started] == [ROUTE] * 3
    assert [m["data"]["id"] for m in started] == ["game-1:say-1", "game-1:say-7", "game-2:say-1"]


async def test_text_nobody_speaks_still_arrives_as_context():
    bridge = Bridge()
    chosen = Dialogue(id="cho-2", speaker="", text="Help her recover her memories.", choice=True)
    await bridge.step(0, line("sub-1", "NieR:Automata", "telo"), chosen, line("nov-3", "Fog.", ""))
    assert bridge.speech() == []
    assert (
        'Game dialogue:\n"NieR:Automata"\n2B chose: "Help her recover her memories."\n"Fog."'
        in bridge.socket.contexts()
    )


async def test_a_line_that_went_out_as_context_is_not_also_spoken():
    # The adapter can attach the speaker a moment after it publishes the text.
    bridge = Bridge()
    await bridge.step(0, line("npc-1", "Hello there.", ""))
    await bridge.step(5, line("npc-1", "Hello there.", ""))
    assert any("Hello there." in text for text in bridge.socket.contexts())
    await bridge.step(5.1, line("npc-1", "Hello there.", "Pascal"))
    await bridge.step(10, line("npc-1", "Hello there.", "Pascal"))
    assert bridge.speech() == []
    assert sum("Hello there." in text for text in bridge.socket.contexts()) == 1


async def test_what_is_said_in_a_fight_leaves_her_free_to_talk():
    bridge = Bridge()
    before, during, cut = line("say-1", ROUTE), line("say-2", "Look out!"), line("sub-3", "Enough.")
    await bridge.step(0, before)
    await bridge.step(1, before, enemies=[enemy("a")])
    for now in range(2, 15):
        await bridge.step(now, before, enemies=[enemy("a")])
    for now in range(15, 23):
        await bridge.step(now, before, during, enemies=[enemy("a")])
    # The line from before the fight ends as usual, and is not told twice.
    assert bridge.speech() == [("started", "game-1:say-1"), ("ended", "game-1:say-1")]
    told = [(text, silent) for text, silent in bridge.sent() if "Game dialogue" in text]
    assert told == [('Game dialogue:\n9S: "Look out!"', True)]
    # She cannot do anything in a cutscene, so its lines are speech in a fight too.
    await bridge.step(23, before, during, cut, mode="cutscene", enemies=[enemy("a")])
    assert bridge.speech()[2:] == [("started", "game-1:sub-3")]


async def test_a_shout_while_9s_fights_with_a_steered_machine_leaves_her_free_to_talk():
    bridge = Bridge()
    shout = line("say-1", "Look out!")
    for now in range(12):
        await bridge.step(now, enemies=[enemy("a")])
    for now in range(12, 20):
        await bridge.step(now, shout, mode="controlling", enemies=[enemy("a")])
    assert bridge.speech() == []
    assert [silent for text, silent in bridge.sent() if "Look out!" in text] == [True]


async def test_a_radio_call_that_began_before_a_fight_is_speech_to_its_end():
    bridge = Bridge()
    call = [line("say-1", "Hello, 2B!"), line("say-2", "Did you see the flowers?"),
            line("say-3", "I bet they suit you."), line("say-4", "Behind you!")]
    await bridge.step(0, call[0])
    await bridge.step(2, *call[:2], enemies=[enemy("a")])
    await bridge.step(5, *call[:3], enemies=[enemy("a")])
    for now in range(6, 20):
        await bridge.step(now, *call[:3], enemies=[enemy("a")])
    # Too late to be the same call.
    await bridge.step(20, *call, enemies=[enemy("a")])
    assert [key for what, key in bridge.speech() if what == "started"] == [
        "game-1:say-1", "game-1:say-2", "game-1:say-3"]
    told = "".join(text for text in bridge.socket.contexts() if "Game dialogue" in text)
    assert "Behind you!" in told and "flowers" not in told and "suit" not in told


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


async def test_a_line_said_in_a_fight_ends_the_one_before_it():
    bridge = Bridge()
    long = line("npc-1", "Stay close to me and do not touch anything down here. " * 4)
    await bridge.step(0, long)
    await bridge.step(1, long, enemies=[enemy("a")])
    assert bridge.speech() == [("started", "game-1:npc-1")]
    await bridge.step(1.1, long, line("npc-2", "Look out!"), enemies=[enemy("a")])
    assert bridge.speech() == [("started", "game-1:npc-1"), ("ended", "game-1:npc-1")]


async def test_what_was_said_in_a_fight_comes_before_the_cutscene_that_follows():
    bridge = Bridge()
    first, second = line("say-1", "I will crush you."), line("say-2", "You bore me.")
    await bridge.step(0, enemies=[enemy("a")])
    await bridge.step(1, first, enemies=[enemy("a")])
    await bridge.step(2, first, second, enemies=[enemy("a")])
    before = len(bridge.socket.messages)
    await bridge.step(3, first, second, line("sub-3", "Enough."), mode="cutscene")
    told = [m for m in bridge.socket.messages[before:]
            if m["command"] == "speech/started" or "Game dialogue" in m["data"].get("message", "")]
    assert [m["data"].get("text") or m["data"]["message"] for m in told] == [
        'Game dialogue:\n9S: "You bore me."', "Enough."]


async def test_what_is_said_after_a_fight_is_speech_again():
    bridge = Bridge()
    during, after = line("say-1", ROUTE), line("say-2", "That was close.")
    for now in (0, 1, 2):
        await bridge.step(now, during, enemies=[enemy("a")])
    for now in range(3, 20):
        await bridge.step(now, during)
    await bridge.step(20, during, after)
    assert bridge.speech() == [("started", "game-1:say-2")]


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


async def test_a_line_is_not_told_again_after_hundreds_of_pickups():
    # The adapter keeps a line for as long as fewer than 32 follow it.
    bridge = Bridge()
    title, said = line("sub-1", "NieR:Automata", "telo"), line("say-2", "Look out!")
    await bridge.step(0, title, said, enemies=[enemy("a")])
    for n in range(600):
        bolt = Notice(id=f"get-{n}", text="Bolt obtained.")
        await bridge.step(1 + n, title, said, pickups=[bolt])
    assert bridge.speech() == []
    told = [text for text in bridge.socket.contexts() if "Game dialogue" in text]
    assert told == ['Game dialogue:\n"NieR:Automata"\n9S: "Look out!"']
