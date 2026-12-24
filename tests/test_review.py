import json
from pathlib import Path

from neur_automata.review import add_marker, write_report


def test_review_distinguishes_observation_send_and_game_effect(tmp_path: Path):
    recording = tmp_path / "recording"
    recording.mkdir()
    (recording / "status.json").write_text(json.dumps({"state": "closed"}))
    snapshots = [
        {
            "session": "native1",
            "seq": n,
            "source": "native",
            "mode": "world",
            "dialogue": [
                {"id": "a", "text": "Hello", "speaker": "9S"},
                {"id": "b", "text": "Missing", "speaker": "2B"},
                {"id": "c", "text": "Spoken", "speaker": "2B"},
            ],
        }
        for n in (1, 3)
    ]
    rows = [
        {"t": 1, "kind": "snapshot", "data": snapshots[0]},
        {"t": 2, "kind": "context_delivery", "data": {"dialogue_keys": [["native1", "a"]]}},
        {"t": 3, "kind": "speech_delivery", "data": {"dialogue_keys": [["native1", "c"]]}},
        {"t": 4, "kind": "snapshot", "data": snapshots[1]},
        {"t": 5, "kind": "action_execute", "data": {"id": "act1", "success": True}},
        {
            "t": 6,
            "kind": "adapter_event",
            "data": {
                "kind": "ui_text",
                "data": {
                    "outcome": "unknown_caller",
                    "text": "Unclassified speech?",
                    "caller_rva": "0x12",
                },
            },
        },
    ]
    for number, chunk in enumerate((rows[:4], rows[4:]), 1):
        (recording / f"events-{number:06}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in chunk)
        )
    with (recording / "events-000002.jsonl").open("a") as stream:
        stream.write('{"unfinished":')
    add_marker(tmp_path, "NPC spoke but nothing appeared in context")
    result = write_report(tmp_path)
    assert result["counts"]["dialogue_observed"] == 3
    # One line went out in a context message and one as a speech message.
    assert result["counts"]["dialogue_keys_sent"] == 2
    assert [d["id"] for d in result["unforwarded_dialogue"]] == ["b"]
    assert result["gaps"][0]["skipped_sequences"] == 1
    assert result["counts"]["partial_lines"] == 1
    assert result["counts"]["actions_accepted"] == 1
    assert len(result["ui_candidates"]) == 1
    assert result["markers"][0]["data"]["note"].startswith("NPC")
    assert "not that the AI processed it" in (tmp_path / "report.md").read_text()


def test_legacy_trace_does_not_claim_missing_delivery(tmp_path: Path):
    row = {
        "t": 1,
        "kind": "snapshot",
        "data": {
            "session": "s",
            "seq": 1,
            "source": "simulator",
            "dialogue": [{"id": "a", "text": "hello"}],
        },
    }
    (tmp_path / "bridge.jsonl").write_text(json.dumps(row) + "\n")
    result = write_report(tmp_path)
    assert result["sources"] == {"simulator": 1}
    assert not result["dialogue_delivery_ids_available"]
    assert "legacy trace" in (tmp_path / "report.md").read_text()


def test_review_joins_action_control_program_feedback_and_loss(tmp_path: Path):
    recording = tmp_path / "recording"
    recording.mkdir()
    (recording / "status.json").write_text(json.dumps({"state": "closed"}))
    (tmp_path / "auxiliary-status.json").write_text(
        json.dumps(
            {
                "logs": [{"file": "bridge.log", "omitted_bytes": 20}],
                "native": {"file": "native.log", "unread_bytes": 10},
            }
        )
    )
    rows = [
        {
            "kind": "snapshot",
            "t": 1,
            "data": {"session": "s", "seq": 1, "source": "native", "dialogue": []},
        },
        {
            "kind": "action_execute",
            "t": 2,
            "data": {
                "id": "a",
                "name": "pod_program",
                "args": {},
                "session": "s",
                "seq": 1,
                "revision_before": 1,
                "revision_after": 2,
                "success": True,
                "message": "queued",
            },
        },
        {
            "kind": "out",
            "t": 3,
            "data": {"command": "action/result", "data": {"id": "a", "success": True}},
        },
        {"kind": "out", "t": 4, "data": {"command": "context", "data": {"message": "x"}}},
        {"kind": "out", "t": 5, "data": {"command": "actions/register", "data": {}}},
        {"kind": "out", "t": 6, "data": {"command": "actions/force", "data": {}}},
        {
            "kind": "control",
            "t": 7,
            "data": {
                "session": "s",
                "based_on_seq": 1,
                "revision": 2,
                "program_nonce": 4,
                "takeover": True,
                "fire": False,
            },
        },
        {
            "kind": "snapshot",
            "t": 8,
            "data": {
                "session": "s",
                "seq": 2,
                "source": "native",
                "dialogue": [],
                "pod_feedback": {"program_nonce": 4, "program_status": "activated"},
            },
        },
        {
            "kind": "adapter_event",
            "t": 9,
            "data": {
                "kind": "native_state",
                "data": {
                    "loss": {"queue_dropped": 3, "transport_dropped": 1, "coalesced": 20},
                    "missing_catalog": [{"em_id": "em1234", "model": "0x1"}],
                },
            },
        },
    ]
    (recording / "events-000001.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    result = write_report(tmp_path)
    action = result["actions"][0]
    assert action["result_sent"]
    assert action["control_drained"]["program_nonce"] == 4
    assert action["program_feedback"]["status"] == "activated"
    assert result["counts"]["context_sent"] == 1
    assert result["counts"]["registration_sent"] == 1
    assert result["counts"]["forced_actions_sent"] == 1
    assert result["native_loss_max"] == {"queue_dropped": 3, "transport_dropped": 1}
    assert result["native_diagnostic_max"] == {"coalesced": 20}
    assert any(entry.get("em_id") == "em1234" for entry in result["unknown_creatures"])
    assert len(result["coverage_warnings"]) == 3
    report = (tmp_path / "report.md").read_text()
    assert "Native observation drops" in report
    assert "Auxiliary log bridge.log" in report
