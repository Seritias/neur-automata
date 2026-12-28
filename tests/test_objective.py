"""What Neuro is told about the objective and the nearest access point, and when."""

from helpers import scene
from test_context import Feed, texts

from neur_automata.models import ObjectiveMarker


def goal(distance, ahead, right, up=0.0):
    return ObjectiveMarker(distance=distance, ahead=ahead, right=right, up=up)


def status(**fields):
    feed = Feed()
    return feed.narrator.status(scene(**fields), feed.controller)[0]


FOREST = {"objective": "Head to the forest.", "objective_marker": goal(200, 200, 0)}
WAY = ("Objective: Head to the forest. "
       "The game's current marker is about 200 m away in a straight line.")


def test_height_is_named_when_it_matters_for_the_way():
    def where(marker):
        line = status(objective="Go", objective_marker=marker).splitlines()[1]
        return line.removeprefix("Objective: Go. The game's current marker is ")

    assert where(goal(450, 450, 0, up=-14)) == (
        "about 450 m away in a straight line, the camera faces it.")
    assert where(goal(130, 130, 0, up=43)) == (
        "about 140 m away in a straight line and 40 m above 2B, the camera faces it.")
    assert where(goal(41, 41, 0, up=-106)) == (
        "about 110 m away in a straight line and 110 m below 2B, the camera faces it.")
    assert where(goal(2, 0, 2, up=43)) == "about 40 m above 2B."
    assert where(goal(2, 0, 2, up=-27)) == "about 30 m below 2B."


def test_a_status_in_a_pause_has_the_last_distance_without_a_direction():
    feed = Feed()
    feed.step(scene(**FOREST), 0)

    def shown(**fields):
        snapshot = scene(**fields)
        feed.step(snapshot, feed.tracker.last_update + 0.1)
        return feed.narrator.status(snapshot, feed.controller)[0]

    text = shown(mode="paused", objective=FOREST["objective"])
    assert WAY in text and "camera" not in text
    # The marker belonged to the old objective.
    text = shown(mode="menu", objective="Find 9S.")
    assert "Objective: Find 9S.\n" in text and "m away" not in text
    # A cutscene or a load can end somewhere else.
    shown(mode="cutscene", objective=FOREST["objective"])
    assert "m away" not in shown(mode="paused", objective=FOREST["objective"])


def test_a_new_area_brings_an_objective_she_was_not_told_however_recent_the_last_one():
    feed = Feed()
    for t in range(8):
        feed.step(scene(**FOREST | {"location": "City Ruins"}), t)
    # A load: the game is back at an older objective and reports no change.
    old = {"objective": "Find 9S.", "objective_marker": goal(60, 60, 0),
           "location": "Forest Zone", "scene": "player-2"}
    sent = [m for t in range(10, 18) for m in texts(feed.step(scene(**old), t))]
    assert any("Objective: Find 9S." in text for text in sent), sent


def test_an_objective_that_replaces_another_at_once_is_told_once():
    feed = Feed()
    for t in range(4):
        feed.step(scene(objective="Go"), t)
    sent = texts(feed.step(scene(objective="Destroy the machines."), 4))
    for tick in range(41, 80):
        sent += texts(feed.step(scene(objective="Rendezvous with 2B."), tick / 10))
    assert sent == ["Objective: Rendezvous with 2B. It is not marked on the map."]
