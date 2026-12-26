"""The credits shooter of ending E: Neuro's orders for the ship, the questions and the news."""

import pytest
from test_hacks import Bridge as HackBridge
from test_hacks import enemies

from neur_automata.neuro_text import TEXT

ALL = ["attack headline far", "attack job close", "attack staff close"]


class Bridge(HackBridge):
    """The bridge and an adapter in ending E. In mode `hacking` the shooter runs, in `cutscene`
    it does not."""

    def __init__(self, **options):
        super().__init__(**options)
        self.fields |= dict(stage="ending-e", time_left=None, enemies=enemies(headline=1),
                            part=1, helpers=0, deaths=0)
        self.choice = None

    async def step(self, at, **fields):
        fields["mode"] = "paused" if self.mode == "paused" else "cutscene"
        await super().step(at, choice=self.choice, **fields)

    async def lose(self, about: str = "give-up"):
        """The ship is destroyed, and the game asks its question."""
        self.mode = "cutscene"
        await self.play(2)
        await self.ask(about)

    async def ask(self, about: str, options=("No", "Yes"), hold="held", question="GIVE UP HERE?"):
        self.menu = getattr(self, "menu", 0) + 1
        self.choice = dict(kind="ending-e", about=about, menu=self.menu, question=question,
                           options=list(options), cursor=0, confirm_delay=0.0, hold=hold)
        await self.play(0.2)

    async def choose(self, option: str) -> dict:
        schema = next(a["schema"] for a in self.session.registered if a["name"] == "choose")
        number, = schema["properties"]["choice_number"]["enum"]
        return await self.act("choose", {"option": option, "choice_number": number})

    async def retry(self, **fields):
        self.choice, self.mode = None, "hacking"
        await self.play(0.3, number=self.fields["number"] + 1,
                        deaths=self.fields["deaths"] + 1, **fields)

    def told(self, key: str) -> list[bool]:
        """Whether each message with this entry's text was silent."""
        start = TEXT[key].split("{")[0]
        return [silent for text, silent in self.sent() if text.startswith(start)]

    def action(self) -> dict:
        return next(a for a in self.session.registered if a["name"] == "hack_orders")


async def in_the_shooter(**options) -> Bridge:
    bridge = Bridge(**options)
    await bridge.play(0.3)
    return bridge


async def test_she_is_asked_when_a_try_starts_and_orders_the_names():
    bridge = await in_the_shooter()
    force, = bridge.forces()
    assert force["action_names"] == ["hack_orders"] and "headline (1)" in force["state"]
    targets = bridge.action()["schema"]["properties"]["orders"]["items"]["properties"]["target"]
    assert {"headline", "job", "staff", "north"} <= set(targets["enum"])
    assert not {"core", "infantry"} & set(targets["enum"])
    result = await bridge.order(*ALL, "attack core close")
    assert "attack core close" in result["message"]
    await bridge.play(2)
    assert bridge.flying == ALL and len(bridge.forces()) == 1


async def test_a_hack_says_nothing_of_the_credits_and_the_credits_nothing_of_a_hack():
    hack, credits = HackBridge(), await in_the_shooter()
    await hack.reconnect()
    await hack.play(0.3)
    before = str(hack.socket.messages).lower()
    assert not any(word in before for word in ("credits", "headline", "ending e", "staff"))
    force = credits.forces()[0]
    texts = credits.action()["description"] + force["query"] + force["state"]
    assert not any(word in texts for word in ("hack", "core", "shield"))


async def test_names_that_still_fly_in_are_not_called_shielded():
    bridge = Bridge()
    await bridge.play(0.3, enemies=[dict(id=1, kind="headline", x=0.0, z=9.0, open=False)])
    assert "headline (1): 9 m north" in bridge.forces()[0]["state"]
    assert "shielded" not in bridge.forces()[0]["state"]


async def test_her_list_does_not_go_from_a_hack_into_the_credits():
    bridge = Bridge()
    await HackBridge.play(bridge, 0.3, stage="qa21", enemies=enemies(infantry=1))
    await bridge.order("attack infantry far")
    await bridge.play(0.3, number=2, stage="ending-e", enemies=enemies(headline=1))
    assert bridge.flying == []


async def test_in_flight_she_is_asked_only_when_nothing_on_the_screen_is_in_her_list():
    bridge = await in_the_shooter()
    await bridge.order("attack headline far")
    # New kinds, no damage and a part that begins are no question while there is a headline.
    await bridge.play(10, enemies=enemies(headline=1, job=2), no_damage_for=9.0, part=2)
    await bridge.play(10, enemies=[])
    assert len(bridge.forces()) == 1
    await bridge.play(0.3, enemies=enemies(job=2))
    assert len(bridge.forces()) == 2
    # She leaves them out again, so they are no news for a while.
    await bridge.order("attack headline far")
    await bridge.play(5)
    assert len(bridge.forces()) == 2
    await bridge.play(0.3, enemies=enemies(job=2, staff=1))
    assert len(bridge.forces()) == 3
    await bridge.order("attack headline far")
    await bridge.play(7)
    assert len(bridge.forces()) == 4


async def test_a_lost_try_is_told_once_before_the_question_and_the_next_one_asks_for_orders():
    bridge = await in_the_shooter()
    await bridge.order(*ALL)
    await bridge.play(4.7)
    bridge.mode = "paused"
    await bridge.play(30)
    bridge.mode = "hacking"
    await bridge.play(1, lives=0)
    await bridge.lose()
    assert bridge.told("context.credits.destroyed") == [True]
    assert any("destroyed after 5 s" in text for text, _ in bridge.sent())
    commands = [m["command"] for m in bridge.socket.messages]
    assert commands[-1] == "actions/force"
    assert bridge.forces()[-1]["action_names"] == ["choose"]

    assert (await bridge.choose("No"))["success"]
    await bridge.play(0.2)
    assert bridge.gateway.controls[-1].choice_option == 0
    await bridge.retry(lives=3)
    assert bridge.told("context.credits.destroyed") == [True]
    assert bridge.flying == ALL
    assert bridge.forces()[-1]["action_names"] == ["hack_orders"]
    assert not bridge.forces()[-1].get("silent")
    assert not any("did not confirm" in text or "closed" in text for text, _ in bridge.sent())


@pytest.mark.parametrize("shown", ["question", "next try"])
async def test_a_death_that_the_last_board_did_not_show_is_told_all_the_same(shown):
    bridge = await in_the_shooter()
    if shown == "question":
        await bridge.lose("connect")
        assert len(bridge.told("context.credits.destroyed")) == 1
        await bridge.ask("give-up")
    await bridge.retry()
    assert len(bridge.told("context.credits.destroyed")) == 1


@pytest.mark.parametrize("about", ["give-up", "connect", "help", "pods"])
async def test_a_question_has_the_games_words_and_what_each_answer_does(about):
    bridge = Bridge()
    bridge.mode = "cutscene"
    await bridge.ask(about, question="IS IT ALL POINTLESS?")
    query = bridge.forces()[0]["query"]
    assert "IS IT ALL POINTLESS?" in query
    for option in ("Yes", "No"):
        assert f'"{option}": {TEXT[f"forces.ending_e.effect.{about} {option.lower()}"]}' in query


async def test_f8_takes_a_question_and_the_ship_until_the_next_try():
    bridge = await in_the_shooter()
    await bridge.play(0.3, taken=True)
    assert any("rest of this try" in text for text, _ in bridge.sent())
    assert "next try" in (await bridge.order(*ALL))["message"]
    await bridge.lose()
    bridge.choice["hold"] = "taken"
    await bridge.play(0.2)
    await bridge.retry(taken=False)
    assert ("Vedal took the choice over with F8.", False) in bridge.sent()
    assert bridge.flying == ALL


async def test_an_answer_after_the_ship_was_lost_counts_for_the_next_try():
    bridge = await in_the_shooter()
    await bridge.lose()
    result = await bridge.order(*ALL)
    assert result["success"] and "try is over" in result["message"]


async def test_she_hears_of_a_checkpoint_the_helpers_and_the_end():
    bridge = await in_the_shooter()
    await bridge.play(1, part=2)
    assert bridge.told("context.credits.checkpoint") == [False]
    for count in (1, 2, 3):
        await bridge.play(1, helpers=count)
    assert len(bridge.told("context.credits.helpers")) == 1
    assert "3 ships of other players" in bridge.session.hacks.describe(bridge.session.hacks.board)
    await bridge.play(3, helpers=2, helper_lost="Test pilot 1")
    assert sum("Test pilot 1" in text for text, _ in bridge.sent()) == 1
    await bridge.play(2, helpers=0, enemies=[], cleared=True)
    assert len(bridge.told("context.credits.cleared")) == 1
    assert sum("A hit destroyed" in text for text, _ in bridge.sent()) == 1
    assert bridge.told("context.credits.destroyed") == []


async def test_without_the_hack_pilot_she_hears_and_answers_but_does_not_fly():
    bridge = await in_the_shooter(hack_pilot=False)
    assert bridge.forces() == [] and bridge.sent_orders is None
    await bridge.lose()
    assert len(bridge.told("context.credits.destroyed")) == 1
    assert bridge.forces()[-1]["action_names"] == ["choose"]
