#!/usr/bin/env python3
"""Exercise the installed official Randy through the simulator and Neuro bridge."""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RANDY = ROOT / ".research/neuro-sdk/Randy"


def port_is_free(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    paths = sorted(path.glob("events-*.jsonl")) if path.is_dir() else [path]
    for source in paths:
        for line in source.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def wait_until(predicate, timeout: float, label: str):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise TimeoutError(f"Timed out waiting for {label}")


def post_action(action_id: str, name: str, args: dict | None = None):
    message = {"command": "action", "data": {"id": action_id, "name": name}}
    if args is not None:
        message["data"]["data"] = json.dumps(args, separators=(",", ":"))
    request = urllib.request.Request(
        "http://127.0.0.1:1337/",
        data=json.dumps(message).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        if response.status != 200:
            raise RuntimeError(f"Randy returned HTTP {response.status}")


def stop(process: subprocess.Popen | None):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--timeout",
        type=float,
        default=22,
        help="Maximum seconds for the end-to-end exercise (default: 22)",
    )
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=ROOT / "artifacts",
        help="Directory for Randy log, JSONL traces, and summary",
    )
    parser.add_argument(
        "--record-session",
        action="store_true",
        help="Use the canonical segmented bridge recording and generate its review",
    )
    args = parser.parse_args()
    if not 12 <= args.timeout <= 60:
        parser.error("--timeout must be between 12 and 60 seconds")
    missing = [
        str(path)
        for path in (
            RANDY / "node_modules/.bin/tsx",
            RANDY / "index.ts",
        )
        if not path.exists()
    ]
    if missing:
        raise SystemExit("Official Randy is not installed; missing: " + ", ".join(missing))
    randy_commit = subprocess.run(
        ["git", "-C", str(RANDY), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not randy_commit.startswith("39575165"):
        raise SystemExit(f"Expected official Randy commit 39575165, found {randy_commit}")
    busy = [port for port in (8000, 1337, 19877) if not port_is_free(port)]
    if busy:
        raise SystemExit(f"Required local ports already in use: {busy}; no process was stopped")

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.artifacts / ("randy-smoke-" + timestamp)
    run_dir.mkdir(parents=True, exist_ok=False)
    randy_log = (run_dir / "randy.log").open("w", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    processes: list[subprocess.Popen] = []
    passed = False
    summary = {
        "status": "failed",
        "randy_commit": randy_commit,
        "artifacts": str(run_dir),
        "origin": "simulation",
        "exercise": "official Randy random action plus manual action injections against simulator",
    }
    try:
        randy = subprocess.Popen(
            [str(RANDY / "node_modules/.bin/tsx"), "index.ts"],
            cwd=RANDY,
            stdout=randy_log,
            stderr=subprocess.STDOUT,
            env=env,
        )
        processes.append(randy)
        wait_until(
            lambda: randy.poll() is None and (not port_is_free(8000) and not port_is_free(1337)),
            5,
            "Randy ports",
        )
        bridge_trace = run_dir / "recording" if args.record_session else run_dir / "bridge.jsonl"
        sim_trace = run_dir / "simulator.jsonl"
        bridge_record_arg = "--record-dir" if args.record_session else "--trace"
        bridge = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "neur_automata.cli",
                "bridge",
                "--url",
                "ws://127.0.0.1:8000",
                "--port",
                "19877",
                "--randy",
                bridge_record_arg,
                str(bridge_trace),
            ],
            cwd=ROOT,
            stdout=randy_log,
            stderr=subprocess.STDOUT,
            env=env,
        )
        processes.append(bridge)
        simulator = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "neur_automata.cli",
                "simulate",
                "--port",
                "19877",
                "--trace",
                str(sim_trace),
            ],
            cwd=ROOT,
            stdout=randy_log,
            stderr=subprocess.STDOUT,
            env=env,
        )
        processes.append(simulator)

        def rows():
            return read_jsonl(bridge_trace)

        wait_until(
            lambda: any(r["kind"] == "out" and r["data"]["command"] == "startup" for r in rows()),
            args.timeout / 4,
            "WebSocket startup",
        )
        wait_until(
            lambda: any(
                r["kind"] == "out" and r["data"]["command"] == "actions/register" for r in rows()
            ),
            args.timeout / 4,
            "stable action registration",
        )
        def spoken_lines(command):
            return {
                r["data"]["data"]["id"]
                for r in rows()
                if r["kind"] == "out" and r["data"]["command"] == command
            }

        # The simulator's lines have speakers, so they arrive as speech, each started and ended.
        wait_until(
            lambda: spoken_lines("speech/started")
            and spoken_lines("speech/started") <= spoken_lines("speech/ended"),
            args.timeout / 2,
            "observed dialogue forwarding",
        )

        # Let Randy complete one real random forced action before injecting deterministic
        # target/program/hold actions. This exercises both the force loop and its result path.
        random_result = wait_until(
            lambda: next(
                (
                    r["data"]["data"]
                    for r in rows()
                    if r["kind"] == "out"
                    and r["data"]["command"] == "action/result"
                    and str(r["data"].get("data", {}).get("id", "")).isdigit()
                ),
                None,
            ),
            args.timeout / 3,
            "Randy generated action and result",
        )
        if not random_result.get("success"):
            raise AssertionError(f"Randy generated action failed: {random_result}")

        explicit = [
            # Neuro addresses creatures by the friendly IDs shown in context.
            ("smoke-focus-machine-2", "pod_focus", {"target": "ranged-machine-1"}),
        ]
        action_results = []
        for action_id, name, payload in explicit:
            post_action(action_id, name, payload)
            result = wait_until(
                lambda aid=action_id: next(
                    (
                        r["data"]
                        for r in rows()
                        if r["kind"] == "out"
                        and r["data"]["command"] == "action/result"
                        and r["data"].get("data", {}).get("id") == aid
                    ),
                    None,
                ),
                args.timeout / 3,
                f"correlated result for {action_id}",
            )
            result = result["data"]
            if not result.get("success"):
                raise AssertionError(f"{action_id} failed: {result}")
            action_results.append(result)
        effects = wait_until(
            lambda: [
                r["data"]
                for r in read_jsonl(sim_trace)
                if r["kind"] == "effect"
                and r["data"]["pod_target"] == "machine-2"
                and r["data"]["damage"] > 0
            ],
            args.timeout / 3,
            "simulator Pod effect on selected target",
        )
        if not any(
            e["pod_target"] == "machine-2" and e["damage"] > 0 and e["human_target"] == "machine-1"
            for e in effects
        ):
            raise AssertionError("No Pod damage to machine-2 while human target stayed machine-1")

        action_id, name, payload = "smoke-program", "pod_program", {}
        post_action(action_id, name, payload)
        program_result = wait_until(
            lambda: next(
                (
                    r["data"]["data"]
                    for r in rows()
                    if r["kind"] == "out"
                    and r["data"]["command"] == "action/result"
                    and r["data"].get("data", {}).get("id") == action_id
                ),
                None,
            ),
            args.timeout / 4,
            "correlated program result",
        )
        if not program_result.get("success"):
            raise AssertionError(f"{action_id} failed: {program_result}")
        action_results.append(program_result)
        program_effects = wait_until(
            lambda: [
                r["data"]
                for r in read_jsonl(sim_trace)
                if r["kind"] == "effect"
                and r["data"]["programs"] >= 1
                and r["data"]["pod_target"] == "machine-2"
            ],
            args.timeout / 4,
            "program effect on machine-2",
        )
        program_feedback = wait_until(
            lambda: next(
                (r["data"]["pod_feedback"] for r in rows()
                 if r["kind"] == "snapshot"
                 and r["data"]["pod_feedback"]["program_status"] == "activated"),
                None,
            ),
            args.timeout / 4,
            "adapter acknowledgement of actual program activation",
        )
        wait_until(
            lambda: any(
                r["kind"] == "out" and r["data"]["command"] == "context"
                and r["data"]["data"]["message"].startswith("Laser fired at Ranged machine")
                for r in rows()
            ),
            args.timeout / 4,
            "program activation feedback reaching Randy",
        )

        action_id, name, payload = "smoke-hold", "pod_order", {"order": "hold"}
        post_action(action_id, name, payload)
        hold_result_row = wait_until(
            lambda: next(
                (
                    i
                    for i, r in enumerate(rows())
                    if r["kind"] == "out"
                    and r["data"]["command"] == "action/result"
                    and r["data"].get("data", {}).get("id") == action_id
                ),
                None,
            ),
            args.timeout / 4,
            "correlated hold result",
        )
        hold_result = rows()[hold_result_row]["data"]["data"]
        if not hold_result.get("success"):
            raise AssertionError(f"{action_id} failed: {hold_result}")
        action_results.append(hold_result)
        wait_until(
            lambda: any(
                i > hold_result_row
                and r["kind"] == "control"
                and r["data"]["takeover"]
                and not r["data"]["fire"]
                for i, r in enumerate(rows())
            ),
            args.timeout / 4,
            "standing hold control",
        )

        # Confirm the controller still owns the Pod immediately before the Neuro socket closes.
        pre_disconnect = rows()
        latest_control = next(r for r in reversed(pre_disconnect) if r["kind"] == "control")
        if not latest_control["data"]["takeover"]:
            raise AssertionError("Pod was not owned immediately before Randy disconnect")
        disconnect_row = len(pre_disconnect)
        sim_row = len(read_jsonl(sim_trace))
        stop(randy)
        neutral = wait_until(
            lambda: next(
                (
                    r
                    for r in rows()[disconnect_row:]
                    if r["kind"] == "control" and not r["data"]["takeover"]
                ),
                None,
            ),
            args.timeout / 3,
            "new neutral control after Randy disconnect",
        )
        neutral_commands = wait_until(
            lambda: [
                r
                for r in read_jsonl(sim_trace)[sim_row:]
                if r["kind"] == "command" and r["data"]["accepted"] and not r["data"]["takeover"]
            ],
            args.timeout / 3,
            "simulator accepted neutral control",
        )
        time.sleep(1.2)  # exceed the adapter's maximum 1000 ms command lease
        release_time = neutral_commands[0]["t"]
        late_effects = [
            r for r in read_jsonl(sim_trace) if r["kind"] == "effect" and r["t"] > release_time
        ]
        if late_effects:
            raise AssertionError("Simulator continued Pod damage after accepted neutral control")
        summary.update(
            {
                "status": "passed",
                "action_results": action_results,
                "machine2_effects": sum(
                    e["damage"] > 0 and e["pod_target"] == "machine-2" for e in effects
                ),
                "program_effects": len(program_effects),
                "program_feedback": program_feedback,
                "dialogue_forwarded": True,
                "disconnect_release": True,
                "disconnect_control": neutral["data"],
                "bridge_recording" if args.record_session else "bridge_trace": str(bridge_trace),
                "simulator_trace": str(sim_trace),
                "randy_log": str(run_dir / "randy.log"),
            }
        )
        passed = True
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        for process in reversed(processes):
            stop(process)
        randy_log.close()
        if args.record_session:
            sys.path.insert(0, str(ROOT / "src"))
            from neur_automata.review import write_report

            try:
                write_report(bridge_trace)
                summary["review"] = str(bridge_trace / "report.md")
            except Exception as exc:
                summary["review_error"] = f"{type(exc).__name__}: {exc}"
                if passed:
                    passed = False
                    summary["status"] = "failed"
        summary["process_exit_codes"] = [p.returncode for p in processes]
        summary_path = run_dir / "summary.json"
        summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if not passed:
            print(f"Randy smoke failed; artifacts: {run_dir}", file=sys.stderr)
        else:
            print(f"Randy smoke passed; summary: {run_dir / 'summary.json'}")


if __name__ == "__main__":
    main()
