# Development notes

## Tools

Do steps 1 and 2 of the [setup](../README.md#setup), then add the test tools:

```bash
pip install -e ".[dev,native]"
```

The tests of the native headers need a C++20 compiler named `c++` (the `g++` package) and are skipped without one. `scripts/smoke_randy.py` needs Randy, which `python scripts/setup_randy.py` downloads once. That takes `git` and Node.js 22 with `npm`.

## Everyday loop

```bash
source .venv/bin/activate
pytest -q -n 4 && ruff check src tests scripts    # also the portable C++ fixtures in tests/native_*.cpp
python scripts/smoke_randy.py                 # official Randy against the simulator, end to end
python scripts/build_native.py && neur-automata install
```

CI is split to save Actions minutes. A pull request runs the Linux suite on Python 3.11, the oldest supported version (`.github/workflows/check.yml`). A release tag or a manual run (`gh workflow run check.yml --ref <branch>`) adds Python 3.13 and the native job. CI does not test Windows. Changes that only touch documentation run nothing. The native job (`.github/workflows/native.yml`) also runs on pull requests that can change the DLL, the wheel or how it installs. It builds the DLL and wheel, then `scripts/check_wheel.py` checks the DLL's PE header and export, installs the wheel into a fresh venv, and runs `neur-automata install` and `neur-automata uninstall` against a stub game folder. Pushing a tag `v<version>` that matches `pyproject.toml` attaches that checked wheel to a GitHub Release. Run the suite on 3.11 locally before pushing, for example with a `uv`-managed interpreter: `PYTHONPATH=src python3.11 -m pytest -q -n 4`.

Native logic that can be tested without the game lives in the `native/*.hpp` headers, listed in the [native README](../native/README.md#files). Every header has portable tests in `tests/native_*.cpp`.

## Live testing (Linux, Proton)

Test in the real game only when a change needs live evidence, and batch the checks into one pass. Before a pass, back up the saves to `~/niero-save-backups/` (`~/.local/share/Steam/steamapps/compatdata/524220/pfx/drive_c/users/steamuser/Documents/My Games/NieR_Automata/`). Afterwards, quit without saving and compare hashes.

| Tool | Use |
| --- | --- |
| `scripts/play_randy.py` | Starts Randy and the bridge, launches the game through Steam, and records to `artifacts/native-randy-*`. |
| `scripts/live_pass.py` | Plays Neuro for a live test pass, with the bridge as its client. `serve` sends the actions it is told to (`do send pod_program program=Laser charge=1`), leaves forces open unless told how to answer them, and logs every message to `artifacts/live-pass-*.jsonl`. `run ROW…` runs rows or groups of the [run sheet](testing.md#run-sheet-for-the-next-live-pass), reads the outcome from the bridge's recording and the adapter's log, and prints a result table. Without row names, `run` lists the rows and groups. `--help` lists the commands. |
| `scripts/game_input.py KEY…` | Focuses the NieR window (Hyprland) and holds keys through `ydotool`. |
| `scripts/game_view.py` | Takes a small JPEG screenshot of the game window. |
| `scripts/walk_to.py` | Steers 2B toward a creature or along waypoints (`--route x z …`) by reading positions from `/proc/<pid>/mem`. It is unreliable around buildings. |
| `scripts/probe_findings.py` | Prints, every half second, what the adapter's newer reads derive from the running game: room and area, objective and access-point markers, boss bar, player level, hits, action and slow motion, hacking state, creature level, ally, shield, last-hit and wildlife state, and enemy shots. Read-only; no adapter needed. Logs to `artifacts/live-findings.jsonl`. |
| `scripts/probe_behavior.py` (`Memory`) | Read-only process memory access for ad-hoc probes. Wine allows ptrace by any process. It reads the build from the game's memory and takes that build's addresses (`scripts/live_addresses.py`); on an unknown build it exits. `walk_to.py` and `probe_findings.py` read through it. |
| `neur-automata poke state` | Prints what the probe of an adapter installed with `install --probe` last read. See the [native README](../native/README.md#probe). |
| Randy HTTP (`127.0.0.1:1337`) | Inject a specific action, for example `{"command":"action","data":{"id":"x","name":"pod_target","data":"{\"target\":\"nearest\"}"}}`. Randy retries a failed injected action with random valid arguments. |

**Save menus are dangerous.** Key presses can be lost during the title-screen transition. A blind sequence once landed on New Game with the confirmation "Delete the current save data and create a new file?" over the real save. Take a screenshot before every confirmation in Load and New Game. Escape always cancels safely. Even the controls menu once wrote two bytes to a slot file, so keep the backup until the hashes match. The slot named "qa" is a disposable prologue slot (New Game, Easy, auto-chips). Loading it plays the opening flight section on its own, which is useful for checking radio capture and flight mode.

**Freezes.** If the game stops responding, get Windows backtraces before killing it:

```bash
PROTON="$HOME/.local/share/Steam/steamapps/common/Proton 10.0/files"
export WINEPREFIX=~/.local/share/Steam/steamapps/compatdata/524220/pfx/ WINEFSYNC=1
export LD_LIBRARY_PATH="$PROTON/lib/x86_64-linux-gnu:$PROTON/lib"
"$PROTON/bin/wine64" winedbg --command "info process"                     # find NieRAutomata.exe
printf 'attach 0x<pid>\nbt all\ndetach\nquit\n' > /tmp/w.txt && "$PROTON/bin/wine64" winedbg --file /tmp/w.txt
```

Frames in `dinput8 (+0x…)` at addresses near the game image are this adapter. Wine's real `dinput8` sits at a different address. The one freeze observed so far was in DXGI/DXVK `Present`, not the adapter (see [testing](testing.md)).

## Research material

`scripts/build_catalog.py [game_dir]` rebuilds enemy labels from an installed game into `native/build/neur-automata-catalog.json`. It needs network access on first use and `g++`. Its output keeps every label and leaves `name` empty for ambiguous models. The shipped `src/neur_automata/data/creatures.json` has a different shape: one string `name` per model, with ambiguous models given a generic family name. `neur_automata.world` relies on that string, so the script does not write the shipped file.

`artifacts/` is git-ignored and local. `artifacts/research/` holds the static reverse-engineering reports behind the game-mode, Pod, program, interaction and subtitle code. `artifacts/native/neur-automata-loaded-text.bin` is a decrypted copy of the game's code section for offline disassembly. Never commit or distribute it. [Native findings](native-findings.md) records the offsets and live evidence.
