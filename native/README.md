# Native adapter

`dinput8.cpp` builds into a `dinput8.dll` proxy that NieR:Automata loads at start. It forwards the real DirectInput entry points to the system DLL and runs a worker thread. That thread waits for the game's code to be readable in memory (SteamStub encrypted it on disk in older builds; build 26534214 ships unencrypted), picks the address table for the exact Steam build by PE timestamp and image size, installs hooks and connects to the bridge on `127.0.0.1:9877`.

```bash
pip install -e '.[native]'
python scripts/build_native.py      # native/build/dinput8.dll
neur-automata install               # into the Steam game folder
```

`neur-automata-native.json` beside the DLL configures the adapter. `neur-automata install` writes it. When the adapter can read this file, these features are always on:

- Pod control: under a lease from the bridge, `ProcessButtons` gives the game Neuro's fire, program and Pod-switch input in place of the human's, and the human's light button does nothing. A taunt is six flashes of the light. At gun level 3 and 4 fire is let go at intervals, so that the charged shot leaves.
- Fishing: it reports the line, and at Neuro's request presses the program button at the next bite, which reels the line in.
- Independent aim: Pod aim setters, bullet redirection (Pod A gun, Pod C missiles) and Pod B's beam end point, all toward Neuro's target.
- Pod programs: any program equipped on any of the Pods, charged with the others if asked. The Laser is aimed at Neuro's target. For the Scanner the button is held for up to 20 s, and the hidden items it finds go into the snapshot. When the bridge runs with `--program-kit`, also eleven programs that no Pod has equipped: the Pod's entry in the table of equipped programs holds the program only inside the two game functions that take and launch a press.
- Dialogue choices: under a lease of its own, the human's confirm does nothing, and Neuro's answer moves the cursor and is confirmed a second later. F8 gives the open choice back to the human.
- Partner's combat style: under the lease the partner's AI is told Neuro's style in place of the game's setting. The setting itself is never written. The settings menu and the player's other allies read it as it is.
- Recovery items: one item from the human's stock on the android for each request, with the game's HUD line and sound. Under a lease the Auto-Use Item chip's function does nothing.
- Screen line: one line from the bridge in the radio-subtitle window, posted once the story windows have been idle for half a second. It needs the text hook.
- Self-destruct: on a request from the bridge, the game's read of the two sticks answers "held" for the local player until the countdown is over.
- Lock-on on Hard and Very Hard: under a lease, one byte of the game's lock-on test is changed so that the difficulty does not drop the lock. It is put back when the lease ends and when the DLL is unloaded.
- Speaker names: radio and banter speakers come from the game's message composer, with its own English name and no name for the lines it hides as ？？？. If that hook cannot install, the voice tag names the speaker.
- Line of sight: the game's own bullet-collision ray from the Pod to up to 24 reported creatures, 3 per input frame, so rows carry `visible`.

Without a readable file the adapter only observes. The file's keys:

| Key | Default | Effect |
| --- | --- | --- |
| `record_observations` | on | Raw UI/subtitle text and per-second diagnostics sent to the bridge recorder (never to Neuro) |
| `observe_ui_text`, `dump_entity_state`, `dump_loaded_text` | off | Local research diagnostics |
| `probe` | off | Development (`neur-automata install --probe`). Turns on the [probe](#probe) |

The adapter writes `neur-automata-native.log` beside the game executable.

## Safety

- Memory is read with `ReadProcessMemory` on the game's own process, so a stale pointer fails the read rather than crashing.
- Every control from the bridge is a lease of at most one second. A bridge disconnect clears control immediately. Without a lease the adapter changes no input, so the human's buttons work as in the unmodded game. A target that has vanished does not end the lease: the gun is silent until the next control.
- A dialogue choice is held under the same kind of lease, and only for the choice the bridge named. When the lease ends, the human's confirm works.
- Input is injected only while the game's state flags show normal gameplay or a flight-unit shooting section (no pause, cutscene, hacking, loading or game over). In flight the shooting lock (STA `0x2000`) must be clear, and fire and the burst wait while the human melees or evades. The game must also allow Pod fire itself (no scripted control lock or gun ban). Its own input sources for Pod fire/program must be enabled, the player and owned Pod must be valid, and no conversation window may be open. The flags are re-read on every input frame.
- A human Interact press pauses Neuro's fire and program presses for 0.5 s. The adapter never writes the game's fire-press buffer, whose handling would wipe the human's buffered presses.
- The table of equipped programs is part of the save. It is written only for a kit program, right before two of the game's functions, and the human's id goes back before they return. The game copies the save at another point of its frame. See [the program kit](../docs/design.md#the-program-kit).
- Bullet redirection only touches newly spawned bullets of the selected Pod (A gun or C missiles) of the local player. The checks cover exact class, model, kind, attack type and speed, and spawn within 3 m of the Pod. Speed is preserved and normal collision applies.

## Probe

The probe logs what the game holds, for a live test. It does nothing unless the config's `probe` key is on, and it never writes into the game. The one exception is a separate DLL for developers, `native/build/dinput8-move.dll`, which `python scripts/build_native.py --move` builds: its probe also moves the player when `scripts/teleport.py` asks. See [Moving the android](../docs/development.md#moving-the-android). The DLL that players get has no such code, and `scripts/check_wheel.py` fails if it does.

With the probe on, the adapter:

- writes `neur-automata-probe.log` beside the game executable, one JSON object a line. Each has the tick `t`, the wall clock `utc`, the input `frame` and a `kind`. An `open` line is written when a value changed, at most one every 100 ms. It holds what live pass 1 did not confirm: the player's action with the petting and berserk fields, and the flag before a hit. Everything the pass did confirm is in the snapshot. A press of the program or Pod-switch input always gets its own `human_press` line: `pressed` is what the human pressed, and `reached` is what the game read after the lease, including Neuro's own program press.
- listens on `127.0.0.1:9878` for `neur-automata poke state`, which prints the newest values. The bridge keeps its socket on port 9877, so both run side by side.

The live checklist is in [testing](../docs/testing.md#for-live-pass-2).

## Game builds

| Steam build | PE timestamp | Image size |
| --- | --- | --- |
| 26534214 | `0x6ac89519` | `0x18be000` |

Any other executable gets no table and no hooks. That includes `NieRAutomataCompat.exe`, which ships with build 26534214 and has different addresses. It also includes build 7020666, the release before it: the adapter supported that build until its table was removed on 25 December 2026. Struct offsets did not change between the two builds and stay in the code that reads them. Addresses in code comments are still those of build 7020666.

To support another build, add a table to `addresses.hpp` and its timestamp and image size to `addresses_for`, and its executable's SHA-256 to `src/neur_automata/steam.py`.

`python scripts/check_addresses.py EXE --tsv addresses.tsv` checks the table against an executable on disk, without starting the game. For build 26534214 it also follows references in the executable from one address to another.

## Files

| File | Contents |
| --- | --- |
| `dinput8.cpp` | Hooks, sampling, protocol, socket loop |
| `addresses.hpp` | One table of game addresses per supported build, and which build an executable is |
| `code_checks.hpp` | The scans and code bytes the adapter expects before it hooks or calls anything |
| `protocol.hpp` | The snapshot protocol's number, the text in the DLL that names it, and how seconds are rounded |
| `pod_lease.hpp` | The bridge's order and its lease, the human's Pod buttons cleared under it and counted, and the light kept as Neuro set it |
| `fishing.hpp` | The phases of the fishing line, what hangs on it, and when Neuro's request to reel in presses the button |
| `pod_control.hpp` | The Pod switch with its retries and time limit, a program's press from the button going down to the launch, and the gun cadence |
| `self_destruct.hpp` | The course of one self-destruct request: when the sticks are held, and how it ended |
| `lock_on.hpp` | The byte of the game's lock-on test and its two values |
| `android_hooks.hpp` | The half of those two that touches the game. Part of `dinput8.cpp`, not tested without the game |
| `program_kit.hpp` | The programs Neuro may fire that no Pod carries, and the two calls of the game around which a Pod's entry in the table is lent to one |
| `partner_stance.hpp` | The names of the partner's combat styles, and which caller is told Neuro's style and which the setting |
| `item_use.hpp` | The recovery items, when one is refused, and the gate that lets a request through once |
| `item_hooks.hpp` | The half that touches the game: the item use with its HUD line and sound, and the hook on the Auto-Use Item chip's function. Part of `dinput8.cpp`, not tested without the game |
| `screen_line.hpp` | The bridge's line for the radio-subtitle window: when it may be shown, once per number, and which rendered text is the adapter's own |
| `taunt.hpp` | The flashes of a taunt: the wait for a silent gun and a usable light, the lit and dark frames, and when it gives up |
| `probe.hpp` | What the probe reads, and when a sampler writes a line |
| `probe_hooks.hpp` | The probe's half that reads the game: samplers and the `poke` server. Part of `dinput8.cpp`, not tested without the game |
| `move.hpp` | Where a developer's move puts the android: the place to stand, the wait for the ground, and the way back |
| `move_hooks.hpp` | The half that touches the game. Only `build_native.py --move` compiles it, as part of `probe_hooks.hpp`; not tested without the game |
| `creature_selection.hpp` | Bounded selection of 128 detail rows that keeps order winners |
| `combat_state.hpp` | Machine aggression from Em AI mode and flags, and whether a machine is attacking the player |
| `pod_beam.hpp` | Pod B beam end point toward Neuro's target |
| `text_markup.hpp` | Radio speaker extraction from voice tags (`voice_speaker`) and diagnostics |
| `program_state.hpp` | Program request lifecycle decisions |
| `program_credit.hpp` | Which program a hit record belongs to, by its attack type, whether Neuro launched it, and who landed a killing blow |
| `flight.hpp` | The flight unit's state, burst readiness, when Neuro's input waits for the human, and the creature range pair |
| `programs.hpp` | Program IDs and names, and which one is aimed at Neuro's target; Pod types |
| `game_mode.hpp` | Game mode classification and the input gate from the game's state flags |
| `target_point.hpp` | Game-derived lock-on (ExLockOn) aim points |
| `input_sources.hpp` | The game's own Pod input-source permission gates |
| `projectiles.hpp` | Which enemy shots the Pod gun can destroy, whether they head at the android, and the lead point to hit them |
| `speakers.hpp` | Speaker code choice, the game's CharName key hash, and the per-window record of composed messages |
| `choices.hpp` | The dialogue window's choice fields, the open menu's question and option texts, and the option the confirmed cursor picks |
| `choice_hold.hpp` | The bridge's lease on a dialogue choice, when a choice may be held, her answer with its second on screen, and F8 |
| `choice_hooks.hpp` | The half of that which touches the game: the window, the F8 key and the two hooks. Part of `dinput8.cpp`, not tested without the game |
| `game_ray.hpp` | Types for the game's collision raycast and ray splitting |
| `observation_queue.hpp` | Bounded queue for raw text observations that drops rather than blocks when its lock is held (`try_lock`) |
| `enemy_intel.hpp` | Boss-bar names for ambiguous models, when an enemy takes no damage (shielded), its taunt, and the recovery items by size |
| `scanner.hpp` | How long the Scanner's button is held, and the game's list of hidden items |
| `pod_state.hpp` | The Pods the player owns, with program, cooldown and charge level |
| `player_state.hpp` | Names for the player's actions and the difficulty |
| `frame_budget.hpp` | The 64 KiB frame limit, and how many of the newest rows fit a byte budget |
| `location.hpp` | Streaming-cell codes, the game's room table lookup and the fast-travel id check |
| `moments.hpp` | The perfect-dodge latch |
| `navigation.hpp` | Map marker records, the minimap's shown predicate, and objective direction from the camera axes |

The headers hold pure logic with portable tests in `tests/native_*.cpp`, which run under `pytest`. Offsets, signatures and the live evidence behind them are in [native findings](../docs/native-findings.md).
