"""The credits shooter of ending E: Neuro's orders for the ship, the questions and the news."""

import pytest
from test_hacks import RULES as HACK_RULES
from test_hacks import Bridge as HackBridge
from test_hacks import enemies

from neur_automata.neuro_text import TEXT, phrase

FAR = "attack headline far"
RULES = phrase("context.credits.rules")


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


async def in_the_shooter(**options) -> Bridge:
    bridge = Bridge(**options)
    await bridge.play(0.3)
    return bridge


async def test_she_hears_the_rules_and_orders_the_names_that_are_there():
    bridge = await in_the_shooter()
    force, = bridge.forces()
    assert force["action_names"] == ["hack_attack", "hack_move"]
    assert "headline (1)" in force["state"]
    assert bridge.offered()["hack_attack"]["target"]["enum"] == ["headline"]
    # The names shoot at the ship, but nothing here ends soon: she may finish what she says.
    assert force["priority"] == "medium" and not force.get("silent")
    assert (await bridge.order(FAR))["success"]
    await bridge.play(2)
    assert bridge.flying == FAR and len(bridge.forces()) == 1
    assert "Invalid" in (await bridge.order("attack core close"))["message"]
    assert bridge.flying == FAR
    # The rules come once, not with every try.
    await bridge.retry()
    assert bridge.socket.contexts().count(RULES) == 1


async def test_a_hack_says_nothing_of_the_credits_and_the_credits_nothing_of_a_hack():
    hack, credits = HackBridge(), await in_the_shooter()
    await hack.reconnect()
    await hack.play(0.3)
    before = str(hack.socket.messages).lower()
    assert not any(word in before for word in ("credits", "headline", "ending e", "staff"))
    force = credits.forces()[0]
    texts = [RULES, force["query"], force["state"]]
    assert not any(word in text for word in ("hack", "core", "shield") for text in texts)
    assert HACK_RULES not in credits.socket.contexts()


async def test_names_that_still_fly_in_are_not_called_shielded():
    bridge = Bridge()
    name = dict(id=1, kind="headline", x=0.0, z=9.0, open=False)
    await bridge.play(0.3, enemies=[name])
    assert "headline (1): 9 m north" in bridge.forces()[0]["state"]
    assert "shielded" not in bridge.forces()[0]["state"]
    # Nor is it news when it has arrived.
    await bridge.order(FAR)
    await bridge.play(5, enemies=[name | dict(z=3.0, open=True)])
    assert len(bridge.forces()) == 1


async def test_she_is_asked_what_comes_next_and_the_ship_finishes_the_kind_first():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(job=1, staff=3))
    await bridge.order("attack job close")
    await bridge.play(1.5)
    assert bridge.forces()[-1]["query"] == phrase("forces.credits_orders.after")
    result = await bridge.order("attack staff far")
    assert result["message"] == phrase(
        "results.credits_orders.next", order=phrase(
            "forces.hack_orders.attack", target="job", distance="close"))
    await bridge.play(3)
    assert bridge.flying == "attack job close; attack staff far" and len(bridge.forces()) == 2
    # There is no pause between the two, and the first one does not come back.
    await bridge.play(0.3, enemies=enemies(staff=3))
    assert bridge.flying == "attack staff far" and len(bridge.forces()) == 2
    await bridge.play(3, enemies=enemies(job=1, staff=3))
    assert bridge.flying == "attack staff far"


async def test_she_is_asked_what_comes_after_a_move_while_the_ship_flies_there():
    bridge = await in_the_shooter()
    await bridge.order("move south")
    await bridge.play(1.3)
    assert bridge.forces()[-1]["query"] == phrase("forces.credits_orders.after")
    await bridge.order(FAR)
    await bridge.play(0.2)
    assert bridge.flying == f"move south; {FAR}"


async def test_an_order_that_answers_another_question_counts_at_once():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(job=1))
    await bridge.order("attack job close")
    await bridge.play(2, enemies=enemies(job=1, headline=1))  # a new kind is there
    assert bridge.forces()[-1]["query"] == phrase("forces.credits_orders.query")
    await bridge.order(FAR)
    await bridge.play(0.2)
    assert bridge.flying == FAR


async def test_an_order_done_is_a_question_at_once():
    bridge = Bridge()
    await bridge.play(0.3, enemies=enemies(job=3, staff=1))
    await bridge.order("attack job close")
    await bridge.play(2)
    await bridge.play(0.2, enemies=enemies(staff=1))
    assert len(bridge.forces()) == 2
    assert phrase("forces.hack_orders.order_done") in bridge.forces()[-1]["state"]


async def test_nothing_is_asked_while_the_screen_is_empty():
    bridge = await in_the_shooter()
    await bridge.order(FAR)
    await bridge.play(20, enemies=[])
    assert len(bridge.forces()) == 1


async def test_she_is_asked_about_a_new_kind_and_a_lost_ship_and_else_every_15_s():
    bridge = await in_the_shooter()
    await bridge.order(FAR)
    await bridge.play(14, part=2, no_damage_for=9.0)
    assert len(bridge.forces()) == 1
    await bridge.play(1.5)
    assert len(bridge.forces()) == 2
    await bridge.order(FAR)
    await bridge.play(3, enemies=enemies(headline=1, job=2))
    assert len(bridge.forces()) == 3
    # Ships that arrive are no question, but one that is lost.
    await bridge.order(FAR)
    await bridge.play(3, helpers=3)
    assert len(bridge.forces()) == 3
    await bridge.play(13)
    await bridge.order(FAR)
    await bridge.play(3)
    assert len(bridge.forces()) == 4
    await bridge.play(1, helpers=2)
    assert len(bridge.forces()) == 5


async def test_no_question_cuts_short_what_she_says():
    bridge = await in_the_shooter()
    await bridge.order(FAR)
    await bridge.play(2, enemies=enemies(job=1))
    await bridge.retry()
    assert len(bridge.forces()) == 3
    assert {force["priority"] for force in bridge.forces()} == {"medium"}


async def test_a_lost_try_is_told_once_before_the_question_and_the_next_one_asks_for_orders():
    bridge = await in_the_shooter()
    await bridge.order(FAR)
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
    assert bridge.flying == ""  # her order was for the last try
    assert bridge.forces()[-1]["action_names"] == ["hack_attack", "hack_move"]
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


async def test_a_question_that_the_adapter_does_not_know_is_asked_without_effects():
    bridge = await in_the_shooter()
    await bridge.lose("")
    query = bridge.forces()[-1]["query"]
    assert "GIVE UP HERE?" in query and '"Yes"' in query and '"Yes":' not in query
    assert bridge.told("context.credits.destroyed") == []


async def test_f8_takes_a_question_and_the_ship_until_the_next_try():
    bridge = await in_the_shooter()
    for _ in range(2):  # she hears of it each time
        asked = len(bridge.forces())
        await bridge.play(0.3, taken=True)
        assert "rest of this try" in (await bridge.order(FAR))["message"]
        await bridge.play(3)
        assert bridge.sent_orders is None and len(bridge.forces()) == asked
        await bridge.lose()
        bridge.choice["hold"] = "taken"
        await bridge.play(0.2)
        await bridge.retry(taken=False)
        assert bridge.sent_orders.number == bridge.fields["number"]
    assert sum("ship over with F8" in text for text, _ in bridge.sent()) == 2
    assert ("Vedal took the choice over with F8.", False) in bridge.sent()


async def test_an_answer_after_the_ship_was_lost_counts_for_nothing():
    bridge = await in_the_shooter()
    await bridge.lose()
    assert "try is over" in (await bridge.order(FAR))["message"]
    await bridge.retry()
    assert bridge.flying == ""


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
    assert sum("in its place" in text for text, _ in bridge.sent()) == 1
    assert bridge.told("context.credits.destroyed") == []


async def test_without_the_hack_pilot_she_hears_and_answers_but_does_not_fly():
    bridge = await in_the_shooter(hack_pilot=False)
    assert bridge.forces() == [] and bridge.sent_orders is None
    await bridge.lose()
    assert len(bridge.told("context.credits.destroyed")) == 1
    assert bridge.forces()[-1]["action_names"] == ["choose"]
