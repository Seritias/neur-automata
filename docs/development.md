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
| `scripts/teleport.py` | Puts the android before the objective marker, before the nearest hostile machine or at coordinates. See [Moving the android](#moving-the-android). |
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

## Moving the android

`scripts/teleport.py` skips the walk to the next fight. It needs a DLL of its own, because the normal one has no way to move the player:

```bash
python scripts/build_native.py --move          # native/build/dinput8-move.dll
neur-automata install --probe --dll native/build/dinput8-move.dll   # with the game closed

python scripts/teleport.py where               # her position, the objective, the nearest hostile; moves nothing
python scripts/teleport.py to marker           # 8 m before the nearest objective marker
python scripts/teleport.py to enemy --stop 15  # 15 m before the nearest machine that is not peaceful or an ally
python scripts/teleport.py to -120 14 630      # on the ground at X Y Z
```

Afterwards, `python scripts/build_native.py && neur-automata install` puts the normal DLL back.

None of this has run in the game yet. It rests on the game's code ([native findings](native-findings.md#placing-the-player)).

**What it does.** The adapter calls the game's own placement function from the player's input frame. If the target's ground is not loaded, it first puts her roughly there, since the game loads the world around the player, and holds her until the ground is solid. Then it looks for a place at the asked distance: on her side of the target if possible, with ground about as high as the target's, room to stand, and nothing solid before the target. Without such a place it takes her back.

**Stopping short.** Quest triggers between the two places do not fire, so stop before the marker and walk the rest. For an objective that is an area, the distance counts from the area's edge. If a quest does not go on, go to the marker in smaller steps, or walk through the trigger that was skipped.

**What it says.** The exit code is 0 only for `arrived`. It looks 1.5 s after the placement, so do not steer her meanwhile.

| Output | Meaning |
| --- | --- |
| `arrived` | She stands where she was put. |
| `something solid stands before the target` | No place with a clear way was found. She may be on the wrong side of a wall. |
| `put back` | The game returned her to the start. |
| `fell` | The ground was not solid, or she was put beyond it. |
| `moved away` | Something carried her, or she was steered. |
| `Not moved: …` | The reason: a menu, a cutscene, flight, no marker, no ground, or the wrong DLL. |

**The second way.** `--way write` calls nothing in the game and works with any DLL. The script writes her position and the game's copies of it into memory from outside for half a second, longer while the ground there loads. It cannot look for ground or walls, so she lands half a metre above the height of the target, on the straight line. Use it if the first way crashes or has no effect.

`neur-automata-probe.log` has a `move` line for each request and each placement.

## Research material

`scripts/build_catalog.py [game_dir]` rebuilds enemy labels from an installed game into `native/build/neur-automata-catalog.json`. It needs network access on first use and `g++`. Its output keeps every label and leaves `name` empty for ambiguous models. The shipped `src/neur_automata/data/creatures.json` has a different shape: one string `name` per model, with ambiguous models given a generic family name. `neur_automata.world` relies on that string, so the script does not write the shipped file.

`artifacts/` is git-ignored and local. `artifacts/research/` holds the static reverse-engineering reports behind the game-mode, Pod, program, interaction and subtitle code. `artifacts/native/neur-automata-loaded-text.bin` is a decrypted copy of the game's code section for offline disassembly. Never commit or distribute it. [Native findings](native-findings.md) records the offsets and live evidence.
