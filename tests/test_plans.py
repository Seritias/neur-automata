from helpers import FULL, SHARED, enemy, scene, wait_for
from test_session import Running

from neur_automata.context import Narrator, intro
from neur_automata.models import Capabilities, Kill, LastHit
from neur_automata.neuro import actions
from neur_automata.plans import PlanController
from neur_automata.world import Destroyed, WorldTracker

GUARDED = FULL.model_copy(update={"intercept": True})


class Feed:
    """Drive tracker, plan controller and narrator the way NeuroSession does."""

    def __init__(self):
        self.tracker = WorldTracker()
        self.controller = PlanController(tracker=self.tracker, human="Vedal")
        self.narrator = Narrator(self.tracker, human="Vedal", plans=True)
        self.control = None

    def step(self, snapshot, now):
        events = self.tracker.update(snapshot, now, self.controller.neuro_targets(now))
        destroyed = [event for event in events if isinstance(event, Destroyed)]
        events += self.controller.observe(snapshot, now, destroyed)
        self.narrator.add(events, snapshot, now)
        self.control = self.controller.control(snapshot, True, now)
        messages = self.narrator.messages(snapshot, self.controller, now)
        for message in messages:
            self.narrator.context_sent(message)
        return messages

    def plan(self, key, snapshot):
        outcome = self.controller.execute("pod_plan", {"plan": key}, snapshot)
        assert outcome.success, outcome.message
        return outcome.message


def goliath(**fields):
    return enemy("g", **{"name": "Goliath Biped", "hp": 6677, "max_hp": 6677, "distance": 30,
                         **fields})


def stubbies(*distances):
    return [enemy(f"s{i}", distance=d, hp=300 + i) for i, d in enumerate(distances)]


def test_the_pod_is_neuros_from_the_start_and_shoots_what_is_closest():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(enemy("far", distance=30), enemy("near", distance=5)), 1)
    assert feed.control.claim_fire and feed.control.fire and feed.control.target == "near"
    assert not feed.controller.awaiting_order()


def test_a_fight_worth_a_plan_lists_options_built_from_it_and_invites_a_reply():
    feed = Feed()
    feed.step(scene(), 0)
    messages = feed.step(scene(goliath(), *stubbies(5, 6, 7), human_target="s1"), 1)
    combat = next(m for m in messages if m.text.startswith("Combat!"))
    assert not combat.silent
    assert combat.text.endswith(
        "Your options, any time (pod_plan):\n"
        "- boss: Take on Goliath Biped [goliath-biped-1] first (6677 HP).\n"
        "- swarm: Clear out the 3 Small Stubby units, weakest first.\n"
        "- back_up: Back Vedal up on Small Stubby [small-stubby-2].\n"
        "- closest: Shoot whatever is closest. (your plan now)\n"
        "- hold: Stop shooting and leave it to Vedal for now."
    )


def test_a_small_fight_offers_nothing_and_stays_quiet():
    feed = Feed()
    feed.step(scene(), 0)
    messages = feed.step(scene(enemy("a")), 1)
    combat = next(m for m in messages if m.text.startswith("Combat!"))
    assert combat.silent and "pod_plan" not in combat.text


def test_the_boss_plan_takes_the_boss_first_then_keeps_going_for_the_toughest():
    feed = Feed()
    feed.step(scene(), 0)
    medium = enemy("m", name="Medium Biped", hp=2000, max_hp=2000, distance=20)
    fight = scene(goliath(), medium, *stubbies(5))
    feed.step(fight, 1)
    message = feed.plan("boss", fight)
    assert message == (
        "Take on Goliath Biped [goliath-biped-1] first (6677 HP). After that, your Pod's "
        "plan is to go for the boss or the toughest one first, until you pick another."
    )
    feed.step(fight, 2)
    assert feed.control.target == "g"
    feed.step(scene(goliath(hp=0), medium, *stubbies(5)), 3)
    feed.step(scene(medium, *stubbies(5)), 4)
    assert feed.control.target == "m"


def test_a_swarm_plan_clears_the_pack_weakest_first_before_anything_else():
    feed = Feed()
    feed.step(scene(), 0)
    flyer = enemy("f", name="Small Flyer", distance=1, hp=50)
    pack = stubbies(9, 8, 7)
    fight = scene(flyer, *pack)
    feed.step(fight, 1)
    feed.plan("swarm", fight)
    feed.step(fight, 2)
    assert feed.control.target == "s0"
    feed.step(scene(flyer, *pack[1:]), 3)
    assert feed.control.target == "s1"
    feed.step(scene(flyer), 4)
    assert feed.control.target == "f"


def test_revenge_goes_after_whatever_hit_the_android():
    feed = Feed()
    feed.step(scene(last_hit=LastHit(seq=0)), 0)
    biter, other, close = enemy("b", distance=20), enemy("o", distance=15), enemy("c", distance=3)
    feed.step(scene(biter, other, close, last_hit=LastHit(seq=0)), 1)
    hit = scene(biter, other, close, player_hp=800, last_hit=LastHit(seq=1, by="b"))
    feed.step(hit, 2)
    assert feed.control.target == "c"
    assert "Get Small Stubby [small-stubby-1], which just hit 2B" in feed.plan("revenge", hit)
    feed.step(hit, 3)
    assert feed.control.target == "b"
    # The picked one stays first even when another lands a hit.
    feed.step(scene(biter, other, close, player_hp=700, last_hit=LastHit(seq=2, by="o")), 4)
    assert feed.control.target == "b"
    # Then the habit goes after the latest hitter, not the closest.
    feed.step(scene(biter.model_copy(update={"hp": 0}), other, close, player_hp=700,
                    last_hit=LastHit(seq=2, by="o")), 5)
    feed.step(scene(other, close, player_hp=700, last_hit=LastHit(seq=2, by="o")), 6)
    assert feed.control.target == "o"


def test_hold_stops_the_pod_at_once_and_any_plan_starts_it_again_mid_fight():
    feed = Feed()
    feed.step(scene(), 0)
    boss_fight = scene(goliath(boss=True), *stubbies(5, 6))
    feed.step(boss_fight, 1)
    assert "stops shooting" in feed.plan("hold", boss_fight)
    feed.step(boss_fight, 2)
    assert feed.control.claim_fire and not feed.control.fire
    feed.step(scene(goliath(boss=True), *stubbies(5, 6), capabilities=SHARED), 3)
    assert not feed.control.fire
    feed.step(boss_fight, 4)
    feed.plan("boss", boss_fight)
    feed.step(boss_fight, 5)
    assert feed.control.fire and feed.control.target == "g"


def test_hold_lasts_across_fights_until_she_picks_again():
    feed = Feed()
    feed.step(scene(), 0)
    feed.plan("hold", scene())
    for t, snapshot in ((1, scene(*stubbies(5))), (2, scene()), (6, scene()),
                        (7, scene(*stubbies(5)))):
        feed.step(snapshot, t)
        assert not feed.control.fire


def test_switching_plans_mid_fight_takes_effect_at_once():
    feed = Feed()
    feed.step(scene(last_hit=LastHit(seq=0)), 0)
    hit = scene(goliath(), enemy("b", distance=20), enemy("c", distance=3),
                player_hp=800, last_hit=LastHit(seq=1, by="b"))
    feed.step(hit, 1)
    feed.plan("boss", hit)
    feed.step(hit, 2)
    assert feed.control.target == "g"
    feed.plan("revenge", hit)
    feed.step(hit, 3)
    assert feed.control.target == "b"
    feed.plan("closest", hit)
    feed.step(hit, 4)
    assert feed.control.target == "c"


def test_an_option_that_comes_up_mid_fight_is_offered_once():
    feed = Feed()
    feed.step(scene(last_hit=LastHit(seq=0)), 0)
    pair = (enemy("a", distance=4), enemy("b", distance=9))
    start = feed.step(scene(*pair, last_hit=LastHit(seq=0)), 1)
    assert all("pod_plan" not in m.text for m in start)
    hit = scene(*pair, player_hp=800, last_hit=LastHit(seq=1, by="b"))
    news = [m for t in (2, 4) for m in feed.step(hit, t) if "New option" in m.text]
    assert len(news) == 1 and not news[0].silent
    assert news[0].text.endswith(
        "New option (pod_plan):\n- revenge: Get Small Stubby [small-stubby-2], which just hit 2B."
    )
    again = scene(*pair, player_hp=600, last_hit=LastHit(seq=2, by="b"))
    later = [m for t in (5, 7) for m in feed.step(again, t)]
    assert all("New option" not in m.text for m in later)


def test_a_pick_between_fights_sets_the_plan_for_the_next():
    feed = Feed()
    feed.step(scene(), 0)
    message = feed.plan("swarm", scene())
    assert message == ("From now on your Pod's plan is to pick off the weakest first, until "
                       "you pick another.")
    feed.step(scene(enemy("strong", hp=900, max_hp=900, distance=1), enemy("weak", hp=50)), 1)
    assert feed.control.target == "weak"


def test_the_fight_summary_counts_last_hits():
    feed = Feed()
    feed.step(scene(), 0)
    feed.step(scene(enemy("a"), enemy("b")), 1)
    feed.step(scene(kills=[Kill(id="a", by="neuro"), Kill(id="b", by="human")]), 2)
    text = " ".join(m.text for t in (3, 6, 9) for m in feed.step(scene(), t))
    assert "Last hits: your Pod 1, Vedal 1." in text


def test_plans_replace_standing_orders_in_the_action_set_and_intro():
    names = [a["name"] for a in actions(GUARDED, plans=True)]
    assert "pod_plan" in names and "pod_order" not in names
    plan = next(a for a in actions(FULL, plans=True) if a["name"] == "pod_plan")
    assert "guard" not in plan["schema"]["properties"]["plan"]["enum"]
    text = intro("Vedal", plans=True)
    assert "pod_plan" in text and "pod_order" not in text
    assert not PlanController(tracker=WorldTracker()).execute(
        "pod_order", {"order": "nearest"}, scene()).success


async def test_a_big_fight_asks_for_a_plan_with_its_options():
    async with Running(scene(), human="Vedal", plans=True) as run:
        await wait_for(lambda: run.registrations())
        assert "pod_plan" in run.registrations()[0]
        assert run.socket.commands("actions/force") == []
        run.show(scene(goliath(boss=True), capabilities=Capabilities(
            fire=True, independent_target=True)))
        await wait_for(lambda: run.socket.commands("actions/force"))
        force = run.socket.commands("actions/force")[0]["data"]
        assert force["action_names"] == ["pod_plan", "pod_focus"]
        assert force["query"].splitlines()[:2] == [
            "A big fight is starting. What does your Pod do? Pick with pod_plan; "
            "you can switch again any time:",
            "- boss: Take on Goliath Biped [goliath-biped-1] first (6677 HP).",
        ]
        await run.socket.act("plan", "pod_plan", {"plan": "boss"})
        await wait_for(lambda: run.socket.result("plan"))
        assert run.socket.result("plan")["success"]
        assert run.gateway.controls[-1].target == "g"
