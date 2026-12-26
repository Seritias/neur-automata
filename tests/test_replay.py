import json

import pytest
from helpers import enemy, line, scene

from neur_automata.context import intro
from neur_automata.replay import translated, write_replay

STUBBY = {"distance": 12.0, "attacking_player": True}


def recording(path, registered=(), human="Vedal", **told):
    """Forty seconds of play: an old order, a fight with a kill, low HP, then the game closes."""
    rows = []

    def add(at, kind, data):
        rows.append({"schema": 1, "event_id": len(rows) + 1, "t": 100 + at,
                     "kind": kind, "data": data})

    def out(at, command, data):
        add(at, "out", {"command": command, "game": "NieR:Automata", "data": data})

    add(0.0, "ws_connection", {"state": "connected"})
    out(0.0, "context", {"message": intro(human, **told), "silent": True})
    for index, name in enumerate(registered):
        out(0.1 + index / 10, "actions/register", {"actions": [{"name": name}]})
    add(0.5, "adapter_connection", {"state": "connected"})
    for step in range(400):
        at = round(1 + step / 10, 1)
        fields = {"seq": step + 1, "recovery_items": 3}
        if at >= 5:
            fields["dialogue"] = [line("say-1", "Watch out!")]
        if 30 <= at < 32:
            fields["player_hp"] = 200
        if 20 <= at < 26:
            fields["program_ready"] = False
        creatures = []
        if 10 <= at < 28:
            creatures = [enemy("e1", hp=400 if at < 20 else 100, **STUBBY)]
        elif 28 <= at < 28.5:
            creatures = [enemy("e1", hp=0, **STUBBY)]
        add(at, "snapshot", scene(*creatures, **fields).model_dump())
        add(at + 0.01, "control_attempt", {})
        # Two fields that protocol 9 had for a while.
        add(at + 0.01, "control", {"screen_nonce": 1, "screen_text": "Pod gun: on"})
        if step == 30:
            add(at + 0.02, "in", {"command": "action", "data": {
                "id": "a1", "name": "pod_order", "data": '{"order": "nearest"}'}})
    add(41.0, "adapter_connection", {"state": "disconnected"})
    add(60.0, "ws_connection", {"state": "disconnected"})
    directory = path / "recording"
    directory.mkdir(parents=True)
    # Two segments, and a last line cut short by a crash.
    lines = [json.dumps(row, separators=(",", ":")) + "\n" for row in rows]
    (directory / "events-000001.jsonl").write_text("".join(lines[:300]))
    (directory / "events-000002.jsonl").write_text("".join(lines[300:]) + '{"schema":1,"eve')
    return path


def replay(path, out, **options):
    text = write_replay(path, out, **options)
    messages = [json.loads(row) for row in (out / "messages.jsonl").read_text().splitlines()]
    return json.loads((out / "metrics.json").read_text()), messages, text


def test_replay_sends_what_the_bridge_would_have_sent(tmp_path):
    report, messages, text = replay(recording(tmp_path / "session"), tmp_path / "out")
    assert report["options"] == {"human": "Vedal", "provoke": True, "program_kit": True,
                                 "movement_programs": False, "actions": "injected"}
    contexts = [m for m in messages if m["command"] == "context"]
    assert [m["type"] for m in contexts] == [
        "introduction", "game started", "card", "fight start",
        "fight update", "fight update", "fight end", "game closed",
    ]
    # The spoken line is a speech message and no context message carries it.
    spoken = [m for m in messages if m["command"].startswith("speech/")]
    assert [(m["command"], m["data"]["id"]) for m in spoken] == [
        ("speech/started", "game-1:say-1"), ("speech/ended", "game-1:say-1"),
    ]
    assert spoken[0]["type"] == "story dialogue"
    assert (spoken[0]["data"]["speaker"], spoken[0]["data"]["text"]) == ("9S", "Watch out!")
    assert spoken[0]["t"] == pytest.approx(5.0, abs=0.2)
    assert spoken[1]["t"] == pytest.approx(6.65, abs=0.2)
    assert not any("Watch out!" in m["data"]["message"] for m in contexts)
    # Virtual time: the fight is announced a second after its hostile appeared, and the
    # game is called closed ten seconds after its last snapshot.
    assert contexts[3]["t"] == pytest.approx(11.0, abs=0.2)
    assert contexts[-1]["data"]["message"] == "The game has closed."
    assert contexts[-1]["t"] == pytest.approx(51.0, abs=0.3)
    assert report["replay"]["forces"] == {}
    # The recorded pod_order is answered as the action it is today.
    [result] = [m for m in messages if m["command"] == "action/result"]
    assert result["data"]["id"] == "a1" and result["data"]["success"]
    assert "The gun is on now." in result["data"]["message"]
    assert result["t"] == pytest.approx(4.0, abs=0.1)
    assert report["actions"]["recorded"] == report["actions"]["injected"] == 1
    assert report["actions"]["translated"] == {"pod_order": 1}
    assert contexts[3]["data"]["message"] == "Fight started, 1 hostile: Small Stubby."
    # The per-type table keeps the row, so older recordings stay comparable.
    assert "| story dialogue | 1 |" in text


def test_replay_metrics(tmp_path):
    report, messages, _ = replay(recording(tmp_path / "session"), tmp_path / "out")
    context = report["replay"]["context"]
    sizes = [len(m["data"]["message"]) for m in messages if m["command"] == "context"]
    assert context["chars"] == sum(sizes)
    assert context["chars_per_minute"] == pytest.approx(sum(sizes) / (39.9 / 60), abs=0.1)
    assert context["loud"] == sum(
        not m["data"]["silent"] for m in messages if m["command"] == "context"
    )
    # Speech text is counted next to context text: the speaker and the line.
    speech, total = report["replay"]["speech"], report["replay"]["total"]
    assert speech == {
        "lines": 1,
        "never_ended": 0,
        "chars": len("9S") + len("Watch out!"),
        "chars_per_minute": pytest.approx(12 / (39.9 / 60), abs=0.1),
    }
    assert total["chars"] == context["chars"] + 12
    assert "story dialogue" not in context["by_type"]
    assert report["recording"]["speech"]["lines"] == 0
    fight, = report["replay"]["fights"]["list"]
    assert fight["start"] == pytest.approx(10.0, abs=0.1)
    # Its start, the program ready again, the android hurt, and its end with the kill.
    assert (fight["messages"], fight["story_dialogue"]) == (4, 0)
    assert report["recording"]["context"]["messages"] == 1

    def spans(name):
        return [pytest.approx(window, abs=0.15) for window in report["windows"][name]]

    assert spans("moment: hostile present") == [[10, 28]]
    assert spans("moment: program ready, hostile present") == [[10, 20], [26, 28]]
    assert spans("moment: android under 25% HP, recovery item in stock") == [[30, 32]]
    # Withdrawn once the game has been gone for ten seconds.
    assert spans("pod_fire: registered") == [[1, 51]]


def test_replay_counts_text_outside_context_messages(tmp_path):
    report, messages, text = replay(recording(tmp_path / "session"), tmp_path / "out")
    results = [m for m in messages if m["command"] == "action/result"]
    other = report["replay"]["other_text"]
    assert other["action result"]["chars"] == sum(
        len(m["data"]["message"]) for m in results
    ) > 0
    assert other["action description"]["chars"] == sum(
        len(action["description"])
        for m in messages
        if m["command"] == "actions/register"
        for action in m["data"]["actions"]
    ) > 0
    assert "| Action result characters a minute |" in text


@pytest.mark.parametrize("human, kit, movement", [
    ("Vedal", True, True), ("Vedal", True, False), ("the human", False, False)])
def test_replay_reads_the_name_and_the_kit_from_the_introduction(tmp_path, human, kit, movement):
    session = recording(tmp_path / "session", human=human, program_kit=kit,
                        movement_programs=movement)
    report, messages, _ = replay(session, tmp_path / "out")
    options = report["options"]
    assert (options["human"], options["program_kit"], options["movement_programs"]) == (
        human, kit, movement)
    offered = [action for m in messages if m["command"] == "actions/register"
               for action in m["data"]["actions"] if action["name"] == "pod_program"]
    assert offered


def test_replay_is_deterministic(tmp_path):
    session = recording(tmp_path / "session")
    for name in ("one", "two"):
        replay(session, tmp_path / name)
    for name in ("messages.jsonl", "metrics.json", "metrics.md"):
        assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "two" / name).read_bytes()


def test_replay_can_drop_neuros_actions(tmp_path):
    report, messages, _ = replay(
        recording(tmp_path / "session"), tmp_path / "out", drop_actions=True
    )
    assert report["actions"]["recorded"] == 1 and report["actions"]["injected"] == 0
    assert not [m for m in messages if m["command"] == "action/result"]
    card = next(m for m in messages if m.get("type") == "card")
    assert "Gun off. Switched on, it shoots what Vedal locks onto" in card["data"]["message"]


@pytest.mark.parametrize(("name", "data", "new"), [
    ("pod_order", '{"order": "hold"}', ("pod_fire", {"on": False})),
    ("pod_order", '{"order": "protect"}', ("pod_target", {"target": "locked"})),
    ("pod_order", '{"order": "assist"}', ("pod_target", {"target": "locked"})),
    ("pod_order", '{"order": "nearest"}', ("pod_target", {"target": "locked"})),
    ("pod_order", '{"order": "weakest"}', ("pod_target", {"target": "locked"})),
    ("pod_focus", '{"target": "small-stubby-2"}', ("pod_target", {"target": "small-stubby-2"})),
    ("pod_engage", '{"target": "moose-1"}', ("pod_target", {"target": "moose-1"})),
    ("pod_scan", None, ("pod_status", None)),
    ("pod_target", '{"target": "nearest"}', ("pod_target", {"target": "locked"})),
    ("pod_target", '{"target": " Attackers"}', ("pod_target", {"target": "locked"})),
    ("pod_target", '{"target": "weakest"}', ("pod_target", {"target": "locked"})),
])
def test_old_actions_are_translated(name, data, new):
    assert translated(name, data) == new


def test_actions_of_today_and_broken_old_ones_are_replayed_as_recorded():
    assert translated("pod_program", None) is None
    for target in ("locked", "bullets", "small-stubby-2"):
        assert translated("pod_target", f'{{"target": "{target}"}}') is None
    # The old bridge refused it.
    assert translated("pod_target", '{"target": "nearest", "also": 1}') is None
    assert translated("pod_order", '{"order": "charge"}') is None
    assert translated("pod_order", "not json") is None
    assert translated("pod_order", '{"order": []}') is None
    # pod_focus never took a rule, and pod_target would set it.
    assert translated("pod_focus", '{"target": "Locked"}') is None


def as_protocol_4(session):
    """Rewrite a recording as the last bridge of protocol 4 would have written it."""
    new = {"pods", "recovery_by_size", "player_action", "difficulty", "self_destruct_enabled",
           "choice", "berserk"}
    for file in (session / "recording").glob("events-*.jsonl"):
        lines = file.read_text().splitlines()
        for index, text in enumerate(lines):
            if '"kind":"snapshot"' not in text:
                continue
            row = json.loads(text)
            row["data"] = {k: v for k, v in row["data"].items() if k not in new}
            row["data"]["protocol"] = 4
            for creature in row["data"]["enemies"]:
                del creature["taunt_left"], creature["taunt_multiplier"]
            lines[index] = json.dumps(row, separators=(",", ":"))
        file.write_text("\n".join(lines))


def test_a_protocol_4_recording_replays_as_the_same_session(tmp_path):
    session = recording(tmp_path / "session")
    today, sent_today = replay(session, tmp_path / "today")[:2]
    as_protocol_4(session)
    before, sent_before = replay(session, tmp_path / "before")[:2]
    assert sent_before == sent_today
    assert before["windows"] == today["windows"]


def test_a_protocol_5_recording_replays_through_the_time_the_human_had_the_pod(tmp_path):
    session = recording(tmp_path / "session")
    today, sent_today = replay(session, tmp_path / "today")[:2]
    taken = 0
    for file in (session / "recording").glob("events-*.jsonl"):
        lines = file.read_text().splitlines()
        for index, text in enumerate(lines):
            if '"kind":"snapshot"' in text:
                row = json.loads(text)
                row["data"] |= {"protocol": 5, "human_override": taken < 3}
                lines[index] = json.dumps(row, separators=(",", ":"))
                taken += 1
        file.write_text("\n".join(lines))
    before, sent_before = replay(session, tmp_path / "before")[:2]
    assert sent_before == sent_today and before["windows"] == today["windows"]
    assert f"with F8 in 3 of {taken} snapshots" in "\n".join(before["notes"])
    assert "F8" not in "\n".join(today["notes"])


@pytest.mark.parametrize("protocol", [7, 8, 9])
def test_an_older_recording_replays_as_the_same_session(tmp_path, protocol):
    session = recording(tmp_path / "session")
    sent_today = replay(session, tmp_path / "today")[1]
    for file in (session / "recording").glob("events-*.jsonl"):
        text = file.read_text()
        assert '"protocol":10' in text and '"pod_feedback":{' in text
        text = text.replace('"protocol":10', f'"protocol":{protocol}')
        if protocol == 8:  # it answered a request to reel in the fishing line
            text = text.replace('"pod_feedback":{', '"pod_feedback":{"reel_nonce":0,'
                                '"reel_status":"idle","reel_reason":"",')
        file.write_text(text)
    assert replay(session, tmp_path / "before")[1] == sent_today


def test_recorded_requests_to_reel_in_are_left_out(tmp_path):
    session = recording(tmp_path / "session")
    before = replay(session, tmp_path / "today")
    file = session / "recording" / "events-000001.jsonl"
    rows = file.read_text().splitlines()
    asked = {"schema": 1, "event_id": 0, "kind": "in", "data": {
        "command": "action", "data": {"id": "reel-1", "name": "reel_in"}}}
    middle = len(rows) // 2
    rows.insert(middle, json.dumps(asked | {"t": json.loads(rows[middle])["t"]}))
    file.write_text("\n".join(rows))
    after = replay(session, tmp_path / "with")
    assert after[1] == before[1]
    assert "1 reel_in actions are left out" in "\n".join(after[0]["notes"])


def test_replay_says_what_a_recording_cannot_show(tmp_path):
    session = recording(tmp_path / "session")
    file = session / "recording" / "events-000001.jsonl"
    assert "combined count" not in "\n".join(
        replay(session, tmp_path / "today")[0]["notes"])
    as_protocol_4(session)
    (session / "recording" / "status.json").write_text('{"dropped_by_kind": {"snapshot": 3}}')
    notes = "\n".join(replay(session, tmp_path / "out")[0]["notes"])
    for name in ("pods", "recovery_by_size", "player_action", "choice", "enemies.taunt_left"):
        assert name in notes
    assert "'snapshot': 3" in notes
    assert "one combined count of recovery items" in notes

    file.write_text(file.read_text().replace('"protocol":4', '"protocol":3'))
    with pytest.raises(ValueError, match="protocol 3"):
        write_replay(session, tmp_path / "old")
    with pytest.raises(ValueError, match="No recording segments"):
        write_replay(tmp_path / "missing")


def extended(session, messages):
    """The session with more sent messages, each followed by the record of its delivery."""
    with (session / "recording" / "events-000003.jsonl").open("w") as file:
        for command, data, record in messages:
            for kind, row in (("out", {"command": command, "data": data}), record):
                file.write(json.dumps({"schema": 1, "t": 165, "kind": kind, "data": row}) + "\n")
    return session


def test_recordings_from_before_the_text_keys_still_name_their_messages(tmp_path):
    old = [
        ("Combat! 1 hostile near 2B (1000/1000 HP):", "event", "combat start"),
        ("Combat status. 2B: 1000/1000 HP.", "status", "combat status"),
        ("Destroyed: Moose [moose-1].", "event", "destroyed"),
        ("2B picked up: 30 G.", "pickups", "pickups"),
        ("2B entered City Ruins.", "event", "other events"),
    ]
    session = extended(
        recording(tmp_path / "session"),
        [
            ("context", {"message": text, "silent": True}, ("context_delivery", {"kind": kind}))
            for text, kind, _ in old
        ],
    )
    types = replay(session, tmp_path / "out")[0]["recording"]["context"]["by_type"]
    assert set(types) == {"introduction", *(name for _, _, name in old)}


def test_messages_and_forces_are_named_by_what_the_bridge_recorded_with_them(tmp_path):
    session = extended(
        recording(tmp_path / "session"),
        [
            (
                "context",
                {"message": "Combat! As reworded.", "silent": True},
                ("context_delivery", {"kind": "context.some_new_entry.line"}),
            ),
            (
                "actions/force",
                {"query": "Anything.", "state": "", "action_names": ["pod_stand_by"]},
                ("force_delivery", {"kind": "critical"}),
            ),
        ],
    )
    report = replay(session, tmp_path / "out")[0]["recording"]
    assert "some new entry" in report["context"]["by_type"]
    assert report["forces"] == {"critical": 1}
