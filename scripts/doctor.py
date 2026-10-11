"""Find Steam's NieR installation and report compatibility facts without changing it."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path


def installations() -> list[Path]:
    roots = [
        Path.home() / ".local/share/Steam",
        Path.home() / ".steam/steam",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam",
    ]
    libraries = set(roots)
    for root in roots:
        config = root / "steamapps/libraryfolders.vdf"
        if config.exists():
            paths = re.findall(r'"path"\s+"([^"\n]+)"', config.read_text())
            libraries.update(Path(path.replace("\\\\", "\\")) for path in paths)
    result = set()
    for library in libraries:
        manifest = library / "steamapps/appmanifest_524220.acf"
        if not manifest.exists():
            continue
        match = re.search(r'"installdir"\s+"([^"\n]+)"', manifest.read_text())
        if match:
            game = library / "steamapps/common" / match[1]
            if (game / "NieRAutomata.exe").exists():
                result.add(game.resolve())
    return sorted(result)


def inspect(game: Path) -> dict:
    exe = game / "NieRAutomata.exe"
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    manifest = game.parent.parent / "appmanifest_524220.acf"
    build = None
    if manifest.exists():
        match = re.search(r'"buildid"\s+"(\d+)"', manifest.read_text())
        build = match[1] if match else None
    return {
        "game_dir": str(game),
        "steam_build": build,
        "exe_sha256": digest,
        "known_research_build": digest
        == "042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8",
        "proxy_dlls": [
            p.name
            for p in game.iterdir()
            if p.name.lower() in {"dinput8.dll", "dxgi.dll", "d3d11.dll", "xinput1_3.dll"}
        ],
        "runtime_check": "Not performed by this static check; see docs/verification.md.",
        "note": "On-disk .text may be SteamStub-encrypted. Probe the loaded game for signatures.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path)
    args = parser.parse_args()
    games = [args.game_dir] if args.game_dir else installations()
    if not games:
        parser.exit(1, "NieR:Automata not found. Supply --game-dir.\n")
    print(json.dumps([inspect(game) for game in games], indent=2))
