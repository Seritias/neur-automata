import pytest
from helpers import SHARED, Bridge, enemy, line, scene

from neur_automata.context import MESSAGE_LIMIT, Narrator, intro
from neur_automata.controller import Controller
from neur_automata.models import Capabilities, Incoming
from neur_automata.world import Destroyed, WorldTracker


class Feed:
    """Drive tracker, controller and narrator the way NeuroSession does."""

    def __init__(self, *, human="Vedal", provoke=True):
        self.tracker = WorldTracker()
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


def test_intro_explains_roles_and_names_peaceful_targets_only_when_they_are_allowed():
    text = intro("Vedal")
    assert "Vedal controls" in text
    for name in ("pod_target", "pod_fire", "pod_program", "pod_switch", "pod_heal", "pod_status",
                 "pod_light", "pod_taunt", "self_destruct", "berserk", "partner_stance",
                 "choose"):
        assert name in text
    for gone in ("pod_order", "pod_focus", "pod_scan", "pod_engage"):
        assert gone not in text
    assert "peaceful" in text and "peaceful" not in intro("Vedal", provoke=False)


def test_game_start_then_quiet_exploration_sends_nothing():
    feed = Feed()
    assert texts(feed.step(scene(), 0)) == [
        "The game is running: Vedal is playing 2B (1000/1000 HP)."
    ]
    for t in range(1, 60):
        assert feed.step(scene(enemy("calm", hostile=None, distance=10 + t % 5)), t) == []


def test_a_character_change_is_announced_as_now_playing():
    feed = Feed()
    feed.step(scene(player="A2"), 0)
    assert texts(feed.step(scene(player="9S"), 1)) == [
        "Vedal is now playing 9S (1000/1000 HP)."
    ]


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


def test_the_intro_names_the_gun_and_the_rule_as_they_stand():
    assert "Right now the gun is off and the rule is locked." in intro("Vedal")
    again = intro("Vedal", gun_on=True, rule="bullets")
    assert "Right now the gun is on and the rule is bullets." in again


def test_the_end_of_one_enemy_is_reported_once_with_the_rule_that_applies_again():
    feed = Feed()
    a, b = enemy("a"), enemy("b", distance=30)
    feed.step(scene(a, b), 0)
    feed.fire("bullets")
    feed.fire("small-stubby-2")
    [status] = [feed.narrator.status(scene(a, b), feed.controller)[0]]
    assert ("Gun on, shooting Small Stubby [small-stubby-2], and after that enemy bullets "
            "close to 2B and nothing else.") in status
    feed.step(scene(a, b), 1)
    feed.step(scene(a, b.model_copy(update={"hp": 0})), 2)
    feed.step(scene(a), 4)
    [message] = feed.step(scene(a), 6)
    assert message.text == (
        "Your target Small Stubby was destroyed. The rule applies again: bullets."
    )


def test_danger_and_death_are_told_and_only_death_invites_a_reaction():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(player_hp=200), 1)
    [hurt] = feed.step(scene(player_hp=190), 2.6)
    assert (hurt.text, hurt.loud) == ("2B is in danger: 190/1000 HP!", False)
    [down] = feed.step(scene(player_hp=0), 2.7)
    assert (down.text, down.loud) == ("2B has fallen!", True)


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


def test_no_status_is_sent_on_its_own_during_a_long_fight():
    feed = Feed()
    a = enemy("a")
    feed.step(scene(a, pod="A"), 0)
    feed.step(scene(a, pod="A"), 1)
    hurt = a.model_copy(update={"hp": 100})
    sent = [m for t in range(2, 90) for m in feed.step(scene(hurt, pod="A"), t)]
    assert sent == []
    status, shown = feed.narrator.status(scene(hurt, pod="A"), feed.controller)
    assert "Small Stubby [small-stubby-1]: 100/400 HP" in status and shown == ["a"]
    assert "Selected Pod: A" in status


def test_a_crowded_status_still_ends_with_the_gun_the_pod_and_the_program():
    feed = Feed()
    crowd = [
        enemy(f"e{i}", name="Medium Flyer Longname", level=30, attacking_player=True,
              shielded=True, visible=False, hp=12345, max_hp=23456)
        for i in range(12)
    ]
    calm = [enemy(f"c{i}", name="White Boar", kind="wildlife", hostile=False) for i in range(4)]
    snapshot = scene(*crowd, *calm, objective="x" * 170, pod="A")
    feed.step(snapshot, 0)
    status, shown = feed.narrator.status(snapshot, feed.controller)
    assert len(status) <= MESSAGE_LIMIT
    assert status.endswith(
        "Gun off. Switched on, it shoots what Vedal locks onto, otherwise the nearest hostile.\n"
        "Selected Pod: A (gatling gun).\nPod program: Laser, ready."
    )
    # The rows it had to leave out are counted, and their IDs were not shown.
    listed = status.count("[medium-flyer-longname-")
    assert 0 < listed < 8 and f"...and {12 - listed} more hostiles." in status
    assert len(shown) == listed + 3


def test_status_keeps_the_creatures_while_a_hacking_minigame_hides_them():
    feed = Feed()
    feed.step(scene(enemy("a", hp=100, max_hp=400)), 0)
    minigame = scene(mode="hacking")
    feed.step(minigame, 1)
    status, shown = feed.narrator.status(minigame, feed.controller)
    # No action takes a target now, so the row has no ID.
    assert "Hostiles:\n- Small Stubby: 100/400 HP" in status and shown == []
    feed.step(scene(), 2)
    assert "No hostiles nearby." in feed.narrator.status(scene(), feed.controller)[0]


def test_failed_sends_keep_events_until_delivered():
    feed = Feed()
    feed.step(scene(), 0)
    assert feed.step(scene(objective="A"), 1, send=False) == []
    first = feed.step(scene(objective="A"), 2.6, send=False)
    assert texts(first) == ["Objective: A. It is not marked on the map."]
    again = feed.step(scene(objective="A"), 3, send=False)
    assert texts(again) == ["Objective: A. It is not marked on the map."]
    feed.narrator.context_sent(again[0], 3)
    assert feed.step(scene(objective="A"), 5) == []


def test_events_from_an_old_game_process_are_dropped():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(objective="Old"), 1, send=False)
    assert texts(feed.step(scene(session="game-2", objective=""), 5)) == [
        "The game is running: Vedal is playing 2B (1000/1000 HP)."
    ]


def test_text_nobody_speaks_is_forwarded_once_with_its_own_budget():
    feed = Feed()
    feed.step(scene(), -10)
    snapshot = scene(dialogue=[line("1", "Chapter 1", "")])
    [message] = feed.step(snapshot, 0)
    assert message.text == 'Game dialogue:\n"Chapter 1"'
    assert message.dialogue_keys == (("game-1", "1"),)
    assert feed.step(snapshot, 5) == []
    long = [line(str(i), "x" * 400, "") for i in range(5)]
    first = feed.step(scene(dialogue=long), 10)
    assert first[0].text.count('\n"x') == 2
    assert feed.step(scene(dialogue=long), 13) == []  # lines are grouped over 5 s
    assert feed.step(scene(dialogue=long), 15)[0].text.count('\n"x') == 2


def test_a_long_text_screen_is_told_to_its_end():
    feed = Feed()
    feed.step(scene(), -10)
    page = "word " * 158 + "the end."  # 798 characters, as the game's longest
    [message] = feed.step(scene(dialogue=[line("1", page, "")]), 0)
    assert message.text == f'Game dialogue:\n"{page}"'


def test_dialogue_from_an_old_game_process_is_not_sent_after_reload():
    feed = Feed()
    feed.step(scene(dialogue=[line("1", "old", "")]), 0, send=False)
    messages = feed.step(scene(session="game-2", dialogue=[line("1", "new", "")]), 3)
    assert texts(messages)[0] == 'Game dialogue:\n"new"'
    assert "old" not in " ".join(texts(messages))


def test_measured_wildlife_reads_as_calm_or_charging():
    calm = enemy("moose", name="Moose", kind="wildlife", hostile=False, distance=20)
    feed = Feed()
    feed.step(scene(), -1)
    [message] = feed.step(scene(calm), 0)
    assert message.text == "Not hostile nearby: Moose."
    text, _ = feed.narrator.status(scene(calm), feed.controller)
    assert "- Moose [moose-1]: 400/400 HP, 20 m, animal, calm" in text
    charging = enemy(
        "moose", name="Moose", kind="wildlife", hostile=True, attacking_player=True, distance=8
    )
    assert feed.step(scene(charging), 9) == []
    assert texts(feed.step(scene(charging), 10)) == ["Fight started, 1 hostile: Moose."]
    text, _ = feed.narrator.status(scene(charging), feed.controller)
    assert "- Moose [moose-1]: 400/400 HP, 8 m, attacking 2B" in text


def test_game_start_and_area_changes_name_the_place():
    feed = Feed()
    assert texts(feed.step(scene(area=10), 0)) == [
        "The game is running: Vedal is playing 2B in City Ruins (1000/1000 HP)."
    ]
    feed.step(scene(area=160), 1)
    feed.step(scene(area=160), 4.5)
    assert texts(feed.step(scene(area=160), 6.1)) == ["2B entered Resistance Camp."]
    # 0 appears in City Ruins and the Forest alike, so it names nothing.
    for second in (7, 10.5, 12.1):
        assert texts(feed.step(scene(area=0), second)) == []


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


def test_an_area_left_over_from_a_load_does_not_beat_the_room():
    feed = Feed()
    feed.step(scene(room=0x100, area=10), 0)
    # A Chapter Select copies the area code from the save, here the Desert's.
    timeline = (
        [scene(mode="loading", player_hp=None, player_max_hp=None) for _ in range(2)]
        + [scene(room=0x160, area=30) for _ in range(20)]
    )
    heard = [text for second, snapshot in enumerate(timeline, 1)
             for text in texts(feed.step(snapshot, second))]
    assert heard == ["2B entered Forest Zone."]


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


def test_neuro_hears_pascals_village_only_once_the_game_names_it():
    feed = Feed()
    feed.step(scene(room=0x100, area=10), 0)
    for second in (1, 2):
        feed.step(scene(mode="loading", player_hp=None, player_max_hp=None,
                        fast_travel="ft_PV"), second)
    feed.step(scene(room=0x140, area=165), 3)
    assert texts(feed.step(scene(room=0x140, area=165), 4.6)) == [
        "2B fast travelled to an unnamed village."
    ]
    for second in (5, 8.1):
        feed.step(scene(room=0x140, area=165, pascal_named=True), second)
    assert texts(feed.step(scene(room=0x140, area=165, pascal_named=True), 9.7)) == [
        "2B entered Pascal's Village."
    ]


def test_speaker_codes_become_names():
    from neur_automata.context import speaker_name

    assert speaker_name("a1d") == "1D"
    assert speaker_name("a11b") == "11B"
    assert speaker_name("op60") == "Operator 6O"
    assert speaker_name("a9s") == "9S"
    assert speaker_name("9S") == "9S"
    assert speaker_name("Pascal") == "Pascal"
    assert speaker_name("telo") == ""
    assert speaker_name("xyz") == ""
    # The stock machine voice, as in the forest machines' "My king..." banter.
    assert speaker_name("n02") == "Machine"
    assert speaker_name("resi") == "Resistance member"
    feed = Feed()
    feed.step(scene(), -10)
    snapshot = scene(dialogue=[line("sub-1", "Enemy vibrations are growing.", "op60"),
                               line("sub-2", "NieR:Automata", "telo")])
    [message] = feed.step(snapshot, 0)
    # The line with a speaker is a speech message; see test_speech.py.
    assert message.text == 'Game dialogue:\n"NieR:Automata"'


def test_neuro_hears_which_dialogue_choice_the_player_confirmed():
    from neur_automata.models import Dialogue

    feed = Feed()
    feed.step(scene(), -10)
    chosen = Dialogue.model_validate(
        {"id": "cho-12", "speaker": "", "text": "Help her recover her memories.", "choice": True}
    )
    snapshot = scene(dialogue=[line("npc-11", "Will you help me?", "Pascal"), chosen,
                               line("npc-13", "Thank you so much.", "Pascal")])
    [message] = feed.step(snapshot, 0)
    assert message.text == 'Game dialogue:\n2B chose: "Help her recover her memories."'
    assert message.dialogue_keys == (("game-1", "cho-12"),)


@pytest.mark.parametrize("others", [[], [enemy("other", distance=9)]])
def test_neuro_hears_when_her_shots_never_land_and_when_they_do_after_all(others):
    from neur_automata.models import PodFeedback

    firing = PodFeedback(firing=True)
    feed = Feed()
    below = enemy("below", distance=6)
    feed.step(scene(below, *others), 0)
    feed.fire()
    heard = []
    for second in range(1, 16):
        heard += texts(feed.step(scene(below, *others, pod_feedback=firing), second))
    [missing] = [text for text in heard if "shots don't hurt" in text]
    assert missing.startswith(
        "Your Pod's shots don't hurt Small Stubby [small-stubby-1] right now."
    )
    assert ("other hostiles" in missing) == bool(others)
    heard = []
    for second in range(16, 30):
        hurt = below.model_copy(update={"hp": 400 - second})
        heard += texts(feed.step(scene(hurt, *others, pod_feedback=firing), second))
    assert heard == ["Small Stubby [small-stubby-1] takes damage now: 384/400 HP."]


def test_shots_that_land_before_she_heard_that_they_do_not_are_no_news():
    from neur_automata.world import ShotsMissing, ShotsMissingOver

    feed = Feed()
    foe = enemy("a")
    for second in range(3):
        feed.step(scene(foe), second)
    now = scene(foe)
    feed.narrator.add([ShotsMissing(foe, focus=False)], now, 3)
    feed.narrator.add([ShotsMissingOver(foe)], now, 3.1)
    assert [m for t in range(4, 20) for m in feed.step(scene(foe), t)] == []


def test_status_includes_the_players_level_and_healing():
    feed = Feed()
    text, _ = feed.narrator.status(scene(player_level=28, recovery_items=4), feed.controller)
    assert text.splitlines()[0] == "2B: 1000/1000 HP, level 28, 4 recovery items."


def test_allies_are_described_and_never_offered_for_provocation():
    ally = enemy("ally", distance=6, hostile=False, ally=True)
    feed = Feed()
    feed.step(scene(), -1)
    assert feed.step(scene(ally), 0) == []
    text, _ = feed.narrator.status(scene(ally), feed.controller)
    # No ID: pod_target takes no ally.
    assert "- Small Stubby: 400/400 HP, 6 m, fighting on 2B's side" in text


def test_objective_marker_reads_as_a_direction_from_the_humans_view():
    from neur_automata.context import marker_text
    from neur_automata.models import ObjectiveMarker

    def where(**fields):
        return marker_text(ObjectiveMarker(**fields), "2B")

    assert where(distance=118, up=0, ahead=80, right=-87) == (
        "about 120 m away in a straight line, a little to the left of where the camera faces")
    assert where(distance=300, up=40, ahead=-300, right=1) == (
        "about 300 m away in a straight line and 40 m above 2B, the camera faces away from it")
    assert where(distance=4, up=-12) == "about 10 m below 2B"
    assert where(distance=60, up=0) == "about 60 m away in a straight line"


def test_hurt_and_objective_lines_name_the_attacker_and_the_way():
    from neur_automata.models import LastHit, ObjectiveMarker

    feed = Feed()
    moose = enemy("m", name="Moose", kind="wildlife", distance=3, attacking_player=True)
    feed.step(scene(moose, last_hit=LastHit(seq=2)), -1)
    hit = scene(moose, player_hp=400, last_hit=LastHit(seq=3, by="m"))
    lines = " ".join(texts(feed.step(hit, 0) + feed.step(hit, 5)))
    assert "2B is hurt: 400/1000 HP. Hit by Moose [moose-1]." in lines
    marker = ObjectiveMarker(distance=55, up=0, ahead=0, right=55)
    goal = scene(moose, player_hp=400, objective="Find 9S", objective_marker=marker)
    lines = " ".join(texts(feed.step(goal, 40) + feed.step(goal, 42)))
    assert "Objective: Find 9S. The game's current marker is about 60 m away" in lines


def test_status_names_the_partner_android():
    from neur_automata.models import Partner

    feed = Feed()
    text, _ = feed.narrator.status(
        scene(partner=Partner(name="9S", hp=820, max_hp=1100)), feed.controller
    )
    assert text.splitlines()[1] == "Partner: 9S, 820/1100 HP."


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


def test_a_failed_quest_is_told_as_failed_and_not_as_updated():
    from neur_automata.models import Notice

    feed = Feed()
    feed.step(scene(), -1)
    # The game shows the same notice in two windows.
    quests = [Notice(id=f"qst-{n}", text='"Parade Escort" updated!', failed=True) for n in (1, 2)]
    sent = [(m.text, m.loud) for t in (0, 1, 3) for m in feed.step(scene(quests=quests), t)]
    assert sent == [("Quest failed: Parade Escort.", True)]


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


def test_a_document_is_told_once_and_whole_in_a_message_of_its_own():
    from neur_automata.models import Document, Notice

    feed = Feed()
    feed.step(scene(), -1)
    text = "Elapsed time: 00:02:13\n\n" + "The gate is still closed. " * 100
    memo = Document(id="doc-7", title="Escape Plan", text=text)
    done = [Notice(id="qst-8", text='"The Wandering Couple" complete.')]
    sent = [(m.text, m.loud) for t in range(4)
            for m in feed.step(scene(mode="menu", document=memo, quests=done), t)]
    assert sent == [
        (f'A document is on screen: "Escape Plan". Its text:\n{text.strip()}', True),
        ("Quest complete: The Wandering Couple.", True),
    ]
    again = Document(id="doc-9", title="Escape Plan", text=text)
    assert len(feed.step(scene(mode="menu", document=again), 5)) == 1


@pytest.mark.parametrize("mode", ["paused", "loading"])
def test_an_ending_is_told_once_with_its_letter_and_title(mode):
    from neur_automata.models import Ending

    feed = Feed()
    feed.step(scene(), 0)
    reached = Ending(id="ending-3", letter="W", title="broken [W]ings")
    fields = dict(mode=mode, player_hp=None, player_max_hp=None)
    sent = [m for t in range(1, 5) for m in feed.step(scene(**fields, ending=reached), t)]
    assert [(m.text, m.loud, m.always_loud) for m in sent] == [
        ('The game has reached ending W: "broken [W]ings".', True, True)
    ]
    # The same one again, in the same game and without a readable title.
    again = Ending(id="ending-9", letter="W")
    assert texts(feed.step(scene(**fields, ending=again), 60)) == [
        "The game has reached ending W."
    ]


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
    from neur_automata.models import PodState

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


def test_the_status_names_the_nearest_access_point():
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    text, _ = feed.narrator.status(
        scene(access_point=ObjectiveMarker(distance=42, up=0, ahead=40, right=-13)),
        feed.controller,
    )
    assert ("Nearest access point (save and fast travel): about 40 m away in a straight line, "
            "the camera faces it.") in text


def test_the_state_of_a_request_leaves_out_what_does_not_decide_it():
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    snapshot = scene(
        enemy("a", attacking_player=True),
        enemy("m", name="Moose", kind="wildlife", hostile=False),
        objective="Find the missing unit.",
        objective_marker=ObjectiveMarker(distance=120, up=0, ahead=100, right=0),
        access_point=ObjectiveMarker(distance=42, up=0, ahead=40, right=-13),
        light_on=True,
    )
    full, _ = feed.narrator.status(snapshot, feed.controller)
    for part in ("Objective:", "Nearest access point", "Not hostile:", "Pod light on."):
        assert part in full
    brief, _ = feed.narrator.status(snapshot, feed.controller, brief=True)
    assert brief.splitlines() == [
        "2B: 1000/1000 HP.",
        "Hostiles:",
        "- Small Stubby: 400/400 HP, 10 m, attacking 2B",
        "Gun off. Switched on, it shoots what Vedal locks onto, otherwise the nearest hostile.",
        "Pod program: Laser, ready.",
    ]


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


def test_the_program_coming_back_mid_fight_is_said_once():
    assert ready_lines(shooting(), (FIGHT, 2), *recharge(**FIGHT), (FIGHT, 30)) == [
        "The Pod's Laser is ready again."
    ]
    # A cooldown watched in full after a respawn counts.
    cooling, respawned = {**FIGHT, "program_ready": False}, {**FIGHT, "scene": "player-2"}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), *recharge(**respawned)) == [
        "The Pod's Laser is ready again."
    ]


def test_the_missile_burst_coming_back_in_flight_is_said():
    flight = {"mode": "flight", "program_name": "Missile burst", "program_aimed": False,
              "enemies": [enemy("a", distance=150)]}
    assert ready_lines(shooting(), (flight, 2), *recharge(**flight)) == [
        "The flight unit's Missile burst is ready again."
    ]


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


def test_a_ready_laser_is_not_said_when_the_pod_cannot_aim_it():
    shared = {**FIGHT, "capabilities": SHARED.model_copy(update={"program": True, "laser": False})}
    assert ready_lines(shooting(), (shared, 2), *recharge(**shared)) == []


def test_the_status_gives_an_id_only_to_what_an_action_takes():
    idle = enemy("idle", name="Medium Biped", hostile=None, distance=12)
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=16)
    feed = Feed(provoke=False)
    feed.step(scene(), -1)
    text, shown = feed.narrator.status(scene(idle, moose), feed.controller)
    assert "- Medium Biped: 400/400 HP, 12 m, not fighting" in text
    assert "- Moose: 400/400 HP, 16 m, animal" in text
    assert shown == []
    # The creature the human has locked is one pod_target takes.
    locked = scene(idle, moose, human_target="moose")
    text, shown = feed.narrator.status(locked, feed.controller)
    assert "- Moose [moose-1]: 400/400 HP, 16 m, animal, calm, Vedal's lock-on target" in text
    assert "- Medium Biped: " in text and shown == ["moose"]
    provoking = Feed()
    provoking.step(scene(), -1)
    text, shown = provoking.narrator.status(scene(idle, moose), provoking.controller)
    assert "Medium Biped [medium-biped-1]" in text and "Moose [moose-1]" in text
    assert shown == ["idle", "moose"]


@pytest.mark.parametrize("fields, line", [
    ({"mode": "paused"}, "Gun on, shooting what Vedal locks onto, otherwise the nearest hostile. "
     "On hold: the game is paused."),
    ({"capabilities": Capabilities(program=True)},
     "Gun on, shooting what Vedal locks onto, otherwise the nearest hostile. "
     "On hold: the Pod cannot fire right now."),
])
def test_the_status_says_when_her_setting_is_on_hold(fields, line):
    feed = Feed()
    feed.step(scene(enemy("a")), -1)
    feed.fire("locked")
    snapshot = scene(enemy("a"), **fields)
    feed.step(snapshot, 0)
    text, _ = feed.narrator.status(snapshot, feed.controller)
    assert line in text.splitlines()


def test_the_gun_line_says_when_there_is_nothing_to_shoot():
    controller = Controller()
    narrator = Narrator(WorldTracker())
    caps = Capabilities(fire=True, independent_target=True, intercept=True)
    empty = scene(capabilities=caps)
    controller.observe(empty, 0)
    assert controller.execute("pod_target", {"target": "bullets"}, empty).success
    bullets = "Gun on, shooting enemy bullets close to 2B and nothing else."
    idle = f"{bullets} No enemy bullets are close by right now."
    assert narrator.gun_line(empty, controller) == idle
    assert narrator.gun_line(scene(enemy("a"), capabilities=caps), controller) == idle
    busy = scene(capabilities=caps, incoming=Incoming(interceptable=2))
    assert narrator.gun_line(busy, controller) == bullets
    purple = scene(capabilities=caps, incoming=Incoming(unstoppable=2))
    assert narrator.gun_line(purple, controller) == (
        f"{bullets} Only purple bullets are close by right now.")
    controller.execute("pod_fire", {"on": False}, empty)
    assert narrator.gun_line(empty, controller) == (
        "Gun off. Switched on, it shoots enemy bullets close to 2B and nothing else.")
    controller.execute("pod_target", {"target": "locked"}, empty)
    assert narrator.gun_line(empty, controller).endswith(" Nothing to shoot right now.")
    assert "Nothing" not in narrator.gun_line(scene(enemy("a"), capabilities=caps), controller)


async def test_the_status_says_that_the_light_is_on():
    bridge = Bridge()
    for on in (True, False):
        await bridge.step(0, light_on=on)
        lines = (await bridge.act("pod_status"))["message"].splitlines()
        assert ("Pod light on." in lines) == on


@pytest.mark.parametrize("incoming, line", [
    (Incoming(), None),
    (Incoming(interceptable=4), "Enemy bullets close by: 4."),
    (Incoming(interceptable=4, unstoppable=2), "Enemy bullets close by: 6, 2 of them purple."),
])
def test_the_status_counts_the_enemy_bullets(incoming, line):
    snapshot = scene(enemy("a"), incoming=incoming)
    controller = Controller()
    controller.observe(snapshot, 0)
    text, _ = Narrator(WorldTracker()).status(snapshot, controller)
    assert [row for row in text.splitlines() if "bullets" in row] == ([line] if line else [])


@pytest.mark.parametrize("before, after, chips", [
    ({}, {"player_max_hp": 900},
     " 2B's plug-in chips stayed with the old body: the maximum HP is 900 now, not 1000."),
    ({}, {}, ""),
    # Another save was loaded.
    ({"player_level": 12}, {"player_level": 11, "player_max_hp": 900}, ""),
])
def test_the_return_after_a_death_is_one_line_with_the_place_and_the_objective(
        before, after, chips):
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    goal = {"objective": "Find 9S.", "objective_marker": ObjectiveMarker(distance=60, up=0)}
    for t in (0, 2):
        feed.step(scene(location="City Ruins", **goal, **before), t)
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
        "The game's current marker is about 60 m away in a straight line.",
        "Not hostile nearby: Moose.",
    ]


def test_the_chips_that_come_back_from_the_old_body_are_told_once():
    feed = Feed()
    feed.step(scene(bodies_recovered=2), 0)
    sent = [m for t, count in enumerate((2, 3, 3, 3, 3, 0, 0), 1)
            for m in texts(feed.step(scene(bodies_recovered=count), t * 3))]
    assert sent == ["2B got the plug-in chips back from the old body."]
