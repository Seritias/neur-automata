"""Pictures that the game draws inside a text, such as the button for an attack.

Each is a character that only the game's own font has, U+E000 to U+E1A1 in the table
TextTagSetting.bxm of its coreui.dat. The names here are what the pictures show.
"""

import re

from .neuro_text import phrase

# Buttons and keys with their name on them. Most have a second picture in another color.
LABELS = {
    "'": "\ue0c4\ue10f", ",": "\ue08d\ue0a9", "-": "\ue10c\ue12c", ".": "\ue0f1\ue10a",
    "/": "\ue0ab\ue131", "0": "\ue12f\ue186", "1": "\ue04c\ue189", "2": "\ue022\ue180",
    "3": "\ue17c\ue196", "4": "\ue12d\ue195", "5": "\ue04f\ue18e", "6": "\ue032\ue199",
    "7": "\ue184\ue1a0", "8": "\ue142\ue171", "9": "\ue076\ue172", ":": "\ue03b\ue0ac",
    ";": "\ue0bb\ue0e6", "=": "\ue0ed\ue120", "A": "\ue00c\ue05b\ue05e\ue17b",
    "B": "\ue054\ue065\ue077\ue122", "C": "\ue04e\ue058", "D": "\ue01c\ue040",
    "E": "\ue03c\ue1a1", "F": "\ue048\ue137", "G": "\ue043\ue04a", "H": "\ue001\ue05d",
    "I": "\ue062\ue178", "J": "\ue06e\ue157", "K": "\ue05c\ue066", "L": "\ue012\ue080",
    "M": "\ue079\ue161", "N": "\ue073\ue13b", "O": "\ue075\ue07c", "P": "\ue01f\ue044",
    "Q": "\ue028\ue130", "R": "\ue01d\ue18f", "S": "\ue019\ue024", "T": "\ue031\ue052",
    "U": "\ue02f\ue127", "V": "\ue035\ue18a", "W": "\ue02c\ue037",
    "X": "\ue00d\ue027\ue072\ue11e", "Y": "\ue011\ue020\ue05a\ue14b", "Z": "\ue018\ue169",
    "[": "\ue08a\ue14d", "\\": "\ue085\ue14f", "]": "\ue055\ue0aa", "^": "\ue101\ue155",
    "¥": "\ue0ce\ue149", "←": "\ue097\ue190", "↑": "\ue10d\ue162", "→": "\ue0ff\ue102",
    "↓": "\ue068\ue16d", "Alt": "\ue013\ue111", "Backspace": "\ue034\ue0ca",
    "Caps Lock": "\ue0a2\ue0d4", "Ctrl": "\ue0c6\ue11c", "Delete": "\ue0a5\ue103",
    "End": "\ue04d\ue0fd", "Enter": "\ue0b2\ue110", "Esc": "\ue0a8\ue0af", "F1": "\ue042\ue13f",
    "F10": "\ue017\ue096", "F11": "\ue092\ue15b", "F12": "\ue08f\ue141", "F2": "\ue01b\ue148",
    "F3": "\ue146\ue19f", "F4": "\ue124\ue158", "F5": "\ue059\ue153", "F6": "\ue039\ue14c",
    "F7": "\ue152\ue17e", "F8": "\ue136\ue13d", "F9": "\ue07f\ue138", "Home": "\ue0b4\ue17a",
    "Insert": "\ue026\ue0f2", "LB": "\ue0df\ue114", "LT": "\ue0d6\ue0d8", "Menu": "\ue088\ue188",
    "Num Enter": "\ue008\ue0e7", "Num Lock": "\ue0b6\ue194", "Num*": "\ue074\ue175",
    "Num+": "\ue03a\ue11f", "Num-": "\ue007\ue07e", "Num.": "\ue09e\ue0ea",
    "Num/": "\ue0c1\ue0f3", "Num0": "\ue010\ue116", "Num1": "\ue118\ue163",
    "Num2": "\ue11b\ue147", "Num3": "\ue06f\ue11a", "Num4": "\ue005\ue112",
    "Num5": "\ue109\ue173", "Num6": "\ue100\ue14e", "Num7": "\ue06c\ue105",
    "Num8": "\ue029\ue0f7", "Num9": "\ue0f9\ue192", "Page Down": "\ue089\ue115",
    "Page Up": "\ue071\ue19d", "Pause": "\ue086\ue0ad", "Print Screen": "\ue0cc\ue19e",
    "R Alt": "\ue03e\ue083", "R Ctrl": "\ue0bc\ue0e4", "RB": "\ue01a\ue177",
    "RT": "\ue041\ue16f", "Scroll Lock": "\ue0c0\ue0e2", "Shift": "\ue070\ue09b\ue0b9\ue133",
    "Space": "\ue07b\ue0e9", "Tab": "\ue053\ue08c", "Win": "\ue047\ue17d",
}
# Marks of the map, and signs that name no button.
MARKS = (
    "\ue025\ue02a\ue087\ue09d\ue0a4\ue0ba\ue0bd\ue0c3\ue0c7"
    "\ue0e1\ue0eb\ue0fb\ue12b\ue139\ue159\ue187\ue18b"
    "\ue056\ue05f\ue128\ue134\ue13a\ue13e\ue15c\ue18d\ue193\ue19a"
)
# Between the buttons of a combination.
SIGNS = {"+": "\ue02b\ue0c9", "/": "\ue0dc\ue16b\ue00b"}

_SHOWN = {
    **{code: phrase("pictures.label", label=label) for label, codes in LABELS.items()
       for code in codes},
    **dict.fromkeys(MARKS, phrase("pictures.mark")),
    **{code: sign for sign, codes in SIGNS.items() for code in codes},
}


def name_pictures(text: str) -> str:
    """The text with what each picture shows in its place."""
    return re.sub(
        "[\ue000-\ue1a1]",
        lambda found: _SHOWN.get(found[0]) or phrase("pictures.button"),
        text,
    )
