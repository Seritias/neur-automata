import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location(
    "session_artifacts", ROOT / "scripts/session_artifacts.py"
)
artifacts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(artifacts)


def test_child_log_keeps_draining_when_capped(tmp_path):
    output = artifacts.BoundedLog(tmp_path / "child.log", limit=100)
    with output:
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdout.write('x' * 1000000)"], stdout=output
        )
        child.wait(timeout=5)
    status = output.finish()
    assert (tmp_path / "child.log").stat().st_size == 100
    assert status["omitted_bytes"] == 999900
    assert not status["drain_incomplete"]


def test_native_slice_excludes_previous_runs_and_handles_replacement(tmp_path):
    source, dest = tmp_path / "native.log", tmp_path / "slice.log"
    source.write_text("old run\n")
    capture = artifacts.NativeLogSlice(source, dest, limit=100)
    with source.open("a") as output:
        output.write("new run\n")
    capture.poll()
    assert dest.read_text() == "new run\n"
    replacement = tmp_path / "replacement.log"
    replacement.write_text("replaced\n")
    os.replace(replacement, source)
    capture.poll()
    assert dest.read_text() == "new run\nreplaced\n"
    assert capture.status()["replacements"] == 1


def test_launcher_tails_complete_lines_across_segments(tmp_path, capsys):
    import play_randy

    row = json.dumps({"kind": "snapshot", "data": {"source": "native", "mode": "world"}})
    first = tmp_path / "events-000001.jsonl"
    first.write_text(row + "\n")
    offsets = {}
    assert play_randy.show_recording(tmp_path, offsets) == (False, True)
    assert play_randy.show_recording(tmp_path, offsets) == (False, False)
    second = tmp_path / "events-000002.jsonl"
    second.write_text(row)
    assert play_randy.show_recording(tmp_path, offsets) == (False, False)
    with second.open("a") as stream:
        stream.write("\n")
    assert play_randy.show_recording(tmp_path, offsets) == (False, True)
