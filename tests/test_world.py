import pytest
from helpers import SHARED, Bridge, enemy, scene

from neur_automata.models import Hack, HackedMachine, Kill, Notice
from neur_automata.world import (
    AimChanged,
    Aliases,
    BossAppeared,
    BossHealth,
    Destroyed,
    EncounterEnded,
    EncounterStarted,
    GameStarted,
    HackEnded,
    ModeChanged,
    ObjectiveChanged,
    PlayerDied,
    PlayerHurt,
    Reinforcements,
    RemoteControl,
    Revived,
    WorldTracker,
    automatic_targets,
    display_name,
    hostile,
    hostiles,
    slug,
)


def kinds(events):
    return [type(event).__name__ for event in events]


def test_names_and_aliases_are_readable_and_stable_per_scene():
    assert display_name("Small Stubby (variant unknown)") == "Small Stubby"
    assert display_name("Machine (em0002)") == "Small Stubby"
    assert display_name("Machine (em6300)") == "Adam"
    assert display_name("Machine (em9999)") == "Machine"
    assert display_name("Medium Flyer/Small Flyer") == "Flyer"
    assert display_name("Adam/Eve") == "Adam or Eve"
    assert slug("Machine (em1234)") == "machine"
    assert slug("Engels (variant unknown)") == "engels"
    aliases = Aliases()
    aliases.enter(("game", "a"))
    first, second = enemy("e-1"), enemy("e-2")
    assert aliases.alias(first) == "small-stubby-1"
    assert aliases.alias(second) == "small-stubby-2"
    assert aliases.alias(first) == "small-stubby-1"
    assert aliases.candidates("[Small-Stubby-2]") == ["e-2"]
    assert aliases.candidates("e-1") == ["e-1"]
    assert aliases.candidates("small-stubby-9") == []
    aliases.enter(("game", "b"))
    assert aliases.candidates("small-stubby-1") == []


def test_loosely_typed_targets_resolve_and_a_bare_kind_fits_every_one_present():
    aliases = Aliases()
    aliases.enter(("game", "a"))
    for row in (enemy("e-1"), enemy("e-2"), enemy("m-1", name="Moose")):
        aliases.alias(row)
    for typed in ("Small Stubby [small-stubby-2]", "small stubby 2", "Small_Stubby #2",
                  "small-stubby2", "SMALL-STUBBY-2", "the small stubby 2"):
        assert aliases.candidates(typed) == ["e-2"], typed
    assert aliases.candidates("moose") == []
    assert aliases.candidates("The Moose", ["e-1", "m-1"]) == ["m-1"]
    assert aliases.candidates("Moose", ["e-1"]) == []
    assert aliases.candidates("small stubby", ["e-1", "e-2"]) == ["e-1", "e-2"]
    assert aliases.candidates("small stubby", ["e-2", "m-1"]) == ["e-2"]
    assert aliases.candidates("", ["e-1"]) == []
    assert aliases.candidates("[]", ["e-1"]) == []


def test_every_displayed_name_resolves_without_its_id():
    aliases = Aliases()
    aliases.enter(("game", "a"))
    names = ("A2", "Goliath Tank (Desert)", "YoRHa (Sword)", "Machine (emffff)", "Moose")
    for index, name in enumerate(names):
        row = enemy(f"e-{index}", name=name)
        aliases.alias(row)
        present = [f"e-{i}" for i in range(len(names))]
        assert aliases.candidates(display_name(row.name), present) == [row.id], name
    assert aliases.candidates("a2-1") == ["e-0"]
    assert aliases.candidates("the Goliath Tank", ["e-1"]) == ["e-1"]


def test_an_id_in_round_brackets_names_that_creature_and_no_other():
    aliases = Aliases()
    aliases.enter(("game", "a"))
    present = ["e-0", "e-1", "e-2"]
    for native in present:
        aliases.alias(enemy(native, name="Small Stubby"))
    assert aliases.candidates("Small Stubby (small-stubby-3)", present) == ["e-2"]
    assert aliases.candidates("Small Stubby (small stubby 2)", present) == ["e-1"]
    # An ID that was never given picks nobody, not the nearest of that name.
    assert aliases.candidates("Small Stubby (small-stubby-9)", present) == []


def test_alias_numbers_are_never_reused_after_eviction():
    aliases = Aliases(limit=2)
    aliases.enter(("game", "a"))
    for index in range(4):
        aliases.alias(enemy(f"e-{index}"))
    assert aliases.candidates("small-stubby-1") == []
    assert aliases.alias(enemy("e-new")) == "small-stubby-5"


def test_unclassified_creatures_become_hostile_only_once_a_fight_has_started():
    calm_moose = enemy("m", name="Moose", kind="wildlife", hostile=None, hp=1707, max_hp=1707)
    hurt_moose = calm_moose.model_copy(update={"hp": 1000})
    passive = enemy("p", hostile=False, hp=10)
    assert not hostile(calm_moose)
    assert hostile(hurt_moose)
    assert not hostile(passive)
    stalking = enemy("u", hostile=None, attacking_player=True)
    assert hostile(stalking)
    assert not hostile(enemy("p2", hostile=False, attacking_player=True))
    targets = automatic_targets(scene(calm_moose, passive, enemy("far", distance=90)))
    assert targets == []


def test_a_distant_animal_starts_no_fight_until_it_charges():
    # Live: a moose 66 m away stood squared up for minutes, and the Laser was spent on it.
    far = enemy("m", name="Moose", kind="wildlife", hostile=True, distance=66)
    assert not hostile(far)
    assert "EncounterStarted" not in kinds(WorldTracker().update(scene(far), 0))
    assert hostile(far.model_copy(update={"attacking_player": True}))
    assert hostile(far.model_copy(update={"distance": 15}))


def test_a_machine_that_is_only_damaged_does_not_keep_a_fight_open():
    # Live: a damaged Linked-sphere Type behind a wall 60 m away held one open for 87 s.
    tracker = WorldTracker()
    foe = enemy("a", hostile=None, attacking_player=True, visible=True)
    calm = foe.model_copy(update={"attacking_player": False})
    hidden = calm.model_copy(update={"hp": 300, "distance": 60, "visible": False})
    tracker.update(scene(foe), 0)
    assert tracker.in_combat
    tracker.update(scene(calm.model_copy(update={"hp": 350})), 1)
    for now in range(2, 10):  # in sight it still counts
        assert tracker.update(scene(calm.model_copy(update={"hp": 350})), now) == []
    assert tracker.update(scene(hidden), 10) == []  # and so does the loss of HP
    ended = [e for now in range(11, 25) for e in tracker.update(scene(hidden), now)]
    assert ended == [EncounterEnded(11, left=(hidden,))]
    assert [e.id for e in hostiles(scene(hidden))] == ["a"]  # a valid target all the same
    # Coming into sight again starts no fight, and neither does a machine found damaged.
    again = hidden.model_copy(update={"visible": True})
    assert tracker.update(scene(again, calm.model_copy(update={"id": "b", "hp": 9})), 25) == []
    hit = again.model_copy(update={"hp": 290})
    assert tracker.update(scene(hit), 26) == [EncounterStarted((hit,))]


def test_a_fight_goes_on_while_she_shoots_an_animal_that_the_game_calls_calm():
    tracker = WorldTracker()
    moose = enemy("m", name="Moose", kind="wildlife", hp=300)
    calm = moose.model_copy(update={"hostile": False})
    tracker.update(scene(moose), 0)
    for now in range(1, 10):
        assert tracker.update(scene(calm), now, frozenset({"m"})) == []
    ended = [e for now in range(10, 24) for e in tracker.update(scene(calm), now)]
    assert kinds(ended) == ["EncounterEnded"]


def test_boss_under_the_boss_bar_is_a_target_beyond_the_usual_range():
    # Live Engels fight: its root stayed 82-87 m from the platform.
    engels = enemy("engels", distance=86, boss=True)
    assert [e.id for e in automatic_targets(scene(engels, enemy("far", distance=86)))] == [
        "engels"
    ]


def test_encounter_lifecycle_with_kills_and_reinforcements():
    tracker = WorldTracker()
    assert kinds(tracker.update(scene(), 0)) == ["GameStarted"]
    a, b = enemy("a", distance=8), enemy("b", distance=12)
    started = tracker.update(scene(a, b), 1)
    assert kinds(started) == ["EncounterStarted"]
    assert {e.id for e in started[0].hostiles} == {"a", "b"}
    # The same snapshot is only processed once.
    snap = scene(a.model_copy(update={"hp": 50}), b)
    tracker.update(snap, 2)
    assert tracker.update(snap, 2.1) == []
    # A vanished row is judged once it has stayed away for a moment.
    reinforced = tracker.update(scene(b, enemy("c", distance=30)), 3, frozenset({"a"}))
    assert kinds(reinforced) == ["Reinforcements"]
    assert {e.id for e in reinforced[0].hostiles} == {"c"}
    # A row with no HP left is a kill at once.
    dead = tracker.update(scene(enemy("b", hp=0, distance=12), enemy("c", distance=60)), 4)
    assert dead == [Destroyed(b)]
    killed = tracker.update(scene(), 5)
    assert killed == [Destroyed(a.model_copy(update={"hp": 50}))]
    assert tracker.in_combat
    # A full-HP creature leaving at long range simply went away.
    assert kinds(tracker.update(scene(), 7)) == []
    for now in (9, 11, 13, 15, 17, 18.9):  # its end is held back for ten seconds
        assert kinds(tracker.update(scene(), now)) == []
    ended = tracker.update(scene(), 19)
    assert kinds(ended) == ["EncounterEnded"]
    assert ended[0] == EncounterEnded(
        4, (Destroyed(b), Destroyed(a.model_copy(update={"hp": 50}))),
        left=(enemy("c", distance=60),),
    )
    assert not tracker.in_combat


def test_loading_screens_and_scene_changes_do_not_invent_kills():
    tracker = WorldTracker()
    tracker.update(scene(enemy("a", hp=10)), 0)
    loading = scene(mode="loading", player_hp=None, player_max_hp=None)
    assert tracker.update(loading, 1) == []
    reloaded = tracker.update(scene(scene="player-2"), 2)
    assert not any(isinstance(event, Destroyed) for event in reloaded)
    assert not tracker.in_combat


def test_player_health_thresholds_rearm_only_after_healing():
    tracker = WorldTracker()
    tracker.update(scene(player_hp=1000), 0)
    hurt = tracker.update(scene(player_hp=450), 1)
    assert hurt == [PlayerHurt(450, 1000, critical=False)]
    assert tracker.update(scene(player_hp=400), 2) == []
    assert tracker.update(scene(player_hp=200), 3) == [PlayerHurt(200, 1000, critical=True)]
    assert tracker.update(scene(player_hp=300), 4) == []
    assert tracker.update(scene(player_hp=240), 5) == []
    assert tracker.update(scene(player_hp=0), 6) == [PlayerDied()]
    assert tracker.update(scene(player_hp=0), 7) == []
    from neur_automata.world import Revived

    assert tracker.update(scene(player_hp=1000), 8) == [Revived("2B")]
    assert tracker.update(scene(player_hp=450), 9) == [PlayerHurt(450, 1000, critical=False)]


def test_objective_and_pod_aim_changes():
    tracker = WorldTracker()
    first = tracker.update(scene(objective="Board the flight units"), 0)
    assert first == [GameStarted("2B"), ObjectiveChanged("Board the flight units")]
    assert tracker.update(scene(objective="Board the flight units"), 1) == []
    # Pod switches settle before being reported, so a flicker stays quiet.
    assert tracker.update(scene(capabilities=SHARED), 4) == []
    assert tracker.update(scene(), 4.5) == []
    assert tracker.update(scene(capabilities=SHARED), 5) == []
    assert tracker.update(scene(capabilities=SHARED), 6.6) == [AimChanged(False)]


def test_encounter_start_counts_kills_in_the_same_snapshot():
    tracker = WorldTracker()
    passive = enemy("p", hostile=False)
    tracker.update(scene(passive, enemy("a", hostile=False)), 0)
    started = tracker.update(
        scene(enemy("p", hostile=False, hp=0), enemy("a")), 1, frozenset({"p"})
    )
    assert started == [Destroyed(passive), EncounterStarted((enemy("a"),))]
    assert tracker.update(scene(enemy("a", hostile=False)), 2) == []
    for now in range(3, 15):
        assert tracker.update(scene(enemy("a", hostile=False)), now) == []
    assert tracker.update(scene(enemy("a", hostile=False)), 15) == [
        EncounterEnded(1, (Destroyed(passive),), left=(enemy("a", hostile=False),))
    ]


def test_creatures_missing_after_an_observation_gap_are_not_kills():
    tracker = WorldTracker()
    tracker.update(scene(enemy("a", hp=10)), 0)
    assert tracker.update(scene(), 30) == []


def test_a_row_that_blinks_out_and_returns_was_not_destroyed():
    # Live: Linked-sphere rows dropped out for 0.1-1.4 s and came back with the same id.
    tracker = WorldTracker()
    sphere = enemy("s", name="Linked-sphere Type", hp=2724, max_hp=2804, distance=23)
    tracker.update(scene(sphere), 0)
    assert tracker.update(scene(), 1) == []
    assert tracker.update(scene(), 2.4) == []
    assert tracker.update(scene(sphere), 2.5) == []
    assert tracker.update(scene(), 3) == []
    assert tracker.update(scene(), 4) == []
    assert tracker.update(scene(), 5.1) == [Destroyed(sphere)]


def test_the_games_kill_record_confirms_a_kill_at_once_at_any_distance():
    tracker = WorldTracker()
    far = enemy("a", distance=70)
    tracker.update(scene(far), 0)
    gone = scene(kills=[Kill(id="a", by="neuro")])
    assert tracker.update(gone, 1, frozenset({"a"})) == [Destroyed(far, "neuro")]


def test_a_boss_that_vanishes_far_off_at_low_health_was_destroyed():
    # Live: Engels rows left at 79-91 m with 2-374 HP; the kill record came 23 s later or never.
    tracker = WorldTracker()
    engels = enemy("engels", name="Engels", hp=26327, max_hp=26327, distance=87, boss=True)
    tracker.update(scene(engels), 0)
    low = engels.model_copy(update={"hp": 13})
    assert kinds(tracker.update(scene(low), 1, frozenset({"engels"}))) == ["BossHealth"]
    assert tracker.update(scene(), 2, frozenset({"engels"})) == []
    assert tracker.update(scene(), 4) == [Destroyed(low)]
    for now in range(5, 15):
        assert tracker.update(scene(), now) == []
    assert tracker.update(scene(), 15) == [EncounterEnded(2, (Destroyed(low),))]


def test_creatures_leaving_in_a_cutscene_were_not_destroyed():
    # Live: Adam and Eve left in a cutscene at 50-80% HP and were announced as destroyed.
    tracker = WorldTracker()
    eve = enemy("eve", name="Eve", hp=19036, max_hp=24170, distance=29, boss=True)
    tracker.update(scene(eve), 0)
    tracker.update(scene(eve, mode="cutscene"), 1)
    for now in (2, 3, 4.1):
        assert tracker.update(scene(mode="cutscene"), now) == []
    # What comes after a cutscene is another fight, so nothing is held back in one.
    assert tracker.update(scene(mode="cutscene"), 5) == []
    assert tracker.update(scene(mode="cutscene"), 5.1) == [EncounterEnded(2, left=(eve,))]


def test_a_pause_freezes_the_fight():
    # Live: a pause emptied the enemy list, ended the Engels fight and replayed "Combat!".
    tracker = WorldTracker()
    engels = enemy("engels", name="Engels", hp=17929, max_hp=26327, distance=82, boss=True)
    tracker.update(scene(engels), 0)
    assert tracker.update(scene(), 1) == []
    for now in range(2, 41):
        assert tracker.update(scene(mode="paused"), now) == []
    # Only unpaused play counts toward the calm that ends a fight.
    assert tracker.update(scene(), 41) == []
    assert tracker.update(scene(), 41.9) == []
    assert tracker.update(scene(engels), 42) == []
    assert tracker.in_combat


def test_game_start_is_announced_once_per_game_process():
    tracker = WorldTracker()
    assert tracker.update(scene(mode="loading", player_hp=None, player_max_hp=None), 0) == []
    assert tracker.update(scene(), 1) == [GameStarted("2B")]
    assert tracker.update(scene(scene="respawned"), 2) == []
    assert tracker.update(scene(session="game-2", player="A2"), 3) == [GameStarted("A2")]


def test_areas_are_named_from_the_game_code_and_announced_once_settled():
    from neur_automata.world import AreaChanged, location_of

    assert location_of(scene(area=160)) == "Resistance Camp"
    assert location_of(scene(area=999)) == ""
    assert location_of(scene(area=None, location="Simulator")) == "Simulator"
    tracker = WorldTracker()
    assert tracker.update(scene(area=10), 0) == [GameStarted("2B", "City Ruins")]
    assert tracker.update(scene(area=0), 1) == []  # another City Ruins code
    assert tracker.update(scene(area=160), 2) == []
    assert tracker.update(scene(area=0), 3) == []  # a boundary flicker resets the wait
    assert tracker.update(scene(area=160), 4) == []
    assert tracker.update(scene(area=160), 6) == []
    assert tracker.update(scene(area=160), 7.1) == [AreaChanged("Resistance Camp")]
    assert tracker.update(scene(area=-1), 20) == []
    assert tracker.location == "Resistance Camp"


def test_flight_and_hacking_sections_are_reported_after_settling():
    tracker = WorldTracker()
    tracker.update(scene(), 0)
    assert tracker.update(scene(mode="flight"), 1) == []
    assert tracker.update(scene(mode="paused"), 1.5) == []  # pausing mid-flight is no change
    assert tracker.update(scene(mode="flight"), 2.1) == [ModeChanged("flight", True)]
    assert tracker.update(scene(mode="hacking"), 3) == []
    assert tracker.update(scene(mode="hacking"), 4.1) == [
        ModeChanged("flight", False), ModeChanged("hacking", True)
    ]
    assert tracker.update(scene(), 5) == []
    assert tracker.update(scene(), 6.2) == [ModeChanged("hacking", False)]


def test_a_flight_section_tracks_its_own_fight():
    from neur_automata.world import BossHealth, Reinforcements

    tracker = WorldTracker()
    tracker.update(scene(enemy("s")), 0)
    # Boarding ends the ground fight quietly; its rows are not kills.
    assert tracker.update(scene(mode="flight"), 1) == []
    assert tracker.update(scene(mode="flight"), 2.1) == [ModeChanged("flight", True)]
    engels = enemy("e", name="Engels", hp=29923, max_hp=29923, distance=198, boss=True)
    assert tracker.update(scene(engels, mode="flight"), 3) == [EncounterStarted((engels,))]
    flyer = enemy("f", name="Medium Flyer/Small Flyer", distance=120)
    assert tracker.update(scene(engels, flyer, mode="flight"), 4) == [Reinforcements((flyer,))]
    low = engels.model_copy(update={"hp": 46, "distance": 95})
    assert tracker.update(scene(low, mode="flight"), 5) == [BossHealth(low, 25)]
    assert tracker.update(scene(mode="flight"), 6) == []
    # The flyer flew off at full health; the boss went down far off.
    assert tracker.update(scene(mode="flight"), 7) == []
    assert tracker.update(scene(mode="flight"), 8) == [Destroyed(low)]
    for now in range(9, 19):
        assert tracker.update(scene(mode="flight"), now) == []
    assert tracker.update(scene(mode="flight"), 19) == [
        EncounterEnded(3, (Destroyed(low),), left=(flyer,))
    ]
    # Landing starts the ground picture afresh once the switch is confirmed.
    stubby = enemy("s2")
    assert tracker.update(scene(stubby), 20) == []
    assert tracker.update(scene(stubby), 21.1) == [
        ModeChanged("flight", False), EncounterStarted((stubby,))
    ]


def test_a_death_in_a_flight_section_and_play_elsewhere_is_no_landing():
    tracker = WorldTracker()
    for mode, now in (("flight", 0), ("flight", 2), ("dead", 3), ("cutscene", 9)):
        tracker.update(scene(mode=mode, player_hp=0 if mode == "dead" else 1000), now)
    [back] = tracker.update(scene(), 60)
    assert isinstance(back, Revived)
    assert tracker.update(scene(), 62) == []


def test_a_cutscene_inside_a_flight_section_does_not_end_it():
    tracker = WorldTracker()
    tracker.update(scene(), 0)
    tracker.update(scene(mode="flight"), 1)
    assert tracker.update(scene(mode="flight"), 2.1) == [ModeChanged("flight", True)]
    assert tracker.update(scene(mode="cutscene"), 3) == []
    assert tracker.update(scene(mode="cutscene"), 6) == []
    assert tracker.update(scene(mode="flight"), 7) == []


def test_a_pause_inside_a_flight_fight_does_not_restart_it():
    tracker = WorldTracker()
    tracker.update(scene(), 0)
    tracker.update(scene(mode="flight"), 1)
    assert tracker.update(scene(mode="flight"), 2.1) == [ModeChanged("flight", True)]
    engels = enemy("e", name="Engels", hp=29923, max_hp=29923, distance=198, boss=True)
    assert tracker.update(scene(engels, mode="flight"), 3) == [EncounterStarted((engels,))]
    assert tracker.update(scene(engels, mode="paused"), 4) == []
    assert tracker.update(scene(engels, mode="paused"), 9) == []
    assert tracker.update(scene(engels, mode="flight"), 10) == []


def test_a_boss_that_the_game_replaces_in_its_fight_stays_the_same_one():
    def simone(identifier, hp, **fields):
        return enemy(identifier, name="Simone", level=15, hp=hp, max_hp=30000, boss=True, **fields)

    tracker = WorldTracker()
    first = simone("e-1", 18000)
    tracker.update(scene(simone("e-1", 30000)), 0)
    assert tracker.update(scene(first), 1) == [BossHealth(first, 75)]
    # As after a hack: at full health again, and not yet marked as a boss.
    second = simone("e-2", 30000).model_copy(update={"boss": False})
    assert tracker.update(scene(second), 2) == []
    # As in a cutscene, with helpers at her side.
    third, helper = simone("e-3", 15000), enemy("m")
    assert tracker.update(scene(third, helper, mode="cutscene"), 3) == [
        BossHealth(third, 50), Reinforcements((helper,))]
    assert tracker.aliases.alias(third) == "simone-1"
    assert tracker.aliases.candidates("simone-1") == ["e-3"]
    # Another machine of the same kind beside her is one more.
    twin = simone("e-4", 30000)
    assert tracker.update(scene(third, helper, twin), 4) == [BossAppeared(twin)]
    assert tracker.aliases.alias(twin) == "simone-2"


def test_boss_health_milestones_are_announced_once_each():
    from neur_automata.world import BossHealth

    tracker = WorldTracker()
    boss = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000)
    tracker.update(scene(boss), 0)
    assert not any(isinstance(e, BossHealth) for e in tracker.update(scene(
        boss.model_copy(update={"hp": 16000})), 1))
    marks = tracker.update(scene(boss.model_copy(update={"hp": 14000})), 1.5)
    assert [e.percent for e in marks if isinstance(e, BossHealth)] == [75]
    marks = tracker.update(scene(boss.model_copy(update={"hp": 4000})), 2)
    assert [e.percent for e in marks if isinstance(e, BossHealth)] == [25]
    assert tracker.update(scene(boss.model_copy(update={"hp": 3900})), 3) == []
    assert tracker.update(scene(boss.model_copy(update={"hp": 1500})), 4) == []
    small = enemy("small", hp=10, max_hp=400)
    assert not any(isinstance(e, BossHealth) for e in tracker.update(scene(small), 5))


def test_game_start_is_announced_even_when_play_opens_with_a_cutscene():
    tracker = WorldTracker()
    events = tracker.update(scene(mode="cutscene", area=105), 0)
    assert events == [GameStarted("2B", "Abandoned Factory")]


def test_pod_switches_are_reported_once_settled():
    from neur_automata.world import PodSwitched

    tracker = WorldTracker()
    tracker.update(scene(pod="A"), 0)
    assert tracker.update(scene(pod="B"), 1) == []
    assert tracker.update(scene(pod="A"), 1.5) == []  # cycling past B
    assert tracker.update(scene(pod="C"), 2) == []
    assert tracker.update(scene(pod="C"), 3.6) == [PodSwitched("C")]


def test_return_after_death_is_announced_once():
    from neur_automata.world import Revived

    tracker = WorldTracker()
    tracker.update(scene(area=0), 0)
    assert tracker.update(scene(player_hp=0, mode="dead"), 1) == [PlayerDied()]
    assert tracker.update(scene(mode="loading", player_hp=None, player_max_hp=None), 2) == []
    # The game has the new HP long before it has loaded.
    assert tracker.update(scene(scene="player-2", area=160, mode="loading"), 3) == []
    back = tracker.update(scene(scene="player-2", area=160), 3.5)
    assert Revived("2B", "Resistance Camp") in back
    assert not any(isinstance(e, Revived) for e in tracker.update(scene(scene="player-2"), 4))


def test_a_new_character_or_game_is_announced_without_a_pod_switch():
    from neur_automata.world import PodSwitched, Revived

    tracker = WorldTracker()
    assert tracker.update(scene(player="A2", pod="B"), 0) == [GameStarted("A2")]
    # Chapter select into 9S with Pod A: a new start, not a switch. The load
    # already shows 9S (live: player and HP appear while still loading).
    tracker.update(scene(player="9S", pod="A", mode="loading"), 0.5)
    events = tracker.update(scene(player="9S", pod="A"), 1)
    assert isinstance(events[0], GameStarted) and events[0].player == "9S" and events[0].switched
    assert not [e for e in tracker.update(scene(player="9S", pod="A"), 3)
                if isinstance(e, PodSwitched)]
    # Restarting the game on another Pod is not a switch either.
    tracker.update(scene(player="9S", pod="C", session="game-2"), 4)
    assert not [e for e in tracker.update(scene(player="9S", pod="C", session="game-2"), 6)
                if isinstance(e, PodSwitched)]
    # A death followed by a retry inside a flight section still says she's back.
    tracker.update(scene(player="9S", session="game-2", player_hp=0), 7)
    events = tracker.update(scene(player="9S", session="game-2", mode="flight"), 8)
    assert Revived("9S") in events


def steered(identifier="m", **fields):
    values = dict(id=identifier, name="Small Biped", level=12, hp=3200, max_hp=3200)
    return HackedMachine(**{**values, **fields})


def watch(tracker, start, end, *rows, **fields):
    """The events of a snapshot each half second, without what `start` itself leaves open."""
    return [event for tick in range(int(start * 2), int(end * 2))
            for event in tracker.update(scene(*rows, player="9S", **fields), tick / 2)]


def test_remote_control_is_a_section_of_its_own():
    tracker = WorldTracker()
    watch(tracker, 0, 2)
    assert ModeChanged("hacking", entered=True) in watch(tracker, 2, 5, mode="hacking")
    machine = steered()
    assert watch(tracker, 5, 9, mode="controlling", controlled=machine) == [
        ModeChanged("hacking", entered=False), RemoteControl(machine, entered=True)
    ]
    spent = steered(hp=0)
    assert watch(tracker, 9, 10, mode="controlling", controlled=spent) == []
    assert watch(tracker, 10, 13) == [RemoteControl(spent, entered=False)]


def test_what_came_of_a_hack_is_told_in_place_of_its_end_and_once():
    tracker = WorldTracker()
    target = enemy("a", distance=5)
    watch(tracker, 0, 2, target)
    watch(tracker, 2, 5, target, mode="hacking")
    hack = Hack(id=1, machine="a", outcome="failed")
    assert watch(tracker, 5, 8, target, hack=hack) == [HackEnded(hack, target)]
    # A hack that was left has no result.
    assert ModeChanged("hacking", entered=True) in watch(tracker, 8, 11, target, mode="hacking")
    assert watch(tracker, 11, 14, target) == [ModeChanged("hacking", entered=False)]


def test_a_machine_that_a_hack_blew_up_is_the_humans_kill():
    tracker = WorldTracker()
    a, b = enemy("a", distance=5), enemy("b", distance=8)
    watch(tracker, 0, 2, a, b)
    watch(tracker, 2, 5, a, b, mode="hacking")
    hack = Hack(id=1, machine="a", outcome="detonated", destroyed=True)
    # Its row is gone by then, and the name comes from the time before.
    seen = watch(tracker, 5, 8, b, hack=hack)
    assert HackEnded(hack, a) in seen
    assert [e for e in seen if isinstance(e, Destroyed)] == [Destroyed(a, "human")]


def test_a_failed_hack_from_a_steered_machine_leaves_it_under_control():
    tracker = WorldTracker()
    first, second = steered("one"), steered("two")
    watch(tracker, 0, 2)
    watch(tracker, 2, 5, mode="controlling", controlled=first)
    # The end of the control is not told when the next hack starts.
    assert watch(tracker, 5, 8, mode="hacking") == [ModeChanged("hacking", entered=True)]
    assert watch(tracker, 8, 11, mode="controlling", controlled=first) == [
        ModeChanged("hacking", entered=False)]
    watch(tracker, 11, 14, mode="hacking")
    assert watch(tracker, 14, 17, mode="controlling", controlled=second) == [
        ModeChanged("hacking", entered=False), RemoteControl(second, entered=True)]


def test_a_fight_goes_on_under_remote_control():
    tracker = WorldTracker()
    a, b = enemy("a", distance=5), enemy("b", distance=8)
    watch(tracker, 0, 3, a, b)
    watch(tracker, 3, 6, a, b, mode="hacking")
    mine = a.model_copy(update={"ally": True, "hostile": False, "distance": 0.0})
    fields = dict(mode="controlling", controlled=steered("a"))
    assert not any(isinstance(e, EncounterStarted)
                   for e in watch(tracker, 6, 9, mine, b, **fields))
    # Its row leaves the snapshot, as when a machine is destroyed.
    seen = watch(tracker, 9, 23, mine, **fields)
    assert [e.enemy.id for e in seen if isinstance(e, Destroyed)] == ["b"]
    ended = [e for e in seen if isinstance(e, EncounterEnded)]
    assert len(ended) == 1 and [kill.enemy.id for kill in ended[0].kills] == ["b"]


def test_leaving_hacking_is_announced_before_the_fight_it_returns_to():
    tracker = WorldTracker()
    tracker.update(scene(player="9S"), 0)
    tracker.update(scene(player="9S", mode="hacking"), 1)
    entered = tracker.update(scene(player="9S", mode="hacking"), 2.1)
    assert ModeChanged("hacking", entered=True) in entered
    biped = enemy("b", name="Small Biped", distance=5)
    events = []
    for now in (3, 3.5, 4.2, 4.6):
        events += tracker.update(scene(biped, player="9S"), now)
    kinds = [type(e).__name__ for e in events]
    assert "ModeChanged" in kinds and "EncounterStarted" in kinds
    assert kinds.index("ModeChanged") < kinds.index("EncounterStarted")


def test_a_fight_goes_on_after_hacking():
    tracker = WorldTracker()
    a, b = enemy("a", distance=5), enemy("b", distance=8)
    events = [tracker.update(scene(a, b, player="9S"), now) for now in range(3)]
    assert EncounterStarted((a, b)) in events[0]
    for now in range(3, 23):
        tracker.update(scene(a, b, player="9S", mode="hacking", player_hp=700), now)
    # The hacked one is destroyed when play goes on.
    fallen = a.model_copy(update={"hp": 0})
    after = [e for now in range(23, 27)
             for e in tracker.update(scene(fallen, b, player="9S", player_hp=700), now)]
    assert not any(isinstance(e, EncounterStarted) for e in after)
    assert [e.enemy.id for e in after if isinstance(e, Destroyed)] == ["a"]
    ended = [e for now in range(27, 41)
             for e in tracker.update(scene(player="9S", player_hp=700), now)
             if isinstance(e, EncounterEnded)]
    assert len(ended) == 1 and ended[0].damage == 0 and ended[0].seconds < 12


def test_the_games_boss_bar_marks_a_notable_enemy_whatever_its_hp():
    from neur_automata.world import notable

    assert notable(enemy("ko-shi", hp=900, max_hp=900, boss=True))
    assert not notable(enemy("stubby", hp=900, max_hp=900))
    assert notable(enemy("goliath", hp=20000, max_hp=20000))


def test_location_comes_from_the_room_with_area_detail_inside_it():
    from neur_automata.world import location_of

    def where(room, area):
        return location_of(scene(room=room, area=area))

    # Chapter Select into the Forest leaves area code 0 behind; the room knows better.
    assert where(0x160, 0) == "Forest Zone"
    # The area code adds detail when it belongs to the same region.
    assert where(0x160, 85) == "Forest Castle"
    assert where(0x110, 160) == "Resistance Camp"
    # A single-place room beats the surrounding region's area name.
    assert where(0x110, 10) == "Resistance Camp"
    assert where(0x550, 155) == "The Bunker"
    assert where(0x5A1, 95) == "Resource Unit (Flooded City)"
    # A stale area from another region is ignored.
    assert where(0x150, 160) == "Desert Zone"
    # Without a room, the old area-code behaviour stays: 0 names nothing.
    assert where(None, 0) == ""
    assert where(None, 60) == "Amusement Park"
    assert where(0x5AB, 155) == "The Bunker"


def test_a_hurt_announcement_credits_only_a_recent_hit():
    from neur_automata.models import LastHit
    from neur_automata.world import PlayerHurt, WorldTracker

    tracker = WorldTracker()
    biped = enemy("b", name="Medium Biped")
    tracker.update(scene(biped, last_hit=LastHit(seq=0)), 0)
    tracker.update(scene(biped, last_hit=LastHit(seq=1, by="b"), player_hp=900), 1)
    # Hurt much later by something unseen (a fall, or a sniper beyond range).
    events = tracker.update(scene(biped, last_hit=LastHit(seq=1, by="b"), player_hp=450), 10)
    [hurt] = [e for e in events if isinstance(e, PlayerHurt)]
    assert hurt.by is None
    events = tracker.update(scene(biped, last_hit=LastHit(seq=2, by="b"), player_hp=200), 11)
    [danger] = [e for e in events if isinstance(e, PlayerHurt)]
    assert danger.critical and danger.by.id == "b"


def test_a_hit_counter_that_changes_across_a_load_is_not_a_hit():
    from neur_automata.models import LastHit
    from neur_automata.world import PlayerHurt, WorldTracker

    tracker = WorldTracker()
    biped = enemy("b", name="Medium Biped")
    tracker.update(scene(biped, last_hit=LastHit(seq=7)), 0)
    tracker.update(scene(mode="loading", player_hp=None, player_max_hp=None), 1)
    # The loaded player struct counts from elsewhere; the HP drop is the save's.
    events = tracker.update(scene(biped, last_hit=LastHit(seq=0, by="b"), player_hp=450), 2)
    [hurt] = [e for e in events if isinstance(e, PlayerHurt)]
    assert hurt.by is None


def test_a_boss_under_the_boss_bar_is_hostile_before_its_ai_engages():
    from neur_automata.world import hostile

    assert hostile(enemy("engels", hostile=None, boss=True))
    assert hostile(enemy("passive-boss", hostile=False, boss=True))
    assert not hostile(enemy("ally-boss", hostile=False, boss=True, ally=True))


def test_two_quest_windows_redrawing_the_same_notice_tell_it_once():
    from neur_automata.world import QuestNotice, WorldTracker

    tracker = WorldTracker()
    seen = []
    for t in range(20):
        # Each redraw of the center message and the quest log gets a fresh id.
        quests = [Notice(id=f"qst-{2 * t}", text='"Amusement Park Rescue" updated!'),
                  Notice(id=f"qst-{2 * t + 1}", text='"Jean-Paul\'s Pod" accepted.')]
        seen += [e for e in tracker.update(scene(quests=quests), t / 10)
                 if isinstance(e, QuestNotice)]
    assert seen == [QuestNotice("updated", "Amusement Park Rescue"),
                    QuestNotice("accepted", "Jean-Paul's Pod")]


@pytest.mark.parametrize(("first", "second", "told"), [
    (("updated!", "accepted."), (), ["accepted"]),
    (("updated!", "complete."), (), ["complete"]),
    (("complete.",), ("updated!",), ["complete"]),
    (("accepted.",), ("updated!",), ["accepted"]),
    (("updated!",), ("complete.",), ["complete"]),
])
async def test_an_update_beside_the_start_or_the_end_of_a_quest_is_not_told(first, second, told):
    bridge = Bridge()
    notices = []
    await bridge.step(0)
    for at, words in enumerate((first, second), 1):
        notices += [Notice(id=f"qst-{at}{n}", text=f'"Lost Girl" {w}') for n, w in enumerate(words)]
        await bridge.step(at / 10, quests=list(notices))
    for at in range(1, 40):
        await bridge.step(at, quests=notices)
    text = " ".join(text for text, _ in bridge.sent() if "Lost Girl" in text)
    assert [word for word in ("accepted", "updated", "complete") if word in text] == told
    assert text.count("Lost Girl") == 1


def loading(**fields):
    return scene(mode="loading", player_hp=None, player_max_hp=None, **fields)


def test_a_fast_travel_names_the_access_point_once_and_no_area_change_follows():
    from neur_automata.world import FastTravelled

    tracker = WorldTracker()
    assert tracker.update(scene(area=10), 0) == [GameStarted("2B", "City Ruins")]
    assert tracker.update(loading(area=10, fast_travel="ft_RC"), 1) == []
    assert tracker.update(loading(area=10, fast_travel="ft_RC"), 2) == []
    arrived = tracker.update(scene(scene="player-2", area=160), 3)
    assert arrived == [FastTravelled("Resistance Camp")]
    for second in (4, 6.5, 10):
        assert tracker.update(scene(scene="player-2", area=160), second) == []


def test_a_fast_travel_to_an_unknown_id_names_where_the_player_landed():
    from neur_automata.world import FastTravelled

    tracker = WorldTracker()
    tracker.update(scene(area=10), 0)
    tracker.update(loading(fast_travel="ft_XX"), 1)
    assert tracker.update(scene(area=160), 2) == [FastTravelled("Resistance Camp")]
    tracker.update(loading(fast_travel="ft_XX"), 3)
    assert tracker.update(scene(area=None), 4) == [FastTravelled("")]


def test_pascals_village_stays_unnamed_until_the_game_names_it():
    from neur_automata.world import AreaChanged, FastTravelled, location_of

    assert location_of(scene(room=0x140, area=165)) == "an unnamed village"
    assert location_of(scene(room=0x140, area=165, pascal_named=False)) == "an unnamed village"
    assert location_of(scene(room=0x140, area=165, pascal_named=True)) == "Pascal's Village"
    assert location_of(scene(area=165, pascal_named=None)) == "an unnamed village"
    assert location_of(scene(room=0x110, area=160)) == "Resistance Camp"

    for named, place in ((None, "an unnamed village"), (False, "an unnamed village"),
                         (True, "Pascal's Village")):
        tracker = WorldTracker()
        tracker.update(scene(area=10, pascal_named=named), 0)
        tracker.update(loading(fast_travel="ft_PV", pascal_named=named), 1)
        arrived = tracker.update(scene(room=0x140, area=165, pascal_named=named), 2)
        assert arrived == [FastTravelled(place)]

        tracker = WorldTracker()
        tracker.update(scene(room=0x100, area=10, pascal_named=named), 0)
        for second in (1, 2):
            assert tracker.update(scene(room=0x140, area=165, pascal_named=named), second) == []
        assert tracker.update(scene(room=0x140, area=165, pascal_named=named), 4.1) == [
            AreaChanged(place)
        ]


def test_a_destination_outside_a_load_or_an_ordinary_load_is_no_fast_travel():
    tracker = WorldTracker()
    tracker.update(scene(area=10), 0)
    assert tracker.update(scene(area=10, fast_travel="ft_RC"), 1) == []
    assert tracker.update(scene(area=10), 2) == []
    assert tracker.update(loading(area=10), 3) == []
    assert tracker.update(scene(area=10), 4) == []


def test_the_boss_bar_going_up_mid_fight_is_one_event_and_no_reinforcement():
    from neur_automata.world import BossAppeared, Reinforcements

    tracker = WorldTracker()
    eve, late = enemy("eve", name="Eve"), enemy("late", boss=True)
    tracker.update(scene(eve), 0)
    crowned = eve.model_copy(update={"boss": True})
    assert tracker.update(scene(crowned), 1) == [BossAppeared(crowned)]
    assert tracker.update(scene(eve), 2) == []
    assert tracker.update(scene(crowned, late, enemy("c")), 3) == [
        BossAppeared(late), Reinforcements((enemy("c"),))
    ]


def test_a_fight_adds_up_the_damage_and_leaves_healing_out():
    tracker = WorldTracker()
    foe = enemy("a", distance=60)
    tracker.update(scene(), 0)
    for now, hp in ((1, 900), (2, 500), (3, 1000), (4, 950)):
        tracker.update(scene(foe, player_hp=hp), now)
    ended = [e for now in range(5, 19) for e in tracker.update(scene(player_hp=950), now)]
    assert ended == [EncounterEnded(4, (), 100 + 400 + 50, left=(foe,))]


def test_a_death_ends_the_fight_without_an_end_line():
    tracker = WorldTracker()
    foe = enemy("a")
    tracker.update(scene(foe), 0)
    assert tracker.in_combat
    died = tracker.update(scene(foe, player_hp=0, mode="dead"), 1)
    assert died == [PlayerDied(fight=EncounterEnded(0, left=(foe,)))] and not tracker.in_combat
    # The scene plays on around the body until the reload.
    after = [e for now in range(2, 9) for e in tracker.update(scene(player_hp=0, mode="dead"), now)]
    assert after == [] and not tracker.in_combat
    # Back in the same scene: a new fight, which lost no HP yet.
    back = tracker.update(scene(foe, player_hp=600), 9)
    assert back == [Revived("2B", ""), EncounterStarted((foe,))]
    ended = [e for now in range(10, 24) for e in tracker.update(scene(player_hp=600), now)]
    assert (ended[-1].seconds, ended[-1].damage) == (1, 0)


def test_what_hacking_cost_is_not_damage_of_the_next_fight():
    tracker = WorldTracker()
    for now in range(3):
        tracker.update(scene(mode="hacking" if now else "world"), now)
    tracker.update(scene(mode="hacking", player_hp=0), 3)
    # The fight is there as soon as the hacking is over.
    for now in range(4, 7):
        tracker.update(scene(enemy("a"), player_hp=600), now)
    assert tracker.in_combat and tracker.damage == 0


def test_a_boss_that_takes_a_dead_ones_id_after_a_reload_is_told_from_the_start():
    tracker = WorldTracker()
    boss = enemy("boss", hp=20000, max_hp=20000, boss=True)
    low, half = (boss.model_copy(update={"hp": hp}) for hp in (4000, 9000))
    tracker.update(scene(boss), 0)
    assert tracker.update(scene(low), 1) == [BossHealth(low, 25)]
    tracker.update(scene(boss, scene="player-2"), 2)
    assert tracker.update(scene(half, scene="player-2"), 3) == [BossHealth(half, 50)]


def test_the_health_of_a_strong_hostile_out_of_range_is_not_news():
    tracker = WorldTracker()
    tank = enemy("tank", hp=20000, max_hp=20000, distance=90)
    tracker.update(scene(tank), 0)
    assert tracker.update(scene(tank.model_copy(update={"hp": 4000})), 1) == []
    near = tank.model_copy(update={"hp": 4000, "distance": 20.0})
    assert BossHealth(near, 25) in tracker.update(scene(near), 2)


def test_a_new_game_process_does_not_finish_the_old_ones_hacking():
    tracker = WorldTracker()
    for now in (0, 1, 2, 3):
        tracker.update(scene(mode="hacking"), now)
    assert tracker.special_mode == "hacking"
    seen = [e for now in range(4, 9) for e in tracker.update(scene(session="game-2"), now)]
    assert "ModeChanged" not in kinds(seen)


def test_play_time_stands_still_outside_play_and_while_nobody_watches():
    tracker = WorldTracker()
    for now, mode in enumerate(("world", "world", "paused", "paused", "menu", "cutscene",
                                "loading", "flight", "flight")):
        tracker.update(scene(mode=mode), now)
    assert tracker.played == 2
    tracker.update(scene(mode="flight"), 100)
    assert tracker.played == 2
