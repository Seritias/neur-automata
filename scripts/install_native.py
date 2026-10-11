"""Install or remove this project's native DLL, refusing unrelated files."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from doctor import installations

from niero.game_catalog import build_catalog, shipped_catalog

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument(
        "--independent-aim", action="store_true", help="Enable experimental scoped Pod aim"
    )
    parser.add_argument(
        "--laser", action="store_true", help="Enable experimental equipped R010 Laser control"
    )
    parser.add_argument(
        "--observe-ui-text", action="store_true", help="Log rendered UI text locally"
    )
    parser.add_argument(
        "--dump-entity-state", action="store_true", help="Write local actor diagnostics"
    )
    parser.add_argument(
        "--enable-pod-control", action="store_true", help="Enable native leased Pod fire"
    )
    parser.add_argument(
        "--observe-input-hook",
        action="store_true",
        help="Install the experimental input observer; it does not inject controls",
    )
    parser.add_argument(
        "--extract-names",
        action="store_true",
        help="Rebuild creature names from the installed game's assets (needs g++ and network)",
    )
    parser.add_argument(
        "--dump-loaded-text",
        action="store_true",
        help="Local diagnostic code dump; never distribute it",
    )
    args = parser.parse_args()
    if args.laser and not (args.enable_pod_control and args.independent_aim):
        parser.error("--laser requires --enable-pod-control and --independent-aim")
    games = [args.game_dir] if args.game_dir else installations()
    if len(games) != 1:
        parser.error("Specify --game-dir when zero or multiple installations are found")
    game = games[0]
    if not (game / "NieRAutomata.exe").is_file():
        parser.error("NieRAutomata.exe is missing")
    manifest_path = game / "niero-install.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    target = game / "dinput8.dll"
    config = game / "niero-native.json"
    catalog = game / "niero-catalog.json"
    for path in (target, config, catalog):
        if path.exists() and manifest.get(path.name) != sha(path):
            parser.error(f"Refusing to replace or delete an unrecognized/modified file: {path}")
    if args.uninstall:
        for path in (target, config, catalog, manifest_path):
            if path.exists():
                path.unlink()
        print("Removed DLL, config and catalog. Diagnostic logs/dumps were retained.")
        return
    source = ROOT / "native/build/dinput8.dll"
    if not source.is_file():
        parser.error("Build first with python scripts/build_native.py")
    # Finish extraction before changing the existing installation.
    labels = build_catalog(game) if args.extract_names else shipped_catalog()
    shutil.copy2(source, target)
    catalog.write_text(json.dumps(labels, ensure_ascii=False, indent=2) + "\n")
    config.write_text(
        json.dumps(
            {
                "protocol": 4,
                "dump_loaded_text": args.dump_loaded_text,
                "observe_input_hook": args.observe_input_hook,
                "enable_pod_control": args.enable_pod_control,
                "enable_independent_aim": args.independent_aim,
                "enable_laser": args.laser,
                "observe_ui_text": args.observe_ui_text,
                "record_observations": True,
                "dump_entity_state": args.dump_entity_state,
            }
        )
        + "\n"
    )
    manifest_path.write_text(
        json.dumps({p.name: sha(p) for p in (target, config, catalog)}, indent=2)
    )
    print(
        f"Installed native adapter in {game}; "
        f"Pod control {'enabled' if args.enable_pod_control else 'disabled'}"
    )
    print('Proton launch option: WINEDLLOVERRIDES="dinput8=n,b" %command%')


if __name__ == "__main__":
    main()
