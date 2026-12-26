"""Pictures that the game draws inside a text."""

import pytest
from helpers import Bridge, line

from neur_automata.context import clean
from neur_automata.pictures import LABELS, MARKS, SIGNS, name_pictures


@pytest.mark.parametrize("drawn, told", [
    # The Y button of a pad, and the same key in its other color.
    ("\ue05a should appear.", "[Y] should appear."),
    ("\ue020 should appear.", "[Y] should appear."),
    ("Equip them and \ue114 will activate them.", "Equip them and [LB] will activate them."),
    ("Press \ue111\ue02b\ue1a1.", "Press [Alt]+[E]."),
    ("Move with \ue0d7.", "Move with [button]."),  # the left stick
    ("on the map as a corpse \ue0eb.", "on the map as a corpse [icon]."),
    ("the □◆£ ¢%th one", "the □◆£ ¢%th one"),  # garbled on purpose
])
def test_a_picture_is_told_by_what_it_shows(drawn, told):
    assert clean(drawn, 500) == told


def test_every_picture_has_one_name():
    codes = "".join([*LABELS.values(), *SIGNS.values(), MARKS])
    assert len(codes) == len(set(codes))
    shown = name_pictures("".join(map(chr, range(0xE000, 0xE1A2))))
    assert not any("\ue000" <= c <= "\uf8ff" for c in shown)


async def test_a_spoken_line_names_its_button():
    bridge = Bridge()
    await bridge.step(0, line("say-1", "Get close, and \ue05a should appear."))
    [spoken] = bridge.socket.commands("speech/started")
    assert spoken["data"]["text"] == "Get close, and [Y] should appear."
