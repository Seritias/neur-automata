"""Check the built adapter DLL and the player wheel: contents, install and uninstall."""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

import pefile

ROOT = Path(__file__).resolve().parents[1]
STUB_EXE = b"stub NieRAutomata.exe"
# In the DLL of `build_native.py --move` only (native/move_hooks.hpp, end_hack_hooks.hpp,
# hack_lab_hooks.hpp, credits_lab_hooks.hpp).
MOVER = b"neur-automata can move the player"
HACK_ENDER = b"neur-automata can end a hacking minigame"
HACK_STARTER = b"neur-automata can start a hacking minigame"
CREDITS_STARTER = b"neur-automata can start the credits of ending E"
INSTALLED = {
    "dinput8.dll",
    "neur-automata-native.json",
    "neur-automata-catalog.json",
    "neur-automata-install.json",
}


def expect(ok: bool, message: str) -> None:
    if not ok:
        sys.exit(f"FAIL: {message}")
    print(f"ok: {message}")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_dll(dll: Path) -> None:
    pe = pefile.PE(str(dll))
    expect(pe.OPTIONAL_HEADER.Magic == 0x20B, "DLL is PE32+")
    expect(pe.FILE_HEADER.Machine == 0x8664, "DLL targets AMD64")
    table = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
    exports = {symbol.name for symbol in table.symbols} if table else set()
    expect(b"DirectInput8Create" in exports, "DLL exports DirectInput8Create")
    expect(MOVER not in dll.read_bytes(), "DLL has no way to move the player")
    expect(HACK_ENDER not in dll.read_bytes(), "DLL has no way to end a hacking minigame")
    expect(HACK_STARTER not in dll.read_bytes(), "DLL has no way to start a hacking minigame")
    expect(CREDITS_STARTER not in dll.read_bytes(),
           "DLL has no way to start the credits of ending E")


def check_wheel(wheel: Path, dll: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="neur-automata-wheel-") as tmp:
        work = Path(tmp)
        venv.create(work / "venv", with_pip=True)
        bin_dir = work / "venv" / ("Scripts" if os.name == "nt" else "bin")

        def run(*args: str) -> str:
            result = subprocess.run(args, cwd=work, capture_output=True, text=True)
            if result.returncode:
                sys.exit(f"FAIL: {' '.join(args)}\n{result.stdout}{result.stderr}")
            return result.stdout

        run(str(bin_dir / "python"), "-m", "pip", "install", "-q", str(wheel))
        package = Path(
            run(
                str(bin_dir / "python"),
                "-c",
                "import neur_automata, pathlib; print(pathlib.Path(neur_automata.__file__).parent)",
            ).strip()
        )
        expect(work in package.parents, f"neur-automata imports from the fresh venv ({package})")
        data = package / "data"
        expect((data / "creatures.json").is_file(), "wheel ships data/creatures.json")
        expect((data / "neuro_text.toml").is_file(), "wheel ships data/neuro_text.toml")
        expect((data / "dinput8.dll").is_file(), "wheel ships data/dinput8.dll")
        expect(digest(data / "dinput8.dll") == digest(dll), "wheel DLL is the checked DLL")
        licenses = data / "licenses"
        for name in ("minhook.txt", "nlohmann-json.txt"):
            expect((licenses / name).is_file(), f"wheel ships data/licenses/{name}")
        minhook = ROOT / "native/build/deps/minhook/LICENSE.txt"
        expect(
            (licenses / "minhook.txt").read_bytes() == minhook.read_bytes(),
            "bundled MinHook notice matches the pinned download",
        )

        game = work / "game"
        game.mkdir()
        (game / "NieRAutomata.exe").write_bytes(STUB_EXE)
        command = str(bin_dir / "neur-automata")
        print(run(command, "install", "--game-dir", str(game)).strip())
        names = {path.name for path in game.iterdir()}
        expect(names == INSTALLED | {"NieRAutomata.exe"}, f"install wrote {sorted(INSTALLED)}")
        expect(digest(game / "dinput8.dll") == digest(dll), "installed DLL is the bundled DLL")
        print(run(command, "uninstall", "--game-dir", str(game)).strip())
        expect(
            [path.name for path in game.iterdir()] == ["NieRAutomata.exe"]
            and (game / "NieRAutomata.exe").read_bytes() == STUB_EXE,
            "uninstall left only the untouched game executable",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path, default=ROOT / "native/build/dinput8.dll")
    parser.add_argument("--wheel-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    wheels = sorted(args.wheel_dir.glob("neur_automata-*.whl"))
    expect(len(wheels) == 1, f"exactly one wheel in {args.wheel_dir}")
    check_dll(args.dll)
    check_wheel(wheels[0], args.dll)


if __name__ == "__main__":
    main()
