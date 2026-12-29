import json

import pytest
from helpers import enemy, line, scene

from neur_automata.context import intro
from neur_automata.replay import write_replay

STUBBY = {"distance": 12.0, "attacking_player": True}


def recording(path, registered=(), human="Vedal"):
    """43 seconds of play: an old order, a fight with a kill, low HP, then the game closes."""
    rows = []

    def add(at, kind, data):
        rows.append({"schema": 1, "event_id": len(rows) + 1, "t": 100 + at,
                     "kind": kind, "data": data})

    def out(at, command, data):
        add(at, "out", {"command": command, "game": "NieR:Automata", "data": data})

    add(0.0, "ws_connection", {"state": "connected"})
    add(0.0, "bridge_options", {"program_kit": True})
    out(0.0, "context", {"message": intro(human), "silent": True})
    for index, name in enumerate(registered):
        out(0.1 + index / 10, "actions/register", {"actions": [{"name": name}]})
    add(0.5, "adapter_connection", {"state": "connected"})
    for step in range(430):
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
    add(44.0, "adapter_connection", {"state": "disconnected"})
    add(63.0, "ws_connection", {"state": "disconnected"})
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
    assert contexts[-1]["t"] == pytest.approx(54.0, abs=0.3)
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
