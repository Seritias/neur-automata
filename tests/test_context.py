import pytest
from helpers import SHARED, Bridge, enemy, scene

from neur_automata.context import Narrator
from neur_automata.controller import Controller
from neur_automata.models import Capabilities, Incoming, Kill, PodState, RecoveryItems
from neur_automata.world import Bodies, Destroyed, WorldTracker

FLYING = ("2B is in a flight unit, and you run its guns now. They fire where Vedal steers. "
          "The gun is off.")


class Feed:
    """Drive tracker, controller and narrator the way NeuroSession does."""

    def __init__(self, *, human="Vedal", provoke=True):
        self.tracker, self.bodies = WorldTracker(), Bodies()
        self.controller = Controller(
            provoke=provoke, human=human, label=self.tracker.aliases.label,
            resolve=self.tracker.aliases.candidates,
        )
        self.narrator = Narrator(self.tracker, human=human, provoke=provoke)

    def fire(self, target="locked"):
        """Turn the gun on at this rule or enemy."""
        for name, args in (("pod_target", {"target": target}), ("pod_fire", {"on": True})):
            assert self.controller.execute(name, args, scene(*self.tracker.alive.values())).success

    def step(self, snapshot, now, *, send=True):
        snapshot = self.bodies.follow(snapshot, now)
        events = self.tracker.update(snapshot, now, self.controller.neuro_targets(now))
        destroyed = [event for event in events if isinstance(event, Destroyed)]
        events += self.controller.observe(snapshot, now, destroyed)
        self.narrator.add(events, snapshot, now)
        self.controller.control(snapshot, True, now)
        messages = self.narrator.messages(snapshot, self.controller, now)
        if send:
            for message in messages:
                self.narrator.context_sent(message, now)
        # The card has its own tests in test_fight_messages.py.
        return [m for m in messages if m.kind != "context.card.line"]


def texts(messages):
    return [message.text for message in messages]


def test_game_start_then_quiet_exploration_sends_nothing():
    feed = Feed()
    assert texts(feed.step(scene(), 0)) == [
        "The game is running: Vedal is playing 2B (1000/1000 HP)."
    ]
    for t in range(1, 60):
        assert feed.step(scene(enemy("calm", hostile=None, distance=10 + t % 5)), t) == []


def test_the_status_names_the_boss_of_a_crowd_and_no_scenery():
    feed = Feed()
    crowd = [enemy(f"m{n}", name="Hanging Android", distance=5 + n) for n in range(40)]
    boss = enemy("s", name="Simone", hp=15819, max_hp=31637, distance=50, boss=True)
    body = enemy("b", name="Android Body", distance=3, hostile=False, ally=True)
    fight = scene(*crowd, boss, body)
    feed.step(fight, 0)
    status, _ = feed.narrator.status(fight, feed.controller)
    rows = [line for line in status.splitlines() if line.startswith("- ")]
    # Her own target comes before it.
    assert rows[1].startswith("- Simone") and "Android Body" not in status


def test_hostiles_get_the_rows_of_the_status_before_peaceful_machines():
    foes = [enemy(f"f{n}", name="Medium Biped", level=50, distance=9 + n, visible=False)
            for n in range(9)]
    calm = [enemy(f"c{n}", name="Small Biped", hostile=False, distance=30 + n, shielded=True,
                  visible=False)
            for n in range(3)]
    fight = scene(*foes, *calm)
    feed = Feed()
    feed.step(fight, 0)
    status, _ = feed.narrator.status(fight, feed.controller)
    assert status.count("- Medium Biped") == 8 and "- ...and 1 more hostile.\n" in status
    assert 0 < status.count("- Small Biped") < 3


def test_dead_bodies_are_no_creatures():
    # A row from the game: a body in the cave of the City Ruins.
    body = enemy("b", name="Machine (em3100)", hp=180, max_hp=180, level=1, hostile=None,
                 attacking_player=True)
    feed = Feed()
    place = scene(body)
    feed.step(scene(), 0)
    assert feed.step(place, 1) == [] and feed.step(place, 5) == []
    status, _ = feed.narrator.status(place, feed.controller)
    assert "Android Body" not in status and "Machine" not in status
    assert feed.controller.named_targets(place) == []


def test_a_line_names_a_creature_with_its_id_only_while_an_action_accepts_it():
    feed = Feed(provoke=False)
    foe = enemy("foe")
    idle = enemy("idle", name="Medium Biped", hostile=None, distance=12)
    far = enemy("far", name="Flyer", distance=95)
    on_foot = scene(foe, idle, far)
    feed.step(on_foot, 0)
    name = feed.controller.name
    assert name(foe, on_foot) == "Small Stubby [small-stubby-1]"
    # pod_target refuses a machine the game has not marked hostile, and one out of reach.
    assert name(idle, on_foot) == "Medium Biped"
    assert name(far, on_foot) == "Flyer"
    # No single enemy can be picked in a flight unit.
    flying = scene(foe, idle, far, mode="flight")
    assert name(foe, flying) == "Small Stubby"
    # The gun line follows the same rule for the enemy she picked.
    feed.fire("small-stubby-1")
    gun_line = feed.narrator.gun_line
    assert gun_line(on_foot, feed.controller).startswith(
        "Gun on, shooting Small Stubby [small-stubby-1], and after that what Vedal locks onto, "
    )
    assert gun_line(flying, feed.controller).startswith(
        "Gun on. The flight unit fires where Vedal steers it."
    )
    feed.controller.gun_on = False
    assert gun_line(flying, feed.controller) == "Gun off."


async def test_the_status_in_a_flight_unit_has_nothing_that_only_helps_on_foot():
    bridge = Bridge()
    fields = dict(
        enemies=[enemy("a", name="Flyer")], incoming=Incoming(interceptable=3, shooter="a"),
        capabilities=Capabilities(fire=True, independent_target=True, intercept=True, heal=True),
        recovery_by_size=RecoveryItems(small=3, medium=0, large=0, full=0),
    )
    for mode, there in (("world", True), ("flight", False)):
        await bridge.step(bridge.now + 1, mode=mode, **fields)
        status = (await bridge.act("pod_status"))["message"]
        assert ("Flyer [flyer-1] is shooting at 2B." in status) is there
        assert ("Recovery items: 3 small." in status) is there


def test_minor_events_stay_silent():
    feed = Feed()
    feed.step(scene(), 0)
    goal = "Search for the Resistance"
    assert feed.step(scene(objective=goal), 2) == []
    [message] = feed.step(scene(objective=goal), 3.6)
    assert message.text == "Objective: Search for the Resistance. It is not marked on the map."
    assert not message.loud
    feed.step(scene(capabilities=SHARED, objective=goal), 4)
    feed.step(scene(capabilities=SHARED, objective=goal), 5.6)
    [switch] = feed.step(scene(capabilities=SHARED, objective=goal), 7.2)
    assert switch.text.startswith("The selected Pod can now only fire where Vedal aims.")
    assert not switch.loud


def test_an_area_crossed_during_play_beats_the_streaming_room_at_a_region_edge():
    # Playtest 2026-10-24 22:18-22:26: walking into the Forest Zone from City Ruins, the
    # area code turned 75 while the streaming room stayed City Ruins' 0x100 for 45 m more.
    feed = Feed()
    feed.step(scene(room=0x100, area=10), 0)
    timeline = (
        [scene(room=0x100, area=75) for _ in range(10)]
        + [scene(mode="cutscene", room=None, area=75) for _ in range(10)]
        + [scene(room=0x100, area=75) for _ in range(10)]
        + [scene(room=0x160, area=75) for _ in range(10)]
    )
    heard = [text for second, snapshot in enumerate(timeline, 1)
             for text in texts(feed.step(snapshot, second))]
    assert heard == ["2B entered Forest Zone."]


def test_a_room_that_changes_after_the_area_names_the_place():
    # Steam Deck session 2026-12-25 18:13: at Pascal's Village the room changes 19 s before
    # the area does. Here with a border crossed earlier.
    feed = Feed()
    feed.step(scene(room=0x100, area=10, pascal_named=True), 0)
    timeline = (
        [scene(room=0x160, area=75, pascal_named=True) for _ in range(10)]
        + [scene(room=0x140, area=75, pascal_named=True) for _ in range(19)]
        + [scene(room=0x140, area=165, pascal_named=True) for _ in range(10)]
    )
    heard = [(second, text) for second, snapshot in enumerate(timeline, 1)
             for text in texts(feed.step(snapshot, second))]
    assert [text for _, text in heard] == [
        "2B entered Forest Zone.", "2B entered Pascal's Village."]
    assert heard[1][0] < 20


def test_a_flight_is_not_in_the_place_whose_piece_of_the_map_it_plays_over():
    feed = Feed()
    feed.step(scene(room=0x120, area=105), 0)
    feed.step(scene(mode="cutscene", room=None, area=210), 1)
    modes = ["flight"] * 10 + ["paused"] * 5 + ["dead"] * 5
    heard = [text for second, mode in enumerate(modes, 2)
             for text in texts(feed.step(scene(mode=mode, room=0x130, area=210), second))]
    assert not [text for text in heard if "entered" in text]


def test_a_fast_travel_names_the_access_point_instead_of_the_area():
    feed = Feed()
    feed.step(scene(area=10), 0)
    for second in (1, 2):
        feed.step(scene(mode="loading", player_hp=None, player_max_hp=None,
                        fast_travel="ft_AP_C"), second)
    feed.step(scene(area=55), 3)
    assert texts(feed.step(scene(area=55), 4.6)) == [
        "2B fast travelled to Park Ruins: Coaster."
    ]
    for second in (6, 8, 10):
        assert texts(feed.step(scene(area=55), second)) == []
    feed.step(scene(mode="loading", player_hp=None, player_max_hp=None,
                    fast_travel="ft_XX"), 11)
    feed.step(scene(area=None), 12)
    assert texts(feed.step(scene(area=None), 13.6)) == ["2B fast travelled."]


@pytest.mark.parametrize("others", [[], [enemy("other", distance=9)]])
def test_neuro_hears_when_her_shots_never_land_and_when_they_do_after_all(others):
    from neur_automata.models import PodFeedback

    firing = PodFeedback(firing=True)
    feed = Feed()
    below = enemy("below", distance=6, boss=True)
    feed.step(scene(below, *others), 0)
    feed.fire()
    heard = []
    for second in range(1, 18):
        heard += texts(feed.step(scene(below, *others, pod_feedback=firing), second))
        assert second > 15 or not any("shots don't hurt" in text for text in heard)
    [missing] = [text for text in heard if "shots don't hurt" in text]
    assert missing.startswith(
        "Your Pod's shots don't hurt Small Stubby [small-stubby-1] right now."
    )
    assert ("other hostiles" in missing) == bool(others)
    heard = []
    for second in range(18, 32):
        hurt = below.model_copy(update={"hp": 400 - second})
        heard += texts(feed.step(scene(hurt, *others, pod_feedback=firing), second))
    assert heard == ["Small Stubby [small-stubby-1] can be hurt now: 382/400 HP."]


def test_shots_land_on_a_creature_that_was_healed_above_its_old_hp():
    from neur_automata.models import PodFeedback

    feed = Feed()
    feed.step(scene(), 0)
    feed.fire()
    heard = []
    for second in range(1, 30):
        boss = enemy("boss", boss=True, hp=100 if second < 3 else 400 - second)
        heard += texts(feed.step(scene(boss, pod_feedback=PodFeedback(firing=True)), second))
    assert not any("shots don't hurt" in text for text in heard)


def test_shots_that_never_land_are_told_of_a_small_creature_only_when_she_picked_it():
    from neur_automata.models import PodFeedback

    feed = Feed()
    crowd = scene(enemy("a", distance=6), enemy("b", distance=7),
                  pod_feedback=PodFeedback(firing=True))
    feed.step(crowd, 0)
    feed.fire()
    heard = [text for t in range(1, 30) for text in texts(feed.step(crowd, t))]
    assert not any("shots don't hurt" in text for text in heard)
    feed.fire("small-stubby-2")
    heard = [text for t in range(30, 45) for text in texts(feed.step(crowd, t))]
    assert any("shots don't hurt your target Small Stubby [small-stubby-2]" in text
               for text in heard)


def test_status_includes_the_players_level_and_healing():
    feed = Feed()
    text, _ = feed.narrator.status(scene(player_level=28, recovery_items=4), feed.controller)
    assert text.splitlines()[0] == "2B: 1000/1000 HP, level 28, 4 recovery items."


def test_quest_notices_and_which_of_them_invites_a_reaction():
    from neur_automata.models import Notice

    feed = Feed()
    feed.step(scene(), -1)
    quests = [
        Notice(id="qst-1", text='"Jean-Paul\'s Pod" accepted.'),
        Notice(id="qst-2", text='"Amusement Park Rescue" updated!'),
        Notice(id="qst-3", text='Reported "Emil\'s Memories".'),
        Notice(id="qst-4", text="Save complete."),  # another center message
        Notice(id="qst-5", text='"The Wandering Couple" complete.'),
    ]
    sent = [(m.text, m.loud) for t in (0, 1, 3) for m in feed.step(scene(quests=quests), t)]
    assert sent == [
        ("Quest accepted: Jean-Paul's Pod.\nQuest complete: The Wandering Couple.", True),
        ("Quest updated: Amusement Park Rescue.\nQuest reported: Emil's Memories.", False),
    ]


def test_a_quest_that_fails_twice_within_seconds_is_told_each_time():
    from neur_automata.models import Notice
    from neur_automata.world import QuestNotice, WorldTracker

    tracker, seen = WorldTracker(), []
    for t, failed in ((0, True), (5, False), (15, True), (20, False)):
        for n in (1, 2):  # the game shows each notice in two windows
            quest = Notice(id=f"qst-{t}-{n}", text='"Parade Escort" updated!', failed=failed)
            seen += [e.status for e in tracker.update(scene(quests=[quest]), t + n / 10)
                     if isinstance(e, QuestNotice)]
    assert seen == ["failed", "updated", "failed", "updated"]


def test_the_game_after_an_ending_is_no_return_from_the_death_before_it():
    from neur_automata.models import Ending

    def after_a_death(**card):
        feed = Feed()
        feed.step(scene(), 0)
        assert texts(feed.step(scene(player_hp=0), 1)) == ["2B has fallen!"]
        feed.step(scene(mode="paused", **card), 40)
        feed.step(scene(mode="loading", player_hp=None, player_max_hp=None), 46)
        play = [text for t in range(50, 60) for text in texts(feed.step(scene(), t))]
        # A death in that next game has a return again.
        assert texts(feed.step(scene(player_hp=0), 60)) == ["2B has fallen!"]
        back = [text for t in range(63, 67) for text in texts(feed.step(scene(), t))]
        assert back == ["2B is back in action."]
        return play

    assert after_a_death() == ["2B is back in action."]
    assert after_a_death(ending=Ending(id="ending-1", letter="W")) == []


def test_a_pod_that_the_player_finds_is_told_once():
    def carrying(names, **fields):
        return scene(pods=[PodState(pod=name, program="", cooldown_left=0) for name in names],
                     pod="A", **fields)

    feed = Feed()
    feed.step(carrying("A"), 0)
    sent = [(m.text, m.loud) for t, names in enumerate(("AC", "A", "AB", "AB", "A", "AB", "AB"), 1)
            for m in feed.step(carrying(names), t)]
    assert sent == [("2B has another Pod now: Pod B (laser beam). pod_switch selects it.", True)]
    # Another save can have more of them.
    assert not feed.step(carrying("ABC", scene="player-2"), 5)


def test_a_boss_she_knows_does_not_appear_and_one_that_leaves_is_not_destroyed():
    feed = Feed()
    eve = {"name": "Eve", "hp": 900, "max_hp": 1000}
    for at in (0, 2):
        feed.step(scene(enemy("eve", **eve)), at)
    # The boss bar comes up for one she was told of; the other joins as a boss.
    eve = enemy("eve", **eve, boss=True)
    adam = enemy("adam", name="Adam", hp=900, max_hp=1000, boss=True)
    told = [*texts(feed.step(scene(eve), 5)), *texts(feed.step(scene(eve, adam), 9))]
    assert told == ["A boss appeared: Adam [adam-1], 900/1000 HP."]
    told = [text for at in range(10, 30) for text in texts(feed.step(scene(mode="cutscene"), at))]
    assert told == ["Fight over. Eve had 900/1000 HP left. Adam had 900/1000 HP left."]


def test_after_a_reload_no_line_says_that_her_target_is_gone():
    feed = Feed()
    eve = enemy("eve", name="Eve", attacking_player=True)
    feed.step(scene(eve, scene="a"), 0)
    feed.fire("eve")
    feed.step(scene(eve, scene="a", player_hp=0, mode="dead"), 5)
    told = [text for at in (10, 12, 14) for text in texts(
        feed.step(scene(eve, scene="b", mode="loading"), at))]
    assert told == []  # nobody plays yet
    told = [text for at in (15, 17) for text in texts(feed.step(scene(scene="b"), at))]
    assert [text.splitlines()[1:] for text in told] == [
        ["Your target is now what Vedal is locked onto, otherwise the nearest hostile."]]


def test_a_target_destroyed_just_before_a_load_is_not_named_after_it():
    feed = Feed()
    eve = enemy("eve", name="Eve", attacking_player=True)
    feed.step(scene(eve, scene="a"), 0)
    feed.fire("eve")
    feed.step(scene(eve, scene="a"), 4)
    feed.step(scene(scene="a", kills=[Kill(id="eve", by="human")]), 5)
    told = [text for at in (5.5, 8, 10) for text in texts(feed.step(scene(scene="b"), at))]
    assert told == ["Your target is now what Vedal is locked onto, otherwise the nearest hostile."]


def test_the_state_of_a_request_leaves_out_what_does_not_decide_it():
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    snapshot = scene(
        enemy("a", attacking_player=True),
        enemy("m", name="Moose", kind="wildlife", hostile=False),
        objective="Find the missing unit.",
        objective_marker=ObjectiveMarker(distance=120, up=0, ahead=100, right=0),
        light_on=True,
    )
    full, _ = feed.narrator.status(snapshot, feed.controller)
    for part in ("Objective:", "Not hostile:", "Pod light on."):
        assert part in full
    brief, _ = feed.narrator.status(snapshot, feed.controller, brief=True)
    assert brief.splitlines() == [
        "2B: 1000/1000 HP.",
        "Hostiles:",
        "- Small Stubby: 400/400 HP, 10 m, attacking 2B",
        "Gun off. Switched on, it shoots what Vedal locks onto, otherwise the nearest hostile.",
        "Pod program: Laser, ready.",
    ]


def test_news_of_a_boss_outlives_the_body_that_it_was_about():
    def simone(identifier, hp):
        return enemy(identifier, name="Simone", hp=hp, max_hp=30000, boss=True)

    feed = Feed()
    feed.step(scene(simone("e-1", 30000)), 0)
    feed.step(scene(simone("e-1", 30000)), 2)
    assert feed.step(scene(simone("e-1", 22000)), 40) == []  # it waits a moment for more news
    told = [feed.step(scene(simone("e-2", 22000)), t) for t in range(41, 50)]
    assert texts(sum(told, [])) == ["Simone [simone-1] is down to three quarters: 22000/30000 HP."]


def test_status_rows_show_level_boss_shields_and_line_of_sight():
    feed = Feed()
    engels = enemy("e", name="Engels", hp=60000, max_hp=60000, distance=40, level=26, boss=True)
    walled = enemy("w", name="Medium Biped", distance=12, level=12, shielded=True)
    hidden = enemy("h", distance=13, visible=False)
    snapshot = scene(engels, walled, hidden)
    feed.step(snapshot, 0)
    text, _ = feed.narrator.status(snapshot, feed.controller)
    # The rule passes over the shielded one and the hidden one, so the boss is her target.
    assert [row for row in text.splitlines() if row.startswith("- ")] == [
        "- Engels [engels-1]: 60000/60000 HP, 40 m, level 26, boss, your target",
        "- Medium Biped [medium-biped-1]: 400/400 HP, 12 m, level 12, "
        "shielded, takes no damage right now",
        "- Small Stubby [small-stubby-1]: 400/400 HP, 13 m, out of the Pod's line of sight",
    ]


def test_a_carried_shield_is_told_at_the_start_of_a_fight_and_in_the_status_until_it_is_gone():
    def bipeds(shield):
        return scene(
            enemy("a", name="Medium Biped", level=50, carries_shield=shield),
            enemy("b", name="Medium Biped", level=50, distance=20),
            enemy("c", level=48, distance=30, carries_shield=True),
        )

    feed = Feed()
    told = "".join(m.text for now in range(4) for m in feed.step(bipeds(True), now))
    assert ("3 hostiles: 2 Medium Biped (level 50): medium-biped-2, medium-biped-1 (shield); "
            "Small Stubby (level 48, shield)." in told)
    for target in ("medium-biped-1", "medium-biped-2"):
        assert feed.controller.execute("pod_target", {"target": target}, bipeds(True)).success

    held, _ = feed.narrator.status(bipeds(True), feed.controller)
    assert "10 m, level 50, holds a shield, your target" in held
    gone, _ = feed.narrator.status(bipeds(False), feed.controller)
    assert "10 m, level 50, your target" in gone


def play(feed, *spans):
    """Step through (snapshot fields, seconds) spans twice a second; return what was sent.

    A span without fields is time the bridge did not watch (Neuro reconnecting).
    """
    sent, now = [], 0.0
    for fields, seconds in spans:
        if fields is None:
            now += seconds
            continue
        for _ in range(int(seconds * 2)):
            sent += feed.step(scene(**fields), now)
            now += 0.5
    return sent


def recharge(**fields):
    return ({**fields, "program_ready": False}, 11), (fields, 3)


def ready_lines(feed, *spans):
    return [m.text for m in play(feed, *spans) if "ready" in m.text]
FIGHT = {"enemies": [enemy("a")]}


def shooting(**kwargs):
    feed = Feed(**kwargs)
    feed.fire()
    return feed


def test_a_ready_program_is_not_news_without_a_recharge_seen_mid_fight():
    cooling = {**FIGHT, "program_ready": False}
    assert ready_lines(shooting(), (FIGHT, 20)) == []  # ready from the first sight
    repair = {"program_name": "Repair", "program_aimed": False}
    assert ready_lines(shooting(), (repair, 2), *recharge(**repair)) == []  # no fight
    far = {"mode": "flight", "program_name": "Missile burst", "program_aimed": False,
           "enemies": [enemy("a", distance=250)]}
    assert ready_lines(shooting(), (far, 2), *recharge(**far)) == []
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 2), (FIGHT, 5)) == []  # a misread
    loading = {"mode": "loading", "player_hp": None, "player_max_hp": None}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), (loading, 3), (FIGHT, 5)) == []
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), (None, 10), (FIGHT, 5)) == []
    respawned = {**FIGHT, "scene": "player-2"}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), (respawned, 5)) == []
    flight = {**FIGHT, "mode": "flight", "program_name": "Missile burst"}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), (flight, 5)) == []
    # The selected Pod changed to one with another program before the line went out.
    swapped = {**FIGHT, "program_name": "Repair", "program_aimed": False}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 11), (FIGHT, 0.5), (swapped, 3)) == []


def test_a_flight_is_told_once_its_guns_are_hers():
    feed = Feed()
    locked = {"mode": "flight", "capabilities": Capabilities()}
    feed.step(scene(), 0)
    assert not any(texts(feed.step(scene(**locked), t)) for t in range(1, 70))
    guns = {"mode": "flight", "capabilities": Capabilities(fire=True)}
    [message] = feed.step(scene(**guns), 70)
    assert message.loud and message.text == (
        FLYING)
    # The story takes them away for a scene in between.
    assert not any(texts(feed.step(scene(**fields), 71 + t)) for t, fields in enumerate(
        [locked, locked, guns, guns]))


def test_a_game_that_begins_with_a_flight_does_not_give_the_pod_back():
    feed = Feed()
    play(feed, ({"mode": "flight", "capabilities": Capabilities(fire=True)}, 5))
    flying_itself = scene(mode="flight", capabilities=Capabilities())
    assert feed.narrator.gun_line(flying_itself, feed.controller) == (
        "Gun off. The gun is on hold: the Pod is unavailable.")
    told = "\n".join(texts(play(feed, ({}, 5))))
    assert "2B left the flight unit." in told and "back in control" not in told
    play(feed, ({"mode": "flight", "capabilities": Capabilities(fire=True)}, 5))
    assert "2B left the flight unit. You're back in control of the Pod." in "\n".join(
        texts(play(feed, ({}, 5))))


def test_a_flight_that_ends_where_the_android_has_no_pod_does_not_give_it_back():
    feed = Feed()
    guns = {"mode": "flight", "capabilities": Capabilities(fire=True)}
    play(feed, ({}, 5), (guns, 5))
    told = "\n".join(texts(play(
        feed, ({"mode": "cutscene"}, 5), ({"pods": [], "capabilities": Capabilities()}, 5))))
    assert "2B left the flight unit." in told and "back in control" not in told


def test_a_bridge_that_starts_in_a_flight_names_the_game_first():
    told = texts(play(Feed(), ({"mode": "flight", "capabilities": Capabilities(fire=True)}, 2)))
    assert told == ["The game is running: Vedal is playing 2B (1000/1000 HP).\n"
                    + FLYING]


def test_a_flight_asks_for_no_reaction_while_her_gun_is_on():
    feed = Feed()
    feed.step(scene(), 0)
    feed.fire()
    guns = {"mode": "flight", "capabilities": Capabilities(fire=True)}
    [message] = [m for t in range(1, 5) for m in feed.step(scene(**guns), t)]
    assert "The gun is on." in message.text and not message.loud


def test_a_fight_and_the_start_of_the_game_are_told_while_the_guns_of_a_flight_are_locked():
    feed = Feed()
    locked = {"mode": "flight", "capabilities": Capabilities()}
    guns = {"mode": "flight", "capabilities": Capabilities(fire=True)}
    foe = enemy("a", distance=100)
    early = [line for t in range(8) for line in texts(feed.step(scene(foe, **locked), t))]
    assert "The game is running" in early[0] and "Fight started" in "".join(early)
    later = [line for t in range(8, 16) for line in texts(feed.step(scene(foe, **guns), t))]
    assert later == [FLYING]


@pytest.mark.parametrize("after, chips", [
    ({"player_max_hp": 900},
     " 2B's plug-in chips stayed with the old body: the maximum HP is 900 now, not 1000."),
    ({}, ""),
])
def test_the_return_after_a_death_is_one_line_with_the_place_and_the_objective(after, chips):
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    goal = {"objective": "Find 9S.", "objective_marker": ObjectiveMarker(distance=60, up=0)}
    for t in (0, 2):
        feed.step(scene(location="City Ruins", **goal), t)
    # More than ten minutes after she heard the objective.
    assert texts(feed.step(scene(mode="dead", player_hp=0, location="City Ruins"), 700)) == [
        "2B has fallen!"
    ]
    back = {"player_hp": 900, "location": "Resistance Camp", "scene": "player-2"} | goal | after
    # The new maximum already shows on the screens in between.
    feed.step(scene(**back | {"mode": "dead"}), 705)
    feed.step(scene(**back | {"mode": "loading"}), 706)
    moose = enemy("m", name="Moose", kind="wildlife", hostile=False)
    sent = [m for t in range(707, 718) for m in texts(feed.step(scene(moose, **back), t))]
    assert sent == [
        f"2B is back in action in Resistance Camp.{chips} Objective: Find 9S. "
        "The marker is about 60 m away.",
        "Not hostile nearby: Moose.",
    ]


def test_a_hack_from_the_flight_unit_does_not_end_the_flight():
    flying = {"player": "9S", "mode": "flight"}
    hacking = {"player": "9S", "mode": "hacking"}
    walking = {"player": "9S"}
    told = [message.text for message in play(
        Feed(), (walking, 3), (flying, 5), (hacking, 5), (flying, 5), (hacking, 5), (walking, 5))]
    assert sum("flight unit" in text for text in told) == 2
    assert sum("started hacking" in text for text in told) == 2
    assert "left the flight unit" in told[-1]


def test_a_fight_goes_on_when_the_human_plays_the_other_android():
    """A script does it in the middle of a fight, and the scene stays the same."""
    feed, now = Feed(), 0.0
    said = []
    a2 = dict(player="A2", player_hp=900, player_max_hp=1000,
              pods=[PodState(pod="A", program="Laser", ready=True, cooldown_left=0.0)])
    nines = dict(player="9S", player_hp=450, player_max_hp=1000,
                 pods=[PodState(pod="B", program="Repair", ready=True, cooldown_left=0.0)])

    def play(android, mode="world", steps=12):
        nonlocal now
        for _ in range(steps):
            now += 0.25
            boss = enemy("e-1", name="Goliath", hp=50000, max_hp=60000, boss=True)
            said.extend(texts(feed.step(scene(boss, mode=mode, **android), now)))

    play(a2)
    feed.fire("e-1")
    said.clear()
    play(nines)
    play(a2)
    assert said == [
        "Vedal is now playing 9S (450/1000 HP).", "Vedal is now playing A2 (900/1000 HP)."
    ]
    assert feed.controller.focus == "e-1" and feed.tracker.toll.damage == 0

    said.clear()
    play(nines, "flight")
    play(a2)
    assert [line.split(".")[0] for line in "\n".join(said).split("\n")] == [
        "Vedal is now playing 9S (450/1000 HP)", "9S is in a flight unit, and you run its guns now",
        "Vedal is now playing A2 (900/1000 HP)", "You're back in control of the Pod",
    ]
    # The scripts change the android in a short cutscene.
    play(nines, "flight")
    said.clear()
    play(a2, "cutscene", 2)
    play(a2)
    assert [line.split(".")[0] for line in "\n".join(said).split("\n")] == [
        "Vedal is now playing A2 (900/1000 HP)", "You're back in control of the Pod",
    ]
    assert feed.tracker.in_combat and feed.controller.focus == "e-1"

    # The game loads after a death, and can go on with the other one.
    play(nines, "flight")
    play(nines | dict(player_hp=0), "dead", 4)
    said.clear()
    play(a2 | dict(scene="0x2"))
    assert said[0] == "Vedal is now playing A2 (900/1000 HP).\nYou're back in control of the Pod."


def test_a_cut_between_two_androids_with_a_boss_each_ends_no_fight():
    def boss(id, name, hp):
        return enemy(id, name=name, hp=hp, max_hp=60000, boss=True)

    def android(player, *rows, **fields):
        return dict(player=player, enemies=list(rows), **fields)

    told = "\n".join(message.text for message in play(
        Feed(),
        (android("9S", boss("r1", "Ro-Shi", 60000)), 3),
        (android("9S", boss("r1", "Ro-Shi", 40000)), 12),
        (android("A2", boss("k1", "Ko-Shi", 60000)), 5),
        (android("A2"), 8),
        # The game makes the boss anew, for a moment with all of its HP.
        (android("9S", mode="cutscene"), 1),
        (android("9S", boss("r2", "Ro-Shi", 60000), mode="cutscene"), 1),
        (android("9S", boss("r2", "Ro-Shi", 40000)), 5),
        (android("A2", boss("k2", "Ko-Shi", 60000)), 5),
    ))
    assert told.count("is down to three quarters") == 1  # Ro-Shi, once
    assert told.count("A boss appeared") == 1  # Ko-Shi, once
    assert told.count("Fight started") == 1 and "Fight over" not in told


def test_the_end_of_a_fight_counts_only_what_the_android_played_last_took():
    def part(player, hp, dodges, *rows, **fields):
        return dict(player=player, player_hp=hp, perfect_dodges=dodges, enemies=list(rows),
                    **fields)

    boss = enemy("e-1", name="Goliath", hp=50000, max_hp=60000, boss=True)
    end = play(
        Feed(),
        (part("A2", 1000, 0, boss), 3),
        (part("A2", 300, 2, boss), 3),
        (part("9S", 900, 2, boss), 3),
        (part("9S", 850, 3, boss), 15),
        (part("9S", 850, 3, kills=[Kill(id="e-1", by="human")]), 5),
        # The scene cuts away before the end of the fight has been told.
        (part("A2", 300, 3, mode="cutscene"), 2),
    )[-1].text
    assert "9S took 50 damage and has 850/1000 HP. 9S made 1 perfect dodge." in end
    assert "A2 took" not in end
