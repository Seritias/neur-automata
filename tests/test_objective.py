"""What Neuro is told about the objective and the nearest access point, and when."""

from helpers import enemy, scene
from test_context import Feed, texts

from neur_automata.models import Notice, ObjectiveMarker


def goal(distance, ahead, right, up=0.0):
    return ObjectiveMarker(distance=distance, ahead=ahead, right=right, up=up)


def status(**fields):
    feed = Feed()
    return feed.narrator.status(scene(**fields), feed.controller)[0]


FOREST = {"objective": "Head to the forest.", "objective_marker": goal(200, 200, 0)}
WAY = ("Objective: Head to the forest. "
       "The game's current marker is about 200 m away in a straight line.")


def test_an_objective_that_changes_in_a_cutscene_is_told_with_its_distance_afterwards():
    feed = Feed()
    feed.step(scene(), 0)
    assert feed.step(scene(mode="cutscene", objective="Find 9S."), 2) == []
    assert feed.step(scene(mode="cutscene", objective="Find 9S."), 9) == []
    # The first frame of play can come without the marker.
    assert feed.step(scene(objective="Find 9S."), 9.1) == []
    found = {"objective": "Find 9S.", "objective_marker": goal(120, 0, -120)}
    assert feed.step(scene(**found), 9.5) == []
    assert texts(feed.step(scene(**found), 10.7)) == [
        "Objective: Find 9S. The game's current marker is about 120 m away in a straight line."
    ]


def test_an_objective_that_changes_while_9s_steers_a_machine_does_not_wait_for_the_end():
    # The adapter reads no marker there, and this can go on for minutes.
    feed = Feed()
    feed.step(scene(), 0)
    steering = scene(mode="controlling", objective="Find 9S.")
    assert feed.step(steering, 2) == []
    assert texts(feed.step(steering, 3.6)) == ["Objective: Find 9S."]


def test_objectives_that_follow_each_other_while_waiting_are_told_as_the_current_one():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(objective="Destroy the machine.", objective_marker=goal(50, 50, 0)), 1)
    assert texts(feed.step(scene(**FOREST), 2.6)) == [
        WAY
    ]


def test_an_objective_that_changes_away_and_back_while_waiting_is_told():
    feed = Feed()
    feed.step(scene(objective="Initial."), 0)
    for t, objective in enumerate(("Find 9S.", "Talk to Pascal.", "Find 9S."), 2):
        feed.step(scene(mode="cutscene", objective=objective), t)
    found = {"objective": "Find 9S.", "objective_marker": goal(120, 0, -120)}
    sent = [m for t in range(5, 9) for m in texts(feed.step(scene(**found), t))]
    assert sent == [
        "Objective: Find 9S. The game's current marker is about 120 m away in a straight line."
    ]


def test_an_objective_waits_for_its_marker_when_other_news_goes_out_at_once():
    feed = Feed()
    foe = enemy("a", attacking_player=True)
    feed.step(scene(), 0)
    feed.step(scene(mode="cutscene", objective="Head to the forest."), 9)
    feed.step(scene(foe), 9.1)
    start = texts(feed.step(scene(foe, objective="Head to the forest."), 10.1))
    assert len(start) == 1 and "Objective" not in start[0]
    sent = [m for t in range(11, 18) for m in texts(feed.step(scene(foe, **FOREST), t))]
    assert WAY in sent


def test_an_objective_that_is_gone_again_leaves_the_way_in_the_line_about_the_area():
    feed = Feed()
    feed.step(scene(location="City Ruins"), 0)
    there = {"location": "Forest Zone", "objective_marker": goal(200, 200, 0)}
    sent = []
    for t, objective in ((70, ""), (71, ""), (72, ""), (73, "New."), (74, ""), (75, "")):
        sent += texts(feed.step(scene(**there, objective=objective), t))
    assert sent == [
        "2B entered Forest Zone. Objective: unknown. "
        "The game's current marker is about 200 m away in a straight line."
    ]


def test_a_new_area_brings_the_objective_unless_she_has_just_heard_it():
    feed = Feed()

    def walk(location, start):
        there = FOREST | {"location": location}
        return texts([
            m for t in range(8) for m in feed.step(scene(**there), start + t)
        ])

    walk("City Ruins", 0)
    assert walk("Forest Zone", 10) == ["2B entered Forest Zone."]
    assert walk("City Ruins", 80) == ["2B entered City Ruins."]
    assert walk("Forest Zone", 700) == [
        f"2B entered Forest Zone. {WAY}"
    ]
    assert walk("City Ruins", 710) == ["2B entered City Ruins."]


def test_a_new_area_brings_an_objective_she_was_not_told_however_recent_the_last_one():
    feed = Feed()
    for t in range(8):
        feed.step(scene(**FOREST | {"location": "City Ruins"}), t)
    # A load: the game is back at an older objective and reports no change.
    old = {"objective": "Find 9S.", "objective_marker": goal(60, 60, 0),
           "location": "Forest Zone", "scene": "player-2"}
    sent = [m for t in range(10, 18) for m in texts(feed.step(scene(**old), t))]
    assert any("Objective: Find 9S." in text for text in sent), sent


def test_the_status_says_what_is_known_without_a_marker_or_without_a_text():
    assert "Objective: Head to the forest. It is not marked on the map." in status(
        objective="Head to the forest."
    )
    # The adapter reads no markers in these modes, so the map may well show one.
    for mode in ("paused", "flight"):
        lines = status(objective="Head to the forest.", mode=mode).splitlines()
        assert "Objective: Head to the forest." in lines
    assert (
        "Objective: unknown. The game's current marker is about 200 m away in a straight line, "
        "the camera faces it."
    ) in status(
        objective_marker=goal(200, 200, 0))
    assert "Objective" not in status()


def test_height_is_named_when_it_matters_for_the_way():
    def where(marker):
        line = status(objective="Go", objective_marker=marker).splitlines()[1]
        return line.removeprefix("Objective: Go. The game's current marker is ")

    assert where(goal(450, 450, 0, up=-14)) == (
        "about 450 m away in a straight line, the camera faces it.")
    assert where(goal(130, 130, 0, up=43)) == (
        "about 130 m away in a straight line and 40 m above 2B, the camera faces it.")
    assert where(goal(41, 41, 0, up=-106)) == (
        "about 40 m away in a straight line and 110 m below 2B, the camera faces it.")
    assert where(goal(2, 0, 2, up=43)) == "about 40 m above 2B."
    assert where(goal(2, 0, 2, up=-27)) == "about 30 m below 2B."


def test_the_update_that_the_game_shows_right_after_accepting_a_quest_is_not_told():
    feed = Feed()
    feed.step(scene(), -1)
    taken = [Notice(id="1", text='"Photographs" accepted.'),
             Notice(id="2", text='"Photographs" updated!')]
    assert texts(feed.step(scene(quests=taken), 0) + feed.step(scene(quests=taken), 2)) == [
        "Quest accepted: Photographs."
    ]
    later = [Notice(id="3", text='"Photographs" updated!')]
    assert texts(feed.step(scene(quests=later), 60) + feed.step(scene(quests=later), 62)) == [
        "Quest updated: Photographs."
    ]


def test_a_change_in_a_fight_waits_and_then_gives_the_place_of_that_moment():
    feed = Feed()
    foe = enemy("a", attacking_player=True)
    feed.step(scene(foe), 0)
    feed.step(scene(foe), 1)
    feed.step(scene(foe, **FOREST), 2)
    near = FOREST | {"objective_marker": goal(40, 0, 40)}
    sent = [m for t in range(3, 10) for m in texts(feed.step(scene(foe, **near), t))]
    assert (
        "Objective: Head to the forest. "
        "The game's current marker is about 40 m away in a straight line."
    ) in sent


def test_a_status_in_a_pause_has_the_last_distances_without_a_direction():
    feed = Feed()
    point = goal(90, 0, 90)
    feed.step(scene(**FOREST, access_point=point), 0)

    def shown(**fields):
        snapshot = scene(**fields)
        feed.step(snapshot, feed.tracker.last_update + 0.1)
        return feed.narrator.status(snapshot, feed.controller)[0]

    text = shown(mode="paused", objective=FOREST["objective"])
    assert WAY in text and "about 90 m away in a straight line." in text
    assert "camera" not in text
    # The marker belonged to the old objective.
    text = shown(mode="menu", objective="Find 9S.")
    assert "Objective: Find 9S.\n" in text and "about 90 m away" in text
    # A cutscene or a load can end somewhere else.
    shown(mode="cutscene", objective="Find 9S.")
    assert "m away" not in shown(mode="paused", objective="Find 9S.")


def test_an_objective_area_that_the_android_is_in_has_no_distance():
    inside = ObjectiveMarker(distance=20, up=0, radius=25, ahead=20, right=0)
    [_, line, *_] = status(objective="Search!", objective_marker=inside).splitlines()
    assert line == "Objective: Search! 2B is in the area that the game marks."
