"""What Neuro decided comes back to her: at the end of a quest, and in a later session."""

import pytest
from helpers import Bridge

from neur_automata.models import Dialogue, DialogueChoice, Notice

HELP = "Agree to help."
FAILED = 'Quest failed: Lost Girl. You took it on with your answer "Agree to help."'
EARLIER = "What happened earlier in this save:"
TAKEN = '- You took on the quest Lost Girl with your answer "Agree to help."'


class Game(Bridge):
    def __init__(self, path=None, session="game-1"):
        super().__init__(human="Vedal", decisions=path)
        self.process, self.menus = session, 0

    async def play(self, seconds, *dialogue, **fields):
        for _ in range(seconds):
            await self.step(self.now + 1, *dialogue, session=self.process, **fields)

    async def quest(self, text: str, *, failed=False, **fields):
        self.menus += 1
        await self.play(1, quests=[Notice(id=f"quest-{self.menus}", text=text, failed=failed)],
                        **fields)

    async def helped(self, *, human=False):
        """The offer is on screen and is accepted; the conversation goes on after it."""
        self.menus += 1
        shown = DialogueChoice(menu=self.menus, question="Please find her.",
                               options=[HELP, "Refuse to help."], cursor=0, confirm_delay=0,
                               hold="free")
        said = Dialogue(id=f"ask-{self.menus}", speaker="Big Sister", text="Please find her.")
        await self.play(1, said, mode="menu", choice=shown)
        if human:
            shown = shown.model_copy(update={"hold": "taken"})
            await self.play(1, said, mode="menu", choice=shown)
        else:
            number = self.session.choices.menu.number
            await self.act("choose", {"option": HELP, "choice_number": number})
        picked = Dialogue(id=f"pick-{self.menus}", speaker="", text=HELP, choice=True,
                          menu=self.menus)
        await self.play(1, said, picked, mode="menu")
        await self.play(15, mode="menu")

    async def earlier(self, **log) -> list[str]:
        """The lines about earlier in the save, whose quests are these."""
        await self.play(1, quest_log={name.replace("_", " "): how for name, how in log.items()})
        await self.play(5)
        return [line for text, _ in self.sent() if EARLIER in text
                for line in text.partition(EARLIER)[2].strip().splitlines()]


async def test_the_end_of_a_quest_names_the_answer_that_started_it():
    game = Game()
    await game.play(3)
    await game.helped()
    await game.quest('"Lost Girl" accepted.', mode="menu")
    await game.play(300)
    await game.quest('"Lost Girl" updated!', failed=True)
    await game.play(3)
    assert any(FAILED in text for text, _ in game.sent())

    # Begun without her: with F8, long after an answer of hers, and after a reconnect.
    await game.helped(human=True)
    await game.quest('"Lost Girl" accepted.', mode="menu")
    await game.helped()
    await game.play(20)
    await game.quest('"Speed Star" accepted.')
    await game.helped()
    await game.reconnect()
    await game.quest('"Photographs" accepted.', mode="menu")
    for name in ("Lost Girl", "Speed Star", "Photographs"):
        await game.play(40)
        await game.quest(f'"{name}" complete.')
    await game.play(3)
    said = " ".join(text for text, _ in game.sent())
    assert "Quest complete: Photographs." in said and "Quest complete: Lost Girl." in said
    assert "You took it on" not in said.replace(FAILED, "")


async def test_the_quests_of_a_save_are_told_once_as_the_game_has_them(tmp_path):
    path = tmp_path / "new" / "decisions.json"
    game = Game(path)
    await game.play(3)
    for name in ("Lost Girl", "Photographs"):
        await game.helped()
        await game.quest(f'"{name}" accepted.', mode="menu")
    assert await Game(path, "game-2").earlier(
        Lost_Girl="failed", Photographs="complete", Speed_Star="accepted") == [
        TAKEN + " It failed.", "- You took on the quest Photographs. It is complete."]
    # An older save, from before the second one, and a new game.
    assert await Game(path, "game-3").earlier(Lost_Girl="accepted") == [TAKEN]
    assert await Game(path, "game-4").earlier() == []

    # Another save is loaded before the lines have gone out.
    game = Game(path, "game-5")
    await game.play(3)
    await game.play(1, quest_log={"Lost Girl": "failed"})
    await game.play(3, mode="loading")
    assert await game.earlier() == []


@pytest.mark.parametrize("content", [b"", b"{", b'{"version": 2}', b"\xff\xfe"])
async def test_a_broken_file_stops_nothing(tmp_path, content):
    path = tmp_path / "decisions.json"
    path.write_bytes(content)
    game = Game(path)
    assert await game.earlier(Lost_Girl="accepted") == []
    await game.helped()
    await game.quest('"Lost Girl" accepted.', mode="menu")
    assert await Game(path, "game-2").earlier(Lost_Girl="accepted") == [TAKEN]
