import pytest
from helpers import FULL, SHARED, enemy, line, scene

from neur_automata.context import Narrator, intro
from neur_automata.controller import Controller
from neur_automata.models import Capabilities, Incoming
from neur_automata.world import Destroyed, WorldTracker


class Feed:
    """Drive tracker, controller and narrator the way NeuroSession does."""

    def __init__(self, *, human="Vedal", provoke=False):
        self.tracker = WorldTracker()
        self.controller = Controller(
            provoke=provoke, human=human, label=self.tracker.aliases.label,
            resolve=self.tracker.aliases.candidates,
        )
        self.narrator = Narrator(self.tracker, human=human, provoke=provoke)

    def fire(self, target="nearest"):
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
                self.narrator.context_sent(message)
        return messages


def texts(messages):
    return [message.text for message in messages]


def test_intro_explains_roles_and_mentions_pod_engage_only_with_provoke():
    text = intro("Vedal")
    assert "Vedal controls" in text and "take the Pod back" in text
    assert "pod_engage" not in text
    for name in ("pod_target", "pod_fire", "pod_program", "pod_status", "pod_light",
                 "pod_stand_by"):
        assert f"- {name} " in text
    assert "pod_order" not in text and "pod_focus" not in text and "pod_scan" not in text
    assert "Vedal's fire button does nothing while the gun is yours." in text
    assert "pod_engage" in intro("Vedal", provoke=True)


def test_game_start_then_quiet_exploration_sends_nothing():
    feed = Feed()
    assert texts(feed.step(scene(), 0)) == [
        "The game is running: Vedal is playing 2B (1000/1000 HP)."
    ]
    for t in range(1, 60):
        assert feed.step(scene(enemy("calm", hostile=False, distance=10 + t % 5)), t) == []


def test_a_character_change_is_announced_as_now_playing():
    feed = Feed()
    feed.step(scene(player="A2"), 0)
    assert texts(feed.step(scene(player="9S"), 1)) == [
        "Vedal is now playing 9S (1000/1000 HP)."
    ]


def test_combat_start_is_immediate_and_readable():
    feed = Feed()
    feed.step(scene(), 0)
    snapshot = scene(
        enemy("a", distance=8.4, attacking_player=True),
        enemy("b", name="Medium Biped", hp=1200, max_hp=1500, distance=30),
        enemy("calm", hostile=False),
        human_target="b",
    )
    [message] = feed.step(snapshot, 1)
    assert message.text.splitlines() == [
        "Combat! 2 hostiles near 2B (1000/1000 HP):",
        "- Small Stubby [small-stubby-1]: 400/400 HP, 8 m, attacking 2B, your target",
        "- Medium Biped [medium-biped-1]: 1200/1500 HP, 30 m, Vedal's lock-on target",
        "Gun off, target: nearest.",
    ]
    assert message.silent
    assert set(message.disclosed) == {"a", "b"}
    assert feed.step(snapshot, 2) == []


def test_kills_are_batched_and_credited_and_combat_end_summarises():
    feed = Feed()
    a, b = enemy("a", distance=5), enemy("b", distance=12)
    feed.step(scene(a, b), 0)
    feed.fire()
    feed.step(scene(a.model_copy(update={"hp": 20}), b), 1)
    # Ordinary kills collect for a while.
    assert feed.step(scene(a.model_copy(update={"hp": 0}), b), 2) == []
    assert feed.step(scene(b), 3.6) == []
    [kill] = feed.step(scene(b), 7.1)
    assert kill.text == "Destroyed: Small Stubby [small-stubby-1] (your target)."
    feed.step(scene(enemy("b", hp=0, distance=12)), 8)
    feed.step(scene(), 9)
    messages = feed.step(scene(), 11.1)
    assert texts(messages) == [
        "Destroyed: Small Stubby [small-stubby-2] (your target).\n"
        "Combat over. 2B: 1000/1000 HP. 2 hostiles destroyed, 2 of them while your Pod was "
        "shooting them."
    ]


def test_combat_end_counts_shots_at_enemy_fire():
    from neur_automata.models import PodFeedback

    feed = Feed()
    a = enemy("a", distance=5)
    feed.step(scene(a, pod_feedback=PodFeedback(intercept_shots=4)), 0)
    feed.step(scene(enemy("a", hp=0), pod_feedback=PodFeedback(intercept_shots=11)), 1)
    messages = feed.step(scene(pod_feedback=PodFeedback(intercept_shots=11)), 9)
    assert texts(messages)[-1].splitlines()[-1] == (
        "Combat over. 2B: 1000/1000 HP. 1 hostile destroyed, 0 of them while your Pod was "
        "shooting them. Your Pod fired 7 shots at enemy fire heading at 2B."
    )


def test_many_kills_are_summarised():
    feed = Feed()
    crowd = [enemy(f"e{i}", distance=5 + i) for i in range(6)]
    feed.step(scene(*crowd), 0)
    feed.step(scene(*(e.model_copy(update={"hp": 0}) for e in crowd[:5]), crowd[5]), 1)
    [message] = feed.step(scene(crowd[5]), 6.1)
    assert message.text == "Destroyed 5 hostiles."


def test_a_flight_fight_is_narrated_like_one_on_foot():
    from neur_automata.models import Capabilities

    feed = Feed()
    feed.step(scene(), 0)
    feed.fire("locked")
    flight = dict(mode="flight", capabilities=Capabilities(fire=True, program=True),
                  program_name="Missile burst", program_aimed=False)
    engels = enemy("e", name="Engels", hp=29923, max_hp=29923, distance=198, boss=True)
    low = engels.model_copy(update={"hp": 46, "distance": 95})
    frames = [(1, scene(**flight)), (2.1, scene(**flight)), (3, scene(engels, **flight)),
              (4, scene(low, **flight)), (5, scene(low, **flight))]
    frames += [(now, scene(**flight)) for now in (6, 7, 8, 9, 10, 11)]
    said = []
    for now, snapshot in frames:
        said += [(m.silent, m.text) for m in feed.step(snapshot, now)]
    assert said == [
        (False, "2B boarded a flight unit. You run its guns now: with the gun on they fire "
         "where Vedal steers, and pod_program fires its missile burst in all "
         "directions.\nCombat! 1 hostile near 2B (1000/1000 HP):\n"
         "- Engels [engels-1]: 29923/29923 HP, 198 m, boss\n"
         "Gun on, target: locked. The flight unit fires where Vedal steers it."),
        (False, "Engels [engels-1] is almost destroyed: 46/29923 HP."),
        (False, "Destroyed: Engels [engels-1].\nCombat over. 2B: 1000/1000 HP. "
         "1 hostile destroyed."),
    ]
    left = [text for now in (12, 13.1, 30) for text in texts(feed.step(scene(), now))]
    assert left == ["2B left the flight unit. You're back on the Pod."]


def test_the_end_of_one_enemy_is_reported_once_with_the_rule_that_applies_again():
    feed = Feed()
    a, b = enemy("a"), enemy("b", distance=30)
    feed.step(scene(a, b), 0)
    feed.fire("attackers")
    feed.fire("small-stubby-2")
    [status] = [feed.narrator.status(scene(a, b), feed.controller)[0]]
    assert "Gun on, target: Small Stubby [small-stubby-2], then attackers." in status
    feed.step(scene(a, b), 1)
    feed.step(scene(a, b.model_copy(update={"hp": 0})), 2)
    [message] = feed.step(scene(a), 4)
    assert message.text == (
        "Your target Small Stubby [small-stubby-2] was destroyed. The rule applies again: "
        "attackers."
    )


def test_a_targeted_boss_that_vanishes_far_off_at_low_health_was_destroyed():
    feed = Feed()
    engels = enemy("e", name="Engels", hp=13, max_hp=26327, distance=87, boss=True)
    feed.step(scene(engels), 0)
    feed.fire("engels-1")
    feed.step(scene(engels), 1)
    said = [text for now in (2, 3, 4, 5, 6, 7) for text in texts(feed.step(scene(), now))]
    assert said == [
        "Your target Engels [engels-1] was destroyed. The rule applies again: "
        "nearest.\nCombat over. 2B: 1000/1000 HP. 1 hostile destroyed, 1 of them while your Pod "
        "was shooting them."
    ]


def test_danger_death_and_override_invite_a_reaction():
    feed = Feed()
    feed.step(scene(), 0)
    [hurt] = feed.step(scene(player_hp=200), 1)
    assert hurt.text == "2B is in danger: 200/1000 HP!"
    assert hurt.silent is False
    [down] = feed.step(scene(player_hp=0), 2)
    assert down.text == "2B has fallen!"
    [taken] = feed.step(scene(player_hp=0, human_override=True), 3)
    assert taken.text.startswith("Vedal took manual control of the Pod.")
    assert taken.silent is False


def test_minor_events_stay_silent():
    feed = Feed()
    feed.step(scene(), 0)
    goal = "Search for the Resistance"
    assert feed.step(scene(objective=goal), 2) == []
    [message] = feed.step(scene(objective=goal), 3.6)
    assert message.text == "Objective: Search for the Resistance"
    assert message.silent
    feed.step(scene(capabilities=SHARED, objective=goal), 4)
    feed.step(scene(capabilities=SHARED, objective=goal), 5.6)
    [switch] = feed.step(scene(capabilities=SHARED, objective=goal), 7.2)
    assert "only fire where Vedal aims" in switch.text and switch.silent


def test_no_status_is_sent_on_its_own_during_a_long_fight():
    feed = Feed()
    a = enemy("a")
    feed.step(scene(a, pod="A"), 0)
    hurt = a.model_copy(update={"hp": 100})
    sent = [m for t in range(1, 90) for m in feed.step(scene(hurt, pod="A"), t)]
    assert sent == []
    status, shown = feed.narrator.status(scene(hurt, pod="A"), feed.controller)
    assert "Small Stubby [small-stubby-1]: 100/400 HP" in status and shown == ["a"]
    assert "Selected Pod: A" in status


def test_handing_the_pod_back_names_her_setting():
    feed = Feed()
    a = enemy("a")
    feed.step(scene(a), 0)
    feed.fire("weakest")
    [taken] = feed.step(scene(a, human_override=True), 1)
    assert taken.text == (
        "Vedal took manual control of the Pod. Your Pod actions are paused until they hand "
        "it back."
    )
    [back] = feed.step(scene(a), 2)
    assert back.text == "Vedal handed the Pod back to you. Gun on, target: weakest."


def test_crowds_are_bounded_and_counted():
    feed = Feed()
    feed.step(scene(), 0)
    crowd = [enemy(f"e{i}", distance=i + 1, name="Small Stubby") for i in range(40)]
    [message] = feed.step(scene(*crowd), 1)
    assert "Combat! 40 hostiles" in message.text
    assert "- ...and 34 more hostiles." in message.text
    assert len(message.disclosed) == 6
    assert len(message.text) <= 1200


def test_failed_sends_keep_events_until_delivered():
    feed = Feed()
    feed.step(scene(), 0)
    assert feed.step(scene(objective="A"), 1, send=False) == []
    first = feed.step(scene(objective="A"), 2.6, send=False)
    assert texts(first) == ["Objective: A"]
    again = feed.step(scene(objective="A"), 3, send=False)
    assert texts(again) == ["Objective: A"]
    feed.narrator.context_sent(again[0])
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


def test_dialogue_from_an_old_game_process_is_not_sent_after_reload():
    feed = Feed()
    feed.step(scene(dialogue=[line("1", "old", "")]), 0, send=False)
    messages = feed.step(scene(session="game-2", dialogue=[line("1", "new", "")]), 3)
    assert texts(messages)[0] == 'Game dialogue:\n"new"'
    assert "old" not in " ".join(texts(messages))


def test_calm_creatures_are_mentioned_only_with_provocation_enabled():
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=20)
    plain = Feed()
    plain.step(scene(), -1)
    assert plain.step(scene(moose), 0) == []
    feed = Feed(provoke=True)
    feed.step(scene(), -1)
    [message] = feed.step(scene(moose), 0)
    assert message.text.splitlines() == [
        "Not hostile nearby (pod_engage could provoke them):",
        "- Moose [moose-1]: 400/400 HP, 20 m, animal, calm",
    ]
    assert feed.step(scene(moose), 100) == []


def test_measured_wildlife_reads_as_calm_or_charging():
    calm = enemy("moose", name="Moose", kind="wildlife", hostile=False, distance=20)
    feed = Feed(provoke=True)
    feed.step(scene(), -1)
    [message] = feed.step(scene(calm), 0)
    assert message.text.splitlines()[1] == "- Moose [moose-1]: 400/400 HP, 20 m, animal, calm"
    charging = enemy(
        "moose", name="Moose", kind="wildlife", hostile=True, attacking_player=True, distance=8
    )
    messages = feed.step(scene(charging), 10)
    assert "- Moose [moose-1]: 400/400 HP, 8 m, attacking 2B" in " ".join(texts(messages))


def test_calm_creatures_in_a_failed_send_are_mentioned_again():
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=20)
    feed = Feed(provoke=True)
    feed.step(scene(), -1)
    assert feed.step(scene(moose), 0, send=False)
    [message] = feed.step(scene(moose), 50)
    assert "Moose [moose-1]" in message.text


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


def test_neuro_hears_when_her_shots_never_land():
    from neur_automata.models import PodFeedback

    feed = Feed()
    below = enemy("below", distance=6)
    feed.step(scene(below), 0)
    feed.fire()
    heard = []
    for second in range(1, 16):
        heard += texts(feed.step(scene(below, pod_feedback=PodFeedback(firing=True)), second))
    assert any(
        "Your Pod's shots aren't reaching Small Stubby [small-stubby-1] (blocked or out of "
        "reach). It shoots other hostiles for a while." in text for text in heard
    ), heard


def test_health_milestones_of_an_enemy_killed_in_the_same_batch_are_dropped():
    feed = Feed()
    flyer = enemy("f", name="Medium Flyer/Small Flyer", hp=5110, max_hp=5110, distance=20)
    feed.step(scene(flyer), 0)
    heard = []
    for now, hp in ((0.2, 1758), (0.4, 499), (0.6, 0)):
        heard += texts(feed.step(scene(flyer.model_copy(update={"hp": hp})), now))
    heard += texts(feed.step(scene(), 3))
    assert heard == ["Destroyed: Flyer [flyer-1]."]


def test_rows_show_level_boss_and_shields():
    feed = Feed()
    feed.step(scene(), -1)
    engels = enemy("e", name="Engels", hp=60000, max_hp=60000, distance=40, level=26, boss=True)
    walled = enemy("w", name="Medium Biped", distance=12, level=12, shielded=True)
    [message] = feed.step(scene(engels, walled), 0)
    # The rule passes over the shielded one, so the boss is her target and comes first.
    assert message.text.splitlines()[1:3] == [
        "- Engels [engels-1]: 60000/60000 HP, 40 m, level 26, boss, your target",
        "- Medium Biped [medium-biped-1]: 400/400 HP, 12 m, level 12, "
        "shielded, takes no damage right now",
    ]
    assert not message.silent  # a boss fight is worth a reaction


def test_status_includes_the_players_level_and_healing():
    feed = Feed()
    text, _ = feed.narrator.status(scene(player_level=28, recovery_items=4), feed.controller)
    assert text.splitlines()[0] == "2B: 1000/1000 HP, level 28, 4 recovery items."


def test_allies_are_described_and_never_offered_for_provocation():
    ally = enemy("ally", distance=6, hostile=False, ally=True)
    feed = Feed(provoke=True)
    feed.step(scene(), -1)
    assert feed.step(scene(ally), 0) == []
    text, _ = feed.narrator.status(scene(ally), feed.controller)
    # No ID: neither pod_target nor pod_engage takes an ally.
    assert "- Small Stubby: 400/400 HP, 6 m, fighting on 2B's side" in text


def test_rows_say_when_the_pod_has_no_line_of_sight():
    feed = Feed()
    feed.step(scene(), -1)
    [message] = feed.step(scene(enemy("b", distance=13, visible=False)), 0)
    assert message.text.splitlines()[1] == (
        "- Small Stubby [small-stubby-1]: 400/400 HP, 13 m, out of the Pod's line of sight"
    )


def test_objective_marker_reads_as_a_direction_from_the_humans_view():
    from neur_automata.context import marker_text
    from neur_automata.models import ObjectiveMarker

    def where(**fields):
        return marker_text(ObjectiveMarker(**fields), "2B")

    assert where(distance=118, up=0, ahead=80, right=-87) == "about 120 m ahead to the left"
    assert where(distance=300, up=30, ahead=-300, right=1) == "about 300 m behind, up high"
    assert where(distance=4, up=-12) == "a few metres away, below"
    assert where(distance=60, up=0) == "about 60 m"
    assert where(distance=20, up=0, radius=25, ahead=20, right=0) == "2B is in the objective area"
    assert marker_text(None, "2B") == ""


def test_hurt_and_objective_lines_name_the_attacker_and_the_way():
    from neur_automata.models import LastHit, ObjectiveMarker

    feed = Feed()
    moose = enemy("m", name="Moose", kind="wildlife", distance=3, attacking_player=True)
    feed.step(scene(moose, last_hit=LastHit(seq=2)), -1)
    hit = scene(moose, player_hp=400, last_hit=LastHit(seq=3, by="m"))
    lines = " ".join(texts(feed.step(hit, 0) + feed.step(hit, 2)))
    assert "2B is hurt: 400/1000 HP. Hit by Moose [moose-1]." in lines
    marker = ObjectiveMarker(distance=55, up=0, ahead=0, right=55)
    goal = scene(moose, player_hp=400, objective="Find 9S", objective_marker=marker)
    lines = " ".join(texts(feed.step(goal, 20) + feed.step(goal, 22)))
    assert "Objective: Find 9S (about 60 m to the right)" in lines


def test_pickups_arrive_as_one_quiet_line_with_counts():
    from neur_automata.models import Notice

    feed = Feed()
    feed.step(scene(), -100)

    def got(*items):
        return [Notice(id=f"get-{i}", text=text) for i, text in items]

    first = scene(pickups=got((1, "Iron Ore obtained."), (2, "30 G obtained."),
                              (5, "1,000 G obtained.")))
    [message] = [m for m in feed.step(first, 0) if "picked up" in m.text]
    assert message.text == "2B picked up: Iron Ore, 1030 G."
    assert message.silent
    # Repeats of the same ids are not news; new ones wait for the next window.
    later = scene(pickups=got((1, "Iron Ore obtained."), (3, "Iron Ore obtained."),
                              (4, "Iron Ore obtained.")))
    assert not [m for m in feed.step(later, 5) if "picked up" in m.text]
    [message] = [m for m in feed.step(later, 21) if "picked up" in m.text]
    assert message.text == "2B picked up: Iron Ore x2."


def test_kills_credit_whose_blow_finished_the_machine():
    from neur_automata.models import Kill

    feed = Feed()
    a, b = enemy("a", distance=5), enemy("b", distance=9)
    feed.step(scene(a, b), 0)
    feed.fire()
    feed.step(scene(a, b), 1)
    # The Pod was shooting "a" but the human's sword finished it; "b" fell to Neuro's shot.
    gone = scene(kills=[Kill(id="a", by="human"), Kill(id="b", by="neuro")])
    lines = " ".join(texts(feed.step(gone, 2) + feed.step(gone, 9)))
    assert (
        "Destroyed: Small Stubby [small-stubby-1] (your target; Vedal finished it), "
        "Small Stubby [small-stubby-2] (your shot finished it)."
    ) in lines


def test_a_reused_id_does_not_inherit_the_old_kill_credit():
    from neur_automata.models import Kill

    feed = Feed()
    a = enemy("a", distance=5)
    feed.step(scene(a), 0)
    first = " ".join(texts(feed.step(scene(kills=[Kill(id="a", by="neuro")]), 1)))
    first += " ".join(texts(feed.step(scene(), 9)))
    assert "(your shot finished it)" in first
    # The game hands the dead machine's handle to a new one, which the human kills.
    feed.step(scene(enemy("a", distance=6)), 20)
    later = " ".join(
        texts(feed.step(scene(), 21) + feed.step(scene(), 23) + feed.step(scene(), 25))
    )
    assert "Small Stubby" in later
    assert "(your shot finished it)" not in later


def test_perfect_dodges_and_access_points():
    from neur_automata.models import ObjectiveMarker

    feed = Feed()
    feed.step(scene(player="9S", perfect_dodges=3), -1)
    dodged = scene(player="9S", perfect_dodges=4)
    lines = " ".join(texts(feed.step(dodged, 0) + feed.step(dodged, 2)))
    assert "Vedal pulled off a perfect dodge." in lines
    # The same dodge count is not news again.
    again = " ".join(texts(feed.step(dodged, 30) + feed.step(dodged, 32)))
    assert "dodge" not in again
    text, _ = feed.narrator.status(
        scene(access_point=ObjectiveMarker(distance=42, up=0, ahead=40, right=-13)),
        feed.controller,
    )
    assert "Nearest access point (save and fast travel): about 40 m ahead." in text


def test_status_names_the_partner_android():
    from neur_automata.models import Partner

    feed = Feed()
    text, _ = feed.narrator.status(
        scene(partner=Partner(name="9S", hp=820, max_hp=1100)), feed.controller
    )
    assert text.splitlines()[1] == "Partner: 9S, 820/1100 HP."


def test_quest_notices_and_level_ups():
    from neur_automata.models import Notice

    feed = Feed()
    feed.step(scene(player_level=27), -1)
    quests = [
        Notice(id="qst-1", text='"Jean-Paul\'s Pod" accepted.'),
        Notice(id="qst-2", text='"Amusement Park Rescue" updated!'),
        Notice(id="qst-3", text='Reported "Emil\'s Memories".'),
        Notice(id="qst-4", text="Save complete."),  # another center message
        Notice(id="qst-5", text='"The Wandering Couple" complete.'),
    ]
    # The higher level has to hold for two snapshots.
    lines = " ".join(
        " ".join(texts(feed.step(scene(player_level=28, quests=quests), t))) for t in (0, 1, 3)
    )
    assert "Quest accepted: Jean-Paul's Pod." in lines
    assert "Quest updated: Amusement Park Rescue." in lines
    assert "Quest reported: Emil's Memories." in lines
    assert "Quest complete: The Wandering Couple." in lines
    assert "Save" not in lines
    assert "2B reached level 28." in lines
    # A load into another save at a higher level is not a level up.
    assert "level" not in " ".join(texts(feed.step(scene(scene="player-2", player_level=40), 30)))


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
    return [(m.text, m.silent) for m in play(feed, *spans) if "ready" in m.text]


FIGHT = {"enemies": [enemy("a")]}


def shooting(**kwargs):
    feed = Feed(**kwargs)
    feed.fire()
    return feed


def test_the_program_coming_back_mid_fight_is_said_once_and_loud():
    assert ready_lines(shooting(), (FIGHT, 2), *recharge(**FIGHT), (FIGHT, 30)) == [
        ("The Pod's Laser is ready again.", False)
    ]
    # A cooldown watched in full after a respawn counts.
    cooling, respawned = {**FIGHT, "program_ready": False}, {**FIGHT, "scene": "player-2"}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 5), *recharge(**respawned)) == [
        ("The Pod's Laser is ready again.", False)
    ]


def test_the_missile_burst_coming_back_in_flight_is_said():
    flight = {"mode": "flight", "program_name": "Missile burst", "program_aimed": False,
              "enemies": [enemy("a", distance=150)]}
    assert ready_lines(shooting(), (flight, 2), *recharge(**flight)) == [
        ("The flight unit's Missile burst is ready again.", False)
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
    # Vedal switched to a Pod with another program before the line went out.
    swapped = {**FIGHT, "program_name": "Repair", "program_aimed": False}
    assert ready_lines(shooting(), (FIGHT, 2), (cooling, 11), (FIGHT, 0.5), (swapped, 3)) == []


def test_a_ready_program_is_not_said_while_vedal_has_the_pod():
    taken = {**FIGHT, "human_override": True}
    assert ready_lines(shooting(), (FIGHT, 2), *recharge(**taken)) == []


def test_a_ready_laser_is_not_said_when_the_pod_cannot_aim_it():
    shared = {**FIGHT, "capabilities": SHARED.model_copy(update={"program": True})}
    assert ready_lines(shooting(), (shared, 2), *recharge(**shared)) == []


TANK = enemy("e-1180", name="Goliath Tank", hp=20000, max_hp=20000, distance=30)
INTERCEPT = FULL.model_copy(update={"intercept": True})


def fire(interceptable, unstoppable=0, shooter="e-1180", **fields):
    incoming = Incoming(interceptable=interceptable, unstoppable=unstoppable, shooter=shooter)
    return {"enemies": [TANK], "capabilities": INTERCEPT, "incoming": incoming, **fields}


def barrage_lines(feed, *spans):
    return [(m.text, m.silent) for m in play(feed, *spans) if "incoming" in m.text]


def test_a_barrage_is_said_once_loud_naming_the_shooter_and_what_would_stop_it():
    assert barrage_lines(
        shooting(), (fire(0), 1), (fire(8, 4), 3), (fire(0), 4), (fire(8, 4), 3),
        (fire(0), 30), (fire(8), 2),
    ) == [
        ("Goliath Tank [goliath-tank-1] is firing a barrage at 2B: 12 shots incoming, 4 your "
         "Pod can't stop. With the gun on and the target attackers, your Pod shoots down "
         "the rest.", False),
        # The second barrage fell within the quiet time; the third did not.
        ("Goliath Tank [goliath-tank-1] is firing a barrage at 2B: 8 shots incoming. "
         "With the gun on and the target attackers, your Pod shoots them down.", False),
    ]


def test_on_attackers_the_barrage_is_her_pod_shooting_it_down():
    feed = Feed()
    feed.fire("attackers")
    assert barrage_lines(feed, (fire(0), 1), (fire(8, 4), 2), (fire(0), 34),
                         (fire(5, shooter=None), 2)) == [
        ("Goliath Tank [goliath-tank-1] is firing a barrage at 2B: 12 shots incoming, 4 your "
         "Pod can't stop. Your Pod is shooting down the rest.", False),
        ("Enemy fire is heading at 2B: 5 shots incoming. Your Pod is shooting them down.",
         False),
    ]


def test_one_enemy_or_a_silent_gun_keeps_the_pod_off_enemy_fire_even_on_attackers():
    feed = Feed()
    feed.step(scene(**fire(0)), 0)
    feed.fire("attackers")
    feed.fire("e-1180")
    [(text, _)] = barrage_lines(feed, (fire(0), 1), (fire(6), 2))
    assert text.endswith(
        "6 shots incoming. With the gun on and the target attackers, your Pod shoots them down."
    )
    silent = Feed()
    silent.controller.execute("pod_target", {"target": "attackers"}, scene(**fire(0)))
    [(text, _)] = barrage_lines(silent, (fire(0), 1), (fire(6), 2))
    assert text.endswith("your Pod shoots them down.")


def test_stray_shots_purple_fire_and_no_interception_are_not_a_barrage():
    assert barrage_lines(shooting(), (fire(0), 1), (fire(2, 1), 5)) == []
    # One snapshot of many shots is a misread, not a barrage.
    assert barrage_lines(shooting(), (fire(0), 1), (fire(9), 0.5), (fire(0), 3)) == []
    # At the adapter's 100 ms rate, a volley must hold for 0.3 s.
    for held, told in ((0.2, 0), (0.3, 1)):
        feed, sent = shooting(), []
        feed.step(scene(**fire(0)), 0)
        for tick in range(round(held * 10) + 1):
            sent += feed.step(scene(**fire(9)), 1 + tick / 10)
        assert sum("incoming" in m.text for m in sent) == told
    # Purple shots alone: no setting of hers can stop them.
    assert barrage_lines(shooting(), (fire(0), 1), (fire(0, 12), 5)) == []
    assert barrage_lines(shooting(), (fire(0, capabilities=FULL), 1),
                         (fire(8, capabilities=FULL), 5)) == []
    assert barrage_lines(shooting(), (fire(0), 1), (fire(8, human_override=True), 5)) == []
    # A pause inside a barrage does not make it a second one.
    assert len(barrage_lines(shooting(), (fire(0), 1), (fire(8), 2), (fire(8, mode="paused"), 5),
                             (fire(8), 2))) == 1


def test_the_status_gives_an_id_only_to_what_an_action_takes():
    idle = enemy("idle", name="Medium Biped", hostile=None, distance=12)
    moose = enemy("moose", name="Moose", kind="wildlife", hostile=None, distance=16)
    feed = Feed()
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
    provoking = Feed(provoke=True)
    provoking.step(scene(), -1)
    text, shown = provoking.narrator.status(scene(idle, moose), provoking.controller)
    assert "Medium Biped [medium-biped-1]" in text and "Moose [moose-1]" in text
    assert shown == ["idle", "moose"]


@pytest.mark.parametrize("fields, line", [
    ({"human_override": True},
     "Gun on, target: weakest. On hold: Vedal has manual control of the Pod right now."),
    ({"mode": "paused"}, "Gun on, target: weakest. On hold: the game is paused."),
    ({"capabilities": Capabilities(program=True)},
     "Gun on, target: weakest. On hold: the Pod cannot fire right now."),
])
def test_the_status_says_when_her_setting_is_on_hold(fields, line):
    feed = Feed()
    feed.step(scene(enemy("a")), -1)
    feed.fire("weakest")
    snapshot = scene(enemy("a"), **fields)
    feed.step(snapshot, 0)
    text, _ = feed.narrator.status(snapshot, feed.controller)
    assert line in text.splitlines()
