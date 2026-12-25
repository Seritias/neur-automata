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


def test_an_objective_that_changes_in_a_cutscene_is_told_with_its_direction_afterwards():
    feed = Feed()
    feed.step(scene(), 0)
    assert feed.step(scene(mode="cutscene", objective="Find 9S."), 2) == []
    assert feed.step(scene(mode="cutscene", objective="Find 9S."), 9) == []
    # The first frame of play can come without the marker.
    assert feed.step(scene(objective="Find 9S."), 9.1) == []
    found = {"objective": "Find 9S.", "objective_marker": goal(120, 0, -120)}
    assert feed.step(scene(**found), 9.5) == []
    assert texts(feed.step(scene(**found), 10.7)) == [
        "Objective: Find 9S (about 120 m away, to the left of where the camera faces)"
    ]


def test_objectives_that_follow_each_other_while_waiting_are_told_as_the_current_one():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(objective="Destroy the machine.", objective_marker=goal(50, 50, 0)), 1)
    assert texts(feed.step(scene(**FOREST), 2.6)) == [
        "Objective: Head to the forest (about 200 m away, the camera faces it)"
    ]


def test_an_objective_that_changes_away_and_back_while_waiting_is_told():
    feed = Feed()
    feed.step(scene(objective="Initial."), 0)
    for t, objective in enumerate(("Find 9S.", "Talk to Pascal.", "Find 9S."), 2):
        feed.step(scene(mode="cutscene", objective=objective), t)
    found = {"objective": "Find 9S.", "objective_marker": goal(120, 0, -120)}
    sent = [m for t in range(5, 9) for m in texts(feed.step(scene(**found), t))]
    assert sent == ["Objective: Find 9S (about 120 m away, to the left of where the camera faces)"]


def test_an_objective_waits_for_its_marker_when_other_news_goes_out_at_once():
    feed = Feed()
    foe = enemy("a", attacking_player=True)
    feed.step(scene(), 0)
    feed.step(scene(mode="cutscene", objective="Head to the forest."), 9)
    start = texts(feed.step(scene(foe, objective="Head to the forest."), 9.1))
    assert len(start) == 1 and "Objective" not in start[0]
    sent = [m for t in range(10, 17) for m in texts(feed.step(scene(foe, **FOREST), t))]
    assert "Objective: Head to the forest (about 200 m away, the camera faces it)" in sent


def test_an_objective_that_is_gone_again_leaves_the_way_in_the_line_about_the_area():
    feed = Feed()
    feed.step(scene(location="City Ruins"), 0)
    there = {"location": "Forest Zone", "objective_marker": goal(200, 200, 0)}
    sent = []
    for t, objective in ((70, ""), (71, ""), (72, ""), (73, "New."), (74, ""), (75, "")):
        sent += texts(feed.step(scene(**there, objective=objective), t))
    assert sent == [
        "2B entered Forest Zone. Objective: unknown (about 200 m away, the camera faces it)"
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
    assert walk("City Ruins", 80) == [
        "2B entered City Ruins. "
        "Objective: Head to the forest (about 200 m away, the camera faces it)"
    ]
    assert walk("Forest Zone", 90) == ["2B entered Forest Zone."]


def test_the_status_says_what_is_known_without_a_marker_or_without_a_text():
    assert "Objective: Head to the forest (not marked on the map)" in status(
        objective="Head to the forest."
    )
    # The adapter reads no markers in these modes, so the map may well show one.
    for mode in ("paused", "flight"):
        lines = status(objective="Head to the forest.", mode=mode).splitlines()
        assert "Objective: Head to the forest" in lines
    assert "Objective: unknown (about 200 m away, the camera faces it)" in status(
        objective_marker=goal(200, 200, 0))
    assert "Objective" not in status()


def test_height_is_named_when_it_matters_for_the_way():
    def where(marker):
        return status(objective="Go", objective_marker=marker).splitlines()[1]

    assert where(goal(450, 450, 0, up=-14)) == (
        "Objective: Go (about 450 m away, the camera faces it)")
    assert where(goal(130, 130, 0, up=43)) == (
        "Objective: Go (about 130 m away, up high, the camera faces it)")
    assert where(goal(2, 0, 2, up=43)) == "Objective: Go (about 40 m above 2B)"
    assert where(goal(2, 0, 2, up=-27)) == "Objective: Go (about 30 m below 2B)"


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
    feed.step(scene(foe, **FOREST), 1)
    near = FOREST | {"objective_marker": goal(40, 0, 40)}
    sent = [m for t in range(2, 9) for m in texts(feed.step(scene(foe, **near), t))]
    assert ("Objective: Head to the forest "
            "(about 40 m away, to the right of where the camera faces)") in sent
