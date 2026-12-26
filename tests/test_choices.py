"""A dialogue choice from the question to the confirm, through the simulator's scene."""

import json

import pytest
from helpers import Bridge as PlainBridge

from neur_automata.models import Dialogue, DialogueChoice, Hack, HackedMachine
from neur_automata.scenes import Choice
from neur_automata.simulator import Simulator

QUESTION, SURE, OPTIONS = Choice.QUESTION, Choice.SURE, list(Choice.OPTIONS)


class Bridge(PlainBridge):
    def schema(self) -> dict | None:
        """The parameters of `choose` as it is registered now, or None."""
        properties = None
        for message in self.socket.messages:
            if message["command"] == "actions/register":
                for action in message["data"]["actions"]:
                    if action["name"] == "choose":
                        properties = action["schema"]["properties"]
            elif message["command"] == "actions/unregister":
                if "choose" in message["data"]["action_names"]:
                    properties = None
        return properties

    def number(self) -> int:
        """The number of the choice she was last offered."""
        *_, choose = [
            action for message in self.socket.commands("actions/register")
            for action in message["data"]["actions"] if action["name"] == "choose"
        ]
        number, = choose["schema"]["properties"]["choice_number"]["enum"]
        return number

    async def choose(self, option: str, number: int | None = None) -> dict:
        """Answer the choice she was last offered, or the one with this number."""
        number = self.number() if number is None else number
        return await self.act("choose", {"option": option, "choice_number": number})


class Table(Bridge):
    """The bridge and the `choice` scene, on one clock and in ticks of 0.1 s."""

    def __init__(self):
        super().__init__(human="Vedal")
        self.game = Simulator(scene="choice")
        self.game.start_scene()
        self.scene = self.game.scene

    async def tick(self):
        self.now += 0.1
        self.game.advance_scene()
        self.gateway.fresh = self.game.snapshot()
        if self.session.connected:
            await self.session.step(self.socket)
        self.deliver()

    def deliver(self):
        for control in self.gateway.controls:
            assert self.game.apply(control)
        self.gateway.controls.clear()

    async def until(self, condition, seconds=60.0):
        """Play until it holds; returns how long that took."""
        started = self.now
        while not condition():
            assert self.now - started < seconds, "it did not happen"
            await self.tick()
        return round(self.now - started, 1)

    async def leave(self):
        await self.session.release()
        self.deliver()

    @property
    def choice(self) -> DialogueChoice | None:
        return self.scene.fields.get("choice")

    @property
    def picked(self) -> list[str]:
        return [line.text for line in self.scene.dialogue if line.choice]

    def offered(self) -> list[str] | None:
        """The options of `choose` as it is registered now, or None."""
        schema = self.schema()
        return schema and schema["option"]["enum"]

    def said(self, text: str) -> list[bool]:
        """Whether each message with this text was silent."""
        return [silent for message, silent in self.sent() if text in message]


async def at_the_choice() -> Table:
    table = Table()
    await table.until(lambda: table.choice is not None)
    return table


async def test_the_question_and_its_follow_up_are_hers():
    table = Table()
    await table.until(lambda: table.scene.t >= 7)
    assert table.offered() is None and table.forces() == []
    await table.until(lambda: table.choice is not None)
    assert table.offered() == OPTIONS
    force, = table.forces()
    assert force["action_names"] == ["choose"] and force["priority"] == "medium"
    assert f'Trader: "{QUESTION}"' in force["query"]
    assert all(f'"{option}"' in force["query"] for option in OPTIONS)
    assert "parts and never came back." in force["state"]

    # The human's confirm does nothing for as long as she thinks.
    await table.until(lambda: table.scene.t >= 40)
    assert table.choice.hold == "held" and table.picked == [] and len(table.forces()) == 1

    result = await table.choose(OPTIONS[0])
    assert result["success"] and table.offered() is None
    # Taken back before the result, so that the request ends with it.
    commands = [m["command"] for m in table.socket.messages]
    assert commands[-2:] == ["actions/unregister", "action/result"]
    # A second answer changes nothing.
    assert OPTIONS[0] in (await table.choose(OPTIONS[2]))["message"]
    await table.until(lambda: table.choice.cursor == 0, 0.5)
    assert 1.0 <= await table.until(lambda: table.picked) <= 1.3
    assert table.picked == [OPTIONS[0]]

    await table.until(lambda: table.choice is not None)
    assert table.choice.question == SURE and table.offered() == ["Yes", "No"]
    assert SURE in table.forces()[-1]["query"] and len(table.forces()) == 2
    # What led to it: the first question's answer is hers.
    assert f'2B: "{OPTIONS[0]}"' in table.forces()[-1]["state"]
    await table.choose("Yes")
    await table.until(lambda: table.scene.done)
    assert table.picked == [OPTIONS[0], "Yes"]
    # She knows what she picked.
    assert table.said("chose:") == [] and table.said("did not confirm") == []


async def test_the_request_leaves_out_what_was_said_before_the_conversation():
    bridge = Bridge()
    call = Dialogue(id="say-1", speaker="Operator 6O", text="Good luck down there!")
    line = Dialogue(id="npc-2", speaker="", text="Hello, travelers.")
    question = Dialogue(id="npc-3", speaker="Pascal", text=QUESTION)
    await bridge.step(0, call)
    await bridge.step(20, call)
    await bridge.step(20.1, call, line)
    named = line.model_copy(update={"speaker": "Pascal"})
    await bridge.step(20.2, call, named, mode="menu")
    await bridge.step(80, call, named, mode="menu")
    more = Dialogue(id="npc-4", speaker="Pascal", text="There is one more thing.")
    await bridge.step(80.1, call, named, more)  # play goes on for a moment
    await bridge.step(82.5, call, named, more)
    await bridge.step(90, call, named, more, question, mode="menu", choice=shown())
    force, = bridge.forces()
    assert "one more thing" in force["state"] and "luck" not in force["state"]
    assert f'Pascal: "{QUESTION}"' in force["query"]


async def test_a_question_the_game_shows_again_over_its_options_is_told_once():
    bridge = Bridge()
    first = Dialogue(id="npc-1", speaker="Pascal", text="Do you like fish?")
    again = Dialogue(id="npc-2", speaker="", text=first.text)
    await bridge.step(0, first, mode="menu")
    choice = shown(question=first.text, options=["Yes.", "No."])
    await bridge.step(1, first, again, mode="menu", choice=choice)
    assert (await bridge.choose("Yes."))["success"]
    picked = Dialogue(id="npc-3", speaker="", text="Yes.", choice=True, menu=choice.menu)
    second = Dialogue(id="npc-4", speaker="Pascal", text=QUESTION)
    await bridge.step(2, first, again, picked, mode="menu")
    await bridge.step(8, first, again, picked, second, mode="menu", choice=shown(menu=2))
    force = bridge.forces()[-1]
    assert force["state"].count(first.text) == 1
    assert not any(first.text in text for text, _ in bridge.sent())


async def test_a_text_screen_of_the_story_asks_her_with_the_text_before_it():
    bridge = Bridge()
    lines = [
        Dialogue(id=f"nov-{number}", speaker="", text=text) for number, text in enumerate((
            "I can hear someone's voice.",
            "The voice asks what I will do.",
            "Mustering all my strength, I force out the words...",
        ))
    ]
    for at in range(1, 4):
        await bridge.step(at * 10, *lines[:at], mode="cutscene")
    # As the game draws them: with a space in front, and quotation marks of their own.
    choice = shown(question=lines[-1].text, options=[" “I'll go with you.”", " “I'll stay.”"])
    await bridge.step(32, *lines, mode="cutscene", choice=choice)
    force, = bridge.forces()
    assert lines[2].text in force["query"] and "I'll stay." in force["query"]
    assert lines[0].text in force["state"] and lines[1].text in force["state"]
    assert bridge.gateway.controls[-1].choice_menu == 1
    offered = bridge.schema()["option"]["enum"]
    assert (await bridge.choose(offered[1]))["success"]
    await bridge.step(32.1, *lines, mode="cutscene", choice=choice)
    assert bridge.gateway.controls[-1].choice_option == 1
    assert not any("paused" in text for text, _ in bridge.sent())


async def test_a_question_of_the_pods_is_hers_also_with_one_option():
    for pod, question, options in (
        ("Pod 042", "Select unit to support.", ["Support A2.", "Support 9S."]),
        ("Pod 153", "Select unit to monitor.", ["Monitor A2."]),
        ("Pod 153", "Do you wish to open this data now?", ["Open it now.", "Open it later."]),
    ):
        bridge = Bridge()
        alert = Dialogue(id="pod-1", speaker="Pod 153", text="Alert.")
        line = Dialogue(id="pod-2", speaker=pod, text=question)
        await bridge.step(0, alert, mode="cutscene")
        await bridge.step(4, alert, line, mode="cutscene")
        await bridge.step(
            5, alert, line, mode="cutscene", choice=shown(question=question, options=options)
        )
        force, = bridge.forces()
        assert f'{pod}: "{question}"' in force["query"]
        assert 'Pod 153: "Alert."' in force["state"] and question not in force["state"]
        assert bridge.schema()["option"]["enum"] == options
        assert (await bridge.choose(options[-1]))["success"]


async def test_an_option_that_is_not_on_screen_is_refused_and_asked_for_again():
    table = await at_the_choice()
    for data in ({"option": "Attack them."}, {"option": 1}, {}, {"option": "Yes", "sure": True}):
        result = await table.act("choose", data | {"choice_number": table.number()})
        # A failed answer to a request makes the API ask for another one.
        assert not result["success"] and f'"{OPTIONS[1]}"' in result["message"]
    assert table.offered() == OPTIONS
    # The same words in another case are the option.
    assert (await table.choose(f" {OPTIONS[1]} "))["success"]
    await table.until(lambda: table.picked)
    # Too late: the question is gone. That is an answer to nothing, so not a failure to retry.
    result = await table.choose(OPTIONS[1])
    assert result["success"] and "No choice is open" in result["message"]


async def test_f8_gives_the_open_choice_to_the_human_and_only_that_one():
    table = await at_the_choice()
    await table.until(lambda: table.scene.t >= 12)
    table.scene.press_f8()
    await table.tick()
    assert table.choice.hold == "taken" and table.offered() is None
    result = await table.choose(OPTIONS[0])
    assert result["success"] and "Vedal has taken this choice over" in result["message"]
    await table.until(lambda: table.picked)
    await table.until(lambda: table.said("Vedal took the choice over"), 1)
    assert table.said(f'and picked "{OPTIONS[1]}"') == [False]
    assert table.said("chose:") == []
    # The follow-up is hers again.
    await table.until(lambda: table.choice is not None)
    assert table.offered() == ["Yes", "No"] and table.choice.question == SURE


async def test_f8_within_the_second_before_her_answer_counts():
    table = await at_the_choice()
    await table.choose(OPTIONS[0])
    await table.until(lambda: table.choice.cursor == 0)
    table.scene.press_f8()
    await table.until(lambda: table.picked)
    assert table.picked == [OPTIONS[1]]
    await table.until(lambda: table.said("Vedal took the choice over"), 1)


async def test_without_her_the_human_can_answer_and_she_is_asked_again_on_return():
    table = await at_the_choice()
    await table.choose(OPTIONS[0])
    await table.leave()
    await table.tick()
    assert table.choice.hold == "free"
    await table.until(lambda: table.choice.cursor == 0)
    await table.reconnect()
    await table.tick()
    # Her answer went with the connection.
    assert table.offered() == OPTIONS and len(table.forces()) == 1
    await table.tick()
    assert table.choice.hold == "held"

    # A bridge that hangs instead: the lease runs out within a second.
    table.session.connected = False
    assert await table.until(lambda: table.choice.hold == "free") <= 1.1
    await table.until(lambda: table.picked)
    assert table.picked == [OPTIONS[1]]


async def test_an_answer_the_game_never_confirmed_is_reported():
    table = await at_the_choice()
    await table.choose(OPTIONS[0])
    await table.tick()
    table.scene.fields["choice"] = None  # a script closed the window
    table.scene.following = None
    await table.until(lambda: table.said("did not confirm"), 1.5)
    assert table.said(f'"{OPTIONS[0]}"') == [True]


async def test_an_answer_while_the_game_is_silent_is_asked_for_again():
    table = await at_the_choice()
    snapshot, table.gateway.fresh = table.gateway.fresh, None
    result = await table.choose(OPTIONS[0])
    assert result["success"] and "not running" in result["message"]
    table.gateway.fresh = snapshot
    await table.tick()
    assert table.offered() == OPTIONS and len(table.forces()) == 2


def shown(**fields) -> DialogueChoice:
    values = dict(menu=1, question=QUESTION, options=["Yes", "No"], cursor=None,
                  confirm_delay=0.0, hold="free")
    return DialogueChoice(**(values | fields))


def hacked(**fields) -> dict:
    """A snapshot's fields while the menu after a hack is open."""
    machine = HackedMachine(id="m", name="Small Biped", level=12, hp=3200, max_hp=3200)
    values = dict(kind="hack", machine=machine, menu=5, question="", confirm_delay=None,
                  options=["Detonate", "Subjugate", "Remote Control"])
    return dict(player="9S", mode="hacking", choice=shown(**(values | fields)))


async def test_what_becomes_of_a_hacked_machine_is_hers_to_say():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, **hacked())
    force, = bridge.forces()
    assert force["action_names"] == ["choose"]
    assert force["query"].startswith(
        "9S hacked Small Biped (level 12), 3200/3200 HP. Choice 1 is open")
    assert '- "Subjugate": it gets all its HP back and fights on 9S\'s side.' in force["query"]
    control = bridge.gateway.controls[-1]
    assert control.choice_menu == 5 and control.choice_option is None
    result = await bridge.choose("Remote Control")
    assert result["success"] and "Remote Control" in result["message"]
    await bridge.step(0.1, **hacked(hold="held"))
    assert bridge.gateway.controls[-1].choice_option == 2
    # The game's own word on it is the only one.
    await bridge.step(1.3, player="9S", mode="hacking")
    hack = Hack(id=1, machine="m", outcome="controlled")
    for tick in range(20):
        await bridge.step(3 + tick / 4, player="9S", mode="controlling", hack=hack)
    told = [line for text, _ in bridge.sent() for line in text.splitlines()
            if "choice" in line or "hacked" in line]
    assert told == ["9S now steers a hacked machine by remote control. The Pod waits."]


async def test_f8_leaves_a_hacked_machine_to_the_human():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, **hacked(options=["Detonate", "Remote Control"]))
    assert "Subjugate" not in bridge.forces()[0]["query"]
    await bridge.step(0.1, **hacked(options=["Detonate", "Remote Control"], hold="taken"))
    assert bridge.schema() is None and bridge.gateway.controls[-1].choice_menu == 0
    await bridge.step(0.2, player="9S", mode="hacking")
    assert ("Vedal took the choice over with F8.", False) in bridge.sent()


async def test_a_menu_the_adapter_cannot_hold_is_the_humans():
    bridge = Bridge(human="Vedal")
    await bridge.step(0, **hacked(hold="unavailable"))
    assert bridge.forces() == [] and bridge.gateway.controls[-1].choice_menu == 0


@pytest.mark.parametrize("mode", ["menu", "loading", "hacking"])
async def test_the_last_ending_asks_her_and_says_what_a_yes_costs(mode):
    bridge = Bridge()
    warning = [
        Dialogue(id="end-1", speaker="pod042",
                 text="Selecting this option enables you to save someone somewhere in the world."),
        Dialogue(id="end-2", speaker="pod042",
                 text="However, in exchange, you will lose all of your save data."),
    ]
    question = "Do you still wish to rescue someone—a total stranger—in spite of this?"
    await bridge.step(0, *warning, mode=mode, player="", choice=shown(question=question))
    [force] = bridge.forces()
    assert question in force["query"] and "you will lose all of your save data" in force["state"]
    assert bridge.gateway.controls[-1].choice_menu == 1


@pytest.mark.parametrize("question", [
    "Do you still wish to rescue someone—a total stranger—in spite of this?",
    "Do you still wish to help?",
    "Do you...still wish to help?",
    "And you are truly—\nTRULY—sure about this?",
    "Do you… still wish to help?",
])
async def test_a_test_session_cannot_delete_the_save_data(question):
    bridge = Bridge(keep_save_data=True)
    await bridge.step(0, mode="menu", player="", choice=shown(question=question))
    assert len(bridge.forces()) == 1
    assert bridge.schema()["option"]["enum"] == ["No"]
    refused = await bridge.choose("Yes")
    assert not refused["success"] and "switched off" in refused["message"]
    await bridge.step(0.1, mode="menu", player="", choice=shown(question=question))
    control = bridge.gateway.controls[-1]
    assert control.choice_menu == 1 and control.choice_option is None
    assert (await bridge.choose("No"))["success"]


async def test_a_test_session_leaves_the_other_choices_alone():
    bridge = Bridge(keep_save_data=True)
    question = "Knowing that, do you still wish for them to survive?"
    await bridge.step(0, mode="menu", player="", choice=shown(question=question))
    assert bridge.schema()["option"]["enum"] == ["Yes", "No"]
    assert (await bridge.choose("Yes"))["success"]


@pytest.mark.parametrize("fields", [
    dict(question="Do you want to save?"),
    dict(question="Before you enter, we'll have to save your game due to\nreasons. "
                  "Will that be okay?"),
    dict(options=["Shop", "Ask for Advice", "Never Mind"]),
    dict(options=["Where should I go now?", "Request unlocking you-know-what.", "I'm good."]),
    dict(question="Choose a combat style.",
         options=["Balanced", "Close-range", "Long-range", "Aggressive", "Cautious", "Passive",
                  "Don't change"]),
    dict(question=""),
    dict(options=[]),
    dict(hold="unavailable"),
    dict(hold="taken"),
])
async def test_choices_that_stay_with_the_human(fields):
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown(**fields))
    assert bridge.forces() == [] and bridge.gateway.controls[-1].choice_menu == 0
    # What the human picks is then told as always.
    picked = Dialogue(id="cho-1", speaker="", text="Yes", choice=True, menu=1)
    for at in (0.1, 5.0):
        await bridge.step(at, picked, mode="menu")
    assert len([text for text, _ in bridge.sent() if 'chose: "Yes"' in text]) == 1


@pytest.mark.parametrize("fields", [
    dict(options=["Give them 50,000 G.", "Refuse."]),
    dict(question="Which rank do you want to attempt?", options=["Rank E (Rec. Lv: 25)", "Quit"]),
    dict(question="What do you want to focus on?", options=["Balance", "Attack"]),
])
async def test_choices_that_spend_money_or_change_the_setup_are_hers(fields):
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown(**fields))
    assert len(bridge.forces()) == 1


async def test_a_choice_with_a_time_limit_says_how_long_is_left():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown(closes_in=12.4))
    assert "in about 12 s" in bridge.forces()[0]["query"]
    await bridge.choose("No")
    await bridge.step(0.1, mode="menu", choice=shown(closes_in=0.1, cursor=1, hold="held"))
    assert bridge.gateway.controls[-1].choice_option == 1
    # The game takes the option under the cursor without a confirm.
    for at in (0.2, 2.0):
        await bridge.step(at, mode="menu")
    assert not any("did not confirm" in text for text, _ in bridge.sent())


async def test_a_choice_replaces_an_open_request_and_does_not_hold_back_the_next():
    from helpers import enemy

    danger = dict(program_name="Repair", program_aimed=False, player_hp=100)
    bridge = Bridge()
    await bridge.step(0, enemies=[enemy("a")], **danger)
    await bridge.step(61, mode="menu", choice=shown())
    assert bridge.forces()[-1]["action_names"] == ["choose"]
    await bridge.choose("Yes")
    await bridge.step(62, mode="menu")
    forces = len(bridge.forces())
    # An ambush right after the conversation.
    for at in range(63, 75):
        await bridge.step(at, enemies=[enemy("b", attacking_player=True)], **danger)
    assert len(bridge.forces()) == forces + 1
    assert "pod_program" in bridge.forces()[-1]["action_names"]


async def test_an_unanswered_request_is_sent_again():
    bridge = Bridge()
    for at in (0, 10, 299):
        await bridge.step(at, mode="menu", choice=shown())
    assert len(bridge.forces()) == 1
    await bridge.step(301, mode="menu", choice=shown())
    assert len(bridge.forces()) == 2


async def test_a_request_the_api_gave_up_on_after_failed_answers_is_sent_again():
    bridge = Bridge()
    open_choice = dict(mode="menu", choice=shown())
    await bridge.step(0, **open_choice)
    # The API repeats the request by itself after a failure, and stops after a few.
    for at in (5, 10, 15):
        await bridge.step(at, **open_choice)
        assert not (await bridge.choose("Maybe"))["success"]
    await bridge.step(44, **open_choice)
    assert len(bridge.forces()) == 1
    await bridge.step(46, **open_choice)
    assert len(bridge.forces()) == 2
    # The new one has the full time again, and its answer counts.
    await bridge.step(100, **open_choice)
    assert len(bridge.forces()) == 2
    assert (await bridge.choose("Yes"))["success"]
    await bridge.step(101, **open_choice)
    assert len(bridge.forces()) == 2 and bridge.gateway.controls[-1].choice_option == 0


async def test_equal_options_are_offered_once_and_line_breaks_are_spaces():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown(options=["Next", "Go\nback", "Next"]))
    assert json.dumps(bridge.schema()["option"]["enum"]) == '["Next", "Go back"]'
    await bridge.choose("Go back")
    await bridge.step(0.1, mode="menu", choice=shown(options=["Next", "Go\nback", "Next"]))
    assert bridge.gateway.controls[-1].choice_option == 1


@pytest.mark.parametrize("fields", [
    dict(question="Please make your choice.", options=["9S", "A2"]),
    dict(question="Which melody would you like?", options=["Medium 2", "8-bit", "Quit"]),
    dict(options=["Let money do the talking.", "Give up and leave."]),
])
async def test_choices_that_are_hers(fields):
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown(**fields))
    assert bridge.schema()["option"]["enum"] == fields["options"]


async def test_a_late_answer_does_not_count_for_the_follow_up():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown())
    first = bridge.number()
    # The human takes it with F8 while she thinks, and "Are you sure?" opens.
    await bridge.step(5, mode="menu", choice=shown(hold="taken"))
    sure = dict(mode="menu", choice=shown(menu=2, question=SURE))
    await bridge.step(6, **sure)
    assert len(bridge.forces()) == 2 and SURE in bridge.forces()[-1]["query"]

    result = await bridge.choose("Yes", first)
    assert f"Choice {first} has closed" in result["message"]
    # A failure would make the API repeat the first question.
    assert result["success"]
    commands = [m["command"] for m in bridge.socket.messages]
    assert commands[-2:] == ["actions/unregister", "action/result"]
    await bridge.step(6.1, **sure)
    control = bridge.gateway.controls[-1]
    assert (control.choice_menu, control.choice_option) == (2, None)
    # She is asked the second question again, and its own answer counts.
    assert len(bridge.forces()) == 3 and SURE in bridge.forces()[-1]["query"]
    await bridge.choose("No")
    await bridge.step(6.2, **sure)
    assert bridge.gateway.controls[-1].choice_option == 1


async def test_a_late_answer_does_not_count_for_a_choice_that_just_opened():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown())
    first = bridge.number()
    # The answer arrives before the step that would ask about the new choice.
    sure = shown(menu=2, question=SURE)
    fresh = bridge.gateway.fresh
    bridge.gateway.fresh = fresh.model_copy(update={"choice": sure, "seq": fresh.seq + 1})
    result = await bridge.choose("Yes", first)
    assert result["success"] and "has closed" in result["message"]
    await bridge.step(0.1, mode="menu", choice=sure)
    control = bridge.gateway.controls[-1]
    assert (control.choice_menu, control.choice_option) == (2, None)
    assert len(bridge.forces()) == 2 and SURE in bridge.forces()[-1]["query"]


async def test_the_game_counting_its_choices_from_one_again_gives_a_new_number():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown())
    first = bridge.number()
    # The adapter connecting again, with the choice still open, changes nothing.
    await bridge.step(1, mode="menu", choice=shown(), session="again")
    assert bridge.number() == first and len(bridge.forces()) == 1
    await bridge.step(30, gone=True)
    await bridge.step(60, mode="menu", choice=shown(), session="restarted")
    assert bridge.number() != first
    # The same choice after a reconnect is still the same one.
    second = bridge.number()
    await bridge.reconnect()
    await bridge.step(61, mode="menu", choice=shown(), session="restarted")
    assert bridge.number() == second


async def test_an_answer_without_a_number_is_not_used():
    bridge = Bridge()
    await bridge.step(0, mode="menu", choice=shown())
    for data in ({"option": "Yes"}, {"option": "Yes", "choice_number": True}):
        result = await bridge.act("choose", data)
        assert result["success"] and "choice_number" in result["message"]
        await bridge.step(bridge.now + 0.1, mode="menu", choice=shown())
        assert bridge.gateway.controls[-1].choice_option is None
    assert len(bridge.forces()) == 3
