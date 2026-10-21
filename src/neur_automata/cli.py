import argparse
import asyncio
import logging
import math
import os
import signal
from pathlib import Path

from . import install
from .gateway import Gateway
from .neuro import NeuroSession
from .overlay import Overlay
from .recording import SessionRecorder
from .simulator import Simulator


async def bridge(args):
    recorder = (
        SessionRecorder(
            record_dir=args.record_dir,
            trace_path=args.trace,
            max_bytes=args.record_max_mib * 1024**2,
        )
        if args.record_dir or args.trace
        else None
    )
    gateway = Gateway(args.port, recorder=recorder)
    session = NeuroSession(
        gateway,
        args.url,
        extras=frozenset(args.extras),
        randy=args.randy,
        force_interval=args.force_interval,
        recorder=recorder,
        human=args.human,
        loud=not args.quiet,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed_signals = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            installed_signals.append(sig)
        except (NotImplementedError, RuntimeError):
            pass
    overlay = Overlay(session.overlay_state, args.overlay_port) if args.overlay_port else None
    try:
        await gateway.start()
        logging.info("Adapter listening on 127.0.0.1:%s", gateway.port)
        if overlay:
            try:
                await overlay.start()
            except OSError as error:
                logging.warning("Overlay unavailable on port %s: %s", args.overlay_port, error)
                overlay = None
        task = asyncio.create_task(session.run())
        stopper = asyncio.create_task(stop.wait())
        done, pending = await asyncio.wait((task, stopper), return_when=asyncio.FIRST_COMPLETED)
        for item in pending:
            item.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for item in done:
            if item is task:
                item.result()
    finally:
        for sig in installed_signals:
            loop.remove_signal_handler(sig)
        await gateway.close()
        if overlay:
            await overlay.close()
        if recorder:
            status = await asyncio.to_thread(recorder.close)
            if status["state"] in ("write_failed", "cap_reached"):
                logging.error("Recording ended: %s", status)
                if status["state"] == "write_failed":
                    raise RuntimeError(f"Recording failed: {status['error']}")


def manage(parser: argparse.ArgumentParser, args) -> None:
    import json

    from .steam import find_game, inspect

    try:
        game = find_game(args.game_dir)
        if args.command == "doctor":
            report = inspect(game)
            report["adapter"] = install.installed(game)
            report["foreign_files"] = install.foreign_files(game)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(install.doctor_text(report, windows=os.name == "nt"))
        elif args.command == "uninstall":
            removed = install.uninstall(game)
            print("Removed " + (", ".join(p.name for p in removed) or "nothing") + f" from {game}")
        else:
            settings = install.config(
                control=not args.observe_only,
                aim=not args.no_aim,
                laser=not args.no_laser,
                intercept=args.intercept,
                speaker_hook=args.speaker_hook,
                visibility_rays=args.visibility_rays,
                override_key=args.override_key,
                observe_ui_text=args.observe_ui_text,
                dump_entity_state=args.dump_entity_state,
                dump_loaded_text=args.dump_loaded_text,
            )
            install.install(game, settings, dll=args.dll)
            enabled = [
                label
                for key, label in (
                    ("enable_pod_control", "Pod control"),
                    ("enable_independent_aim", "independent aim"),
                    ("enable_programs", "Pod programs"),
                )
                if settings[key]
            ]
            features = ", ".join(enabled) or "observe only"
            print(f"Installed the NeuR:Automata adapter in {game}: {features}")
            if os.name != "nt":
                print('Steam launch options must include: WINEDLLOVERRIDES="dinput8=n,b" %command%')
    except (FileNotFoundError, PermissionError) as error:
        parser.exit(1, f"{error}\n")


def main():
    parser = argparse.ArgumentParser(description="Neuro's NieR:Automata Pod companion")
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("bridge", help="Connect a game adapter to Neuro or Randy")
    b.add_argument(
        "--url",
        default=os.environ.get("NEURO_SDK_WS_URL") or "ws://127.0.0.1:8000",
        help="Neuro API websocket (default: $NEURO_SDK_WS_URL or ws://127.0.0.1:8000)",
    )
    b.add_argument(
        "--human",
        default=os.environ.get("NEUR_AUTOMATA_HUMAN", "the human"),
        help="Name Neuro uses for the person playing, e.g. Vedal",
    )
    b.add_argument(
        "--quiet",
        action="store_true",
        help="Send every game event silently; by default big moments invite a reaction",
    )
    b.add_argument("--port", type=int, default=9877, help="Loopback game adapter port")
    b.add_argument(
        "--overlay-port",
        type=int,
        default=8765,
        help="Loopback port of the OBS status page (default 8765, 0 disables)",
    )
    b.add_argument(
        "--force-interval",
        type=float,
        default=None,
        help="Periodic request interval in seconds; by default Neuro is asked only when a "
        "decision helps, 0 never asks",
    )
    b.add_argument("--randy", action="store_true", help="Force only schema-faker-friendly actions")
    b.add_argument("--extras", nargs="*", choices=["light", "provoke"], default=[])
    destination = b.add_mutually_exclusive_group()
    destination.add_argument("--trace", type=Path, help="Write a local JSONL trace")
    destination.add_argument("--record-dir", type=Path, help="Record numbered session segments")
    destination.add_argument(
        "--record",
        action="store_true",
        help="Record into a new timestamped folder under ./recordings",
    )
    b.add_argument("--record-max-mib", type=int, default=2048)
    sim = commands.add_parser("simulate", help="Run a clearly labeled deterministic game adapter")
    sim.add_argument("--port", type=int, default=9877)
    sim.add_argument("--trace", type=Path)
    inst = commands.add_parser("install", help="Install the native adapter into the game")
    inst.add_argument("--game-dir", type=Path, help="Folder containing NieRAutomata.exe")
    inst.add_argument("--dll", type=Path, help="Adapter DLL to install (default: native/build)")
    inst.add_argument("--observe-only", action="store_true", help="Report state, never act")
    inst.add_argument("--no-aim", action="store_true", help="Disable independent Pod aiming")
    inst.add_argument("--no-laser", action="store_true", help="Disable Pod program control")
    inst.add_argument(
        "--intercept",
        action="store_true",
        help="Experimental: under the protect order, shoot down enemy shots heading at the android",
    )
    inst.add_argument(
        "--speaker-hook",
        action="store_true",
        help="Experimental: take radio and banter speakers from the game itself, "
        "which keeps the speakers it hides hidden",
    )
    inst.add_argument(
        "--visibility-rays",
        action="store_true",
        help="Experimental: check line of sight from the Pod with the game's own bullet "
        "collision, so standing orders skip targets behind walls",
    )
    inst.add_argument(
        "--override-key",
        default="F8",
        type=str.upper,
        choices=sorted(install.KEYS, key=lambda k: (len(k), k)),
        help="Key that takes the Pod back from Neuro (default F8)",
    )
    for flag in ("--observe-ui-text", "--dump-entity-state", "--dump-loaded-text"):
        inst.add_argument(flag, action="store_true", help=argparse.SUPPRESS)
    uninst = commands.add_parser("uninstall", help="Remove the native adapter from the game")
    uninst.add_argument("--game-dir", type=Path)
    doctor = commands.add_parser("doctor", help="Show the game installation and adapter state")
    doctor.add_argument("--game-dir", type=Path)
    doctor.add_argument("--json", action="store_true", help="Print the raw report")
    review = commands.add_parser("review", help="Regenerate a session report")
    review.add_argument("record_dir", type=Path)
    mark = commands.add_parser("mark", help="Annotate a session recording")
    mark.add_argument("record_dir", type=Path)
    mark.add_argument("note")
    args = parser.parse_args()
    if args.command in ("bridge", "simulate") and not 0 <= args.port <= 65535:
        parser.error("port must be in 0..65535")
    if args.command == "bridge" and args.record:
        from datetime import datetime

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.record_dir = Path("recordings") / f"session-{stamp}"
    if args.command == "bridge" and args.record_max_mib <= 0:
        parser.error("record-max-mib must be positive")
    if (
        args.command == "bridge"
        and args.force_interval is not None
        and (not math.isfinite(args.force_interval) or args.force_interval < 0)
    ):
        parser.error("force interval must be finite and nonnegative")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command in ("install", "uninstall", "doctor"):
        return manage(parser, args)
    if args.command == "review":
        from .review import write_report

        write_report(args.record_dir)
        print(args.record_dir / "report.md")
        return
    if args.command == "mark":
        from .review import add_marker

        print(add_marker(args.record_dir, args.note))
        return
    try:
        asyncio.run(
            bridge(args) if args.command == "bridge" else Simulator(args.port, args.trace).run()
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
