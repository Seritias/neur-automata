# Native adapter

`dinput8.cpp` builds into a `dinput8.dll` proxy that NieR:Automata loads at start. It forwards the real DirectInput entry points to the system DLL and runs a worker thread. That thread waits for the SteamStub-protected code to decrypt, then checks for the exact Steam build (PE timestamp `0x60d3a8bf`, image size `0x18e9000`), installs hooks and connects to the bridge on `127.0.0.1:9877`.

```bash
pip install -e '.[native]'
python scripts/build_native.py      # native/build/dinput8.dll
niero install                       # into the Steam game folder
```

`niero-native.json` beside the DLL enables features. `niero install` writes it, and verified features are on by default:

| Key | Default | Effect |
| --- | --- | --- |
| `enable_pod_control` | on | Leased Pod fire/hold through `ProcessButtons` |
| `enable_independent_aim` | on | Pod A aim setters and bullet redirection toward Neuro's target |
| `enable_laser` | on | Equipped R010 Laser activation, aimed at Neuro's target |
| `record_observations` | on | Raw UI/subtitle text and per-second diagnostics sent to the bridge recorder (never to Neuro) |
| `observe_ui_text`, `dump_entity_state`, `dump_loaded_text` | off | Local research diagnostics |

The adapter writes `niero-native.log` beside the game executable.

## Safety

- Memory is read with `ReadProcessMemory` on the game's own process, so a stale pointer fails the read rather than crashing.
- Every control from the bridge is a lease of at most one second. A bridge disconnect clears control immediately.
- F8 toggles a human override that ignores the bridge entirely.
- Input is injected only while the game's own input sources for Pod fire/program are enabled, the player and owned Pod are valid, and no conversation window is open.
- Bullet redirection only touches newly spawned Pod A gun bullets of the local player. The checks cover exact class, model, kind, attack type and speed, and spawn within 3 m of the Pod. Speed is preserved and normal collision applies.

## Files

| File | Contents |
| --- | --- |
| `dinput8.cpp` | Hooks, sampling, protocol, socket loop |
| `creature_selection.hpp` | Bounded selection of 128 detail rows that keeps order winners |
| `combat_state.hpp` | Machine aggression from Em AI mode and flags |
| `program_state.hpp` | R010 request lifecycle decisions |
| `target_point.hpp` | Game-derived lock-on (ExLockOn) aim points |
| `input_sources.hpp` | The game's own Pod input-source permission gates |
| `observation_queue.hpp` | Lock-free bounded queue for raw text observations |

The headers hold pure logic with portable tests in `tests/native_*.cpp`, which run under `pytest`. Offsets, signatures and the live evidence behind them are in [native findings](../docs/history/native-findings.md).
