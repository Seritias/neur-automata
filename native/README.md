# Native adapter

`dinput8.cpp` builds into a `dinput8.dll` proxy loaded by NieR:Automata at startup. It forwards DirectInput entry points to the system `dinput8.dll` and starts a worker thread that checks the executable build, installs MinHook hooks, and connects to the Python bridge on `127.0.0.1:9877`.

## Building and installing

```bash
pip install -e ".[dev,native]"
python scripts/build_native.py      # writes native/build/dinput8.dll
neur-automata install
```

The first build downloads MinHook and `nlohmann/json` into `native/build/`. On Linux, run NieR:Automata with Proton 10 or newer.

Pure logic that can be unit-tested without the game lives in `native/*.hpp` and is tested by `tests/native_*.cpp` under `pytest` (requires a C++20 compiler named `c++`).

The code that touches the running game is one translation unit in parts: `dinput8.cpp` includes them in the order in which they need each other, and each part says at its top what it holds.

## Configuration and logs

`neur-automata install` writes `neur-automata-native.json` beside `dinput8.dll`. Without a readable config file, the adapter still sends snapshots but takes no leases and injects no input.

| Key | Default | Effect |
| --- | --- | --- |
| `record_observations` | `true` | Send raw UI/subtitle text (without the names of players) and per-second diagnostics to the bridge recorder (never forwarded to Neuro). |
| `probe` | `false` | Developer diagnostics (`neur-automata install --probe`): logs sampled game fields to `neur-automata-probe.log` and listens on `127.0.0.1:9878` for `neur-automata poke state` (which prints the latest readings). |
| `observe_ui_text`, `dump_entity_state`, `dump_loaded_text` | `false` | Extra reverse-engineering diagnostics written to `neur-automata-native.log`; `dump_entity_state` and `dump_loaded_text` also write dump files to the game folder that `neur-automata uninstall` does not remove (delete them by hand). |

Runtime logs are written to `neur-automata-native.log` in the game folder.

For developer testing only, `python scripts/build_native.py --move` builds `native/build/dinput8-move.dll`, which adds player teleportation for `scripts/teleport.py`, hacking-minigame controls for `scripts/start_hack.py` and `scripts/end_hack.py`, and offline-only ending-E credits shooter controls for `scripts/ending_e.py` when installed via `neur-automata install --probe --dll native/build/dinput8-move.dll`. This DLL blocks the game's network on startup, with or without `--probe`. Use `neur-automata bridge` when running with a custom `--dll` (`neur-automata play` replaces it with the default adapter DLL — `native/build/dinput8.dll` in a source checkout, or the wheel's bundled DLL). Release wheels never include this code, and `scripts/check_wheel.py` fails if one of its marker strings appears in the shipped DLL.

## Safety invariants

- All game memory reads go through `ReadProcessMemory` on the current process so stale pointers fail safely instead of crashing the game.
- Pod input, dialogue choice holds, and the hacking ship each use a separate lease of at most 1 second. Disconnecting the bridge or stopping control frames releases the lease and restores all player controls.
- Pod input injection runs only in normal gameplay or active flight-unit shooting when the game's state flags permit Pod fire, player and Pod handles are valid, and no menu, pause, cutscene, conversation, or hacking screen is open and no hacked machine is under remote control. A human Interact press pauses Neuro's program presses for 0.5 s, not the gun.
- The ship of a hacking minigame or ending E's credits shooter is flown only during the game's own update of it, seen from above, and only while the ship's lease holds. Stick, fire button, direction (and lock-on in hacking minigames) are written for that one update; the pause menu is not touched. When Neuro orders the ship to open a node, the interact button is held only for the player's controller and only while the ship is at the node. F8 toggles the ship between Neuro and the human (for the current hack, or until the next try in ending E); the human also keeps control while there is nothing for Neuro to order. One flight needs no lease: after the last core the pilot goes on dodging until the human moves a stick or presses a button.
- Pod A's bullets and charged shells and Pod C's missiles are redirected only at spawn (within 3 m of the Pod) after matching local owner, class, model, kind, attack type, and speed; bullet speed and normal collision stay untouched. A missile also gets Neuro's target as the machine it homes on, in place of one that the human's camera sees; its turning stays the game's. The charged beam of Pod B gets Neuro's target in place of the shared aim point while the Pod fires it. The ring of bombs of a charged Pod C falls around the Pod, as it does for a human.
- Pod programs that aim are redirected only during the game's own update of a program that Neuro launched, and only at the listed call sites in `native/addresses.hpp`. The player's lock-on is read, never written.
- For unequipped program-kit requests (enabled by default unless `--no-program-kit` is passed), hooks on the game's program press, launch, update, and Scanner-check functions swap the requested program ID into the active Pod's table entry right before calling each original function and restore the player's equipped ID before returning. The update and the check do so only while her press is held.
- On Hard and Very Hard, the single difficulty-check byte that disables lock-on is patched only while the Pod lease is active and restored when the Pod lease ends or the DLL unloads.
- On Very Hard, a hit on the ship in a hack or in the credits of ending E takes all three lives. While Neuro flies the ship, one byte in each of the two difficulty checks is patched so that a hit takes one life. The bytes are restored while the human flies, when the lease ends and when the DLL unloads.

## Supported game builds

| Steam build | PE timestamp | Image size |
| --- | --- | --- |
| `26534214` | `0x6ac89519` | `0x18be000` |

Any other executable (including `NieRAutomataCompat.exe` and earlier Steam builds) receives no address table and installs no hooks.

To add support for a new Steam build:

1. Keep a copy of the old `NieRAutomata.exe`. A port needs the old and the new executable. If the tool says that the code is encrypted (SteamStub), it needs a decrypted copy.
2. Run `python scripts/port_addresses.py OLD_EXE NEW_EXE --write STEAM_BUILD > port.txt` (about a minute, needs `pip install -e ".[native]"`). It adds the new table to `native/addresses.hpp`, the build to `src/neur_automata/steam.py`, and moves the addresses in `scripts/check_addresses.py` and `scripts/live_addresses.py`.
3. Settle every line of `port.txt` that begins with `check` or `missing`. These entries are 0 in the sources. Most have a candidate: compare the code there with the old code, then fill it in.
4. Read the end of `port.txt`. Update expected code that changed in `native/code_checks.hpp`, offsets that changed in `LINKS` of `scripts/check_addresses.py`, and struct offsets that moved. A moved struct offset is for every build, so look at what the functions named there do with it.
5. Run `python scripts/check_addresses.py NEW_EXE` until nothing fails, and add the build to the table above.
6. Build the DLL and try it in the game.
