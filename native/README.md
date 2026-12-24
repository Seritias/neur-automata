# Native adapter

`dinput8.cpp` builds into a `dinput8.dll` proxy that NieR:Automata loads at start. It forwards the real DirectInput entry points to the system DLL and runs a worker thread. That thread waits for SteamStub-protected code to decrypt (build 26534214 ships unencrypted), then picks the address table for the exact Steam build by PE timestamp and image size, installs hooks and connects to the bridge on `127.0.0.1:9877`.

```bash
pip install -e '.[native]'
python scripts/build_native.py      # native/build/dinput8.dll
neur-automata install               # into the Steam game folder
```

`neur-automata-native.json` beside the DLL configures the adapter. `neur-automata install` writes it. When the adapter can read this file, these features are always on:

- Pod control: leased Pod fire/hold through `ProcessButtons`.
- Independent aim: Pod aim setters, bullet redirection (Pod A gun, Pod C missiles) and Pod B's beam end point, all toward Neuro's target.
- Pod programs: any equipped program except Wire, Missile and Scanner. The Laser is aimed at Neuro's target.
- Speaker names: radio and banter speakers come from the game's message composer, with its own English name and no name for the lines it hides as ？？？. If that hook cannot install, the voice tag names the speaker.
- Line of sight: the game's own bullet-collision ray from the Pod to up to 24 reported creatures, 3 per input frame, so rows carry `visible`.

Without a readable file the adapter only observes. The file's keys:

| Key | Default | Effect |
| --- | --- | --- |
| `enable_intercept` | off | Experimental (`neur-automata install --intercept`). Under the `protect` order, Pod A gun shots go to enemy shots heading at the android that Pod fire can destroy, led to where they will be |
| `override_key` | `0x77` (F8) | Windows virtual-key code that hands the Pod back to the human |
| `record_observations` | on | Raw UI/subtitle text and per-second diagnostics sent to the bridge recorder (never to Neuro) |
| `observe_ui_text`, `dump_entity_state`, `dump_loaded_text` | off | Local research diagnostics |

The adapter writes `neur-automata-native.log` beside the game executable.

## Safety

- Memory is read with `ReadProcessMemory` on the game's own process, so a stale pointer fails the read rather than crashing.
- Every control from the bridge is a lease of at most one second. A bridge disconnect clears control immediately.
- The override key (F8 by default) toggles a human override that ignores the bridge entirely.
- Input is injected only while the game's state flags show normal gameplay or a flight-unit shooting section (no pause, cutscene, hacking, loading or game over). In flight the shooting lock (STA `0x2000`) must be clear, and fire and the burst wait while the human melees or evades. The game must also allow Pod fire itself (no scripted control lock or gun ban). Its own input sources for Pod fire/program must be enabled, the player and owned Pod must be valid, and no conversation window may be open. The flags are re-read on every input frame.
- A human Interact press pauses Neuro's fire and program presses for 0.5 s. The adapter never writes the game's fire-press buffer, whose handling would wipe the human's buffered presses.
- Bullet redirection only touches newly spawned bullets of the selected Pod (A gun or C missiles) of the local player. The checks cover exact class, model, kind, attack type and speed, and spawn within 3 m of the Pod. Speed is preserved and normal collision applies.

## Game builds

| Steam build | PE timestamp | Image size |
| --- | --- | --- |
| 7020666 | `0x60d3a8bf` | `0x18e9000` |
| 26534214 | `0x6ac89519` | `0x18be000` |

Any other executable gets no table and no hooks. That includes `NieRAutomataCompat.exe`, which ships with build 26534214 and has different addresses. Struct offsets are the same in both builds and stay in the code that reads them. Addresses in code comments are those of build 7020666.

`python scripts/check_addresses.py EXE... --tsv addresses.tsv` checks the tables against executables on disk, without starting the game.

## Files

| File | Contents |
| --- | --- |
| `dinput8.cpp` | Hooks, sampling, protocol, socket loop |
| `addresses.hpp` | One table of game addresses per supported build, and which build an executable is |
| `code_checks.hpp` | The scans and code bytes the adapter expects before it hooks or calls anything |
| `creature_selection.hpp` | Bounded selection of 128 detail rows that keeps order winners |
| `combat_state.hpp` | Machine aggression from Em AI mode and flags, and whether a machine is attacking the player |
| `pod_beam.hpp` | Pod B beam end point toward Neuro's target |
| `text_markup.hpp` | Radio speaker extraction from voice tags (`voice_speaker`) and diagnostics |
| `program_state.hpp` | Program request lifecycle decisions |
| `flight.hpp` | The flight unit's state, burst readiness, when Neuro's input waits for the human, and the creature range pair |
| `programs.hpp` | Program IDs and names, and which are allowed or aimed; Pod types |
| `game_mode.hpp` | Game mode classification and the input gate from the game's state flags |
| `target_point.hpp` | Game-derived lock-on (ExLockOn) aim points |
| `input_sources.hpp` | The game's own Pod input-source permission gates |
| `projectiles.hpp` | Which enemy shots the Pod gun can destroy, whether they head at the android, and the lead point to hit them |
| `speakers.hpp` | Speaker code choice, the game's CharName key hash, and the per-window record of composed messages |
| `choices.hpp` | A dialogue choice menu's option texts, and the option the confirmed cursor picks |
| `game_ray.hpp` | Types for the game's collision raycast and ray splitting |
| `observation_queue.hpp` | Bounded queue for raw text observations that drops rather than blocks when its lock is held (`try_lock`) |
| `enemy_intel.hpp` | Boss-bar names for ambiguous models, and when an enemy takes no damage (shielded) |
| `frame_budget.hpp` | The 64 KiB frame limit, and how many of the newest rows fit a byte budget |
| `location.hpp` | Streaming-cell codes, the game's room table lookup and the fast-travel id check |
| `moments.hpp` | The perfect-dodge latch |
| `navigation.hpp` | Map marker records, the minimap's shown predicate, and objective direction from the camera axes |

The headers hold pure logic with portable tests in `tests/native_*.cpp`, which run under `pytest`. Offsets, signatures and the live evidence behind them are in [native findings](../docs/native-findings.md).
