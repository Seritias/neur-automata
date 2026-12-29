import pytest
from helpers import enemy, scene

from neur_automata.models import Capabilities, Hack, HackedMachine, Kill
from neur_automata.world import (
    Aliases,
    Bodies,
    BossAppeared,
    BossHealth,
    BossRecovered,
    Destroyed,
    EncounterEnded,
    EncounterStarted,
    HackEnded,
    ModeChanged,
    Pauses,
    PlayerDied,
    PlayerHurt,
    Reinforcements,
    RemoteControl,
    Revived,
    Riders,
    WorldTracker,
    automatic_targets,
    hostile,
    hostiles,
    with_next_machine,
    with_one_body_each,
)


def kinds(events):
    return [type(event).__name__ for event in events]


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


def test_a_distant_animal_starts_no_fight_until_it_charges():
    # Live: a moose 66 m away stood squared up for minutes, and the Laser was spent on it.
    far = enemy("m", name="Moose", kind="wildlife", hostile=True, distance=66)
    assert not hostile(far)
    assert "EncounterStarted" not in kinds(WorldTracker().update(scene(far), 0))
    assert hostile(far.model_copy(update={"attacking_player": True}))
    assert hostile(far.model_copy(update={"distance": 15}))


def test_a_machine_stays_hostile_while_its_fight_with_somebody_else_pauses():
    # Live: escorted machines were attacked, and the game called the attackers idle for seconds.
    pauses = Pauses()

    def fair(now, **fields):
        return hostiles(pauses.bridge(scene(enemy("m", **fields)), now))

    quiet = {"hostile": None, "attacking_player": False}
    assert not fair(0, **quiet)
    assert fair(1, hostile=True, attacking_player=False)
    assert fair(9, **quiet)
    assert not fair(12, **quiet)
    # One that the game has made peaceful is so at once, and stays so.
    assert fair(13, hostile=True)
    assert not fair(14, hostile=False)
    assert not fair(15, **quiet)


def test_a_paused_fight_is_still_on_after_a_menu_or_a_hack():
    pauses, quiet = Pauses(), enemy("m", hostile=None, attacking_player=False)
    pauses.bridge(scene(enemy("m")), 0)
    assert hostiles(pauses.bridge(scene(quiet, mode="menu"), 20))
    for now in (21, 49):
        pauses.bridge(scene(mode="hacking"), now)  # the game lists no machine then
    assert hostiles(pauses.bridge(scene(quiet), 50))
    assert not hostiles(pauses.bridge(scene(quiet), 60))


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
    assert ended == [EncounterEnded(11, player="2B", left=(hidden,))]
    assert [e.id for e in hostiles(scene(hidden))] == ["a"]  # a valid target all the same
    # Coming into sight again starts no fight, and neither does a machine found damaged.
    again = hidden.model_copy(update={"visible": True})
    assert tracker.update(scene(again, calm.model_copy(update={"id": "b", "hp": 9})), 25) == []
    hit = again.model_copy(update={"hp": 290})
    assert tracker.update(scene(hit), 26) == [EncounterStarted((hit,))]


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
    # One that vanished without a kill record was not destroyed as far as anybody knows.
    reinforced = tracker.update(scene(b, enemy("c", distance=30)), 3, frozenset({"a"}))
    assert kinds(reinforced) == ["Reinforcements"]
    assert {e.id for e in reinforced[0].hostiles} == {"c"}
    # A row with no HP left is a kill at once.
    dead = tracker.update(scene(enemy("b", hp=0, distance=12), enemy("c", distance=60)), 4)
    assert dead == [Destroyed(b)]
    assert tracker.update(scene(), 5) == []
    assert tracker.in_combat
    # A full-HP creature leaving at long range simply went away.
    assert kinds(tracker.update(scene(), 7)) == []
    for now in (9, 11, 13, 15, 17, 18.9):  # its end is held back for ten seconds
        assert kinds(tracker.update(scene(), now)) == []
    ended = tracker.update(scene(), 19)
    assert kinds(ended) == ["EncounterEnded"]
    assert ended[0] == EncounterEnded(
        4, (Destroyed(b),),
        player="2B", left=(enemy("c", distance=60),),
    )
    assert not tracker.in_combat


@pytest.mark.parametrize("last, after, destroyed", [
    # Nine of them at full HP went at a cut to the other android.
    (dict(hp=400), dict(player="9S", mode="cutscene"), False),
    (dict(hp=400), {}, False),
    # The game joins two bosses at 1% of their HP, in a cutscene.
    (dict(hp=636, max_hp=63629, boss=True), dict(mode="cutscene"), False),
    # It takes Engels away with a little left.
    (dict(hp=46, max_hp=29923, boss=True), {}, True),
    # A flyer that is about to fall.
    (dict(hp=1), {}, True),
    # There are no kill records of animals.
    (dict(hp=70, kind="wildlife"), {}, True),
])
def test_what_vanishes_without_a_kill_record_is_destroyed_only_at_its_end(
    last, after, destroyed,
):
    tracker = WorldTracker()
    foe = enemy("a", **{"distance": 10, **last})
    tracker.update(scene(foe.model_copy(update={"hp": foe.max_hp}), enemy("b")), 0)
    tracker.update(scene(foe, enemy("b")), 0.5)
    events = [e for now in range(1, 6) for e in tracker.update(scene(enemy("b"), **after), now)]
    assert (Destroyed(foe) in events) is destroyed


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
        EncounterEnded(1, (Destroyed(passive),), "2B", left=(enemy("a", hostile=False),))
    ]


def test_a_boss_that_the_game_replaces_in_its_fight_stays_the_same_one():
    def simone(identifier, hp, **fields):
        return enemy(identifier, name="Simone", level=15, hp=hp, max_hp=30000, boss=True, **fields)

    tracker, bodies = WorldTracker(), Bodies()

    def update(now, *enemies, **fields):
        return tracker.update(bodies.follow(scene(*enemies, **fields), now), now)

    first = simone("e-1", 18000)
    update(0, simone("e-1", 30000))
    assert update(1, first) == [BossHealth(first, 75)]
    # As after a hack: at full health again, and not yet marked as a boss.
    second = simone("e-2", 30000)
    assert update(2, second.model_copy(update={"boss": False})) == []
    [back] = update(2.5, second)
    assert isinstance(back, BossRecovered) and (back.enemy.hp, back.percent) == (30000, 75)
    # As in a cutscene, with helpers at her side.
    third, helper = simone("e-3", 15000), enemy("m")
    assert update(3, third, helper, mode="cutscene") == [
        BossHealth(simone("e-1", 15000, new_body=True), 50), Reinforcements((helper,))]
    assert tracker.aliases.candidates("simone-1") == ["e-1"] and bodies.of("e-1") == "e-3"
    # Another machine of the same kind beside her is one more.
    twin = simone("e-4", 30000)
    assert update(4, third, helper, twin) == [BossAppeared(twin)]
    assert tracker.aliases.alias(twin) == "simone-2"


def test_a_boss_that_gets_up_again_and_changes_bodies_in_cutscenes_is_one_fight():
    def adam(identifier, hp, **fields):
        return enemy(identifier, name="Adam", level=25, hp=hp, max_hp=27249, boss=True, **fields)

    def waiting(identifier, hp):  # as the game places the next body
        return adam(identifier, hp, hostile=None, attacking_player=None,
                    visible=None).model_copy(update={"boss": False})

    tracker, bodies = WorldTracker(), Bodies()
    seen = []

    def play(now, *enemies, mode="world"):
        snapshot = bodies.follow(with_one_body_each(scene(*enemies, mode=mode)), now)
        seen.extend(tracker.update(snapshot, now))

    play(0, adam("e-1", 27249))
    play(1, adam("e-1", 6000))
    for now in range(2, 9):
        play(now, adam("e-1", 1, shielded=True))  # down, and not dead
    play(9, adam("e-1", 27249))
    play(10, adam("e-1", 13000))
    for now in range(11, 46):  # the scene takes its time
        play(now, waiting("e-2", 27249), mode="cutscene")
    play(46, adam("e-2", 27249))
    play(47, adam("e-2", 2912))
    play(48, adam("e-2", 2912), waiting("e-3", 27249), mode="cutscene")
    play(49, adam("e-2", 2912), waiting("e-3", 13625), mode="cutscene")
    play(50, waiting("e-3", 13625), mode="cutscene")
    play(51, adam("e-3", 13625))
    play(52, adam("e-3", 6245))
    play(53, adam("e-3", 1, shielded=True))
    play(54)  # his body can go just before the scene
    play(55, mode="cutscene")
    play(56.5, mode="cutscene")
    play(56.9, waiting("e-4", 27249), mode="cutscene")
    old = adam("e-4", 9077, lockable=False, visible=False)
    play(60, adam("e-4", 27249))
    play(61, adam("e-4", 9077))
    play(62, old, waiting("e-5", 27249), mode="cutscene")
    play(63, old, adam("e-5", 27249))  # and an old body can stay
    play(64, old, adam("e-5", 1, shielded=True, lockable=False, visible=None))
    play(65, old, adam("e-5", 27249))
    down, up = BossHealth, BossRecovered
    assert [(type(e), e.enemy.id, e.percent) for e in seen[2:]] == [
        (kind, "e-1", percent) for percent in (25, 50, 25, 25, 50, 25) for kind in (down, up)]
    assert bodies.of("e-1") == "e-5"
    twins = scene(adam("a", 27249), adam("b", 900, visible=False))
    assert with_one_body_each(twins) == twins


def test_a_strong_one_that_is_destroyed_out_of_range_is_not_told_as_alive():
    # Live: a segment of a long boss went over 80 m away and was broken when it came back.
    boss = enemy("a", name="Hegel", hp=9000, max_hp=9000, boss=True)
    tracker = WorldTracker()
    seen = []
    for now, enemies, kills in (
        (0, [boss, enemy("b", hp=8000, max_hp=9000)], []),
        *((now, [boss], []) for now in range(1, 6)),
        *((now, [], ["a", "b"]) for now in range(6, 40)),
    ):
        records = [Kill(id=kill, by="other") for kill in kills]
        seen.extend(tracker.update(scene(*enemies, kills=records), now))
    end = seen[-1]
    assert isinstance(end, EncounterEnded)
    assert ({kill.enemy.id for kill in end.kills}, end.left) == ({"a", "b"}, ())


def test_the_next_machine_that_9s_steers_starts_no_fight():
    # Live: the story puts 9S at it, and the game calls it hostile until he takes it over.
    following = enemy("n", name="Small Biped", distance=1.4, lockable=False)
    foe = enemy("a", name="Small Stubby", distance=1.4)

    def fought(*enemies, **fields):
        return [e.id for e in hostiles(with_next_machine(scene(*enemies, **fields)))]

    assert fought(following, foe, player="9S") == ["a"]
    assert fought(following.model_copy(update={"distance": 9}), player="9S") == ["n"]
    assert fought(following, player="2B") == ["n"]
    # Live: two or more that nobody can lock on to are enemies, also right beside him.
    other = following.model_copy(update={"id": "o", "distance": 20})
    assert fought(following, other, player="9S") == ["n", "o"]


def test_those_who_only_talk_start_no_fight():
    # Live: two of them talk, and the game calls them hostile and lockable for single snapshots.
    talks = enemy("t", level=1, hp=800, max_hp=800, lockable=False)
    flash = talks.model_copy(update={"lockable": True})
    foe = enemy("a")

    def starts(*scenes):
        tracker = WorldTracker()
        return [[e.hostiles for e in tracker.update(scene(*enemies), now / 10)
                 if isinstance(e, EncounterStarted)] for now, enemies in enumerate(scenes)]

    assert starts([talks], [flash], [flash], [talks, foe]) == [[], [], [], [(talks, foe)]]
    hurt = talks.model_copy(update={"hp": 700})
    assert starts([talks], [hurt]) == [[], [(hurt,)]]


def test_the_body_on_a_flight_unit_is_no_enemy():
    unit = enemy("u", name="YoRHa (Flight Unit)", level=50, distance=20)
    rider = enemy("r", name="YoRHa (Heavy Armament)", level=1, distance=20.4, lockable=False)
    parked = unit.model_copy(update={"id": "p", "level": 1, "lockable": False})
    far = enemy("f", name="Goliath Biped", level=48, distance=20, lockable=False)
    walks = rider.model_copy(update={"id": "w", "distance": 30})
    riders = Riders()

    def left(*enemies, now=0.0):
        return [e.id for e in riders.without(scene(*enemies), now).enemies]

    # Far away, the game lets nobody lock on to those who fight either.
    assert left(unit.model_copy(update={"lockable": False}), rider, far, walks) == ["u", "f", "w"]
    assert left(rider, far) == ["f"]  # the unit is down
    assert left(parked, rider) == []
    free = [e.model_copy(update={"lockable": True}) for e in (parked, rider)]
    assert left(*free, now=0.1) == []
    assert left(*free, now=1) == ["p", "r"]


def test_boss_health_milestones_are_announced_once_each():
    from neur_automata.world import BossHealth

    tracker = WorldTracker()
    boss = enemy("boss", name="Goliath Biped", hp=20000, max_hp=20000, boss=True)
    tracker.update(scene(boss), 0)
    assert not any(isinstance(e, BossHealth) for e in tracker.update(scene(
        boss.model_copy(update={"hp": 16000})), 1))
    marks = tracker.update(scene(boss.model_copy(update={"hp": 14000})), 1.5)
    assert [e.percent for e in marks if isinstance(e, BossHealth)] == [75]
    marks = tracker.update(scene(boss.model_copy(update={"hp": 10001})), 1.7)
    assert [e.percent for e in marks if isinstance(e, BossHealth)] == [50]
    marks = tracker.update(scene(boss.model_copy(update={"hp": 4000})), 2)
    assert [e.percent for e in marks if isinstance(e, BossHealth)] == [25]
    assert tracker.update(scene(boss.model_copy(update={"hp": 3900})), 3) == []
    assert tracker.update(scene(boss.model_copy(update={"hp": 1500})), 4) == []
    small = enemy("small", hp=1000, max_hp=20000)
    assert not any(isinstance(e, BossHealth) for e in tracker.update(scene(small), 5))
    # A2 has no boss bar when 9S fights her.
    tracker = WorldTracker()
    a2 = enemy("a2", name="A2", hp=20000, max_hp=20000)
    low = a2.model_copy(update={"hp": 9000})
    tracker.update(scene(a2), 0)
    assert tracker.update(scene(low), 1) == [BossHealth(low, 50)]


def test_a_boss_that_starts_in_its_last_quarter_is_no_news():
    # The game sets up such bodies for a part of a fight, one of them with 4 of 8000 HP.
    tracker = WorldTracker()
    boss = enemy("boss", name="Grün", hp=4, max_hp=8000, boss=True)
    assert not any(isinstance(e, BossHealth) for e in tracker.update(scene(boss), 0))
    assert tracker.aliases.alias(boss) == "grun-1"
    assert tracker.aliases.candidates("Grün 1") == ["boss"]
    # It goes for the next part. Nobody destroyed it.
    tracker.update(scene(boss.model_copy(update={"hp": 2})), 1)
    events = [e for now in range(2, 30) for e in tracker.update(scene(), now)]
    assert [type(e) for e in events] == [EncounterEnded] and events[0].kills == ()
    # One that starts with half of its HP does so after a death in its fight.
    half = enemy("half", hp=9000, max_hp=20000, boss=True)
    assert BossHealth(half, 50) in tracker.update(scene(half), 40)
    low = half.model_copy(update={"hp": 5000})
    assert tracker.update(scene(low), 41) == [BossHealth(low, 25)]


def test_pod_switches_are_reported_once_settled():
    from neur_automata.world import PodSwitched

    tracker = WorldTracker()
    tracker.update(scene(pod="A"), 0)
    assert tracker.update(scene(pod="B"), 1) == []
    assert tracker.update(scene(pod="A"), 1.5) == []  # cycling past B
    assert tracker.update(scene(pod="C"), 2) == []
    assert tracker.update(scene(pod="C"), 3.6) == [PodSwitched("C")]


def steered(identifier="m", **fields):
    values = dict(id=identifier, name="Small Biped", level=12, hp=3200, max_hp=3200)
    return HackedMachine(**{**values, **fields})


def watch(tracker, start, end, *rows, **fields):
    """The events of a snapshot each half second, without what `start` itself leaves open."""
    return [event for tick in range(int(start * 2), int(end * 2))
            for event in tracker.update(scene(*rows, player="9S", **fields), tick / 2)]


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
    watch(tracker, 2, 5, mode="controlling", controlled=first,
          hack=Hack(id=1, machine="one", outcome="controlled"))
    # The end of the control is not told when the next hack starts.
    assert watch(tracker, 5, 8, mode="hacking") == [ModeChanged("hacking", entered=True)]
    assert watch(tracker, 8, 11, mode="controlling", controlled=first) == [
        ModeChanged("hacking", entered=False)]
    watch(tracker, 11, 14, mode="hacking")
    assert watch(tracker, 14, 17, mode="controlling", controlled=second,
                 hack=Hack(id=2, machine="two", outcome="controlled")) == [
        HackEnded(Hack(id=2, machine="two", outcome="controlled"), None),
        RemoteControl(second, entered=True)]


def test_a_machine_of_the_story_is_not_taken_for_the_one_hacked_before():
    tracker = WorldTracker()
    watch(tracker, 0, 2)
    # Destroyed before the control of it was told.
    watch(tracker, 2, 2.5, mode="controlling", controlled=steered("one"),
          hack=Hack(id=1, machine="one", outcome="controlled"))
    watch(tracker, 2.5, 5)
    assert watch(tracker, 5, 8, mode="controlling", controlled=steered("two"), scene="next") == [
        RemoteControl(steered("two"), entered=True, hacked=False)]


def test_guns_that_a_load_has_locked_again_are_told_again():
    tracker = WorldTracker()
    hers = ModeChanged("flight", entered=True)
    guns, locked = Capabilities(fire=True), Capabilities()
    assert hers in watch(tracker, 0, 5, mode="flight", capabilities=guns)
    # A moment without them in one flight is no news.
    watch(tracker, 5, 8, mode="flight", capabilities=locked)
    assert hers not in watch(tracker, 8, 10, mode="flight", capabilities=guns)
    watch(tracker, 10, 12, mode="loading", player_hp=None, player_max_hp=None)
    assert watch(tracker, 12, 60, mode="flight", capabilities=locked, scene="next") == []
    assert watch(tracker, 60, 62, mode="flight", capabilities=guns, scene="next") == [hers]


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


def test_a_fight_in_the_air_goes_on_after_hacking():
    tracker = WorldTracker()
    engels = enemy("a", distance=50, hp=20000, max_hp=20000, boss=True)
    watch(tracker, 0, 5, engels, mode="flight")
    assert tracker.fighting
    after = watch(tracker, 5, 15, engels, mode="hacking")
    after += watch(tracker, 15, 20, engels, mode="flight")
    after += watch(tracker, 20, 40, mode="flight")
    assert not any(isinstance(e, EncounterStarted) for e in after)
    [ended] = [e for e in after if isinstance(e, EncounterEnded)]
    assert 5 < ended.seconds < 15  # without the hack


def test_a_boss_shown_in_the_scene_before_a_flight_is_fought_once():
    tracker = WorldTracker()
    engels = enemy("a", distance=50, hp=20000, max_hp=20000, boss=True)
    biped = enemy("b", distance=5)
    watch(tracker, 0, 3)
    seen = watch(tracker, 3, 8, engels, biped, mode="cutscene")
    seen += watch(tracker, 8, 14, engels, mode="flight")
    assert [e for e in seen if isinstance(e, EncounterStarted)] == [
        EncounterStarted((engels, biped))]
    # Without a boss, the flight has a fight of its own.
    tracker = WorldTracker()
    watch(tracker, 0, 3)
    seen = watch(tracker, 3, 8, biped, mode="cutscene")
    seen += watch(tracker, 8, 14, biped, mode="flight")
    assert len([e for e in seen if isinstance(e, EncounterStarted)]) == 2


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
    # Codes that are no single place, or that the game's map does not name.
    assert where(None, 200) == where(None, 20) == ""


def test_a_hurt_announcement_credits_only_a_recent_hit():
    from neur_automata.models import LastHit
    from neur_automata.world import WorldTracker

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


def test_a_fight_adds_up_the_damage_and_leaves_healing_out():
    tracker = WorldTracker()
    foe = enemy("a", distance=60)
    tracker.update(scene(), 0)
    for now, hp in ((1, 900), (2, 500), (3, 1000), (4, 950)):
        tracker.update(scene(foe, player_hp=hp), now)
    ended = [e for now in range(5, 19) for e in tracker.update(scene(player_hp=950), now)]
    assert ended == [EncounterEnded(4, (), "2B", 100 + 400 + 50, left=(foe,))]


def test_a_death_ends_the_fight_without_an_end_line():
    tracker = WorldTracker()
    foe = enemy("a")
    tracker.update(scene(foe), 0)
    assert tracker.in_combat
    died = tracker.update(scene(foe, player_hp=0, mode="dead"), 1)
    assert died == [PlayerDied(fight=EncounterEnded(0, player="2B", left=(foe,)))]
    assert not tracker.in_combat
    # The scene plays on around the body until the reload.
    after = [e for now in range(2, 9) for e in tracker.update(scene(player_hp=0, mode="dead"), now)]
    assert after == [] and not tracker.in_combat
    # Back in the same scene: a new fight, which lost no HP yet.
    back = tracker.update(scene(foe, player_hp=600), 9)
    assert back == [Revived("2B", ""), EncounterStarted((foe,))]
    ended = [e for now in range(10, 24) for e in tracker.update(scene(player_hp=600), now)]
    assert (ended[-1].seconds, ended[-1].damage) == (1, 0)
