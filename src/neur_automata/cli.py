import argparse
import asyncio
import contextlib
import errno
import logging
import os
import signal
import sys
import traceback
from importlib.metadata import version
from pathlib import Path

from websockets.exceptions import InvalidURI
from websockets.uri import parse_uri

from . import install, poke
from .controller import DEFAULT_HUMAN
from .gateway import Gateway
from .neuro import NeuroSession
from .recording import DEFAULT_MAX_MIB, SessionRecorder
from .scenes import SCENES
from .shown import Shown, host_of
from .simulator import Simulator


async def until_signalled(work):
    """Run a coroutine until it ends or SIGINT or SIGTERM arrives."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed_signals = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            installed_signals.append(sig)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        task = asyncio.create_task(work)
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


async def standin(args):
    from datetime import datetime

    from .standin import ChatModel, StandIn

    out = args.out or Path("artifacts") / f"standin-{datetime.now():%Y%m%d-%H%M%S}"
    server = StandIn(
        ChatModel(args.model_url, args.model),
        model_name=args.model,
        context_chars=args.context_chars,
        delay=args.delay,
        chat_per_minute=args.chat_per_minute,
        unprompted_per_minute=args.unprompted_per_minute,
        seed=args.seed,
        out=out,
        human=args.human,
        listen_command=args.listen,
        speak_command=args.speak,
        terminal=sys.stdin.fileno() if sys.stdin and sys.stdin.isatty() else None,
    )
    await until_signalled(server.serve(args.port))
    print((out / "report.json").read_text(encoding="utf-8"), end="")
    print(f"Log and report: {out}")


def warn_of_installation() -> None:
    """Say what keeps the game from connecting, or that the adapter is another build."""
    from .steam import installations, supported_build

    try:
        games = installations()
        adapted = [game for game in games if install.installed(game) is not None]
        if games and not adapted:
            logging.warning(
                "The adapter is not installed in the game folder, or its files were changed. "
                "Run `neur-automata doctor`."
            )
        for game in adapted:
            if supported_build(game / "NieRAutomata.exe") is None:
                logging.warning(
                    "This version of neur-automata does not support the installed build of the "
                    "game, so Neuro gets no game state and no Pod. Run `neur-automata doctor`."
                )
            if problem := install.stale_adapter(game):
                logging.warning("%s", problem)
    except (OSError, ValueError) as error:
        logging.debug("Could not check the installed adapter: %s", error)


def prepare_game(game_dir: Path | None) -> Path | None:
    """Put the adapter in place for `neur-automata` alone. The game to start, None if it runs."""
    from .steam import find_game, find_game_processes, launch_options, proton_version

    game = find_game(game_dir)
    running = bool(find_game_processes())
    current = install.installed(game)
    if current is None or install.stale_adapter(game):
        if running:
            raise PermissionError(
                "The game is running without the adapter of this version of neur-automata. "
                "Quit the game, then run `neur-automata` again."
            )
        shipped = install.default_dll()
        if shipped.is_file() and (problem := install.protocol_problem(shipped)):
            raise PermissionError(
                f"{problem} Build it again with python scripts/build_native.py, then run "
                "`neur-automata` again."
            )
        install.install(game, install.config(**(current or {})))
        logging.info("Installed the adapter in %s", game)
    if problem := install.proton_problem(proton_version(game), launch_options(game)):
        logging.warning("%s", problem)
    return None if running else game


async def bridge(args):
    recorder = None
    if args.record_dir or args.trace:
        try:
            recorder = SessionRecorder(
                record_dir=args.record_dir,
                trace_path=args.trace,
                max_bytes=args.record_max_mib * 1024**2,
            )
        except OSError as error:
            if error.strerror is None:
                raise
            raise OSError(
                f"Cannot record into {error.filename}: {error.strerror}. Name a folder that you "
                "can write to: --record-dir FOLDER"
            ) from error
    gateway = Gateway(args.port, recorder=recorder)
    session = NeuroSession(
        gateway,
        args.url,
        provoke=args.provoke,
        program_kit=args.program_kit,
        movement_programs=args.movement_programs,
        randy=args.randy,
        recorder=recorder,
        human=args.human,
        idle_check=args.idle_check,
        keep_save_data=args.keep_save_data,
        hack_pilot=args.hack_pilot,
    )
    try:
        await gateway.start()
        logging.info(
            "Waiting for the game on port %s. If it runs and does not connect, "
            "run `neur-automata doctor`.",
            gateway.port,
        )
        if args.start:
            from .steam import start_game

            await asyncio.to_thread(start_game, args.start)
            logging.info("Asked Steam to start the game")
        await asyncio.to_thread(warn_of_installation)
        await until_signalled(session.run())
    finally:
        await gateway.close()
        if recorder:
            status = await asyncio.to_thread(recorder.close)
            if status["state"] in ("write_failed", "cap_reached"):
                logging.error("Recording ended: %s", status)
                if status["state"] == "write_failed":
                    raise OSError(f"Recording failed: {status['error']}")


def exit_with(parser: argparse.ArgumentParser, error: OSError, game_dir: Path | None) -> None:
    if error.strerror is None:  # one of our own, which says what to do
        parser.exit(1, f"{error}\n")
    parser.exit(1, f"Cannot access {error.filename or game_dir}: {error.strerror}. "
                "Your user needs write access to the game folder. If it is on a second drive, "
                "check that the drive is not full or mounted read-only.\n")


def manage(parser: argparse.ArgumentParser, args) -> None:
    import json

    from .steam import (
        find_game,
        find_game_processes,
        inspect,
        launch_options,
        proton_version,
        sha256,
        supported_build,
    )

    try:
        game = find_game(args.game_dir)
        if args.command != "doctor" and find_game_processes():
            raise PermissionError(
                f"The game is running. Quit it, then run `neur-automata {args.command}` again."
            )
        if args.command == "doctor":
            report = inspect(game)
            report["adapter"] = install.installed(game)
            report["foreign_files"] = install.foreign_files(game)
            adapted = report["adapter"] is not None
            dll = game / "dinput8.dll"
            report["adapter_protocol"] = install.dll_protocol(dll) if adapted else None
            report["adapter_problem"] = install.stale_adapter(game) if adapted else None
            if args.json:
                print(json.dumps(report, indent=2), file=sys.stdout.stream)
            else:
                print(install.doctor_text(report, windows=os.name == "nt"))
        elif args.command == "uninstall":
            kept = install.foreign_files(game)
            removed = install.uninstall(game)
            print("Removed " + (", ".join(p.name for p in removed) or "nothing") + f" from {game}")
            if kept:
                print(f"Left {', '.join(kept)} there: not as `neur-automata install` wrote it. "
                      "Delete what no other mod uses.")
        else:
            settings = install.config(
                probe=args.probe,
                observe_ui_text=args.observe_ui_text,
                dump_entity_state=args.dump_entity_state,
                dump_loaded_text=args.dump_loaded_text,
            )
            dll = args.dll or install.default_dll()
            target = game / "dinput8.dll"
            old = sha256(target) if target.is_file() else None
            install.install(game, settings, dll=dll)
            print(f"Installed the NeuR:Automata adapter in {game}")
            if old and old != sha256(dll):
                print("It replaces a different version of the adapter DLL.")
            if problem := install.protocol_problem(dll):
                print(problem + " Build the DLL again with python scripts/build_native.py, "
                      "then run `neur-automata install`.")
            elif install.stale_adapter(game):
                print("This is not the DLL that this version of neur-automata ships.")
            if supported_build(game / "NieRAutomata.exe") is None:
                print(install.unsupported_build())
            if os.name != "nt" and (
                problem := install.proton_problem(proton_version(game), launch_options(game))
            ):
                print(problem)
    except OSError as error:
        exit_with(parser, error, args.game_dir)


def main():
    with (contextlib.redirect_stdout(Shown(sys.stdout)),
          contextlib.redirect_stderr(Shown(sys.stderr))):
        try:
            run()
        except KeyboardInterrupt:
            raise SystemExit(130) from None
        except Exception:
            traceback.print_exc()
            raise SystemExit(1) from None


def run():
    b = argparse.ArgumentParser(add_help=False)  # the options that `play` and `bridge` share
    b.add_argument(
        "--url",
        default=os.environ.get("NEURO_SDK_WS_URL") or "ws://127.0.0.1:8000",
        help="Neuro API websocket (default: $NEURO_SDK_WS_URL or ws://127.0.0.1:8000)",
    )
    b.add_argument(
        "--human",
        default=os.environ.get("NEUR_AUTOMATA_HUMAN", DEFAULT_HUMAN),
        help="Name Neuro uses for the person playing (default: $NEUR_AUTOMATA_HUMAN or Vedal)",
    )
    b.add_argument("--port", type=int, default=9877, help="Loopback game adapter port")
    b.add_argument(
        "--randy",
        action="store_true",
        help="For the test server Randy, which makes up its answers: offer pod_target only the "
        "rules and the hostiles in reach",
    )
    b.add_argument(
        "--no-provoke",
        dest="provoke",
        action="store_false",
        help="Refuse a peaceful machine or a calm animal as Neuro's target",
    )
    kit = b.add_mutually_exclusive_group()
    kit.add_argument(
        "--no-program-kit",
        dest="program_kit",
        action="store_false",
        help="Let Neuro fire only the Pod programs that a Pod has equipped",
    )
    kit.add_argument(
        "--movement-programs",
        action="store_true",
        help="Let Neuro also fire Mirage, Wave, Wire and Missile, which move the android, when "
        "no Pod has them equipped",
    )
    b.add_argument(
        "--no-hack-pilot",
        dest="hack_pilot",
        action="store_false",
        help="Leave the ship of the hacking minigame to the human",
    )
    b.add_argument(
        "--keep-save-data",
        action="store_true",
        help="In the last ending, Neuro cannot pick Yes where that leads to deleting "
        "all save data",
    )
    b.add_argument(
        "--idle-check",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Force a decision when a fight starts while Neuro has never set the gun or its "
        "target, and in a fight once she has used no action for 5 minutes of play (default: on)",
    )
    destination = b.add_mutually_exclusive_group()
    destination.add_argument("--trace", type=Path, help="Write a local JSONL trace")
    destination.add_argument("--record-dir", type=Path, help="Record numbered session segments")
    destination.add_argument(
        "--record",
        action="store_true",
        help="Record into a new timestamped folder under ./recordings",
    )
    b.add_argument("--record-max-mib", type=int, default=DEFAULT_MAX_MIB)
    parser = argparse.ArgumentParser(
        description="Neuro's NieR:Automata Pod companion. Without a command, it runs `play`, whose "
        "options `neur-automata play --help` lists, such as --url for the address of her server."
    )
    parser.add_argument(
        "--version", action="version", version=f"neur-automata {version('neur-automata')}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser(
        "play", parents=[b], help="Start the game through Steam and connect it to Neuro (Linux)"
    )
    play.add_argument("--game-dir", type=Path, help="Folder containing NieRAutomata.exe")
    commands.add_parser(
        "bridge", parents=[b], help="Connect a game that you start yourself to Neuro or Randy"
    )
    sim = commands.add_parser("simulate", help="Run a clearly labeled deterministic game adapter")
    sim.add_argument("--port", type=int, default=9877)
    sim.add_argument("--trace", type=Path)
    sim.add_argument(
        "--scene",
        choices=list(SCENES),
        help="Play one scripted scene and exit (default: an endless training encounter)",
    )
    stand = commands.add_parser(
        "standin", help="Play Neuro's side of the API with a language model, for offline tests"
    )
    stand.add_argument("--port", type=int, default=8000, help="Loopback port for the bridge")
    stand.add_argument(
        "--model-url",
        default="http://127.0.0.1:11434/v1",
        help="OpenAI-compatible endpoint; $STANDIN_API_KEY is sent if set (default: %(default)s)",
    )
    stand.add_argument("--model", required=True, help="Model name at that endpoint")
    stand.add_argument(
        "--context-chars", type=int, default=6000, help="Size of the rolling context"
    )
    stand.add_argument(
        "--delay", type=float, default=2.0, help="Shortest time to an answer, in seconds"
    )
    stand.add_argument("--chat-per-minute", type=float, default=20.0, help="Distractor chat lines")
    stand.add_argument(
        "--unprompted-per-minute", type=float, default=1.0, help="Actions nobody asked for"
    )
    stand.add_argument("--seed", type=int, default=0, help="Seed for chat and timing")
    stand.add_argument(
        "--human",
        default=os.environ.get("NEUR_AUTOMATA_HUMAN", DEFAULT_HUMAN),
        help="Name of the player, whose lines are typed here or come from --listen",
    )
    stand.add_argument(
        "--listen",
        metavar="CMD",
        help="Shell command that prints one line for each thing the player says",
    )
    stand.add_argument(
        "--speak",
        metavar="CMD",
        help="Shell command run for each thing the model says, with the text on standard input",
    )
    stand.add_argument(
        "--out", type=Path, help="Folder for log.jsonl and report.json (default: under ./artifacts)"
    )
    inst = commands.add_parser("install", help="Install the native adapter into the game")
    inst.add_argument("--game-dir", type=Path, help="Folder containing NieRAutomata.exe")
    inst.add_argument(
        "--dll",
        type=Path,
        help="Adapter DLL to install (default: the one in native/build of a source checkout, "
        "otherwise the one that comes with this version)",
    )
    inst.add_argument(
        "--probe",
        action="store_true",
        help="Development: log native state and answer `neur-automata poke` "
        "(Steam build 26534214 only)",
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
    replay = commands.add_parser(
        "replay", help="Run a recording through the current bridge without a game or Neuro"
    )
    replay.add_argument("record_dir", type=Path)
    replay.add_argument("--out", type=Path, help="Result folder (default: RECORD_DIR/replay)")
    replay.add_argument(
        "--drop-actions", action="store_true", help="Leave out the actions Neuro took"
    )
    replay.add_argument("--human", help="Name of the person playing (default: as recorded)")
    replay.add_argument(
        "--no-provoke", dest="provoke", action="store_false",
        help="Refuse a peaceful machine or a calm animal as Neuro's target",
    )
    mark = commands.add_parser("mark", help="Annotate a session recording")
    mark.add_argument("record_dir", type=Path)
    mark.add_argument("note")
    poker = commands.add_parser(
        "poke",
        help="Send one probe command to the running game (needs `install --probe`)",
        epilog=poke.COMMANDS,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    poker.add_argument("poke_command", metavar="command")
    poker.add_argument("--port", type=int, default=poke.PORT, help=argparse.SUPPRESS)
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version"):
        argv = ["play", *argv]
    args = parser.parse_args(argv)
    bridging = args.command in ("play", "bridge")
    if (bridging or args.command in ("simulate", "standin")) and not 0 <= args.port <= 65535:
        parser.error("port must be in 0..65535")
    if args.command == "standin":
        if args.context_chars <= 0:
            parser.error("context-chars must be positive")
        if min(args.delay, args.chat_per_minute, args.unprompted_per_minute) < 0:
            parser.error("delay and rates cannot be negative")
    if bridging and args.record:
        from datetime import datetime

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.record_dir = Path("recordings") / f"session-{stamp}"
    if bridging:
        try:
            parse_uri(args.url)
        except (InvalidURI, ValueError) as error:
            shown = host_of(args.url)
            rest = "" if shown == args.url else " (the rest is not shown)"
            # The text of a ValueError can repeat a part of the address.
            problem = error.msg if isinstance(error, InvalidURI) else "wrong host or port"
            parser.error(
                f"{shown!r}{rest} is not a Neuro address: {problem}. Pass one such as "
                "--url ws://192.168.1.20:8000, or set NEURO_SDK_WS_URL"
            )
    if bridging and args.record_max_mib <= 0:
        parser.error("record-max-mib must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command in ("install", "uninstall", "doctor"):
        return manage(parser, args)
    if args.command == "poke":
        raise SystemExit(poke.main(args.poke_command, port=args.port))
    if args.command == "review":
        from .review import write_report

        try:
            write_report(args.record_dir)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        print(args.record_dir / "report.md")
        return
    if args.command == "replay":
        from .replay import write_replay

        # The bridge logs every message it sends, which is what the result files hold.
        logging.getLogger().setLevel(logging.WARNING)
        try:
            text = write_replay(
                args.record_dir,
                args.out,
                human=args.human,
                provoke=args.provoke,
                drop_actions=args.drop_actions,
            )
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        print(text)
        return
    if args.command == "mark":
        from .review import add_marker

        try:
            print(add_marker(args.record_dir, args.note))
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        return
    args.start = None  # the folder of the game that the bridge has to start
    if args.command == "play":
        if os.name == "nt":
            parser.error("play works on Linux only: start the game in Steam and run "
                         "`neur-automata bridge`")
        try:
            args.start = prepare_game(args.game_dir)
        except OSError as error:
            exit_with(parser, error, args.game_dir)
    try:
        if args.command == "simulate":
            asyncio.run(Simulator(args.port, args.trace, args.scene).run())
        else:
            asyncio.run(bridge(args) if bridging else standin(args))
    except KeyboardInterrupt:
        pass
    except OSError as error:
        if error.strerror is None:  # one of our own, which says what to do
            parser.exit(1, f"{error}\n")
        if error.errno != errno.EADDRINUSE:
            raise
        stop = (
            "Stop the other bridge, or whatever program has it: the game always connects to "
            "port 9877." if bridging else "Stop the program or pass another --port."
        )
        parser.exit(1, f"Port {args.port} is in use by another program. {stop}\n")


if __name__ == "__main__":
    main()
