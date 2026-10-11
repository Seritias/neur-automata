from niero.context import ContextFeed, combat
from niero.controller import Controller
from niero.models import Capabilities, Dialogue, Enemy, Snapshot


def snapshot(**changes):
    data = dict(
        session="session-a",
        seq=1,
        source="simulator",
        mode="world",
        location="Empty test room",
        player="2B",
        player_hp=700,
        player_max_hp=1000,
        capabilities=Capabilities(dialogue=True),
        enemies=[],
        dialogue=[],
    )
    data.update(changes)
    return Snapshot(**data)


def acknowledge(feed, messages):
    for message in messages:
        feed.context_sent(message)


def test_dialogue_is_forwarded_once_and_repeated_snapshot_state_is_suppressed():
    feed = ContextFeed()
    controller = Controller()
    line = Dialogue(id="line-1", speaker="Pod 042", text="Hostiles detected.")
    first = snapshot(dialogue=[line])
    messages = feed.messages(first, controller, 10.0)
    assert any('Pod 042: "Hostiles detected."' in m.text for m in messages)
    assert any("Empty test room" in m.text for m in messages)
    acknowledge(feed, messages)
    second = snapshot(seq=2, dialogue=[line])
    repeated = feed.messages(second, controller, 11.0)
    assert all("Observed game dialogue" not in m.text for m in repeated)


def test_dialogue_budget_bounds_each_message_and_defers_backlog():
    feed = ContextFeed()
    controller = Controller()
    lines = [Dialogue(id=f"line-{i}", speaker="S" * 50, text="x" * 450) for i in range(8)]
    messages = feed.messages(snapshot(dialogue=lines), controller, 10.0)
    dialogue = next(m.text for m in messages if m.text.startswith("Observed game dialogue:"))
    assert len(dialogue) <= 1010
    assert feed.pending
    acknowledge(feed, messages)
    later = feed.messages(snapshot(seq=2, dialogue=lines), controller, 13.0)
    assert any(m.text.startswith("Observed game dialogue:") for m in later)
    assert len(feed.pending) < 8
    acknowledge(feed, later)


def test_empty_enemy_context_is_explicit_and_bounded():
    message = combat(snapshot(), Controller(), limit=240)
    assert "No confirmed targetable hostiles nearby" in message
    assert len(message) <= 240


def test_creature_context_reports_exact_hp_distance_and_omits_blank_location():
    enemy = Enemy(
        id="e-abc",
        name="Moose",
        kind="wildlife",
        hp=10,
        max_hp=50,
        distance=6.4,
        hostile=True,
        visible=None,
        targetable=True,
    )
    message = combat(snapshot(location="", enemies=[enemy]), Controller())
    assert "world. 2B 700/1000 HP." in message
    assert "Moose [e-abc]: 10/50 HP, 6 m; aggro=yes t=yes v=?." in message
    assert "Location unknown" not in message


def test_unknown_maximum_is_explicit_and_known_peaceful_creatures_are_reported():
    enemies = [
        Enemy(
            id="e-unknown",
            name="Boar",
            kind="wildlife",
            hp=14,
            max_hp=None,
            distance=4,
            hostile=False,
            visible=None,
            targetable=True,
        ),
        Enemy(
            id="e-peaceful",
            name="Machine",
            kind="machine",
            hp=30,
            max_hp=90,
            distance=8,
            hostile=False,
            visible=True,
            targetable=True,
        ),
    ]
    message = combat(snapshot(enemies=enemies), Controller())
    assert "Boar [e-unknown]: 14/? HP, 4 m; aggro=no t=yes v=?." in message
    assert "Nearby: aggro=yes 0, aggro=no 2, aggro=? 0." in message
    assert "Not shown: 1 passive." in message


def test_player_state_can_have_unknown_maximum_or_be_unavailable():
    known_current = combat(snapshot(player_hp=514, player_max_hp=None), Controller())
    unavailable = combat(snapshot(player_hp=None, player_max_hp=None), Controller())
    assert "2B 514 HP (max unknown)." in known_current
    assert "Player state unavailable." in unavailable


def test_crowd_context_keeps_whole_rows_and_counts_every_omission():
    enemies = [
        Enemy(
            id=f"hostile-{i}",
            name="Machine",
            kind="machine",
            hp=200 + i,
            max_hp=500,
            distance=5 + i,
            hostile=True,
            visible=True,
            targetable=True,
        )
        for i in range(9)
    ]
    controller = Controller()
    controller.order = controller.order.model_copy(
        update={"strategy": "focus", "focus": "hostile-8"}
    )
    message = combat(snapshot(enemies=enemies), controller, limit=500)
    rows = [line for line in message.splitlines() if "]:" in line]
    assert len(rows) <= 5
    assert any("[hostile-8]" in row for row in rows)
    assert f"{9 - len(rows)} hostiles" in message
    assert len(message) <= 500
    assert all(line.endswith(".") for line in rows)


def test_dialogue_from_an_old_session_is_not_sent_after_reload():
    feed = ContextFeed()
    lines = [Dialogue(id=f"old-{i}", speaker="Old", text="x" * 450) for i in range(8)]
    feed.messages(snapshot(dialogue=lines), Controller(), 10)
    assert feed.pending
    new = Dialogue(id="new", speaker="New", text="We are somewhere else now.")
    messages = feed.messages(snapshot(session="reloaded", dialogue=[new]), Controller(), 11)
    dialogue = next(m.text for m in messages if m.text.startswith("Observed game dialogue"))
    assert "New:" in dialogue and "Old:" not in dialogue
    assert "Old:" not in feed.recap()
    acknowledge(feed, messages)


def test_late_dialogue_acknowledgement_does_not_remove_new_session_line():
    feed = ContextFeed()
    old = Dialogue(id="same-id", speaker="9S", text="Old session")
    prepared = feed.messages(snapshot(dialogue=[old]), Controller(), 0)
    new = old.model_copy(update={"text": "New session"})
    current = snapshot(session="new-session", dialogue=[new])
    feed.ingest(current)
    acknowledge(feed, prepared)

    messages = feed.messages(current, Controller(), 2)
    speech = next(m for m in messages if m.dialogue_keys)
    assert "New session" in speech.text and "Old session" not in speech.text
    acknowledge(feed, messages)
    assert not feed.pending


def test_dialogue_overflow_acknowledges_only_retained_prepared_entries():
    feed = ContextFeed()
    initial = [Dialogue(id=f"line-{i}", speaker="9S", text=f"Line {i}") for i in range(2)]
    prepared = feed.messages(snapshot(dialogue=initial), Controller(), 0)
    added = [Dialogue(id=f"line-{i}", speaker="9S", text=f"Line {i}") for i in range(2, 34)]
    feed.ingest(snapshot(dialogue=added))
    acknowledge(feed, prepared)

    assert len(feed.pending) == 32
    retained = {line.key for line in feed.pending}
    assert retained == {("session-a", f"line-{i}") for i in range(2, 34)}
    message = next(m for m in feed.messages(snapshot(), Controller(), 2) if m.dialogue_keys)
    feed.context_sent(message)
    assert {line.key for line in feed.pending} == retained - set(message.dialogue_keys)


def test_short_fight_is_reported_before_the_regular_context_interval():
    feed = ContextFeed()
    controller = Controller()
    peaceful = Enemy(id="a", name="Small Stubby", hp=50, max_hp=50, distance=6, hostile=False)
    acknowledge(feed, feed.messages(snapshot(enemies=[peaceful]), controller, 10))
    fighting = peaceful.model_copy(update={"hostile": True, "hp": 40})
    messages = feed.messages(snapshot(seq=2, enemies=[fighting]), controller, 10.2)
    assert any("aggro=yes 1" in message.text and "40/50 HP" in message.text for message in messages)
    acknowledge(feed, messages)
    messages = feed.messages(snapshot(seq=3), controller, 12)
    assert any("aggro=yes 0" in message.text for message in messages)
    acknowledge(feed, messages)


def test_combat_state_flicker_is_bounded_without_delaying_dialogue():
    feed = ContextFeed()
    controller = Controller()
    creature = Enemy(id="a", name="Machine", hp=50, max_hp=50, distance=6, hostile=True)
    acknowledge(feed, feed.messages(snapshot(), controller, 0))
    fighting = feed.messages(snapshot(enemies=[creature]), controller, 0.1)
    assert fighting
    acknowledge(feed, fighting)
    calm = feed.messages(snapshot(), controller, 0.2)
    assert not calm
    line = Dialogue(id="speech", speaker="9S", text="Wait!")
    messages = feed.messages(snapshot(dialogue=[line]), controller, 0.3)
    assert len(messages) == 1 and '9S: "Wait!"' in messages[0].text
    acknowledge(feed, messages)
    next_state = feed.messages(snapshot(), controller, 1.1)
    assert next_state
    acknowledge(feed, next_state)
