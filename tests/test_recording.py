import json
import threading

import pytest

import neur_automata.recording as recording
from neur_automata import cli
from neur_automata.gateway import Gateway
from neur_automata.models import Capabilities, Control, Snapshot
from neur_automata.recording import SessionRecorder


def records(path):
    return [
        json.loads(line)
        for segment in sorted(path.glob("events-*.jsonl"))
        for line in segment.read_text().splitlines()
    ]


def test_recorder_segments_and_rejects_populated_directory(tmp_path):
    path = tmp_path / "session"
    recorder = SessionRecorder(record_dir=path, segment_bytes=300)
    for n in range(8):
        recorder.write("example", {"n": n, "text": "x" * 50})
    status = recorder.close()
    rows = records(path)
    assert status["state"] == "closed"
    assert status["segments"] > 1
    assert [row["data"]["n"] for row in rows] == list(range(8))
    assert [row["event_id"] for row in rows] == list(range(1, 9))
    assert all(row["wall_time"] and row["t"] for row in rows)
    assert json.loads((path / "status.json").read_text())["state"] == "closed"
    with pytest.raises(FileExistsError):
        SessionRecorder(record_dir=path)


def test_cap_stops_without_erasing_early_evidence(tmp_path):
    path = tmp_path / "session"
    recorder = SessionRecorder(record_dir=path, max_bytes=1800, segment_bytes=700)
    for n in range(30):
        recorder.write("snapshot", {"n": n, "text": "x" * 100})
    status = recorder.close()
    rows = records(path)
    assert status["state"] == "cap_reached"
    assert rows[0]["data"]["n"] == 0
    assert status["dropped_by_kind"]["snapshot"] > 0
    assert any(row["kind"] == "recording_stopped" for row in rows)
    assert sum(path.stat().st_size for path in path.glob("events-*.jsonl")) <= 1800


async def test_gateway_records_received_snapshot_once_and_control_boundary(tmp_path):
    path = tmp_path / "session"
    recorder = SessionRecorder(record_dir=path)
    gateway = Gateway(0, recorder=recorder)
    await gateway.start()
    reader, writer = await __import__("asyncio").open_connection("127.0.0.1", gateway.port)
    snapshot = Snapshot(
        session="game",
        seq=1,
        source="native",
        mode="world",
        location="camp",
        player="2B",
        player_hp=100,
        player_max_hp=100,
        capabilities=Capabilities(),
    )
    writer.write((snapshot.model_dump_json() + "\n").encode())
    await writer.drain()
    for _ in range(30):
        if gateway.fresh is not None:
            break
        await __import__("asyncio").sleep(0.01)
    assert gateway.fresh is not None
    await gateway.send(Control(session="game", based_on_seq=1, revision=2))
    assert json.loads(await reader.readline())["revision"] == 2
    writer.write(b'{"type":"snapshot","wrong":true}\n')
    await writer.drain()
    await reader.read()
    await gateway.close()
    recorder.close()
    rows = records(path)
    assert [row["kind"] for row in rows].count("snapshot") == 1
    assert any(row["kind"] == "control" and row["data"]["revision"] == 2 for row in rows)
    assert any(row["kind"] == "adapter_rejected" for row in rows)


def test_serialization_failure_reports_write_failed_and_counts_pending(tmp_path):
    path = tmp_path / "session"
    recorder = SessionRecorder(record_dir=path)
    recorder.write("broken", {"value": object()})
    recorder.write("pending", {"value": 1})
    status = recorder.close()
    assert status["state"] == "write_failed"
    assert "serializable" in status["error"]
    assert status["dropped_by_kind"]["pending"] == 1
    assert json.loads((path / "status.json").read_text())["state"] == "write_failed"


def test_close_does_not_claim_clean_state_before_writer_drains(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    real_dumps = recording.json.dumps

    def delayed_dumps(value, *args, **kwargs):
        if isinstance(value, dict) and value.get("kind") == "slow":
            entered.set()
            assert release.wait(3)
        return real_dumps(value, *args, **kwargs)

    monkeypatch.setattr(recording.json, "dumps", delayed_dumps)
    recorder = SessionRecorder(record_dir=tmp_path / "session")
    recorder.write("slow", {"value": 1})
    assert entered.wait(1)
    result = []
    closer = threading.Thread(target=lambda: result.append(recorder.close()))
    closer.start()
    assert recorder.status["state"] == "running"
    release.set()
    closer.join(3)
    assert result[0]["state"] == "closed"


def test_a_recording_lasts_a_stream_of_eight_hours(monkeypatch):
    given = []

    async def bridge(args):
        given.append(args)

    monkeypatch.setattr(cli, "bridge", bridge)
    monkeypatch.setattr("sys.argv", ["neur-automata", "bridge"])
    cli.main()
    # The busiest five minutes recorded so far took 7.3 MiB a minute.
    assert given[0].record_max_mib >= 8 * 60 * 7.3
