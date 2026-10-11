"""Inspect real-game evidence or send a test action through the running official Randy."""

import argparse
import json
import time
import urllib.request
import uuid
from pathlib import Path


def rows(path):
    result = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                result.append(json.loads(line))
            except ValueError:
                continue
    return result


def summarize(records):
    native = [r for r in records if r["kind"] == "snapshot" and r["data"]["source"] == "native"]
    results = [
        r["data"]["data"]
        for r in records
        if r["kind"] == "out" and r["data"]["command"] == "action/result"
    ]
    return {
        "native_snapshots": len(native),
        "world_snapshots": sum(r["data"]["mode"] == "world" for r in native),
        "observed_creature_ids": sorted({e["id"] for r in native for e in r["data"]["enemies"]}),
        "dialogue_events": len({d["id"] for r in native for d in r["data"]["dialogue"]}),
        "accepted_actions": sum(r["success"] for r in results),
        "fire_frames": max(
            (r["data"].get("pod_feedback", {}).get("fire_frames", 0) for r in native), default=0
        ),
        "aim_frames": max(
            (r["data"].get("pod_feedback", {}).get("aim_frames", 0) for r in native), default=0
        ),
        "latest": native[-1]["data"] if native else None,
        "limits": "Input/aim feedback is native instrumentation. "
        "Projectile direction and impacts require separate observation.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--action", choices=["hold", "assist", "nearest", "focus", "engage"])
    parser.add_argument("--target")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    records = rows(args.trace)
    if args.action:
        latest = next((r for r in reversed(records) if r["kind"] == "snapshot"), None)
        if not latest or latest["data"]["source"] != "native" or time.monotonic() - latest["t"] > 2:
            parser.error(
                "A fresh native snapshot is required; this command never acts on a simulator."
            )
        if args.action in ("focus", "engage") and not args.target:
            parser.error("--target must name a currently observed creature ID")
        action_id = "native-check-" + uuid.uuid4().hex[:12]
        name = "pod_order" if args.action in ("hold", "assist", "nearest") else "pod_" + args.action
        payload = {"order": args.action} if name == "pod_order" else {"target": args.target}
        message = {
            "command": "action",
            "data": {"id": action_id, "name": name, "data": json.dumps(payload)},
        }
        request = urllib.request.Request(
            "http://127.0.0.1:1337/",
            data=json.dumps(message).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            response.read()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            records = rows(args.trace)
            found = next(
                (
                    r["data"]["data"]
                    for r in records
                    if r["kind"] == "out"
                    and r["data"]["command"] == "action/result"
                    and r["data"]["data"]["id"] == action_id
                ),
                None,
            )
            if found:
                print(json.dumps(found))
                if not found["success"]:
                    raise SystemExit(1)
                break
            time.sleep(0.1)
        else:
            parser.error("Randy did not return a correlated action result")
        # The correlated result confirms acceptance. Wait separately for the
        # adapter to report subsequent state rather than printing pre-action data.
        baseline_seq = latest["data"]["seq"]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            time.sleep(0.1)
            records = rows(args.trace)
            after = next((r for r in reversed(records) if r["kind"] == "snapshot"), None)
            if after and after["data"]["session"] == latest["data"]["session"]:
                state = after["data"]
                if state["seq"] > baseline_seq + 2:
                    break
        else:
            parser.error("Action was accepted, but no subsequent native state arrived")
    report = summarize(records)
    text = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
