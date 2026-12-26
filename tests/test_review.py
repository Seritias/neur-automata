import json
from pathlib import Path

from neur_automata.review import write_report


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
