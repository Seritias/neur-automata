"""The choices Neuro answers: the game's dialogue choices, what becomes of a machine that 9S
has hacked, and the questions around the credits shooter of ending E.

A choice is hers from the snapshot that first shows it until it closes or the human
takes it with F8. A second press gives it back, and she is asked again. While it is
hers the bridge names it in every control message, and the adapter then refuses the
human's confirm. Her answer goes the same way: the adapter moves the cursor to it and
confirms it a second later.
"""

from collections import deque
from dataclasses import dataclass

from .context import ContextMessage, clean, hp_text, sentence, speaker_name
from .controller import Outcome
from .force_scheduler import UNANSWERED_SECONDS, Force
from .models import Control, Dialogue, DialogueChoice, Snapshot
from .neuro_text import Phrase, phrase, phrases
from .world import PLAY_MODES, display_name

NAME = "choose"
# The option the game confirmed reaches the snapshot a moment after the choice has gone.
PICK_SECONDS = 1.0
# The SDK repeats a request after an answer that failed, but only a limited number of times,
# and does not say when it gives up. Without another answer for this long, it has.
RETRY_SECONDS = 30.0
# The last lines of the conversation, as the state of the request.
LINES = 6
# A conversation stops play, and can let it go on for a moment in between. What was said
# longer than this before it is not part of it.
TALK_LEAD_SECONDS = 5.0

# Questions the game asks in the same window that stay with the human: how each ends.
# They are the bed's (rest, save, back to the title), the save before the colosseum, the
# camera setting, how the brightness looks and the vibration feels when 9S sets 2B up, the
# partner's combat style, for which Neuro has `partner_stance`, the maintenance shop's advice,
# whose last two questions replace the plug-in chips, the weapons trader's offer, which opens
# his shop, and the jukebox.
# The adapter holds no choice in any language but English, because of this list.
HUMAN_QUESTIONS = tuple(text.casefold() for text in (
    "Do you want to take a break?",
    "Do you want to save?",
    "Do you want to continue the game?",
    "we'll have to save your game due to reasons. Will that be okay?",
    "What kind of setting would you like?",
    "Okay. How does this look?",
    "How was that? Did you feel it?",
    "Did you feel that?",
    "Er, how was that?",
    "...Well?",
    "Choose a combat style.",
    "What would you like advice on?",
    "Wanna give it a try?",
    "What do you want to focus on?",
    "Wanna try 'em out?",
    "Which song would you like to play?",
    "Which melody would you like?",
))
# The last ending's questions from the one on that follows the Pod's warning that all save
# data will be lost. Yes to every one of them deletes it. With --keep-save-data, for tests,
# Neuro is asked them without a Yes, as is any question of ending E that the adapter cannot
# name. Only their letters are compared.
DELETING_QUESTIONS = (
    "doyoustillwishtorescuesomeoneatotalstrangerinspiteofthis",
    "doyoustillwishtohelp",
    "andyouaretrulytrulysureaboutthis",
)
# Options of menus that are the human's: a shop, which only the human can work, and the
# questions about the game's controls, whose later versions sell achievements too.
HUMAN_OPTIONS = frozenset({"shop", "how do i save?"})


def plain(text: str) -> str:
    return clean(text, 2000)


def hers(choice: DialogueChoice | None) -> bool:
    """Whether Neuro may answer this choice: the adapter can hold it, and it is known
    to be none of the human's."""
    if choice is None or choice.hold not in ("free", "held") or not choice.options:
        return False
    if choice.kind == "hack":
        return True
    question = plain(choice.question).casefold()
    return (
        bool(question)
        and not question.endswith(HUMAN_QUESTIONS)
        and not any(plain(option).casefold() in HUMAN_OPTIONS for option in choice.options)
    )


@dataclass
class _Menu:
    """One choice that is hers, or was until the human took it."""

    choice: DialogueChoice
    # What she calls it, so that a late answer cannot count for the next one.
    number: int
    # When the request is sent again if no answer comes; None while there is no request.
    again_at: float | None = None
    answer: int | None = None
    taken: bool = False
    closed_at: float = 0.0

    @property
    def options(self) -> list[str]:
        return [plain(option) for option in self.choice.options]

    @property
    def hack(self) -> bool:
        return self.choice.kind == "hack"

    @property
    def shows(self) -> bool:
        """Whether what comes next in the game shows the answer. The adapter does not report
        the option that was confirmed then."""
        return self.hack or self.choice.about == "connect"

    @property
    def unknown(self) -> bool:
        """Whether the adapter cannot say which question of ending E this is."""
        return self.choice.kind == "ending-e" and not self.choice.about

    def same(self, choice: DialogueChoice | None) -> bool:
        return choice is not None and (choice.menu, choice.options) == (
            self.choice.menu, self.choice.options
        )


class ChoiceDesk:
    def __init__(self, human: str, *, keep_save_data: bool = False):
        self.human = human
        self.keep_save_data = keep_save_data
        self.session = ""
        self.menu: _Menu | None = None
        # The number of the newest choice, and which one that is. It counts on over the
        # game's sessions, unlike DialogueChoice.menu.
        self.number = 0
        self.numbered: tuple | None = None
        # Closed ones whose confirmed option has not arrived yet.
        self.closed: list[_Menu] = []
        self.messages: deque[ContextMessage] = deque()
        # What was said in the conversation on screen, options that were picked included,
        # by ID, with the time each line was first there.
        self.talk: dict[str, tuple[float, Dialogue]] = {}
        self.heard: deque[str] = deque(maxlen=128)
        # Neuro's last answer that the game confirmed, until another option is picked, another
        # choice opens or play has gone on for a while.
        self.given = ""
        self.played = 0.0  # seconds of play since then
        self.listened = 0.0

    @property
    def waiting(self) -> bool:
        """Whether a choice is open that she has not answered."""
        return self.menu is not None and not self.menu.taken and self.menu.answer is None

    @property
    def asked(self) -> bool:
        """Whether the request for the open choice still waits for its answer."""
        return self.waiting and self.menu.again_at is not None

    def reset(self) -> None:
        """Forget every choice. One that is still open is then asked again."""
        self.menu = None
        self.closed.clear()
        self.messages.clear()
        self.given = ""

    def observe(self, snapshot: Snapshot, now: float) -> list[tuple[str, str]]:
        """Follow the choice on screen. Returns the keys of the confirmed options that
        need no line of their own, because she knows them or hears of them here."""
        if snapshot.session != self.session:
            self.session = snapshot.session
            self.closed.clear()
            self.talk.clear()
            self.heard.clear()
            self.given = ""
            if self.menu is not None and not self.menu.same(snapshot.choice):
                self.menu = None
        self._listen(snapshot, now)
        choice = snapshot.choice
        if self.menu is not None and not self.menu.same(choice):
            self.menu.closed_at = now
            if not self.menu.shows:
                self.closed.append(self.menu)
            elif self.menu.taken:
                self._tell(phrase("context.choice.taken_shown", Human=sentence(self.human)),
                           loud=True)
            self.menu = None
        if self.menu is not None:
            self.menu.choice = choice
            if choice.hold == "taken":
                self.menu.taken = True
            elif self.menu.taken and hers(choice):  # F8 once more
                self.menu.taken = False
                self.menu.answer = self.menu.again_at = None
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

    def _listen(self, snapshot: Snapshot, now: float) -> None:
        if snapshot.mode in ("loading", "dead"):
            self.talk.clear()
            self.given = ""
        if snapshot.mode in PLAY_MODES:
            self.played += now - self.listened
        self.listened = now
        if snapshot.choice is not None or self.played > TALK_LEAD_SECONDS:
            self.given = ""
        for line in snapshot.dialogue:
            if line.id in self.talk:  # it can get its speaker after its text
                self.talk[line.id] = (self.talk[line.id][0], line)
            elif line.id not in self.heard:
                self.heard.append(line.id)
                self.talk[line.id] = (now, line)
                if line.choice:
                    self.given = ""
        if snapshot.mode == "world" and snapshot.choice is None:
            self.talk = {
                key: (at, line) for key, (at, line) in self.talk.items()
                if now - at <= TALK_LEAD_SECONDS
            }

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
            self.given, self.played = plain(line.text), 0.0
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

    def _offered(self, menu: _Menu) -> list[str]:
        """The options she can pick. Two can have the same text."""
        options = list(dict.fromkeys(menu.options))
        letters = "".join(filter(str.isalpha, menu.choice.question.casefold()))
        if self.keep_save_data and (menu.unknown or letters.endswith(DELETING_QUESTIONS)):
            options = [option for option in options if option.casefold() != "yes"]
        return options

    def actions(self) -> list[dict]:
        """`choose`, while there is something to answer."""
        if not self.waiting:
            return []
        return [{
            "name": NAME,
            "description": phrase("actions.choose_hack") if self.menu.hack
            else phrase("actions.choose", human=self.human),
            "schema": {
                "type": "object",
                "properties": {
                    "option": {"type": "string", "enum": self._offered(self.menu)},
                    "choice_number": {"type": "integer", "enum": [self.menu.number]},
                },
                "required": ["option", "choice_number"],
            },
        }]

    def due(self, snapshot: Snapshot, now: float) -> Force | None:
        """The request for the open choice: once, and again when an answer never came."""
        if not self.waiting or (self.asked and now < self.menu.again_at):
            return None
        self.menu.again_at = now + UNANSWERED_SECONDS
        choice = self.menu.choice
        if self.menu.hack:
            return self._hack(self.menu, snapshot)
        if choice.kind == "ending-e" and not self.menu.unknown:
            return self._ending_e(self.menu)
        question = plain(choice.question)
        said = [(line, plain(line.text)) for _, line in self.talk.values()]
        speaker = next(
            (name for line, text in reversed(said)
             if text == question and (name := speaker_name(line.speaker))), ""
        )
        left = "" if choice.closes_in is None else phrase(
            "forces.choice.left", seconds=round(choice.closes_in)
        )
        options = phrase("forces.choice.separator").join(
            f'"{option}"' for option in self._offered(self.menu)
        )
        query = phrase(
            "forces.choice.query", number=self.menu.number, left=left, options=options,
            question=phrase("forces.choice.line", speaker=speaker, line=question)
            if speaker else phrase("forces.choice.unnamed", line=question),
        )
        lines = []
        voices = {text for line, text in said if speaker_name(line.speaker)}
        for line, text in said:
            name = snapshot.player if line.choice else speaker_name(line.speaker)
            # An earlier question that the game showed again over its options, without
            # its speaker, is in the conversation once.
            again = not name and text in voices
            if text != question and not again:
                lines.append(
                    phrase("forces.choice.line", speaker=name, line=text) if name
                    else phrase("forces.choice.unnamed", line=text)
                )
        lines = lines[-LINES:]
        state = "\n".join([phrase("forces.choice.header"), *lines]) if lines else ""
        return Force(
            "dialogue choice", query, "medium", False, (NAME,), state=state, spaced=False
        )

    def _hack(self, menu: _Menu, snapshot: Snapshot) -> Force:
        """The request for what becomes of a machine that 9S has hacked."""
        player = snapshot.player or phrase("names.player")
        machine = menu.choice.machine
        if machine is None:
            name = phrase("context.hack.unknown")
        else:
            level = "" if machine.level is None else phrase(
                "context.remote_control.level", level=machine.level)
            name = phrase("forces.hack.machine", machine=clean(display_name(machine.name), 80),
                          level=level, health=hp_text(machine.hp, machine.max_hp))
        effects = phrases("forces.hack.effect", player=player, human=self.human)
        options = "\n".join(
            phrase("forces.hack.option", option=option, effect=effects[option])
            for option in self._offered(menu) if option in effects
        )
        query = phrase("forces.hack.query", number=menu.number, player=player, machine=name,
                       options=options)
        return Force("hacked machine", query, "medium", False, (NAME,), spaced=False)

    def _ending_e(self, menu: _Menu) -> Force:
        """The request for a question around the credits shooter, in the game's words and with
        what each answer does."""
        effects = phrases("forces.ending_e.effect")
        options = "\n".join(
            phrase("forces.ending_e.option", option=option, effect=effect)
            if (effect := effects.get(f"{menu.choice.about} {option.casefold()}"))
            else phrase("forces.ending_e.option_alone", option=option)
            for option in self._offered(menu)
        )
        query = phrase("forces.ending_e.query", number=menu.number,
                       question=plain(menu.choice.question), options=options)
        return Force("ending E", query, "medium", False, (NAME,), state="", spaced=False)

    def ask_again(self) -> None:
        """A request ended without settling the choice, if one is still open."""
        if self.waiting:
            self.menu.again_at = None

    def refused(self, now: float) -> None:
        """An answer to the request failed, so the SDK repeats it, for now."""
        self.menu.again_at = now + RETRY_SECONDS

    def answer(self, args: dict) -> Outcome:
        """Carry out `choose`."""
        menu = self.menu
        if menu is None:
            return Outcome(False, phrase("results.choose.none"))
        offered = self._offered(menu)
        listed = phrase("results.choose.separator").join(f'"{option}"' for option in offered)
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
        if wanted not in offered:
            return Outcome(
                False, phrase("results.choose.switched_off", option=wanted, options=listed)
            )
        menu.answer = options.index(wanted)
        return Outcome(True, phrase("results.choose.done", option=wanted))
