"""The dialogue choices Neuro answers.

A choice is hers from the snapshot that first shows it until it closes or the human
takes it with F8. While it is hers the bridge names it in every control message, and the
adapter then refuses the human's confirm. Her answer goes the same way: the adapter
moves the cursor to it and confirms it a second later.
"""

import re
from collections import deque
from dataclasses import dataclass

from .context import ContextMessage, clean, sentence, speaker_name
from .controller import Outcome
from .force_scheduler import UNANSWERED_SECONDS, Force
from .models import Control, Dialogue, DialogueChoice, Snapshot
from .neuro_text import Phrase, phrase

NAME = "choose"
# The option the game confirmed reaches the snapshot a moment after the choice has gone.
PICK_SECONDS = 1.0
# The last lines of the conversation, as the state of the request.
LINES = 4

# Questions the game asks in the same window that stay with the human: how each ends.
# They are the bed's (rest, save, back to the title), the save before the colosseum, the
# camera setting, the maintenance shop's chip setup, which replaces the equipped chips,
# the partner's combat style, which is saved with the slot, the ranks and trials of the
# three arenas and the questions of the last ending, which can delete the save data. The
# adapter holds no choice in any language but English, nor in the last ending's phases;
# the ending is listed as well because its script also ships with the chapter before it.
HUMAN_QUESTIONS = tuple(text.casefold() for text in (
    "Do you want to take a break?",
    "Do you want to save?",
    "Do you want to continue the game?",
    "we'll have to save your game due to reasons. Will that be okay?",
    "What kind of setting would you like?",
    "Wanna give it a try?",
    "What do you want to focus on?",
    "Choose a combat style.",
    "Which rank you want to challenge?",
    "Which rank do you want to attempt?",
    "Which trial do you wish to challenge?",
    "Accept the Pod's request?",
    "Knowing that, do you still wish for them to survive?",
    "GIVE UP HERE?",
    "IS IT ALL POINTLESS?",
    "DO YOU ACCEPT DEFEAT?",
    "DO YOU ADMIT THERE IS NO MEANING TO THIS WORLD?",
    "DO YOU THINK GAMES ARE SILLY LITTLE THINGS?",
    "ACCEPT OFFER?",
    "who are suffering because they cannot finish NieR:Automata?",
    "Do you have any interest in helping the weak?",
    "Do you still wish to help?",
    "Do you still wish to rescue someone—a total stranger—in spite of this?",
    "Do you...still wish to help?",
    "And you are truly—TRULY—sure about this?",
))
# Options that open a shop, which is the human's to use. The second is the one that sells
# achievements.
SHOPS = frozenset({"shop", "request unlocking you-know-what."})
# An option that names an amount of money spends it: "Give them 50,000 G."
MONEY = re.compile(r"\d[\d,.]* ?G\b")


def plain(text: str) -> str:
    return clean(text, 2000)


def hers(choice: DialogueChoice | None) -> bool:
    """Whether Neuro may answer this choice: the adapter can hold it, and it is known
    to be none of the human's."""
    if choice is None or choice.hold not in ("free", "held") or not choice.options:
        return False
    question = plain(choice.question).casefold()
    return (
        bool(question)
        and not question.endswith(HUMAN_QUESTIONS)
        and not any(
            plain(option).casefold() in SHOPS or MONEY.search(plain(option))
            for option in choice.options
        )
    )


@dataclass
class _Menu:
    """One choice that is hers, or was until the human took it."""

    choice: DialogueChoice
    # What she calls it, so that a late answer cannot count for the next one.
    number: int
    asked_at: float | None = None
    answer: int | None = None
    taken: bool = False
    closed_at: float = 0.0

    @property
    def options(self) -> list[str]:
        return [plain(option) for option in self.choice.options]

    def same(self, choice: DialogueChoice | None) -> bool:
        return choice is not None and (choice.menu, choice.options) == (
            self.choice.menu, self.choice.options
        )


class ChoiceDesk:
    def __init__(self, human: str):
        self.human = human
        self.session = ""
        self.menu: _Menu | None = None
        # The number of the newest choice, and which one that is. It counts on over the
        # game's sessions, unlike DialogueChoice.menu.
        self.number = 0
        self.numbered: tuple | None = None
        # Closed ones whose confirmed option has not arrived yet.
        self.closed: list[_Menu] = []
        self.messages: deque[ContextMessage] = deque()

    @property
    def waiting(self) -> bool:
        """Whether a choice is open that she has not answered."""
        return self.menu is not None and not self.menu.taken and self.menu.answer is None

    @property
    def asked(self) -> bool:
        """Whether the request for the open choice still waits for its answer."""
        return self.waiting and self.menu.asked_at is not None

    def reset(self) -> None:
        """Forget every choice. One that is still open is then asked again."""
        self.menu = None
        self.closed.clear()
        self.messages.clear()

    def observe(self, snapshot: Snapshot, now: float) -> list[tuple[str, str]]:
        """Follow the choice on screen. Returns the keys of the confirmed options that
        need no line of their own, because she knows them or hears of them here."""
        if snapshot.session != self.session:
            self.session = snapshot.session
            self.closed.clear()
            if self.menu is not None and not self.menu.same(snapshot.choice):
                self.menu = None
        choice = snapshot.choice
        if self.menu is not None and not self.menu.same(choice):
            self.menu.closed_at = now
            self.closed.append(self.menu)
            self.menu = None
        if self.menu is not None:
            self.menu.choice = choice
            if choice.hold == "taken":
                self.menu.taken = True
            elif not self.menu.taken and not hers(choice):
                self.menu = None
        elif hers(choice):
            shown = (snapshot.session, choice.menu, tuple(choice.options))
            if shown != self.numbered:
                self.numbered = shown
                self.number += 1
            self.menu = _Menu(choice, self.number)
        told = [
            (snapshot.session, line.id)
            for line in snapshot.dialogue
            if line.choice and line.menu is not None and self._picked(line)
        ]
        for menu in [m for m in self.closed if now - m.closed_at >= PICK_SECONDS]:
            self.closed.remove(menu)
            self._unpicked(menu)
        return told

    def _picked(self, line: Dialogue) -> bool:
        """The game confirmed an option. True when that needs no line of its own."""
        menu = next((m for m in self.closed if m.choice.menu == line.menu), None)
        if menu is None:
            return False
        self.closed.remove(menu)
        if menu.taken:
            self._tell(phrase("context.choice.taken", Human=sentence(self.human),
                              option=plain(line.text)), loud=True)
            return True
        if menu.answer is None:
            return False
        if menu.options[menu.answer] == plain(line.text):
            return True
        self._tell(phrase("context.choice.not_confirmed", option=menu.options[menu.answer]))
        return False

    def _unpicked(self, menu: _Menu) -> None:
        """A choice closed, and the game confirmed no option."""
        if menu.taken:
            self._tell(
                phrase("context.choice.taken_closed", Human=sentence(self.human)), loud=True
            )
        elif menu.answer is None:
            self._tell(phrase("context.choice.closed"))
        elif menu.choice.closes_in is None or menu.choice.cursor != menu.answer:
            # One with a time limit closes by itself, with the option under the cursor.
            self._tell(phrase("context.choice.not_confirmed", option=menu.options[menu.answer]))

    def _tell(self, text: Phrase, *, loud: bool = False) -> None:
        self.messages.append(ContextMessage(text, loud=loud, kind=text.key))

    def control(self, control: Control, connected: bool) -> Control:
        """The control message with what the adapter is to do about the choice."""
        if not connected or self.menu is None or self.menu.taken:
            return control
        return control.model_copy(update={
            "choice_menu": self.menu.choice.menu, "choice_option": self.menu.answer,
        })

    def actions(self) -> list[dict]:
        """`choose`, while there is something to answer."""
        if not self.waiting:
            return []
        return [{
            "name": NAME,
            "description": phrase("actions.choose", human=self.human),
            "schema": {
                "type": "object",
                "properties": {
                    # Two options can have the same text.
                    "option": {"type": "string", "enum": list(dict.fromkeys(self.menu.options))},
                    "choice_number": {"type": "integer", "enum": [self.menu.number]},
                },
                "required": ["option", "choice_number"],
                "additionalProperties": False,
            },
        }]

    def due(self, snapshot: Snapshot, now: float) -> Force | None:
        """The request for the open choice: once, and again when an answer never came."""
        if not self.waiting or (
            self.menu.asked_at is not None and now - self.menu.asked_at < UNANSWERED_SECONDS
        ):
            return None
        self.menu.asked_at = now
        choice = self.menu.choice
        left = "" if choice.closes_in is None else phrase(
            "forces.choice.left", seconds=round(choice.closes_in)
        )
        query = phrase(
            "forces.choice.query",
            number=self.menu.number, question=plain(choice.question), left=left,
        )
        lines = [
            phrase("forces.choice.line", speaker=speaker_name(line.speaker), line=plain(line.text))
            if speaker_name(line.speaker)
            else phrase("forces.choice.unnamed", line=plain(line.text))
            for line in [
                line for line in snapshot.dialogue
                if not line.choice and plain(line.text) != plain(choice.question)
            ][-LINES:]
        ]
        state = "\n".join([phrase("forces.choice.header"), *lines]) if lines else ""
        return Force(
            "dialogue choice", query, "medium", False, (NAME,), state=state, spaced=False
        )

    def ask_again(self) -> None:
        """A request ended without settling the choice, if one is still open."""
        if self.waiting:
            self.menu.asked_at = None

    def answer(self, args: dict) -> Outcome:
        """Carry out `choose`."""
        menu = self.menu
        if menu is None:
            return Outcome(False, phrase("results.choose.none"))
        listed = phrase("results.choose.separator").join(f'"{option}"' for option in menu.options)
        number = args.get("choice_number")
        if type(number) is not int or number != menu.number:
            # A failure would repeat the request she answered, which may be about an
            # earlier question. The open one is asked afresh instead.
            self.ask_again()
            if type(number) is not int:
                return Outcome(False, phrase("results.choose.invalid", options=listed))
            return Outcome(False, phrase("results.choose.closed", number=number))
        if menu.taken:
            return Outcome(False, phrase("results.choose.taken", Human=sentence(self.human)))
        options = menu.options
        if menu.answer is not None:
            return Outcome(
                False, phrase("results.choose.answered", option=options[menu.answer])
            )
        option = args.get("option")
        if set(args) != {"option", "choice_number"} or not isinstance(option, str):
            return Outcome(False, phrase("results.choose.invalid", options=listed))
        wanted = plain(option)
        if wanted not in options:
            return Outcome(
                False,
                phrase("results.choose.not_on_screen", option=clean(option, 120), options=listed),
            )
        menu.answer = options.index(wanted)
        return Outcome(True, phrase("results.choose.done", option=wanted))
