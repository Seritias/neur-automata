#!/usr/bin/env python3
"""Launch a recorded native NieR session with Randy or an existing Gary server."""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from doctor import installations
from session_artifacts import BoundedLog, NativeLogSlice, fingerprints

ROOT = Path(__file__).resolve().parents[1]
RANDY = ROOT / ".research/neuro-sdk/Randy"
REVISION = "0cad33ac692f6cc90d36747fea9bbc53ca34b97a"
PORTS = (8000, 1337, 9877)
APP_ID = "524220"
BACKEND_LABEL = "Randy"


def report(message: str) -> None:
    stamp = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def interrupt_session(_signum, _frame):
    raise KeyboardInterrupt


def require_native(game: Path, independent_aim: bool, laser: bool = False) -> dict:
    if not (game / "NieRAutomata.exe").is_file():
        raise RuntimeError(f"NieRAutomata.exe is missing from {game}")
    manifest_path = game / "niero-install.json"
    dll = game / "dinput8.dll"
    config_path = game / "niero-native.json"
    if not all(path.is_file() for path in (manifest_path, dll, config_path)):
        raise RuntimeError(
            "Native DLL/config/manifest missing; run install_native.py with --enable-pod-control"
        )
    manifest = json.loads(manifest_path.read_text())
    for path in (dll, config_path):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if manifest.get(path.name) != digest:
            raise RuntimeError(f"Installed native file differs from installation manifest: {path}")
    config = json.loads(config_path.read_text())
    if config.get("protocol") != 4:
        raise RuntimeError(
            "Installed adapter uses the old telemetry format; rebuild with "
            "scripts/build_native.py and reinstall with scripts/install_native.py "
            "--enable-pod-control (add --independent-aim if wanted)"
        )
    catalog = game / "niero-catalog.json"
    if (
        not catalog.is_file()
        or manifest.get(catalog.name) != hashlib.sha256(catalog.read_bytes()).hexdigest()
    ):
        raise RuntimeError("Creature catalog is missing or modified; reinstall the native adapter")
    if not config.get("enable_pod_control"):
        raise RuntimeError("Native Pod control is disabled; reinstall with --enable-pod-control")
    if independent_aim and not config.get("enable_independent_aim"):
        raise RuntimeError("--independent-aim requires an installation with --independent-aim")
    if laser and not (config.get("enable_programs") or config.get("enable_laser")):
        raise RuntimeError("--laser requires an installation with --independent-aim --laser")
    return config


def require_randy() -> None:
    if not (RANDY / "node_modules/.bin/tsx").exists() or not (RANDY / "index.ts").is_file():
        raise RuntimeError("Official Randy is missing; run python scripts/setup_randy.py")
    revision = subprocess.check_output(
        ["git", "-C", str(RANDY), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != REVISION:
        raise RuntimeError(f"Randy checkout is {revision}; expected {REVISION}")


def require_free_ports() -> None:
    busy = []
    for port in PORTS:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                busy.append(port)
    if busy:
        raise RuntimeError(f"Required ports in use: {busy}; no process was stopped")


def find_game_processes(proc_root: Path = Path("/proc")) -> dict[int, int]:
    games = {}
    for path in proc_root.glob("[0-9]*"):
        try:
            command = (path / "cmdline").read_bytes().split(b"\0", 1)[0]
            name = os.fsdecode(command).replace("\\", "/").rsplit("/", 1)[-1].lower()
            if name != "nierautomata.exe":
                continue
            executable = os.readlink(path / "exe")
            if not Path(executable).name.startswith(("wine-preloader", "wine64-preloader")):
                continue
            stat = (path / "stat").read_text()
            games[int(path.name)] = int(stat.rsplit(") ", 1)[1].split()[19])
        except (OSError, ValueError, IndexError):
            continue
    return games


def steam_launch_env(env: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in env.items()
        if key not in {"SteamAppId", "SteamGameId", "WINEPREFIX", "WINEDLLOVERRIDES"}
        and not key.startswith("STEAM_COMPAT_")
    }


def steam_prompt(log_text: str, app_id: str = "524220") -> str | None:
    """The question Steam is waiting on before it launches the game, if any.

    For example, Steam asks before ending the account's game session on another
    device; only the user should answer that.
    """
    found = None
    for line in log_text.splitlines():
        if f"AppID {app_id}" not in line:
            continue
        match = re.search(r'waiting for user response to (\w+) "([^"]*)"', line)
        if match:
            found = f"{match[1]} ({match[2]})" if match[2] else match[1]
        elif "state changed" in line or "LaunchApp changed task" in line:
            found = None
    return found


def startup_failure(
    game_seen: bool,
    game_alive: bool,
    native_connected: bool,
    expired: bool,
    request_code: int | None,
) -> str | None:
    if request_code not in (None, 0) and not game_seen:
        return f"Steam launch request exited with code {request_code}; inspect game.log"
    if game_seen and not game_alive:
        if native_connected:
            return None
        return "Game exited before a native snapshot; inspect Steam logs and niero-native.log"
    if expired and not game_seen:
        return (
            "Steam launch timed out before NieRAutomata.exe appeared; "
            "inspect Steam logs and game.log"
        )
    if expired and not native_connected:
        return (
            "Game started but no native snapshot arrived; "
            "check niero-native.log and Steam launch "
            'option WINEDLLOVERRIDES="dinput8=n,b" %command%'
        )
    return None


def stop_owned(process: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            if process.poll() is None:
                process.terminate()
        else:
            os.killpg(process.pid, signal.SIGTERM)
        if process.poll() is None:
            process.wait(timeout=12)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=2)
    except ProcessLookupError:
        pass


def show_trace(path: Path, position: int) -> tuple[int, bool, bool]:
    if not path.exists():
        return position, False, False
    registered = False
    snapshot = False
    with path.open(encoding="utf-8") as stream:
        stream.seek(position)
        while True:
            line_start = stream.tell()
            line = stream.readline()
            if not line or not line.endswith("\n"):
                position = line_start
                break
            position = stream.tell()
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            kind = row.get("kind")
            data = row.get("data", {})
            if kind == "snapshot":
                if not isinstance(data, dict) or data.get("source") != "native":
                    source = data.get("source") if isinstance(data, dict) else data
                    raise RuntimeError(f"Bridge trace contains a non-native snapshot: {source}")
                snapshot = True
                if show_trace.last_mode != data.get("mode"):
                    show_trace.last_mode = data.get("mode")
                    report(
                        f"ACTUAL GAME snapshot: mode={data.get('mode')} "
                        f"capabilities={data.get('capabilities')}"
                    )
            elif kind == "out" and isinstance(data, dict):
                command = data.get("command")
                payload = data.get("data", {})
                if command == "context":
                    report(
                        f"Context → {BACKEND_LABEL}: "
                        + str(payload.get("message", "")).replace("\n", " | ")
                    )
                elif command == "actions/register":
                    registered = True
                    names = [action.get("name") for action in payload.get("actions", [])]
                    report(f"Pod actions available: {names}")
                elif command == "actions/force":
                    report(f"{BACKEND_LABEL} action requested: {payload.get('action_names')}")
                elif command == "action/result":
                    report(f"ACTUAL GAME action result: {payload}")
            elif kind == "in" and isinstance(data, dict) and data.get("command") == "action":
                report(f"Action via {BACKEND_LABEL}: {data.get('data')}")
    return position, registered, snapshot


show_trace.last_mode = None


def show_recording(path: Path, positions: dict) -> tuple[bool, bool]:
    registered = snapshot = False
    for segment in sorted(path.glob("events-*.jsonl")):
        offset, actions, observed = show_trace(segment, positions.get(segment.name, 0))
        positions[segment.name] = offset
        registered |= actions
        snapshot |= observed
    return registered, snapshot


def main() -> int:
    global BACKEND_LABEL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, help="Directory containing NieRAutomata.exe")
    parser.add_argument("--proton", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--no-game", action="store_true", help="Run services for an already launched game"
    )
    parser.add_argument(
        "--extras",
        nargs="*",
        choices=["provoke", "light"],
        default=[],
        help="Optional bridge actions",
    )
    parser.add_argument(
        "--independent-aim",
        action="store_true",
        help="Require experimental aim enabled in installed config",
    )
    parser.add_argument(
        "--laser", action="store_true", help="Require experimental Laser in installed config"
    )
    parser.add_argument(
        "--force-interval",
        type=float,
        default=None,
        help="Periodic action requests in seconds; default asks only when a decision helps, "
        "0 never asks",
    )
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=ROOT / "artifacts",
        help="Run logs and trace parent directory",
    )
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=90,
        help="Seconds to wait for the game and first native snapshot (default: 90)",
    )
    parser.add_argument("--backend", choices=["randy", "gary"], default="randy")
    parser.add_argument(
        "--url",
        default="ws://127.0.0.1:8000",
        help="SDK backend WebSocket URL (Gary server must already be running)",
    )
    parser.add_argument("--human", default="the human", help="Name Neuro uses for the player")
    parser.add_argument(
        "--record-max-mib",
        type=int,
        default=2048,
        help="Recording budget in MiB; earlier segments retained at cap",
    )
    args = parser.parse_args()
    BACKEND_LABEL = "Gary" if args.backend == "gary" else "Randy"
    if args.record_max_mib < 1:
        parser.error("--record-max-mib must be positive")
    endpoint = urlsplit(args.url)
    if endpoint.scheme not in {"ws", "wss"} or not endpoint.hostname:
        parser.error("--url must be a ws:// or wss:// endpoint")
    if endpoint.hostname in {"localhost", "127.0.0.1", "::1"} and endpoint.port == 9877:
        parser.error("Backend port 9877 conflicts with the native adapter port")
    if args.backend == "randy" and args.url != "ws://127.0.0.1:8000":
        parser.error("The owned Randy server uses ws://127.0.0.1:8000")
    if args.proton:
        parser.error(
            "--proton direct launch is unsupported; choose a Proton version in Steam "
            "and launch normally, or use --no-game to attach"
        )
    if not 0 < args.startup_timeout < float("inf"):
        parser.error("--startup-timeout must be a finite positive number")
    if args.force_interval is not None and not 0 <= args.force_interval < float("inf"):
        parser.error("--force-interval must be finite and nonnegative")
    games = [args.game_dir.resolve()] if args.game_dir else installations()
    if len(games) != 1:
        parser.error("Specify --game-dir when zero or multiple game installations are found")
    game = games[0]
    try:
        config = require_native(game, args.independent_aim, args.laser)
        if args.backend == "randy":
            require_randy()
            require_free_ports()
        else:
            with socket.socket() as adapter_socket:
                adapter_socket.bind(("127.0.0.1", 9877))
            with socket.create_connection(
                (endpoint.hostname, endpoint.port or (443 if endpoint.scheme == "wss" else 80)),
                timeout=2,
            ):
                pass
        if os.name != "nt" and not args.no_game and find_game_processes():
            raise RuntimeError("NieR:Automata is already running; use --no-game to attach")
        if os.name != "nt" and not args.no_game:
            steam = shutil.which("steam")
            if not steam:
                raise RuntimeError("Steam command not found; start Steam or supply --no-game")
        else:
            steam = None
    except (RuntimeError, OSError, ValueError, json.JSONDecodeError) as error:
        parser.exit(1, f"Cannot launch: {error}\n")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.artifacts / f"native-{args.backend}-{stamp}-{os.getpid()}"
    run_dir.mkdir(parents=True)
    bridge_trace = run_dir / "recording"
    native_slice = NativeLogSlice(game / "niero-native.log", run_dir / "native.log")
    positions = {}
    child_logs = []
    recording_problem = None
    sys.path.insert(0, str(ROOT / "src"))
    from niero.review import write_report

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    processes = []
    launch_request = None
    game_process = None
    game_identity = None
    status = "stopped"
    started = time.monotonic()
    seen_snapshot = False
    seen_actions = False
    diagnostic_reported = False
    (run_dir / "session.json").write_text(
        json.dumps(
            {
                "started_utc": datetime.now(UTC).isoformat(),
                "source": "actualgame",
                "game_dir": str(game),
                "backend": args.backend,
                "backend_endpoint": (
                    f"{endpoint.scheme}://{endpoint.hostname}:"
                    f"{endpoint.port or (443 if endpoint.scheme == 'wss' else 80)}"
                ),
                "randy_revision": REVISION if args.backend == "randy" else None,
                "fingerprints": fingerprints(ROOT, game),
                "record_max_mib": args.record_max_mib,
                "recording_directory": "recording",
                "markers_file": "markers.jsonl",
                "native_config": config,
                "extras": args.extras,
                "force_interval": args.force_interval,
                "force_mode": (
                    "decision"
                    if args.force_interval is None
                    else "off"
                    if args.force_interval == 0
                    else "periodic"
                ),
                "game_launch": "external" if args.no_game else ("steam" if steam else "direct"),
            },
            indent=2,
        )
        + "\n"
    )
    report(f"ACTUAL GAME session. Artifacts: {run_dir}")
    if args.force_interval is None:
        report("Pod requests: decision-timed (aggressive onset or focus expiry)")
    elif args.force_interval == 0:
        report("Pod requests: disabled")
    else:
        report(f"Pod requests: periodic every {args.force_interval:g} seconds")
    report(f"Recording enabled ({args.record_max_mib} MiB cap); backend: {BACKEND_LABEL}")
    previous_sigterm = signal.signal(signal.SIGTERM, interrupt_session)
    try:
        with (
            BoundedLog(run_dir / "randy.log") as randy_log,
            BoundedLog(run_dir / "bridge.log") as bridge_log,
        ):
            child_logs.extend([randy_log, bridge_log])
            randy = None
            if args.backend == "randy":
                randy = subprocess.Popen(
                    [str(RANDY / "node_modules/.bin/tsx"), "index.ts"],
                    cwd=RANDY,
                    env=env,
                    stdout=randy_log,
                    stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                )
                processes.append(randy)
            bridge_command = [
                sys.executable,
                "-m",
                "niero.cli",
                "bridge",
                "--url",
                args.url,
                "--port",
                "9877",
                "--extras",
                *args.extras,
                "--record-dir",
                str(bridge_trace),
                "--record-max-mib",
                str(args.record_max_mib),
                "--human",
                args.human,
            ]
            if args.backend == "randy":
                bridge_command.append("--randy")
            if args.force_interval is not None:
                bridge_command.extend(["--force-interval", str(args.force_interval)])
            bridge = subprocess.Popen(
                bridge_command,
                cwd=ROOT,
                env=env,
                stdout=bridge_log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            processes.append(bridge)
            if not args.no_game:
                command = (
                    [steam, "-applaunch", APP_ID] if steam else [str(game / "NieRAutomata.exe")]
                )
                game_env = steam_launch_env(env) if steam else env.copy()
                if not steam:
                    game_env["SteamAppId"] = APP_ID
                    game_env["SteamGameId"] = APP_ID
                    game_env["WINEDLLOVERRIDES"] = "dinput8=n,b"
                with BoundedLog(run_dir / "game.log") as game_log:
                    child_logs.append(game_log)
                    launch_request = subprocess.Popen(
                        command,
                        cwd=game if not steam else ROOT,
                        env=game_env,
                        stdout=game_log,
                        stderr=subprocess.STDOUT,
                        start_new_session=os.name != "nt",
                    )
                started = time.monotonic()
                if steam:
                    report(f"Requested Steam launch for app {APP_ID}; waiting for actual game")
                else:
                    game_process = launch_request
                    report(f"Started actual game (PID {game_process.pid})")
                report(f"Native log: {game / 'niero-native.log'}")
            else:
                report("Waiting for actual game; native adapter connects to port 9877")
            while True:
                time.sleep(0.5)
                registered, snapshot = show_recording(bridge_trace, positions)
                native_slice.poll()
                try:
                    recording_status = json.loads((bridge_trace / "status.json").read_text())
                except (OSError, ValueError):
                    recording_status = {}
                state = recording_status.get("state")
                if state in {"write_failed", "cap_reached"} and state != recording_problem:
                    recording_problem = state
                    report(f"RECORDING INCOMPLETE: {state}; gameplay continues")
                seen_actions |= registered
                if snapshot and not seen_snapshot:
                    report("Native adapter connected; Pod actions become available in gameplay")
                seen_snapshot |= snapshot
                if steam:
                    games = find_game_processes()
                    if game_identity is None and games:
                        game_identity = next(iter(games.items()))
                        report(f"Actual game process detected (PID {game_identity[0]})")
                    game_alive = (
                        game_identity is not None
                        and games.get(game_identity[0]) == game_identity[1]
                    )
                    failure = startup_failure(
                        game_identity is not None,
                        game_alive,
                        seen_snapshot,
                        time.monotonic() - started > args.startup_timeout,
                        launch_request.poll(),
                    )
                    if failure and game_identity is None:
                        log = Path.home() / ".local/share/Steam/logs/content_log.txt"
                        prompt = steam_prompt(
                            log.read_text(errors="replace")[-20000:] if log.exists() else ""
                        )
                        if prompt:
                            failure += (f". Steam is waiting for an answer in its window: "
                                        f"{prompt}. Answer it there; nothing was clicked.")
                    if failure:
                        raise RuntimeError(failure)
                    if game_identity is not None and not game_alive:
                        if not seen_actions:
                            report("Game closed before Pod actions became available")
                        status = "game_exited"
                        report("Actual game process exited; stopping owned services")
                        break
                elif game_process is not None and game_process.poll() is not None:
                    if not seen_snapshot:
                        raise RuntimeError(
                            f"Game exited with code {game_process.returncode} "
                            "before a native snapshot"
                        )
                    if game_process.returncode != 0:
                        raise RuntimeError(f"Game exited with code {game_process.returncode}")
                    if not seen_actions:
                        report("Game closed before Pod actions became available")
                    status = "game_exited"
                    report(f"Actual game exited with code {game_process.returncode}")
                    break
                elif (
                    game_process is not None
                    and not seen_snapshot
                    and (time.monotonic() - started > args.startup_timeout)
                ):
                    raise RuntimeError(
                        "No native snapshot before startup timeout; inspect niero-native.log"
                    )
                if (
                    seen_snapshot
                    and not seen_actions
                    and not diagnostic_reported
                    and time.monotonic() - started > 20
                ):
                    report(
                        "Native adapter is connected; waiting for playable world state. "
                        "Load a save to enable Pod actions. If already playing, check bridge.log."
                    )
                    diagnostic_reported = True
                if (
                    not seen_snapshot
                    and not diagnostic_reported
                    and time.monotonic() - started > 20
                ):
                    report(
                        "DIAGNOSTIC: no native snapshot received. Check "
                        "niero-native.log and bridge.log."
                    )
                    diagnostic_reported = True
                if (randy is not None and randy.poll() is not None) or bridge.poll() is not None:
                    raise RuntimeError(
                        "Owned backend or bridge exited; inspect backend log and bridge.log"
                    )
    except KeyboardInterrupt:
        status = "interrupted"
        report("Stopping owned integration services. Any game process is left running.")
    except (OSError, RuntimeError) as error:
        status = "failed"
        report(f"ERROR: {error}")
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for process in reversed(processes):
            stop_owned(process)
        auxiliary = [output.finish() for output in child_logs]
        native_status = native_slice.finish()
        (run_dir / "auxiliary-status.json").write_text(
            json.dumps({"logs": auxiliary, "native": native_status}, indent=2) + "\n"
        )
        try:
            session_report = write_report(run_dir)
            recording_status = session_report["status"]
            if recording_status.get("state") != "closed":
                recording_problem = recording_status.get("state", "missing_status")
            if any(recording_status.get("dropped_by_kind", {}).values()):
                recording_problem = recording_problem or "events_dropped"
            if any(
                session_report.get("native_loss_max", {}).get(key, 0)
                for key in ("queue_dropped", "transport_dropped")
            ):
                report("Native observation gaps recorded; inspect report.json native_loss_max")
        except (OSError, ValueError) as error:
            recording_problem = str(error)
            report(f"Could not finish recording review: {error}")
        if recording_problem:
            report(
                f"Recording coverage incomplete: {recording_problem}; inspect report.md/bridge.log"
            )
        if any(
            item.get("error") or item.get("omitted_bytes") or item.get("drain_incomplete")
            for item in auxiliary
        ) or any(native_status.get(key) for key in ("error", "omitted_bytes", "unread_bytes")):
            report("Auxiliary log coverage incomplete; inspect auxiliary-status.json")
        (run_dir / "result.json").write_text(
            json.dumps(
                {
                    "status": status,
                    "recording_problem": recording_problem,
                    "auxiliary_logs": auxiliary,
                    "native_log": native_status,
                    "game_identity": game_identity,
                    "actual_game_snapshots": seen_snapshot,
                    "actions_registered": seen_actions,
                    "finished_utc": datetime.now(UTC).isoformat(),
                },
                indent=2,
            )
            + "\n"
        )
        report(f"Session {status}. Logs and trace: {run_dir}")
        signal.signal(signal.SIGTERM, previous_sigterm)
    return 0 if status in {"game_exited", "interrupted"} and not recording_problem else 1


if __name__ == "__main__":
    raise SystemExit(main())
