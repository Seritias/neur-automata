import json

import pytest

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


def test_half_an_emoji_from_neuro_does_not_end_the_recording(tmp_path):
    recorder = SessionRecorder(record_dir=tmp_path / "session")
    recorder.write("action_execute", {"args": {"option": "Yes \ud83e"}})
    recorder.write("action_execute", {"args": {"option": "Yes"}})
    assert recorder.close()["error"] is None
    assert [row["data"]["args"]["option"] for row in records(tmp_path / "session")
            if row["kind"] == "action_execute"] == ["Yes ?", "Yes"]


def test_a_folder_that_holds_a_recording_is_left_alone_and_named(tmp_path, monkeypatch, capsys):
    (tmp_path / "events-000001.jsonl").write_text("{}\n")
    monkeypatch.setattr(
        "sys.argv", ["neur-automata", "bridge", "--port", "0", "--record-dir", str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1 and str(tmp_path) in capsys.readouterr().err
    assert [path.name for path in tmp_path.iterdir()] == ["events-000001.jsonl"]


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
