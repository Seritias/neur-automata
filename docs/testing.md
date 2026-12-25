# Live test record

The passes up to 22 October 2026 used Steam build 7020666 under Proton 10.0. From 25 December on they use build 26534214 under Proton Experimental. Every pass backs up the saves to `~/niero-save-backups/` first, quits without saving, and compares the save hashes afterwards.

## Stand-in for Neuro

`neur-automata standin` shows how a language model uses the Pod actions when its context is small and shared with chat. It needs no game and no Neuro. It is a separate Neuro API server, so whatever can connect to Neuro can connect to it.

The model is any OpenAI-compatible chat-completions endpoint that is already running. The default address is Ollama's. If the endpoint needs a key, put it in `STANDIN_API_KEY`. Run each command in its own terminal, in this order, because the scene starts as soon as the simulator reaches the bridge:

```bash
neur-automata standin --model MODEL --model-url http://127.0.0.1:11434/v1 --out artifacts/standin-boss
neur-automata bridge --url ws://127.0.0.1:8000 --human Vedal --keep-save-data
neur-automata simulate --scene boss
```

The simulator exits when the scene is over. Then press Ctrl+C in the bridge, and after that in the stand-in, which prints the report. Use a new `--out` folder for each run; it holds `report.json` and `log.jsonl`, with every message, chat line, model request and model reply.

| Scene | What happens |
| --- | --- |
| `mob` | Four small machines attack after 3 s. The human alone needs about 22 s. |
| `boss` | A boss with 30,000 HP in three phases, about 150 s. In the second phase the android drops to 390/1663 HP once, then heals. |
| `walk` | Two quiet minutes with five dialogue lines, a new area at 45 s and a new objective at 75 s. The android pats the Pod at 30 s. Pod C carries the Scanner, and two items are hidden nearby. |
| `choice` | A conversation with a choice of three options at 8 s and "Are you sure?" after it; a no asks the first question again. Both are Neuro's to answer. Without her the human answers after ten seconds, and a choice she leaves open for 45 s the human takes with F8. |
| `taunt` | Three machines attack after 3 s. The human taunts them with the light at 6 s, starts the self-destruct at 24 s and is left with 1 HP at 26 s. |
| `pods` | Laser, Repair and Bomb on the three Pods. Two machines attack at 3 s, and the android drops under 25% HP at 16 s. The fight ends at 40 s, and at 47 s the human puts Slow on Pod C in the menu. |
| `fishing` | The human casts three times. Something bites 8 s into each line. The human reels in at the second bite and misses the others. About 60 s. |

The scenes run in real time and are the same every time, apart from what the Pod does to them.

| Option | Default | Effect |
| --- | --- | --- |
| `--context-chars` | 6000 | Characters of messages the model sees. The oldest fall out first. The prompt and the action list come on top. |
| `--delay` | 2 | Shortest time in seconds between a prompt and the answer. A slower model takes as long as it takes. |
| `--chat-per-minute` | 20 | Chat lines that have nothing to do with the game. |
| `--unprompted-per-minute` | 1 | How often the model is told to call an action without anything having happened. |
| `--seed` | 0 | Seed for the chat lines and the timing. |
| `--human` | "the human" | Name of the player. `$NEUR_AUTOMATA_HUMAN` sets it too, as for the bridge. |
| `--listen CMD` | off | Shell command that keeps running and prints one line for each thing the player says. |
| `--speak CMD` | off | Shell command that runs once for each thing the model says, with the text on standard input. |

How it behaves:

- A force is always answered. The model gets three tries, then random valid calls are sent until the game accepts one (at most five). `forces.fallback_calls` and `calls.fallback` count those, so a run in which they are high says little about the model. They are part of `calls.sent`, `accepted` and `refused`, and of nothing else in the report.
- A non-silent context message prompts the model, which may stay quiet. A silent one only goes into the context.
- A `high` or `critical` force cuts short a turn that is not a force. `low` and `medium` ones wait for it.
- It does not start talking while a line reported with `speech/started` is open. It still answers forces.

- A line typed into the stand-in's terminal, or printed by the `--listen` command, goes into the rolling context as `[player] NAME: …`, and the next request quotes it and asks for an answer. It is not sent to the bridge. A line that arrives while no bridge is connected only goes into the context.

In the report:

- `player` counts the player's lines, how many of them were followed by speech or an action in the turn that put them to the model, and the seconds from the line to that answer. It does not judge whether the answer fits the question. Speech and actions of a force do not count as an answer.
- `invalid_calls.unknown_action` counts names that were not on offer, including registered actions that a force did not list. They are not sent to the game. Calls that break the schema are sent, since the real Neuro may do that too. `refused` counts valid calls that the game turned down.
- `repeats` counts calls with the same action and parameters as one sent in the last 30 s.
- `decision_delay_seconds` runs from the arrival of a force to the first action the model sent for it. A force that only a fallback call answered has none.
- `context_received` counts characters of context, force, speech and action result text from the game. `rolling_context` counts what no longer fitted, and how much of that the model never saw in a request that came back. Its counts include the `[game] ` or `[chat] ` label in front of each message, so they run a little higher than `context_received`.
- After Ctrl+C the stand-in prints the report and then waits for a model request that is still running, for up to 60 s.

### Talking with the stand-in while playing

This setup recognises the player's speech and reads the model's lines aloud. Both programs run on the CPU. The recogniser is Parakeet 0.6B v2, for English only, through `sherpa-onnx`; the voice is Piper. They take about 1 GB of disk space in one folder and need `uv`, `parec` (PulseAudio's tools, which also work with PipeWire) and `aplay`:

```bash
mkdir -p ~/.local/opt/neur-voice/voices && cd ~/.local/opt/neur-voice
uv venv --python 3.12 venv
uv pip install --python venv/bin/python sherpa-onnx==2.0.4 numpy piper-tts==1.9.2
models=https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models
curl -fLO $models/silero_vad.onnx
curl -fL $models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2 | tar xj
venv/bin/python -m piper.download_voices --data-dir voices en_US-lessac-medium
```

Then start the stand-in from the repository, and the bridge as above:

```bash
V=~/.local/opt/neur-voice
neur-automata standin --model MODEL --human Vedal \
  --listen "parec --rate=16000 --channels=1 --format=s16le --latency-msec=30 | $V/venv/bin/python scripts/listen.py $V" \
  --speak "$V/venv/bin/piper -m en_US-lessac-medium --data-dir $V/voices --output-raw | aplay -q -t raw -r 22050 -f S16_LE -c 1 -"
```

- Use headphones. The recogniser writes down every voice the microphone picks up, including the game's and the model's.
- `parec` records from the default source. `pactl list short sources` lists the others, and `parec -d NAME` picks one.
- The stand-in prints each line it heard and each answer to it. `Listening.` appears once the recogniser is ready.
- If either command fails, the stand-in logs it once and goes on. It does not restart `--listen`. A `--speak` command that runs for more than 60 s is stopped.
- Lines are spoken one after the other. A new line replaces one that has not started yet.

Measured on 25 December 2026 on a 12-thread desktop that was also running other work, with sentences spoken by the Piper voice and fed to `scripts/listen.py` in real time:

| What | Result |
| --- | --- |
| End of a sentence to its line | 0.6 to 0.7 s for 4 words, 0.9 to 1.0 s for 17 words. 0.5 s of it is the silence that ends a sentence (`--silence`). |
| Recogniser | Starts in 1.3 to 1.9 s and takes up to 840 MB of memory. It wrote "Nero" for "Neuro". |
| Piper, for a sentence of 3 s | 0.5 to 0.6 s to make the sound, 220 MB of memory while it runs. |
| GPU memory | Neither program uses the GPU. The language model does: `gemma3:12b` in Ollama held 6.1 of the 8 GB. |

The capture command was run against the monitor of an empty sound output instead of a microphone. A real microphone, a human voice and the game running beside all this have not been tried.

## Run sheet for the next live pass

The needed rows ran on 25 December 2026 ([live pass 2](#2026-12-25-live-pass-2-steam-build-26534214)). The sheet stays for the next time the adapter changes that much, and for the useful rows.

One session through the rows of [live pass 2](#for-live-pass-2) and [live pass 3](#for-live-pass-3), and A1 to A3 of the [first checklist](#m1-about-10-minutes). Row names here are those of these tables; P and R are the partner and fishing rows, not those of live pass 1. The needed rows take about **34 minutes** when nothing has to be repeated. 11 of them are loading screens and one cutscene, timed in the recordings of live pass 1; the rest is estimated from the waits in the script and the cooldowns. The backup and the terminals before the launch are not counted. A freeze of the game costs 3 minutes more.

A row is *needed* before a person plays when its failure would harm the save, stop the human from playing, crash the game or leave a feature without effect. *Useful* rows are run when there is time. *Drop* means that nobody runs it.

**The save slots.** The first row of the Load Game screen is slot 0, the human's save. It is never loaded and never written. Only slot 3 is loaded and written; it may be changed and needs no restoring. Take a screenshot before every confirm in the Load, New Game and Save lists, and confirm only when the cursor is on slot 3. Never send two confirms in one go: the game misses a short key press now and then, and the list wraps around to slot 0.

**Before the game starts.**

- `GAME_DIR` is the folder with `NieRAutomata.exe`, where the adapter writes its logs. `SAVE_DIR` is the folder with the `SlotData_*.dat` files. Slot 0 is `SlotData_0.dat` and slot 3 is `SlotData_2.dat`.
- Copy `SAVE_DIR` to `~/niero-save-backups/`, and write down the hash of slot 0 with `sha256sum SAVE_DIR/SlotData_0.dat`. After the session the hash must be the same.
- Use one Python environment in every terminal: the one of [development.md](development.md#everyday-loop), with `evdev` for the pad.
- Run `neur-automata install --probe` with the game closed.
- Start `python scripts/game_pad.py` before the game. It is required: G10 holds lock-on through its FIFO `/tmp/pad.fifo`.
- Launch the game alone on an empty workspace. If another window takes the focus in the first 20 s, the screen stays black; this cost 13 minutes in live pass 1.

These two run for the whole session, each in its own terminal:

```bash
python scripts/live_pass.py serve --record-dir recordings --probe-log GAME_DIR/neur-automata-probe.log \
  --native-log GAME_DIR/neur-automata-native.log --slot-file SAVE_DIR/SlotData_2.dat
./bridge.sh
```

`bridge.sh` is written for the session. It keeps the process number of the bridge, so that H6 and L5 stop this process and no other:

```bash
#!/bin/sh
echo $$ > /tmp/bridge.pid
exec neur-automata bridge --human Vedal --record --program-kit --keep-save-data
```

`python scripts/live_pass.py run GROUP` runs a group and prints its table. A `do:` line says what the hands do. Some of them have to act within a second or two, which an agent that reads the line first cannot do. For those, give the script the command beforehand, one for each `do:` line of the row, in order:

```bash
hands() { python scripts/live_pass.py do hands "$@"; }
hands H4 'python scripts/game_input.py Escape'
hands L1 './buttons.sh'
hands L5 './buttons.sh'
hands L5 'kill -STOP $(cat /tmp/bridge.pid); ./buttons.sh; kill -CONT $(cat /tmp/bridge.pid)'
hands H6 'kill -9 $(cat /tmp/bridge.pid)'
hands H6 './buttons.sh; ./bridge.sh'
hands H6 './buttons.sh'
hands P4 'python scripts/game_input.py Escape'
hands G10 'echo set ABS_Z 255 > /tmp/pad.fifo'      # lock-on
hands G10 'echo set ABS_Z 0 > /tmp/pad.fifo'
hands J1 './choice.sh'
hands J4 'python scripts/game_input.py F8'
hands J4 'python scripts/game_input.py s; python scripts/game_input.py Return'
```

`buttons.sh` is written for the session: fire, the program button, both Pod-switch inputs and the light through the pad, 1 s each. `choice.sh` presses `Return` twice, `s` once and the pad's cancel button twice. The command for P4 only opens the menu, and Settings is done by hand, like the change of program in H4. A command that its row did not use is printed and dropped when the row ends, so give a row its commands again before it is repeated.

A result of Look means that the row passed as far as the script can tell, and names what a screenshot (`scripts/game_view.py`) has to show.

### The needed rows, in order

| Group | Where, and what to set up | Script row: rows of the checklist it proves | Minutes |
| --- | --- | --- | --- |
| Start | Launch, load slot 3 with Start Game. The log must have the line `program kit=1` | | 3 |
| `line` | A2 in City Ruins, where the save loads. No machine is near. A radio talk from about 30 s to 90 s after the load is expected. It keeps her lines off the screen, and M1 goes on until 10 lines have come, for up to 2.5 minutes of talk | M1: M1, M2, M6 | 2.5 |
| `pods` | The same place. A moose usually stands within 20 m. Pods as saved: Laser, M Shield and Hammer. H4 has Hammer replaced by the Scanner, which Q1 uses | T2: T2, T4. D1. D3. D5. H1: H1, H3, H10. H4: H4, H5, D9, D10. Q1: Q1, Q8 | 6 |
| `fight` | The machines about 45 m away: `scripts/walk_to.py --point -30 568 --stop 14`. They have 4,400 to 5,100 HP, so they outlast a row. For F3 lock on to a machine or turn the camera to the machines, because the light points there | A2: A2, and the beam of Pod B. N1: N1, N2. F3: F3, F4, F5. L1: L1, A1. L5. H6: H6, H2, and the killed bridge of L5 | 5 |
| `fishing` | The [fishing place](#environment-1) at the coast, by fast travel. Start the group with `run limit=180 fishing` | R2: R1, R2, R8 | 3 |
| Load | Chapter Select 03-01 as 2B | | 2.5 |
| `desert` | Out of the canyon to the Small Stubbies, 45 m ahead. Hands off the sword: they have 430 HP, and P2 leaves 9S on Passive so that some survive. Type `run limit=180 desert` before the walk, so that 9S is on Passive on arrival; otherwise 9S destroys the machines within seconds. P4 opens Settings once, for the difficulty and for the self-destruct that G3 and G1 need. For G10 the machine must be in the camera's view | P2: P1, P2, P3. P4: P4, P6, P7. G10: G10, G11. G3. G1: G1, G2, G7, E1, E3, E8, A3 | 5 |
| Load | Chapter Select 17-09, with a cutscene of 2 minutes 20 seconds. If the pause screen offers to skip it, do | | 5 |
| `choice` | The question whether A2 or 9S fights. The script starts to wait during the cutscene with `run limit=300 choice` | J1: J1, J2, J3. J5. J4 | 2 |

Every group after `pods` ends with the row END, which reads the native log for faults and counts whose shots destroyed what.

**At the end.** The next question of the `choice` group stays open, and an open question blocks the system menu. End the game there by killing its process, by number; that saves nothing. Anywhere else, quit without saving. Then compare the hash of slot 0 with the one from before, and run `neur-automata install` without `--probe`.

Why each is needed:

- **The game could stop, or the save be harmed.** M1: rendering stopped once after such a line. H1, H4, H6: a kit program stands in the table of equipped programs, which is part of the save, during two of the game's calls. G10: it changes a byte of the game's code. P4: Settings writes the partner's style to the save.
- **The human could not play.** L1, L5, H6: the buttons are taken and given back. J1, J4, J5: a choice that nobody can confirm ends the session. G3: an explosion after Neuro is gone.
- **The feature would do nothing.** A2, D1, D3, D5, E1, F3, G1, N1, P2, Q1, R2, T2.

The parts of G3 with the pause menu and the killed bridge are not run. J5 does not kill the bridge or suspend it, because the adapter sees no more than a missing lease each time, and H6 and L5 do both. G10 runs on Hard only, since the test it changes is the same on Very Hard.

### Useful rows

By place, with the script row where there is one.

| Where | Rows | What for |
| --- | --- | --- |
| City Ruins, at the start | D2 (hands), D7, D13, L2, L3 and D6 (hands) | Single faults of buttons and programs that L1, D3 and H4 pass over. D7 also answers whether the game switches Pods after an ordinary P Shield |
| | H8 | Only slot 3 is saved to and loaded, never slot 0, the human's save: take a screenshot before each confirm. The access point is 3 m away. No other row looks at the table in the slot file |
| | F11 (`do state` does not show it; look for "is patting the Pod") | The pat was never seen in the game |
| | T1 | Free while a moose is near: "Not hostile nearby: …" once |
| | Q2, Q3 with an item near; Q6: `do send pod_switch pod=A` during a scan | The direction that Neuro is told, and the end of a scan |
| | K1, K3 | Directions held in October; K3 comes for free on any walk |
| | G9, before H6, whose new bridge starts without the cooldown | Berserk mode, which uses the input that G1 proves |
| City Ruins, in a fight | D11, L4 (hands), F1, F2, F7, F10 | Whether the charged shot goes to her target, where the taunt's light points, and its factor. F3 prints the factor |
| | N3, N5, N6, N8, N9, T3 | The wording for overlapping hits. D5 and H1 bring some of them into the recording for free, and END prints N9 |
| At the water | R4, R6, R7 | A missed bite, a pause, and the human's other buttons |
| Desert | G5 | A false alarm when both sticks are pressed by accident |
| | E2; E9 and E10 with the Auto-Use Item chip equipped | The other sizes, and the chip. Its hook ran in live pass 1 |
| | P5 | Her style ends when the human changes the setting |
| | L8 as 9S, last of all | The human's fire while hacking, where the bridge holds no lease. The graphics driver stopped once after a hack |
| 17-09 | J8, K4 | A pause over an open choice, and the objective line |
| Elsewhere | L7 in a flight section, D8 with Mirage, Wave, Wire and Missile equipped | Each costs 3 to 4 minutes of loading or menus |
| | J7 at a bed | The questions that stay with the human. If one went to Neuro, F8 takes it back (J4) |
| | M4, M5 at an area border with banter | Her line against the story's. The adapter waits for a free window |
| | T5 in Pascal's Village, without saving | Whether villagers can be hurt |

### Dropped rows

| Rows | Why |
| --- | --- |
| L6 | L1 and L4 show the button masked with the gun off and on. What is left is a single stray shot |
| L9 | J4 presses F8 where it does something |
| D4 | The bridge picks the Pod, and the tests cover that |
| D12 | It tests the game's shields and not this project |
| G4, G14 | The game refuses, and the answer goes the way of any failed request |
| G6 | After G1 the refusal gives the cooldown, not the HP. The bridge refuses before the game is asked |
| G8 | The setting is read as in G1, and the tests cover the rest |
| G12 | The changed test lets every difficulty below Hard through anyway |
| B1, G13 | Both passed in the [short pass](#2026-12-25-the-rule-bullets-and-the-bunker-steam-build-26534214) after live pass 2 |
| Q4, Q5, Q9 | Curiosities of the count, the gun and the menu button. None can do harm |
| Q7 | The same end of the lease as in H6 |
| H7 | The conversation drops a press, as in H4. The program charges again and fires afterwards |
| H9 | An icon for the length of a charge |
| H11 | Without the option the bridge never asks, and the tests cover that. The equipped programs go through the same hooks in D3, D5 and L5 |
| P8, P9, P10, P11 | Tests cover the load, the swapped android and the flight. P10 needs a hacked ally for a machine that behaves as usual |
| R3, R5, R9, R10, R11 | Rare orders of events, covered by the simulator. A failure is a wrong or missing line |
| E4, E5, E6, E7, E11 | At worst one item of 99 is lost |
| F6, F8, F9, F12 | Refusals and interruptions, covered by the simulator |
| N4, N7 | Lines about a program that did nothing |
| K2, K5, K6 | Wording of the marker in rare places |
| K7, J6 | Every quest is done in this save, so there is none to accept |
| J9 | Another language means another setup, and the failure leaves the choice with the human |
| M3, M7 | The tests cover M3 and `--no-screen-text`. In flight the line uses the same window as on foot |

## 2026-09-26: prototype passes

These passes came before the bridge rework. Their aim, lock-on point, aggression and disconnect evidence is in [native findings](native-findings.md). Their raw traces are local, under `artifacts/`. Three results are recorded only here:

- **Separate targets.** The human held lock-on on Small Stubby A while Neuro's focus selected Small Stubby B. The human's lock stayed on A in all 26 samples while A was alive. Two Pod bullets flew within 0.05 degrees of B, against 26 to 46 degrees from A. Both R010 aim copy sites used B, and the shared player aim was unchanged (`artifacts/independent-lockon/pass-3/`).
- **Dark-screen stall.** The first pass with the input-source guard stopped at a dark, unresponsive world screen before any attack. Backtraces did not find the cause. Later runs with and without the guard completed the same route. The freezes recorded below point at the graphics stack.
- **A save write from the controls menu.** Inspecting the controls menu once wrote two bytes to a slot file. A backup with the exact pre-test hash was restored with the game closed (`artifacts/independent-lockon/pass-1/result.md`).

## 2026-10-11: bridge rework, game modes, programs, interaction

Session `artifacts/native-randy-20261011T092201Z-944485`: official Randy and `--extras provoke`, with actions injected through Randy's HTTP port. The save is City Ruins, objective "Board the flight units", 2B with Pod A and the R010 Laser.

| Check | Result |
| --- | --- |
| Game start | Neuro was told "The game is running: Vedal is playing 2B in City Ruins (1663/1663 HP)", then "Objective: Board the flight units." Area code 0 resolved to City Ruins. |
| Stable actions | Registered once when gameplay began. They were not withdrawn through pauses or conversations. |
| Mode flags | `world` in play. `menu` during the 9S conversation. `paused` for both the main pause and the event pause (STA_PAUSE, game mode 4). `loading` on the title screen. |
| Standing order persistence | `nearest` survived pause/resume and F8 on/off. Takeover resumed automatically each time. |
| F8 | Neuro heard "Vedal took manual control of the Pod (F8)…" and "…handed the Pod back to you. Resuming your order: nearest." |
| Fire without the press buffer | Firing started from the held bit alone. Feedback showed `firing`, 60 bullets redirected, and the target's HP falling. |
| `pod_engage` on a calm moose | Accepted with the "may start a fight" warning. Once damaged, the moose counted as hostile: "Combat! 1 hostile near 2B (1663/1663 HP): Moose [moose-4] … your target". |
| Laser (generalized programs) | "Laser queued at Moose [moose-4]." The game activated program 1, and Neuro heard "Laser fired at Moose [moose-4]." It worked again once the cooldown ended. |
| Combat narrative | "2B is hurt: 751/1663 HP." Then the 20 s combat status. Then "Your focus target Moose [moose-4] was destroyed. Back to your standing order: nearest." Then "Combat over. 2B: 785/1663 HP. 1 hostile destroyed, 1 of them while your Pod was shooting them." |
| Decision requests | None were sent: Neuro already had an order before the fight, as designed. |
| Interaction | The Interact press registers as bit 8. Its 20-tick buffer now decays naturally rather than being wiped. Talking to 9S worked, and his line was forwarded as `9S: "You want to adjust my combat style?"`. Failed talk attempts came from 2B's facing and range, and failed identically with F8 on. |
| Saves | All three hashes were unchanged. |

**Not exercised.** Reaching these needed navigation that wasn't done:
- Cutscene and movie subtitles (render callsite `0x9a88c8`)
- Radio and banter speaker extraction
- Flight-unit and hacking detection
- Pod B and Pod C aim

All are verified statically only (`artifacts/research/`). Radio speakers and flight detection were verified in later sessions below. This save owns three Pod handles, but only Pod A has a program equipped.

**Pod light** (`--extras light`; session `artifacts/native-randy-20261011T094406Z-963011`):
- `pod_light` on: `light_on` became true and the scene brightened.
- `pod_light` off: the light switched back off.
- The saves were unchanged.

**Bug found.** Killing the game raised an unhandled `ConnectionResetError` in the gateway's socket cleanup. Fixed.

## 2026-10-11: prologue (new game, Easy, auto-chips)

A new game was started in the empty second slot. The game created `SlotData_1.dat` (named "qa") and updated its slot index `GameData.dat`. The original `SlotData_0.dat` is byte-identical. The new slot can be deleted in-game.

| Check | Result |
| --- | --- |
| Cutscene mode | The opening event was reported as `cutscene`. |
| Radio capture with speakers | Captured lines with correct speakers: Operator 6O (`op60`), 2B (`a2b`), Pod 042 (`pod042`) and squad member 1D (`a1d`, now named "1D"). An example: `op60: "Permission granted!"`. |
| Cutscene subtitles (`0x9a88c8`) | Not seen in this pass. Still unverified. |
| Flight section | Reported as `world`, because the prologue flight unit uses the second attachment slot, not `+0x15b60`. The game's `STA 0x1000` "shooting" flag was set. Flight now uses that flag, and Pod input is blocked during it. Not yet re-checked live. |
| Narration | Each wave of small Flyers produced a "Destroyed …" line. Fixed: combat narration pauses during flight and hacking sections, ordinary kills batch for 5 s, and more than two are summarized as a count. "Medium Flyer/Small Flyer" now displays as "Flyer". |

## 2026-10-11: prologue again (test slot "qa")

The test slot was loaded with auto-chips. The flight section plays itself.

- **Flight detection, verified.** The session went `loading`, then `cutscene` (25 s opening), then `flight` for the whole section (about 9.5 minutes of snapshots). The game's STA word showed `0x1200`/`0x3200` (STA_SHOOTING set) across sub-phases `Prologue_STG1` to `STG3`. Pod input was blocked throughout.
- **Radio, verified.** 36 lines were forwarded with speakers. Neuro saw `Operator 6O: "We need you to rendezvous with unit 9S and begin gathering data on the local terrain."` and `2B: "Understood."`
- **Cutscene subtitles: still not observed.** The opening cutscene has no subtitle file: the "Everything that lives…" monologue exists only in `subtitle1270`, the ending. The first prologue subtitle file (`subtitle0010`, Pod 042's crash alert) belongs to a later event.
- **Other text.** HUD notices such as "Small Recovery used. (Remaining: 14)" render at `0x8fff3f`. They are recorded as raw UI text and not forwarded.

### Freeze during the prologue flight (not the adapter)

About 40 s after the last radio line in `Prologue_STG3`, the game froze on a static frame. The input callback stopped and Escape did nothing. Backtraces taken with Proton's `winedbg` (run with `WINEFSYNC=1` against the game's prefix) showed:

- the main thread blocked in DXGI → D3D11 (DXVK), inside `Present`;
- the adapter present only in its own socket thread, in `recv`/`select`;
- no game thread with a frame inside any hook.

This is consistent with the unexplained dark-screen stall in the prototype passes, and points at the graphics stack (DXVK with the NVIDIA 610.57 driver) rather than the adapter. The same check is a good first step if a freeze happens on stream:

```bash
PROTON="$HOME/.local/share/Steam/steamapps/common/Proton 10.0/files"
WINEPREFIX=~/.local/share/Steam/steamapps/compatdata/524220/pfx/ WINEFSYNC=1 \
  LD_LIBRARY_PATH="$PROTON/lib/x86_64-linux-gnu:$PROTON/lib" \
  "$PROTON/bin/wine64" winedbg --command "info process"   # then: attach <pid>, bt all
```

## 2026-10-11: regression after the review fixes (City Ruins save)

- **Light without an order.** Neuro held a lease with `claim_fire=false`, so human Pod fire was untouched, and the light turned on.
- **`pod_engage` on a calm moose.** Accepted, and Pod fire started under the new per-frame gate (1811 → 1790 HP).
- **A wrong ID got a helpful error.** The reply listed the valid targets: "Valid targets: Moose [moose-2], Moose [moose-4]".
- **The moose fled beyond 80 m.** Neuro heard "Your focus target Moose [moose-2] is out of reach. Back to your standing order: hold." and then "Combat over."
- **Laser without a target.** Refused with "No target. Give a standing order or use pod_focus first."
- **Save.** The user save is unchanged.

### Freezes are environmental: A/B without the adapter

The freeze happened twice with the adapter installed, both times in the prologue flight section, 7–8 minutes after loading. The same slot was then run with the adapter **uninstalled**: no `dinput8.dll` and no config, launched straight from Steam.

The vanilla game froze too, about 7 minutes in. It had progressed further this time, to the ground fight after landing. Its main thread was blocked in the same DXGI → D3D11 `Present` call, and only Wine's own DirectInput was loaded.

The hangs therefore come from this machine's graphics stack: Proton 10.0's DXVK with NVIDIA driver 610.57.04. They are not caused by the integration. Windows uses native D3D11 and is unaffected. A different Proton version has not ended them since; see [the GPU freeze on Linux](#the-gpu-freeze-on-linux-xid-109).

### Prologue without screenshots

The prologue ran again with no screen captures during play, to test whether the capture tool contributes to the freezes. 2B was shot down in the second flight stage (auto-chips are not invincible). With no checkpoint before the prologue ends, the game showed joke "Ending W". The freeze question is still open.

Verified along the way: Neuro got "2B has fallen!", followed by the ending narration as dialogue ("The YoRHa force was annihilated... And Earth went on to become a paradise for the machines."). Cutscene subtitles (`0x9a88c8`) remain unobserved. That is expected here: across the prologue recordings, the opening monologue and flight-section lines ("Everything that lives is designed to end.") are drawn by the playable message window (`0x8ff84e`, captured as radio). Every run ended before the first story cutscene, so the prologue says nothing about the subtitle hook either way. The screenshot-free run had no freeze, but 2B was shot down about 3.5 minutes in, before the 7–8 minute mark of the earlier freezes.

## 2026-10-11: guarded hooks smoke

After the hooks were wrapped in exception guards, a short check:
- `world` mode, with an input age of 9 ms;
- the objective forwarded (UI text hook);
- `pod_light` turned the light on (injection path);
- `hook_errors` stayed at 0;
- `pod_scan` returned "2B: 1663/1663 HP. Objective: Board the flight units. No hostiles nearby. Your Pod order: hold. Selected Pod: A (gatling gun). Pod program: Laser, ready."

The user save is unchanged.

## 2026-10-11: late-game save (Pods B/C, programs, 9S)

A downloaded 100% save (all endings, Pods A/B/C, level 99) went into the free slot 3. Its 15-byte owner header was re-stamped from this account's own slot, and the user's slot and `GameData.dat` were left untouched. Loading it opens a Start Menu with Chapter Select. Session `artifacts/native-randy-20261011T131523Z-1152583`, with actions injected through Randy.

| Check | Result |
| --- | --- |
| Pod switch | Alt+Right switched A2 from Pod A (Laser) to Pod C (Hammer), then to Pod B (P Shield). Neuro heard "A2 switched to Pod C (missile launcher)." |
| Pod C aim | With order `nearest`, 40 missiles were redirected to Neuro's target. Three Medium Bipeds and a Flyer died, and Neuro heard "Destroyed 3 hostiles, 1 of them while your Pod was shooting them." |
| Non-Laser program | `pod_program` with Pod B returned "P Shield queued", followed by "P Shield activated." |
| Pod B aim | Firing at a Moose 3 m away, the beam curled away and never hit it in about 35 s. The human then fired Pod B with F8 and killed the Moose in 4 s. **Fixed:** Pod B no longer claims independent aim, so it fires along the human's aim. |
| Idle machines | Five Medium Bipeds 45–58 m away were idle (AI mode 0, no flags), yet their AI target was the player. Neuro heard a false "Combat! 5 hostiles". When A2 approached they switched to mode 2 and the classifier reported them as aggressive. **Fixed:** an AI target only counts as attacking once the AI is out of mode 0. |
| Banter | Pod 042 and A2 lines arrived with the right speakers. An unvoiced forest-machine line ("My king...") inherited an earlier line's `n02` tag and became "No. 2". A stricter rule, requiring the tag right before the line, lost Pod 042's speaker in the verification pass and was reverted. Resolved in the speaker format pass below. |
| 9S, Chapter Select (13-04) | 9S started in the Forest. Neuro's Pod shot 1,300 bullets at a Stubby 13 m below the bridge without hurting it; from 10 m the hits landed. **Fixed:** a target that takes no damage for 8 s is reported and skipped for 20 s. The chapter start also announced a Pod switch rather than the new character. **Fixed:** a character change is announced as a new start. |
| Area | The area value read 0 throughout, including in the Forest after Chapter Select. Normal play had shown 0 for City Ruins and 200/210 for the factory, so the value appeared to go stale on Chapter Select loads. (Corrected in the cutscene session below: 0 is not stale but ambiguous.) |
| Not reached | Hacking: Q produced no lock-on, and the heavy-attack click started no hack. No cutscene subtitle line was observed. |

All save hashes were unchanged afterwards (the user's slot `697ae0d0ba23cbe0`).

**Verification pass** (same save, rebuilt adapter):
- **Idle machines:** the same idle Medium Bipeds were reported as `attacking_player: false`. Neuro heard only "The game is running…" and a calm Moose, with no false "Combat!".
- **Pod B on shared aim:** the adapter reported `independent_target: false`. The `nearest` order was accepted with "This Pod can only fire where Vedal aims." In the fight the Pod fired with no aim override (`aim_frames` 0), and the nearest Biped dropped from 4406 to 3133 HP.

Saves were unchanged.

**Speaker format pass** (same save, gap-logging adapter): Pod 042's speaker was back ("Pod 042: \"Thirty seconds have passed.\""). The log showed that a voiced line is stored as `<VO_…_a2>` followed by a single `\x07` byte, then the text. The earlier strict rule failed only because it didn't treat that byte as a separator. The rule now accepts control bytes and is strict again, so an unvoiced line can't inherit an earlier speaker. This has not been re-run in the game yet. The same fight showed a Flyer's "half health" and "almost destroyed" lines arriving in the batch that announced its death. **Fixed:** health milestones of an enemy killed in the same batch are dropped.

**Strict speaker rule in the game:** Pod 042 and A2 kept their speakers through a banter exchange of eight lines. One line was rejected, and its log showed a second tag form, `<VOIN_010_…_pod042>`. The rule searched only for `<VO_`, so it found the previous line's tag. The old permissive rule had borrowed that tag, which happened to be the right speaker. **Fixed:** any `<VO…>` tag counts. The extraction is now `voice_speaker` in `text_markup.hpp`, tested against the captured buffer. Saves were unchanged.

## 2026-10-11: cutscene subtitles (Chapter Select, 9S)

Session `artifacts/native-randy-20261011T174156Z-1362015`, slot 3.

- **Cutscene subtitles, verified.** Chapter 13-01 ("9S Awakens") opened in `cutscene` mode. The subtitle hook (`0x9a88c8`) produced `sub-1` to `sub-3` with speaker codes `a9s`, `ppl` and `dbl`. Neuro heard 9S: "Nnngh...", Popola: "Looks like he's awake, Devola." and Devola: "Mornin'. Slept well, didn't ya, 9S?". The conversation that followed came through the NPC channel with names, for example Devola: "Her black box signal...disappeared." and Pod 153: "Proposal: A word of appreciation is appropriate."
- **Area codes.** The Resistance Camp read 160 and was announced. Chapter 13-04 (the Forest) then read 0, after a title trip from 160. So 0 is not a stale value: it appears in City Ruins phases, A2's City Ruins phase and the Forest phase alike. **Fixed:** 0 names nothing, and the stale-value guard, which rested on the wrong theory, was removed.
- **Idle machines** in the Forest read `attacking_player: false` until provoked.
- **Hacking:** still not reached. The Stubbies stayed on a lower level about 30 m away, and holding right mouse (separate press and release) started no hack.
- **Launch hiccup:** a launch request from earlier had left Steam waiting on "you are playing CONTROL Resonant on another computer". The user had stopped playing Control, so the stale prompt was cancelled and the game relaunched.

Saves were unchanged.

## 2026-10-11: 9S hacking attempt (virtual gamepad)

Session `artifacts/native-randy-20261011T175427Z-1372683`, slot 3, Chapter 13-04. A virtual Xbox pad (`scripts/game_pad.py`) drove the gamepad-only inputs.

- **Lock-on works through the pad.** Holding LT reported the player's lock target (`human_target`), which the keyboard Q had not produced. Lock-on preferred a Moose over idle Stubbies, and stick flicks didn't switch the target.
- **Neuro's `pod_focus` provoked the idle Stubbies** (unclassified, so focusable). They turned aggressive and approached, although the Pod's shots from the upper ledge never hurt them.
- **Hacking:** 9S's hack (Y, with no lock) fired at an adjacent Stubby, but no minigame opened. Snapshots stayed in `world`, and no hacking flag (`STA 0x8000`, `GAME 0x4000`) appeared. This is consistent with a level-99 9S hacking low-level machines instantly. A second try held LT and then Y (a locked-on hack should open the minigame). With a provoked Stubby 6 m away, the reported lock target stayed on a Moose about 40 m off, through eight camera turns with the right stick. Y then did nothing. Seeing the minigame needs a scripted hack, or a way to lock onto the machine. **Still unverified.**

Saves were unchanged.

## 2026-10-11: Amusement Park (boss attempt)

Chapter 04-02 ("Tank Boss") as 9S, with the virtual pad connected (the game showed "Controller Connected").
- "9S entered Amusement Park" (area 60) was announced.
- The park's peaceful Medium Biped classified as passive (`hostile: false`), so standing orders left it alone.
- The checkpoint starts before the tank spawns. Walking forward didn't trigger it, so boss behaviour (aggression, health milestones, the notable-fight request) is **still unverified**.

Saves were unchanged.

## 2026-10-11: Pod B beam aim (low-level copy of the 100% save)

Slot 2 ("qa") was replaced, after a backup, with a copy of the 100% save at EXP 50,000 (`0x3871C`; the game derives level from EXP, which gives level 28). The user's slot was not touched. Session `artifacts/native-randy-20261011T183521Z-1412575`.

- **Pod B independent aim, verified.** The adapter now rewrites the beam's raw end inside the laser update (`0x6c9f80`, copy return `0x6ca89b`) to point at Neuro's target. A first build rejected every frame: it expected a 100 m beam, but the live beam is clamped where it hits geometry (about 30 m, at a wall). After the fix, `pod_engage` on a Moose beside A2 made the beam bend from the Pod to the Moose while A2 faced the wall. The Moose fell from 3472 to 1979 HP in about 5 s, and `aim_frames` matched `fire_frames` frame for frame. The adapter reports `independent_target: true` for Pod B again.
- **Hacking at level 28:** 9S's hack (Y) still produced only the instant burst on a provoked Stubby 5.7 m away, so level is not why the minigame never appears. LT showed no lock target. **Still unverified.**

Saves: the user's slot and slot 3 were unchanged; slot 2 holds the low-level copy.

## 2026-10-11: hacking follow-up (chips, level 1)

- **Chips:** the 100% save's equipped chips (read from the slot's chip table at `0x324BC`, 48-byte records) include nothing that changes hacking. They are HUD chips, attack, defence and heal chips, Shock Wave, Taunt Up, Overclock, Auto-collect Items and Hijack Boost.
- **Level 1** (EXP 0) behaves like levels 28 and 99. The "instant hack" bursts seen earlier were **Neuro's own Pod shots** hitting the Stubby, since her Pod was focusing it. With her Pod on hold, Y starts 9S's golden hacking sigil, but no hack lands.
- **Blocker:** lock-on (LT) never takes the forest Stubbies, which sit below the bridge out of view, so the hack has no target. A machine on the same level and in view should work. The minigame stays **unverified**.

## 2026-10-11: hacking minigame, verified (desert, Chapter 03-01)

As you suggested, Chapter Select put 9S somewhere else: Chapter 03-01 ("At the Desert"), open ground with Small Bipeds. Session `artifacts/native-randy-20261011T185228Z-1429406`, using slot 3 and the virtual pad, with Neuro's Pod on hold.
- A Biped came within 1.3 m and in view. LT locked it (`human_target` was its ID), and holding Y opened the hacking minigame.
- The snapshots went `world → hacking → world` for the 11 s minigame. Nobody played it, so the hack failed and 9S lost HP.
- Neuro heard "9S started hacking. The Pod waits." and "9S finished hacking." The second line had arrived after the "Combat!" for the fight it returned to. **Fixed:** combat narration now resumes only once the end of the section is confirmed.

Saves were unchanged.

## 2026-10-22: static-analysis features (100% save, Chapter Select)

Sessions `artifacts/native-randy-20261022T070706Z-3938046` and `…T072653Z-3967700`: official Randy with `--extras provoke light`, actions injected through Randy's HTTP port, the adapter installed with `--intercept --speaker-hook --visibility-rays`, all audio muted. `scripts/probe_findings.py` read the new fields from memory alongside. Saves were unchanged afterwards.

| Area | Result |
| --- | --- |
| Hooks | `line-of-sight raycast=1` and `message composer observer=1`: both byte checks passed and both ran for the whole session without a fault. |
| Allies | Every ordinary machine read `ally [0, -1, 0, 0]`. Over 31,747 recorded rows of 36 creatures, none was flagged `ally`, `boss` or `shielded`. A hacked ally was not tested. |
| Location | City Ruins: room `0x100` with area code 0, "City Ruins". Desert after Chapter Select 03-01: room `0x150`, "Desert Zone". Chapter Select 06-05: room `0x160` with area 85, "Forest Castle". |
| Levels, partner, items | Enemy levels 30 to 66 matched their areas; A2 and 9S read 99 and 308 recovery items. As 9S, scans said "Partner: 2B, 9057/9057 HP." |
| Line of sight | A moose in plain view read `visible: true`; Medium Bipeds behind the street wall read `false`, flagged "out of the Pod's line of sight" in scans. |
| Objective and camera | The camera's forward axis is the negated third view-matrix row: a moose on screen ahead and left of centre read ahead +4.9 m, right −3.1 m. The desert objective marker sat ahead of 9S at the canyon exit. Direction words are on. |
| Access point | The vending-machine terminal beside A2 read 3.3 m ahead-right. |
| Speaker hook | Every A2 and Pod 042 banter line got the game's own name ("a2" → "A2", "pod042" → "Pod 042"). No masked line came up. |
| Wildlife | Idle moose read action `0x3` or `0x16` (now counted as calm). Neuro's `pod_engage` put a moose into flinch `0x11` and walk-away `0xc` three times; it never counter-charged. Its focus killed it in about 9 s, with the half, quarter and almost-destroyed lines. |
| Kill credit, pickups, hits | In the desert: "Destroyed 5 hostiles, 5 of them while your Pod was shooting them; your shots finished 5.", "Destroyed: Medium Biped [medium-biped-1] (your shot finished it).", "9S picked up: 1090 G." ("capacity full" popups stayed out). The hit counter rose with each hit and named the Small Stubby that took 9S from 9057 to 7245 HP. |
| Hacking | Two hacks entered the minigame (`mode=hacking`, "9S started hacking", "finished hacking"). The adapter reported no hack result for either, and the one hack traced at 20 Hz never set the predicted success bit, so hack results are not reported (see native findings). |
| Not exercised | Shot interception (the desert machines idled and no orb was fired at the android), perfect dodges, quests and level-ups (the save is level 99 with every quest done), the boss bar's positive case, a masked speaker line. |

**GPU fault.** The first session ended at 09:23:18 with `NVRM: Xid 109 … NieRAutomata.ex … CTX SWITCH TIMEOUT` right after the second hack returned to the world. The main thread was blocked in `Present` (`dxgi`/`d3d11`) with no adapter frame on its stack, like the earlier freezes below.

**Entity handles are reused.** In the desert a new Medium Biped took the exact handle (generation included) of one that had just died, so the bridge gave it the dead machine's alias and the kill line and the reinforcement line named the same `medium-biped-2`.

## 2026-12-24: replay baseline (Gary sessions of 24 October)

`neur-automata replay` over the seven Gary sessions, with the bridge at `7660b7f`. Numbers in parentheses are what the recorded, older bridge sent. [Recording](recording.md#replaying-a-recording) explains the measures. The 19:52 session ended before the game connected.

| Session (UTC) | 19:52 | 19:56 | 20:01 | 20:06 | 21:05 | 21:14 | 21:40 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Minutes of game state | 0 | 3.6 | 3.9 | 20.1 | 7.5 | 20.6 | 64.8 |
| Context messages | 1 (1) | 2 (2) | 4 (4) | 48 (44) | 54 (42) | 122 (114) | 533 (529) |
| **Context characters a minute** | - | 428 (371) | 474 (420) | 305 (269) | 856 (630) | 697 (629) | 986 (951) |
| Story dialogue | - | 0 | 0 | 36 | 114 | 133 | 346 |
| Combat status | - | 0 | 0 | 30 | 278 | 153 | 196 |
| Combat start | - | 0 | 37 | 67 | 93 | 129 | 137 |
| Destroyed | - | 0 | 35 | 10 | 29 | 94 | 132 |
| Reinforcements | - | 0 | 0 | 0 | 0 | 25 | 30 |
| Combat end | - | 0 | 0 | 40 | 8 | 14 | 8 |
| Program ready | - | 0 | 0 | 2 | 12 | 0 | 1 |
| Objective | - | 0 | 0 | 4 | 10 | 13 | 12 |
| Pickups | - | 0 | 0 | 5 | 18 | 22 | 33 |
| Other events | - | 36 | 34 | 40 | 104 | 44 | 46 |
| Introduction | - | 392 | 368 | 71 | 190 | 69 | 45 |
| **Loud messages a minute** | - | 0 (0) | 0 (0) | 0.8 (0.6) | 1.5 (0.5) | 0.4 (0.2) | 0.4 (0.3) |
| **Finished fights** | 0 | 0 | 1 (1) | 12 (11) | 4 (3) | 12 (11) | 29 (29) |
| Messages per fight, median | - | - | 2 (2) | 2 (2) | 8 (6) | 5 (4) | 6 (5) |
| Messages per fight, most | - | - | 2 (2) | 8 (7) | 13 (12) | 12 (12) | 22 (22) |
| Most in a fight under 30 s | - | - | 2 (2) | 4 (4) | 7 (6) | 7 (7) | 7 (7) |
| **Forces: start** | 0 | 1 (1) | 1 (1) | 1 (1) | 1 (1) | 1 (1) | 1 (1) |
| Forces: first | 0 | 0 | 0 | 0 | 0 | 0 | 0 (1) |
| Forces: notable | 0 | 0 | 0 | 2 (3) | 2 (1) | 2 (1) | 9 (9) |
| **Windows: times, total seconds** | | | | | | | |
| `pod_order` takes effect at once | - | 1, 5 | 2, 89 | 8, 387 | 2, 340 | 6, 675 | 59, 2487 |
| `pod_focus` has a target | - | - | 1, 13 | 18, 81 | 3, 135 | 11, 305 | 46, 1020 |
| `pod_program` would be accepted | - | - | 1, 13 | 19, 60 | 7, 205 | 13, 373 | 46, 990 |
| Program ready, hostile present | - | - | 1, 13 | 19, 60 | 7, 190 | 12, 378 | 51, 1040 |
| Android under 25% HP | - | - | - | - | - | - | 4, 9 |

All four stretches under 25% HP had a recovery item in stock. The snapshots carry one combined count of recovery items, so stock by size, and of any other item, is unknown. The adapter ran without shot interception, so no barrage could be announced.

**Fidelity.** Each session was also replayed through the bridge version that recorded it, found by the source hashes in `session.json`. All 813 outgoing messages matched the recordings exactly, in text and order. Differences between the two numbers above therefore come from bridge changes made after the recordings.

The redesign plan's 12% for "destroyed" in the 21:40 session counted only lines that start with "Destroyed:". The type here also has the counted form ("Destroyed 3 hostiles"), which makes 14.9% of the recording.

## Live pass 1: checklist

[Live pass 1](redesign-plan.md#p-port-to-the-current-steam-build) has 75 minutes on Steam build 26534214: 30 for the port, 30 for the open questions under [Native work](redesign-plan.md#native-work), 5 for shot interception and 10 for M1. It ran on 25 December; the [results](#2026-12-25-live-pass-1-steam-build-26534214) follow the checklist, and the rows it corrected are corrected here. A row gets one retry; a row that fails twice is written down and moves to the next pass.

**Rules.** Slot 0 is never loaded. Slot 3 is the 100% save with Chapter Select, and every row uses it. The saves are backed up to `~/niero-save-backups/` first, the game is quit without saving, and the save hashes are compared afterwards. Closing the game's Settings menu writes the changed settings into the loaded slot's file, so a pass that changes one restores that file from the backup. Audio stays muted, and the game unmutes the default output when it starts, so the mute is checked again after every launch. `scripts/play_randy.py` records the session, and Neuro's actions are injected through Randy's HTTP port.

**Starting the game.** On Hyprland the game is started on a workspace with no other window. Build 26534214 leaves and re-enters fullscreen about 20 s after it starts; if another window takes the focus in that moment, the screen stays black after the boot text.

**Install.** `neur-automata install --probe --intercept`. `neur-automata doctor` must name build 26534214 and say "installed with the probe".

**Places.** "Desert" means Chapter Select 03-01 with machines in reach. "Choice" means Chapter Select 17-09, which asks whether A2 or 9S fights the last battle. If that prompt is not a message-window choice, rows R8 and W8 fail and need another place.

**Setup in the menu, before the Desert.** Three Pods. Laser on Pod A, and Blade, a shield, Decoy or Repair on Pod B. No Scanner on the Pod that W3 uses. The Auto-Use Item chip equipped. Self-destruct switched on in the settings. Difficulty Normal. Note how many recovery items of each size are in stock.

**Evidence.** The recording of the session. The probe writes `neur-automata-probe.log` beside the game executable: one JSON object a line with the tick `t`, the wall clock `utc`, the input `frame`, a `kind` and, while a test runs, its `test` id. Keep that file, `neur-automata-native.log`, and the output of every poke (`neur-automata poke … | tee -a pass1-pokes.log`). The bridge uses port 9877 and pokes use 9878, so both run at once.

`poke stop` ends the running test and turns every toggle off. Run it when anything looks wrong and before quitting. Before the first row, `neur-automata poke state` must answer with `"player_found": true`; if it says the probe is off, its answer gives the reason and the native rows stop there.

### The port (about 30 minutes)

| # | Situation | Do | Expected | Evidence to keep |
| --- | --- | --- | --- | --- |
| P1 | Title screen | Start the session | `neur-automata-native.log` says `timestamp=0x6ac89519`, every hook reports installed and nothing is refused. The first snapshot arrives within 90 s | `doctor` output, the head of the native log |
| P2 | Where the save loads | Wait 30 s. Open and close the menu. Pause and resume | Neuro hears "The game is running" with the right character, area and HP. `mode` goes `world`, `paused`, `world`: the system menu reads `paused`, and `menu` is a conversation | The recording, one screenshot with the HUD |
| P3 | Same | `scripts/probe_findings.py` for 30 s | Room and area names, the objective marker, the player's level, and a row for each creature in view with a plausible name, HP and level | Its JSONL file |
| P4 | Desert, Pod A | Inject `pod_order nearest`, then `pod_focus` with one machine's ID, then `pod_order hold` | The gun fires at the nearest machine and its HP falls; the focus target's HP falls; on `hold` the gun stops. The feedback counts aim frames while it fires. Kill lines name the right machine | The recording |
| P5 | Desert, Laser ready | Inject `pod_program` | The Laser fires at her target, whose HP drops. The program reads not ready, then ready again | The recording, one screenshot of the beam |
| P6 | Desert | Switch to the Pod with the beam gun by hand. Inject `pod_order nearest` | The switch line names the Pod and its gun. The beam bends to her target and its HP falls | The recording, one screenshot |
| P7 | Desert | Inject `pod_light` on, then off | The light is on in a screenshot, then off | Two screenshots |
| P8 | Desert, while her gun fires | Hold the human's fire button. Press F8, hold fire again, press F8 | While the gun is hers the button changes nothing. After F8 the human fires and Neuro hears that the Pod was taken, then handed back | The recording |
| P9 | Chapter Select 13-01 | Watch the cutscene and the talk after it | `mode` is `cutscene`. The lines arrive with their speakers: 9S, Popola, Devola, Pod 153 | The recording |
| P10 | The whole pass | Nothing | No freeze and no crash. The native log has no fault line | The tail of the native log |

### Native read-only checks (about 8 minutes)

These need no command. Do the thing in the game and note the time; the log lines of the named kind are the evidence. R8 runs with W8.

| # | Situation | Do | Expected in the log |
| --- | --- | --- | --- |
| R1 | Desert, three Pods | Switch Pods by hand: forward twice, back once | `pod`: `active` and `requested` go 0, 1, 2, 1. `human_press`: `0x200` for forward, `0x400` for back |
| R2 | Desert | Launch a program. Then hold the program button to charge level 2 and release | `pod`: `latch` 1 and `latched_id` equal to the equipped id while held; the Pod's `charge` goes 0, 1, 2 with `charge_time` and `charge_step`; `program` is set at launch; `cooldown_left` falls. Note whether `active` changes by itself after Blade, a shield, Decoy or Repair |
| R3 | Desert, Pod level 3 or 4 | Hold fire for 3 s, release | `pod`: `gun_level`, and `shot3_time` or `shot4_time` rising toward its `_full` value while held |
| R4 | One machine within 10 m, in front of the camera | Flick the light 6 to 8 times quickly | `enemies`: that machine's `flashes` counts up; at 5 `taunt_left` starts at 15 and `multiplier` reads 1.5 |
| R5 | Anywhere quiet | Pat the Pod | `player`: `action` `0xd1`, `petting` rising to 90, one of `pets` up by one |
| R6 | In a fight | Take a hit | `player`: `incoming` jumps shortly before the hit, then `hp` falls |
| R7 | Lock-on available | Lock on to a machine and let go | `player`: `lock_target`, `locked` and `lock_state` change; `difficulty` reads the setting (0 Easy to 3 Very Hard) |
| R8 | Choice | Open it and move the cursor. Do not confirm; W8 follows | `dialogue`: `state` 5, `options`, `base`, `cursor` following the moves, `confirm_delay` falling to 0, `choice_or_dialog_up` true; `duration` and `auto_advance` 0 for an untimed choice |
| R9 | Anywhere, HP below the maximum | Use one recovery item from the item menu | `items`: the count of that size falls by one |

### Native write tests (about 22 minutes)

`poke pod`, `poke charge`, `poke cadence`, `poke taunt`, `poke self-destruct` and `poke lock-on-hard` have since moved into the adapter and are no longer commands of the probe.

One command a test, in this order. `poke` prints the result when the test ends; `ok` is the test's own verdict, and `blocked` lists the gates that refused it.

| # | Situation | Command | Expected | Evidence to keep |
| --- | --- | --- | --- | --- |
| W1 | Desert, three Pods, no program running | `poke pod next`, `poke pod previous`, `poke pod 2`. Then launch Blade, a shield, Decoy or Repair by hand, let the game switch Pods, and run `poke pod 0` | Each result has `ok` true and the asked `active`; one press each, two at most after the game's own switch. While lock-on is held, `poke pod next` ends with `ok` false | `pod_press` and `test_end` lines |
| W2 | Desert | `poke mask all on`. Press the program button, both Pod-switch inputs and the light. `poke mask all off`. Press them again | On: nothing happens in the game. Off: all four work | One `human_press` and one `masked_press` line a press; `light_restored` lines. Note whether the light flickers for a frame |
| W3a | Desert, the active Pod off cooldown | `poke charge 1` | The world slows while it charges; `reached` 1, `launch_seen` true | `charge_release` and `pod` lines |
| W5 | Machine within 10 m, in front of the camera, not taunted | `poke taunt` | The light flashes; the result names the `taunted` handle after 6 to 8 flashes. Note whether the light follows the camera or the lock-on | `taunt_frame` lines |
| W6 | Pod level 3 or 4, a machine to shoot | `poke cadence on`, wait 10 s, `poke cadence off` | Fire stops for 90 frames after every 150; a charged shot leaves at each release | `cadence` and `pod` lines |
| W7 | Difficulty set to Hard, a machine in reach | Lock on by hand: the lock drops. `poke lock-on-hard on`, lock on again. `poke lock-on-hard off`. Set the difficulty back afterwards | On: `byte_before` 2, `byte_after` 127, and the lock stays. Off: the bytes are back and the lock drops again | `lock_on_patch` and `player` lines |
| W4a | Active Pod with Laser equipped | `poke swap 15` (Bomb) | Bomb launches. `outcome` is `launched` and `restored` true. The next program press launches Laser again. Note whether the HUD icon changed | `swap_write`, `swap_restore`, `test_end` |
| W4b | Straight after W4a, two or more Pods owned | `poke swap 6` (P Shield) | The shield goes up. `outcome` is `launched` and `restored` true, and the next program press launches Laser. Note whether the game makes the next Pod the active one | `swap_write` with `pod`, `swap_restore`, `test_end`; `pod` samples showing `active` change |
| W3b | Desert, all three Pods off cooldown | `poke charge 2` | `reached` 2, `launch_seen` true. Afterwards every Pod's `cooldown_left` is about double | `charge_release` and `pod` lines |
| W9 | In the world, no dialogue on screen | `poke text Probe line one` | The line shows where radio subtitles show, for about 3 s. `rendered` true | `text_posted`, `text_rendered`; no `dialogue say-` line for it in `neur-automata-native.log` |
| W10a | Desert, 2B or 9S (not A2), more than 1 HP, no machine near | `poke self-destruct`, then `poke self-destruct abort` within a second | The action ends with no explosion and HP is unchanged | `player` lines (`action` `0x37`), `test_end` |
| W10b | Same | `poke auto-use-skip on` (for W11), then `poke self-destruct` | `outcome` `committed` after about 120 frames; the android explodes and is left on 1 HP | `player` lines (`action` `0x37` then `0x38`, `self_destruct`, `exploded`), `test_end` |
| W11 | Straight after W10b: 1 HP, the Auto-Use Item chip equipped, items in stock | With the skip still on, wait 5 s. `poke auto-use-skip off` | On: no item is used. Off: one is used at once | `auto_use_skipped` and `items` lines |
| W12 | HP below the maximum, a small recovery item in stock | `poke item 0`. Then heal to full from the item menu and run it again | The HUD line and the sound play; `count_after` is one less and `hp_after` is higher. At full HP the result is `blocked: ["full_hp"]` and nothing is used | `item_used`, `items`, `test_end` |
| W8 (`poke choice` no longer exists; see [J1 to J4](#for-live-pass-3)) | Choice, straight after R8, mouse pointer off the options | With the choice open: `poke choice hold 1` (it is refused when no choice is open). Try to confirm by hand, then move the cursor by hand. `poke choice confirm`. Load the chapter again and open the choice: `poke choice hold 1`, then `poke choice release` and confirm by hand | Held: the confirm does nothing and the highlight returns to option 1. Confirm: option 1 is taken. After release the human's confirm works | `choice_cursor` with `highlight_drawn` true, and `choice_accept`; `choice confirmed … text=` in `neur-automata-native.log` |

W10b leaves the android on 1 HP, so it runs away from machines and never in the Bunker.

### Shot interception (about 5 minutes)

| # | Situation | Do | Expected | Evidence to keep |
| --- | --- | --- | --- | --- |
| I1 | City Ruins, machines that fire orbs at the android, such as Small Flyers | Inject `pod_order protect` and let them fire for a minute | The Pod shoots orbs down before they reach the android. With three or more orbs in the air Neuro hears the barrage line, which names the shooter | The recording, the interception counters in the native log |

### M1 (about 10 minutes)

Rows A1 to A3. They need the M1 bridge. If it is not merged when the pass runs, they move to live pass 2.

| # | Situation | Do | Expected | Evidence to keep |
| --- | --- | --- | --- | --- |
| A1 | Desert | Connect and give no action. Hold the human's fire button | The gun stays silent and the button does nothing | The recording |
| A2 | Desert | Inject `pod_fire` on, then off, then `pod_target` with the ID of a machine that is not the nearest | The gun fires at the nearest machine, stops, then fires at the one named | The recording |
| A3 | Desert, HP under 25% in a fight with Repair or a shield ready | Wait | The critical-moment force arrives once and offers `pod_program` and `pod_stand_by` | The recording |

**After.** `poke stop`, quit without saving, copy the two logs out of the game folder, compare the save hashes and install the adapter again without `--probe`.

## 2026-12-25: live pass 1 (Steam build 26534214)

Four launches with the adapter installed with `--probe --intercept`, slot 3, all audio muted. The keyboard went through `scripts/game_input.py`, the human's Pod buttons through the virtual gamepad of `scripts/game_pad.py`, Neuro's actions through Randy's HTTP port and the probe through `neur-automata poke`. The pass took 57 minutes from the first launch to the last exit, 13 of them on a black screen (see below).

| Launch | Session | Where | Ended by |
| --- | --- | --- | --- |
| 1 | `artifacts/native-randy-20261225T000643Z-2610735` | Black screen after the boot text | Killed after 5 minutes |
| 2 | `…T001942Z-2644736` | City Ruins as A2 (Start Game) | The GPU fault below, after 8 minutes |
| 3 | `…T003014Z-2678161` | Desert as 2B with 9S (Chapter Select 03-01), then Chapter Select 17-09 | Killed at the open choice |
| 4 | `…T005539Z-2775527` | City Ruins as A2 | Killed |

The probe log, the native log, every poke output, the step notes and the screenshots are in `artifacts/live-pass-1-20261225/`.

### The port

| # | Result | What was seen |
| --- | --- | --- |
| P1 | Pass | `timestamp=0x6ac89519`; every hook reported installed and none was refused; `doctor` named build 26534214 as supported. The first snapshot came within seconds. |
| P2 | Pass | "The game is running: Vedal is playing A2 in City Ruins (9057/9057 HP)." matched the screen. Opening the system menu gave `world`, `paused`, `world`. |
| P3 | Pass | Room `0x100`, area 0, level 99, 9057 HP, the objective marker, the access point 3.2 m ahead, a moose (`Baa010`) at 5.8 m, and `Em0010` and `Em0030` machines of levels 49 to 53 with plausible HP. `pod_scan` named them. `probe_findings.py` prints an empty `name` for every creature. |
| P4 | Pass | In City Ruins under `protect`, the gun killed a Flyer (5110 HP) and two Medium Bipeds with 4.4 s of fire: 243 fire frames, 486 aim frames, 60 redirected bullets, and kill lines with credit. A `pod_focus` target was destroyed and the line said "Back to your standing order: hold." Under `hold` the gun stayed silent. |
| P5 | Pass | With a Flyer in focus, `pod_program` answered "Laser queued at Flyer [flyer-1]." and the context said "Laser fired at Flyer [flyer-1]." The program read not ready for its 11 s, then ready. No screenshot of the beam was kept. Under `hold` with no focus the same action answers "No target. Give a standing order or use pod_focus first." |
| P6 | Not run | The one machine that attacked while Pod B was selected came during `hold`; under `nearest` none was hostile in reach. |
| P7 | Pass | `pod_light` on: the game's light flag read 1 and the snapshot said `light_on` true. Off: 0 and false. |
| P8 | Pass | While the gun was hers the human's fire button (`human_held` `0x40`) gave `held` `0x0` and no shot. After F8 the same button gave `held` `0x40` and shots, Neuro heard "Vedal took manual control of the Pod. Your orders are paused until they hand it back.", and her actions were refused with "Not now: Vedal has manual control…". The second F8 gave "Vedal handed the Pod back to you. Resuming your order: nearest." |
| P9 | Pass, at 17-09 instead of 13-01 | `mode` read `cutscene`. The cutscene's 35 lines arrived as `speech/started` with the speakers 9S, A2 and Pod 153, an expected duration and `reply: maybe`, each followed by `speech/ended`. |
| P10 | One freeze, no fault line | Launch 2 froze with the GPU fault below. The native log of the four launches has no fault line. |

### Native read-only checks

| # | Result | What was seen |
| --- | --- | --- |
| R1 | Pass | One switch forward and one back by hand: `human_press` `0x200` and `0x400`, `active` 1 then 0. |
| R2 | Part | A launch by hand gave `latch` 1, `latched_id` 1, the Pod's `program` 1, player action `0xa6` and a falling `cooldown_left`. A charge by hand was not done; W3 charged through the probe. |
| R3 | Pass | With W6: at gun level 4, `shot3_time` reached its full 1.0 after 60 held frames, and `shot4_time` then rose by 1/60 a frame to 1.5 of 2.0 at frame 150. |
| R4 | Pass | With W5, by the probe's flashes. |
| R5 | Not run | |
| R6 | Fail | `incoming` read 0.0 in every logged sample through seven melee hits (three in the Desert, four in City Ruins). The probe samples ten times a second, writes a line only on a change and compares `incoming` in steps of 5, so a brief small value could have gone unlogged. |
| R7 | Pass | `difficulty` read 1 on Normal and 2 after the setting changed to Hard. `lock_target`, `locked` and `lock_state` followed the lock in W7. |
| R8 | Pass | The 17-09 prompt is a message-window choice: `state` 5, `options` 2, `base` 0, `cursor` −1 until the first move and then 1, 0, 1 with the moves, `confirm_delay` falling from 0.4 to 0, `duration` and `auto_advance` 0. |
| R9 | Pass | With W12, by the probe's item use: the `items` lines matched the counts. |

### Native write tests

| # | Result | What was seen |
| --- | --- | --- |
| W1 | Pass, two cases not run | `pod next` 0 to 1, `pod previous` 1 to 0, `pod 2` 0 to 2, `pod 0` 2 to 0, one press each. The bridge reported each switch. Not run: after the game's own switch, and while lock-on is held. |
| W2 | Pass | Mask on: the program press and both Pod-switch presses each logged a `human_press` and a `masked_press`, and nothing happened in the game. The light press logged `light_restored`: the light can be on for up to 6 frames before it is put back. The counter of masked presses read 4. Mask off: all four worked. |
| W3a | Pass | `reached` 1 after 120 held frames, `launch_seen` true. Pods A and B then had 16.5 s of cooldown each. |
| W3b | Pass | `reached` 2 after 240 held frames. Afterwards all three Pods had 20 to 22 s of cooldown, against 11 s for an uncharged Laser. |
| W4a | Pass | Bomb launched; `restored` true after 3 frames and the equipped id was back at 1. The HUD icon was not watched. |
| W4b | Pass, with a finding | P Shield launched from Pod A and the entry was restored; Pod A took the shield's 21 s cooldown. `active` stayed 0: the game did not switch Pods. |
| W5 | Pass | Six flashes. All three Small Stubbies within 8 m (6.0, 6.4 and 7.6 m) read `flashes` 5, `taunt_left` 15.0 and `multiplier` 1.5; one at 29 m read nothing. The light was off again afterwards. Whether the light follows the camera or the lock-on was not settled. |
| W6 | Pass | Three holds of 150 frames with two full releases of 90 between them, run while the human had the Pod (F8). See R3 for the charge times. |
| W7 | Pass | On Hard without the patch the lock-on button locked nothing. With `lock-on-hard on` (`byte_before` 2, `byte_after` 127) the lock held for 83 frames, until the target died. With it off the byte was 2 again; the lock was not tried again, because no machine was left in reach. |
| W8 | Pass | `choice hold 1` moved the cursor from 0 to 1 with `highlight_drawn` true. A confirm by hand did nothing, and a cursor move by hand was written back (`choice_cursor_writes` 2). `choice confirm` gave `choice_accept` and `choice confirmed count=2 base=0 cursor=1 text=A2`. The game then asked "Are you sure?" as a second choice; there `hold 1` blocked the confirm again, `choice release` freed it, and the confirm by hand took "No" and returned to the first prompt. Without an open choice the command was not tried. |
| W9 | Pass | `posted`, `seen` and `rendered` true; the line showed at the subtitle position and the native log had no dialogue line for it. |
| W10a | Pass | The first try answered `blocked: ["setting_off"]`, because this save has self-destruct switched off. With the setting on, the abort came at 40 of 120 with HP unchanged and no explosion. |
| W10b | Pass | `outcome` `committed` after 122 frames, action `0x38`, the explosion, and 1 HP. Neuro heard "2B is in danger: 1/9057 HP!". |
| W11 | Open | No item was used at 1 HP with the skip on or off, so the Auto-Use Item chip is not equipped on this save. With the skip on the counter of skipped calls rose from 300 to 2060. |
| W12 | Pass | `item 0` at 1 HP: small items 99 to 98, HP 1 to 2265. `item 3`: full-recovery items 11 to 10, HP 9057. `item 0` at full HP: `blocked: ["full_hp"]`. |

### Shot interception and M1

I1 was not exercised. In City Ruins under `protect` the gun killed the two Medium Bipeds that attacked (150 fire frames, 38 redirected bullets), but no machine fired an orb at the android in either City Ruins launch or in the Desert: `incoming` in the snapshots stayed at 0 and so did `intercept_shots`. The capability is offered only while the gatling Pod is selected.

The M1 rows were not run, because the M1 bridge was not merged.

### What the pass changes

- **Refused actions come back.** Randy sends a failed action again every 500 ms until one succeeds, and Neuro retries a failed forced action too. `pod_focus` offered an ID from the scan's "Not hostile" list, refused it with "is not hostile", and was retried about 95 times until the machine turned hostile. An action must not offer an option that its handler refuses.
- **No Pod switch after a swapped P Shield.** The static pass said the game moves to the next idle Pod after Blade, a shield, Decoy or Repair. It did not after a P Shield launched through the table write. Whether it does after an ordinary launch is a row for live pass 2.
- **The taunt works on every machine in reach**, so `pod_taunt` needs no target.
- **The level-4 charged shot needs about 180 held frames**, by extrapolation; the full charge was not seen. The Auto-Fire cadence of 150 held frames fully charges only the level-3 shot.
- **A charged program costs every Pod that joins it a longer cooldown**: one and a half times the usual one for two Pods at level 1, twice for all three at level 2.
- **Self-destruct follows the game's setting**, which is stored in the save slot, and the probe refuses when it is off.
- **A choice can be followed by a second one.** The 17-09 prompt asks "Are you sure?" after the first answer. During a choice Escape shows a plain pause screen with no system menu. The System Message dialogs ("Load this save file?", "Begin …?") are not the dialogue window, which reads `state` 0 while they are up.
- **The flag before a hit was not seen.** The M4 lead that the game raises a flag shortly before an attack hits the android found nothing at ten samples a second.
- Smaller things: the bridge reported `loading` for two snapshots in the Desert at 00:40:40 UTC with no load on screen; a new Small Stubby took a dead one's handle and alias, as on 22 October; the line for a confirmed choice reads `A2 chose: "A2"`; 9S kills the Desert's machines within seconds, which leaves the Pod little to shoot at there.

### Environment

**Black screen at the start.** Launch 1 stayed black after the boot text, and so did a launch without the adapter, so the hooks were not the cause. The Proton log said `Presenter: Surface does not allow swapchain creation`. Hyprland's events showed the game leaving and re-entering fullscreen about 20 s after its start, with the focus going to a Steam window in that moment. Started on a workspace of its own, the game rendered every time.

**Audio.** The game unmuted the default output at each start. During launch 1 and the launches without the adapter, about 12 minutes, nothing muted it again, so the game may have been audible. From launch 2 on a watcher muted it within a second of each start.

**GPU fault.** Launch 2 stopped rendering at 00:27:30 UTC, 2.5 s after the W9 text line, and `NVRM: Xid 109 … NieRAutomata.ex … CTX SWITCH TIMEOUT` followed at 00:27:34, like the freezes of October. The two `charge 1` results of `blocked: ["no_input_frames"]` in the poke log were answers from the frozen game.

**Settings and the save.** W10 needed self-destruct switched on and W7 needed Hard. Closing the Settings menu wrote five bytes into `SlotData_2.dat`: three in the header at `0x10`, the difficulty at `0x3974c` (1 to 2) and the self-destruct switch at `0x39758` (0 to 1). The file was restored from the backup with the game closed, and all five files then matched the backup's hashes, also after launch 4.

### For live pass 2

P6, with a machine in reach before the switch. I1, at a place where machines fire orbs at the android. W1 after the game's own switch and while lock-on is held, without the bridge. A P Shield launched by hand from the Pod that has it equipped, to see whether the game switches Pods. The M1 rows.

The [run sheet](#run-sheet-for-the-next-live-pass) says which of the rows below are run, and in what order. `scripts/live_pass.py run` lists the ones it runs; it takes Neuro's place, so Randy is left out.

A row that needs hands prints `do: …` and goes on when a snapshot shows it, or after 15 s if no snapshot can; `live_pass.py do done` ends that wait early, and `do skip` gives up what a row waits for. The table at the end says Pass, Fail, Look (nothing failed, and the rest is for a person to judge on the screen), Part (some parts could not run) or Skipped. The script does not cover the flight unit in D9.

The lease (`native/pod_lease.hpp`), with the probe on and slot 3 in the Desert. `poke mask` is gone, because the adapter does this itself while Neuro is connected. A `human_press` line in the probe log shows what the human pressed and, as `reached`, what the game read.

| # | Do | Expect |
| --- | --- | --- |
| L1 | Neuro connected, gun off. Press fire, the program button, both Pod-switch inputs and the light, one after the other | Nothing happens in the game. `reached` is `0x0` for the program and switch presses. Note how long the light flickers |
| L2 | The light on by Neuro's `pod_light`, then the human's light button; the same with it switched off by her | The light stays as she set it |
| L3 | `pod_program` while the human presses the program button repeatedly, with a P Shield and with the Laser; again while the human taps fire, with her gun off. Then press the program button in the last moment before a conversation or menu closes | Her program fires once each time. The human's presses start none, also after the cooldown and after the menu |
| L4 | `pod_fire` on while the human holds and releases fire | The gun keeps firing, and stops when she switches it off with the button still held |
| L5 | Close Neuro's side; then, connected again, kill the bridge process; then suspend it with `kill -STOP` | Each time all five buttons work within a second. The light stays as it was, and the button toggles it |
| L6 | Gun off, the human holds fire while Neuro's target dies or despawns, several times; the same with the gun on | No shot by the human in the frames after the target is gone. With the gun on, it goes to the next target |
| L7 | A flight section: hold the guns, press the missile burst, then `pod_fire` and `pod_program` | Only her guns and her burst fire. The human still steers and melees |
| L8 | Start a hack with 9S while Neuro is connected | The human's fire works in the hacking game |
| L9 | F8 | Nothing |

Pod switch, programs, charge and cadence (`native/pod_control.hpp`), with a save that has three Pods. `poke pod`, `poke charge` and `poke cadence` are gone, because the adapter does this itself for Neuro. Use the actions through Randy, and keep the recording and the probe log.

| # | Do | Expect |
| --- | --- | --- |
| D1 | `pod_switch` to each Pod, also from C to A, and to the Pod that is out | The Pod comes out after one press. She hears nothing more. For the Pod that is out, the result says so |
| D2 | The human holds lock-on, `pod_switch`; let go within a second. Then again, holding for 3 s | First: the switch happens after the release. Second: "Pod B was not selected: …" after about 2 s, and no switch later |
| D3 | `pod_program` with a program on a Pod that is not out | That Pod comes out and that program fires, nothing else |
| D4 | The same program on two Pods, one of them cooling down | The ready one fires |
| D5 | `pod_program` with `charge` 1, then 2 with all Pods ready, then 2 with one of them cooling down; the Laser with a target that is not in front of the android | It launches at the level it can reach. `program_charge` in the feedback is that level, and the Pods that took part have the longer cooldown. With the Laser, see whether every beam goes to her target |
| D6 | Change her target while the Laser charges; open the pause menu while a program charges | The Laser goes to the new target. The pause drops the program with a `program latch cleared` line. When play goes on it charges again from the start and fires at the level she asked for, and she hears nothing about the pause |
| D7 | Launch Blade, each shield, Decoy and Repair with `pod_program`, uncharged | Whether the game selects another Pod afterwards. If it does, "The game switched Pods. …" follows once |
| D8 | Launch Mirage, Wave, Wire, Missile and Scanner with `pod_program` | Each fires; the first four move the android |
| D9 | `pod_program`, and change that Pod's program in the menu before it fires; the same while boarding a flight unit | Nothing fires in its place, and no missile burst |
| D10 | Change a program in the menu | `pod_program` is registered again with the new name |
| D11 | Gun on for 15 s with each Pod at gun level 3 or 4 | Fire stops for 90 frames at intervals and the large shot leaves. Whether that shot goes to her target |
| D12 | M Shield, then P Shield, under machine shots and under melee hits | M Shield stops the shots and P Shield the melee hits, as the menu says |
| D13 | Each program once | Its cooldown from `cooldown_left`; the programs of the kit are measured, see [live pass 2](#what-the-pass-changed) |

Self-destruct and lock-on on Hard (`native/self_destruct.hpp`, `native/lock_on.hpp`). `poke self-destruct` and `poke lock-on-hard` are gone, because the adapter does this itself for Neuro. The native log has a line for each step of a request and for each change of the lock-on test. G1 to G7 need the game's self-destruct setting on.

| # | Do | Expect |
| --- | --- | --- |
| G1 | 2B or 9S, a machine close by, more than half HP: `self_destruct` | The countdown runs, then the explosion, and 1 HP. The log goes `queued`, `countdown`, `committed`, `activated`. She hears nothing about the human setting it off, and no hostile is named for the HP lost. See whose kills the machines count as |
| G2 | `self_destruct` again right after, and after a reconnect of Neuro | Refused with the seconds left of 10 minutes |
| G3 | `self_destruct`, and close Neuro's side during the countdown; again with the pause menu; again with the bridge killed | The countdown stops and the HP stays. After a reconnect none starts by itself. She is told that it did not go off, except after the bridge was killed |
| G4 | `self_destruct` while the android falls, dodges, is hit, and stands on a ladder | It starts late or not at all. If not, she hears why within about 2 s, and no cooldown runs |
| G5 | The human holds both sticks: briefly, then to the end | The brief press is not told. The other one is, once and loud, before the explosion |
| G6 | At 1 HP: `self_destruct` | Refused, and the game shows no notice of its own |
| G7 | The fight ends after G1 | The last line gives the damage taken and the HP lost to the self-destruct apart |
| G8 | The self-destruct setting off, 2B or 9S | `self_destruct` is unregistered once play goes on. With the setting on it is back |
| G9 | A2, with the setting on and off: `self_destruct` | Berserk mode starts. The description and the result say berserk mode. `berserk` is `true` in the snapshots until 1 HP is left. The HP drained is not told as a hit |
| G10 | Hard, then Very Hard, a machine in reach, Neuro connected: lock on | The lock holds. The log has "lock-on on Hard lifted" |
| G11 | As G10, then close Neuro's side with the lock held | The lock drops within a second and does not come back. The log has "lock-on on Hard put back" |
| G12 | Normal, Neuro connected: lock on and switch targets | As in the unmodded game |
| G13 | In the Bunker, with the setting on and nothing in the save to lose: `self_destruct` | The android explodes, ending U plays, and the bridge follows the game back to the title without an error |
| G14 | At once after a request that was interrupted (G3), start one by hand and use `self_destruct` | Refused as already running, and she is told about the human's |

The Scanner (`native/scanner.hpp`), with the Scanner on Pod C, in the City Ruins with slot 3. Keep the recording.

| # | Do | Expect |
| --- | --- | --- |
| Q1 | Gun off, `pod_program` with the Scanner | The Pod searches and pings for 20 s, then stops by itself. She hears once how many items there are and where the nearest is |
| Q2 | During a scan, walk to within 10 m of the nearest item | The Pod turns to it. Its distance and direction match what she was told, seen from where the android stood then |
| Q3 | Pick that item up while the Pod points at it, then scan again | It can be picked up. The second scan finds one item less |
| Q4 | Scan near an android body that can be examined, before and after examining it | Whether the count includes it, and still does afterwards |
| Q5 | Scan with the gun on and a hostile coming into range; scan again while the gun is shooting at a hostile that lives for more than 20 s | First: the scan ends and the gun fires. Second: the gun waits for the scan |
| Q6 | During a scan, `pod_switch`; during another, a program of another Pod | The scan ends and the switch or the program follows |
| Q7 | During a scan, kill the bridge | The search stops within a second |
| Q8 | `cooldown_left` in the recording after a scan | It has none, seen in live pass 2 |
| Q9 | During a scan, press the menu button; close what opens and press it again | From the code: first the plain pause screen, which ends the scan, then the system menu |

The program kit (`native/program_kit.hpp`), with the bridge started with `--program-kit` on slot 3, Laser on Pod A. Keep the native log. At the start it must have the line `program kit=1`. A line `program kit: latch cleared` means that Neuro was told that a program did not fire, or that the bridge disconnected, while the game still had the press noted. A line `program table: … not written` must never appear.

| # | Do | Expect |
| --- | --- | --- |
| H1 | `pod_program` with each of the kit that no Pod carries, one after the other | Each fires from the selected Pod. The Pod's cooldown is the program's own |
| H2 | The human's program after H1: end the lease, press the program button | Laser fires. The button is not stuck |
| H3 | A kit program with `charge` 1, then 2, then the Laser with Pod A carrying something else | It launches at that level, and the Laser goes to her target |
| H4 | Open the pause menu, and in another run the system menu, while a kit program charges. Look at the Pod's program in the menu, wait, close it | The menu shows the human's program. After it the kit program charges again from the start and fires, never Laser |
| H5 | As H4, and equip another program on that Pod in the menu | The kit program fires, and the one the human chose stays on the Pod |
| H6 | Kill the bridge process while a kit program charges | The program is dropped with the `latch cleared` line, its sound stops, and the human's program button works within a second |
| H7 | Start a conversation, and in another run let the android die, while a kit program charges | The conversation drops it, and it charges again and fires afterwards. After the reload the Pod carries the save's program |
| H8 | Save at an access point while a kit program charges, or right after one, then quit and load. Compare the slot file's table of programs | The Pods carry the same programs as before. The table holds no id of the kit |
| H9 | Watch the program icon on the screen while a kit program is charged | The human's program throughout |
| H10 | The pat, evade, jump and attack in the frames after a kit program | The program fires, or she is told that it did not and nothing fires. Never Laser |
| H11 | The bridge without `--program-kit`, all of `pod_program`, and the human's own programs, charged and not | As in the unmodded game |

The partner's combat style (`native/partner_stance.hpp`), with a save where 9S is with 2B and machines are near. The rows P1 to P11 here are not those of live pass 1. Keep the recording, the native log and a copy of the slot file from before and after.

| # | Do | Expect |
| --- | --- | --- |
| P1 | Start with 9S present, then read the native log and `pod_status` | `partner stance hook=1`. The partner's line names the style that the settings menu shows |
| P2 | `partner_stance` with each of the six styles, one fight each | 9S fights as the action's description says. With Long-range he keeps away and shoots, with Close-range he does not shoot |
| P3 | `partner_stance` Passive while 9S is attacking | He starts no new attack. Note how long the one under way goes on |
| P4 | With her style active, open Settings and look at "Partner NPC Combat Style"; close it without a change | The row shows the human's value. Her style applies again after the menu |
| P5 | With her style active, change the row in Settings; later the same by talking to 9S | Hers ends and 9S follows the new value. She is told once |
| P6 | With her style active, close Neuro's side; again, and kill the bridge process | 9S fights by the setting within a second. After Neuro's side reconnects to the same bridge her style applies again |
| P7 | With her style active, save at an access point, and read the int at `0x39744` of the slot file | It holds the human's value |
| P8 | With her style active, load another save that has another value; then reach a place where 9S leaves | The load keeps hers without a message. When he leaves she is told once and the action is gone |
| P9 | Play 9S with 2B beside him, `partner_stance` Aggressive, then Passive | 2B follows it |
| P10 | `partner_stance` Passive with a hacked machine fighting on the player's side | The machine goes on attacking; only 9S stops |
| P11 | `partner_stance` in a flight section with 9S, then land | The answer is "It does not apply yet: …". On foot the style applies |

Fishing (`native/fishing.hpp`), at any fishing spot. The native log has a `fishing:` line for each change of phase, with the game's raw values, and a `reel nonce=` line for each request. Use `reel_in` through Randy, and keep the recording and the native log.

| # | Do | Expect |
| --- | --- | --- |
| R1 | Sit down, cast, wait and get up, with no action of hers | The mode stays `world` and `controlled` stays true. `reel_in` is registered while the android sits, and not after. "Vedal is fishing, with your Pod as the lure. The line is out." once it is in the water |
| R2 | `reel_in` with the line out, and hands off the controls | The line comes in at the next bite with a catch on it. "You reeled in: …" with the name in the game's line, once. Note `left` in the log at the press |
| R3 | `reel_in` before the cast, then cast by hand | The same at the first bite of that line. Her request does not cast |
| R4 | Let a bite with the sound pass, then `reel_in` | "Something bit and got away. …", then the line comes in empty at once |
| R5 | `reel_in`, then reel in by hand at the bite; again, reeling in by hand before one | First "Vedal reeled in: …" and nothing more from her request. Second: the empty line is not mentioned, and her request holds for the next cast |
| R6 | `reel_in`, then get up; `reel_in`, then open and close the pause menu with the line out | "You did not reel in: 2B stopped fishing." once. After the pause the request still holds |
| R7 | Cast and reel in by hand with confirm, both attacks, evade, lock-on, fire and the program button | The first five work. Fire and the program button do nothing while Neuro is connected, and work again after a disconnect |
| R8 | Gun on, at Pod gun level 3 or higher, through a whole cast | The gun neither casts nor reels in |
| R9 | Fish in the camp or the village, and wherever the Pod's gun is forbidden | Whether `reel_in` is offered there. Without the lease it is not |
| R10 | The catches of Pod B and the Iron Pipe, if the save allows it | `catch` is `pod_b` or `iron_pipe`, and the line names it |
| R11 | Have an enemy hit the android while a catch is coming in, once after `reel_in` and once after reeling in by hand | No "reeled in" line and no pickup line. After her own: "You did not reel in: 2B stopped fishing." once. Then cast and reel in by hand: that catch is told as Vedal's |

Peaceful creatures, with slot 3 and without `--no-provoke`. Randy is not offered one, so inject `pod_target` through its HTTP port.

| # | Do | Expect |
| --- | --- | --- |
| T1 | Walk up to moose or peaceful Small Stubbies outside a fight, stay with them, and leave | "Not hostile nearby: …" once for each kind, and no second line while they stay near |
| T2 | `pod_target` with the name of a peaceful Small Stubby that has others next to it | The result says "The target is not hostile." and names it. The gun hits it and it turns hostile; note whether the others stay calm |
| T3 | `pod_target` with "moose", within 18 m of it; a few times | It charges about half the time and walks away otherwise. She keeps it as her target until it is destroyed or gone |
| T4 | After T2, `pod_target` `nearest` with peaceful machines around | None of them is shot |
| T5 | In Pascal's Village: `pod_status`, then `pod_target` with a villager's name for one short burst, and leave without saving | Whether the villager loses HP, fights back or stays passive, and whether the human can lock onto it. This settles whether villagers carry the game's NPC flag |

Recovery items (`native/item_use.hpp`), with small, medium and large items in stock. `poke item` and `poke auto-use-skip` are gone, because the adapter does both itself. W11 is E9 and E10. Before E9, put the Auto-Use Item chip in the equipped chip set; the 100% save does not have it equipped.

| # | Do | Expect |
| --- | --- | --- |
| E1 | HP below the maximum, `pod_heal` without `item` | One small item is used, with the HUD line "Small Recovery used." and the sound. The result has the HP before and after, which match the HUD, and what is left of every size, which matches the item menu. No message repeats it |
| E2 | `pod_heal` with `item` `medium`, then with `large` | One item of that size is used. 50% of the maximum HP comes back, then 75% |
| E3 | `pod_heal`, and again straight after its result, below full HP both times. Then twice in the same moment | Two items are used the first time. The second time one is, and the other request is refused because the first is still on its way |
| E4 | `pod_heal` at full HP, without and with a Max HP Up chip equipped | Refused both times. With the chip, an item can be used between the maximum without the chip and the one with it |
| E5 | `pod_heal`, and in the same moment open the menu; the same with a conversation or a cutscene starting | The item is used before the menu opens, or she is told that it was not used. Exactly one of the two, and nothing is used after the menu closes |
| E6 | `pod_heal`, and close Neuro's side in the same moment. Then the same with the bridge process killed and started again | The stock falls by one at most |
| E7 | Use up the last item of a size in the menu, then pick one up | `pod_heal` is registered again without that size, then with it |
| E8 | HP under 25% in a fight, an item in stock; answer with `pod_stand_by` and stay that low for two minutes | The critical-moment force offers `pod_heal` and comes once |
| E9 | Neuro connected, the Auto-Use Item chip equipped, HP under 30% | No item is used by itself |
| E10 | Straight after E9, close Neuro's side | The chip uses an item within a second or so |
| E11 | `pod_heal` during the first and the second two seconds of a self-destruct | Refused both times, and no item is used |

The taunt (`native/taunt.hpp`) and the pat. `poke taunt` is gone, because the adapter flashes the light itself for Neuro. Use `pod_taunt` through Randy and keep the recording, whose `taunt_left` and `pod_feedback` are the evidence. Except for F7, F8 and F12, use machines that are already hostile.

| # | Do | Expect |
| --- | --- | --- |
| F1 | No lock-on. Stand with machines within 10 m on one side and turn the camera away from them, `pod_taunt`. Then the same with the camera on them | From the code: the light goes where the camera looks, so the first takes none ("The flashes taunted nothing.") and the second takes them |
| F2 | Lock on to a machine, turn the camera as far from it as the lock allows, `pod_taunt`, with `pod_target` set to a machine on another side | From the code: the light goes to the lock-on target and not to her target or the camera |
| F3 | Three machines close together in front, gun on, `pod_taunt` | Six flashes. The gun stops for them and fires again by itself. One line names the machines, and their number is the number of rows whose `taunt_left` started at about 15. `pod_status` shows the seconds left |
| F4 | `pod_taunt` again while all of them are taunted | Refused, with the seconds left |
| F5 | Light off, `pod_taunt`; light on, `pod_taunt`; then `pod_light` in the middle of the flashes | The light ends as it was before, and in the last case as `pod_light` set it |
| F6 | Kill the bridge in the middle of the flashes; then open the pause menu in the middle of them | The flashing stops and the light is as it was before. After the pause she hears that the Pod did not taunt |
| F7 | A calm animal and a peaceful machine in front, `pod_taunt`, once with a hostile machine beside them and once without | Accepted both times. Both creatures turn hostile, and the line after the flashes names them. Note whether the animal turns hostile at all, and how long after the flashes |
| F8 | With `--no-provoke`: the same two beside a hostile machine; then one that walks up during the flashes | The first is refused and names the nearest. The second stops the flashes, and the creature stays calm |
| F9 | `pod_taunt`, then at once `pod_program`; `pod_taunt`, then at once `pod_switch`; `pod_taunt` while a beam or missiles are in the air | The program and the switch work. Whether the taunt still takes the machines |
| F10 | `pod_taunt` with the Taunt Up chip equipped and without it | `taunt_multiplier` 1.5 without it and more with it; the line gives the same number |
| F11 | Pat the Pod for 10 s, stop for 10 s, pat it again (R5) | `player_action` is `pat`. "… is patting the Pod." once for each pat, and she may speak |
| F12 | Nothing within 17 m, `pod_taunt` | Refused |

Protocol 5 sends most of what the read-only rows checked, so a recording of the bridge session now holds that evidence. The probe has no `enemies`, `items`, `dialogue`, `pod` or `player` lines any more. It writes `open` lines, for the pat (F11), A2's berserk mode and the flag before a hit (R6). Compare these snapshot fields with the screen:

- `pods` with all three Pods and, if a save has them, with one or two; each `cooldown_left` after a program and after a charged one.
- `player_action`: `pat` during F11, `berserk` when A2 starts it, and both self-destruct values.
- `choice` at the 17-09 prompt: the option texts, the cursor, and a new `menu` number for "Are you sure?" and again when the first question comes back.
- `taunt_left` on taunted machines, `null` on animals, and `taunt_multiplier` with the Taunt Up chip.
- `recovery_by_size` before and after an item is used, and `difficulty` on Easy and Very Hard.

What a program did (`native/program_credit.hpp`, `outcome.py`). Compare each line she reads with the hostile's health bar, and keep the recording: `enemies[].program_hit` and `kills[].program` show what the game recorded.

| # | Do | Expect |
| --- | --- | --- |
| N1 | Gun off, the human not attacking: `pod_program` with the Laser at a machine that survives it | `program_hit` is `Laser` on every machine the beam hit. "Laser hit …" with the HP on its health bar before and after, and the seconds until it is ready |
| N2 | The same at a weak machine | "Laser destroyed …", and "Your Laser destroyed …" in the fight's end line |
| N3 | The Laser with the gun on while the human hits the same machine | "Laser hit …", or "… lost … HP while the Laser fired" when another hit replaced the record. Note how often each comes. "… for … HP" when the human hit it between two hits of the beam |
| N4 | The Laser at a machine behind a wall or with a shield, and at a moose | "The Laser took no HP from …". For the moose "… lost … HP while the Laser fired" |
| N5 | The Laser with `charge` 2 | "Laser (charge level 2) hit …", with the hits of all three Pods in it |
| N6 | Bomb, Hammer, Blade, Spear and Wave, once each on a machine, gun off; then Wave with the gun on | `program_hit` names the program. With the gun on, a hostile that only the gun hits has no `Wave` |
| N7 | Mirage, Missile, Volt, Gravity and Slow, once each on a machine, gun off | No `program_hit` and no line. A kill by Mirage or Missile counts as the human's |
| N8 | Repair below full HP; again with a recovery item used in the same moment; P Shield | "2B got … HP back while Repair ran", with the HP the bar gained. Nothing in the other two cases |
| N9 | Destroy a machine with Pod B's gun while the human does not attack; then with a program from Pod B | `kills` has `by: "neuro"` for both, and `program` only for the second |

### For live pass 3

The objective and the nearest access point, on a walk to an objective in the open world. Keep the recording; `pod_status` goes through Randy.

| # | Do | Expect |
| --- | --- | --- |
| K1 | `pod_status` with the camera at the objective marker, then turned 90° left, 180° and 90° right, standing still | "ahead", "to the right", "behind" and "to the left", with the same distance each time. The access point's direction turns with it |
| K2 | `pod_status` near a marker on a roof or in a cave, then right above or below it | "up high" or "below", then "about … m above 2B" or "below 2B" |
| K3 | Walk into another area, stay a minute, walk back | Each "entered" line ends with the objective and its direction at that moment |
| K4 | Let the objective change in a conversation or cutscene | One "Objective: …" line about 1.5 s after play resumes, with a direction |
| K5 | `pod_status` in the pause menu, and in a place where the map shows no objective marker | The objective without a place; "not marked on the map" |
| K6 | Take off the objective chip, then `pod_status` | Whether the text goes missing or stays the last one shown. The place is still right |
| K7 | Accept a side quest and track it in the quest menu | One "Quest accepted" line. Note whether the marker moves to the side quest while the objective text stays that of the story |

Dialogue choices (`native/choice_hold.hpp`), with Neuro's side played by Randy or by hand through Randy's HTTP port. `poke choice` is gone, because the adapter holds the choice itself while Neuro is connected; J1 to J4 cover what R8 and W8 checked. Keep a recording: `choice.hold` in the snapshots and the `dialogue choice … held` and `choice confirmed by=…` lines in `neur-automata-native.log` are the evidence. Use a save that may be lost, and keep a copy of the save files outside the game's folder.

| # | Do | Expect |
| --- | --- | --- |
| J1 | Chapter Select 17-09, the 9S/A2 choice, with an answer held back for 20 s. Press confirm, also in the first moment after the choice opens, move the cursor, and press cancel twice on the last option | `choice` has the right `question` and options and `hold` is `held` within half a second. No press takes or closes the choice |
| J2 | Answer with `choose`, the mouse pointer resting on another option | The highlight goes to her option and stays there. It is confirmed about a second later, with the game's own sound, and she hears nothing more |
| J3 | "Are you sure?" after J2: answer No, then answer the first question again and Yes | Each is a new request with a new `menu` and the next `choice_number`. `choose` is gone between them |
| J4 | F8 at an open choice, then confirm by hand; the same within the second after her answer; F8 held down from before the choice opens | The human's confirm and cancel work. She hears "… took the choice over with F8 and picked …". The next choice is hers again. A key that was already down does nothing. If "Are you sure?" opens after the F8, answer it with the `choice_number` of the first question: she hears "Dialogue choice … has closed.", nothing is confirmed, and she is asked the second question again |
| J5 | At an open choice: close Neuro's side; connect again; kill the bridge; start it again; suspend it with `kill -STOP` | The human's confirm works within a second each time. After a return she is asked again |
| J6 | A side-quest offer in the Resistance Camp | Whether it is asked through `choose`. The game's scripts say so. "Agree" starts the quest |
| J7 | A bed: rest, save, and the question about going back to the title | `hold` is `free`, she is not asked, and the human answers. The same at the maintenance shop for "Shop", and for "Request unlocking you-know-what." The chip setup under "Ask for Advice", the ranks of an arena, an option with a price such as "Give them 50,000 G." and the jukebox are hers |
| J8 | A choice while the game is paused and unpaused with Escape | It is still held after the pause, and an answer given during the pause is confirmed after it |
| J9 | The game's text in another language, one choice | `hold` is `unavailable` and the human answers |

The last ending's questions are hers since 25 December. Yes to the final ones deletes all save data. Start the bridge of every test with `--keep-save-data`: it takes Yes away from Neuro in the questions after the Pod's warning. The human's own confirm is not affected, so never answer Yes there with the pad. `play_randy.py` and `smoke_randy.py` set the switch by themselves.

The line for the human (`native/screen_line.hpp`), with the bridge's recording on. `poke text` is gone, because the adapter does this itself. `neur-automata-native.log` has a `screen line shown:` entry for each line, and `screen line N waits: …` with the reason when it had to wait. The game's rendering stopped 2.5 s after the one line of live pass 1 (see "GPU fault" above). The cause was not found, so do M1 first and let each line run out on the screen.

| # | Do | Expect |
| --- | --- | --- |
| M1 | In the world, no dialogue: `pod_target` with a rule, then 10 s later with one hostile, then `pod_fire` off and on. Repeat until 20 lines have been shown | Each line shows where radio subtitles show, about 2 s after the action and for 3 s. The game keeps rendering |
| M2 | Two actions within 2 s: two targets; a target, then `pod_fire` off | One line, with the last state |
| M3 | Let a picked target die, and let the rule move to the next hostile | No line |
| M4 | Set a target just before a conversation, a pause menu and a radio line | The story line shows as usual. Hers shows only if a free moment came within a second |
| M5 | Set a target 1 to 4 s before a radio line starts, for example at an area border with banter. Then set a target in the last second of a radio conversation with several parts | First: hers leaves and the radio line shows at once with its voice. Neuro hears it once, with its speaker. Second: the next part comes without a gap, and hers shows after the conversation or not at all |
| M6 | Pause right after one of her lines appears, wait 10 s and go on. Then look through the recording of M1 to M6 | No `speech/started` or context message with one of these lines |
| M7 | The same in a flight section, and with `--no-screen-text` | Lines in flight; none with the flag |

## 2026-12-25: live pass 2 (Steam build 26534214)

The needed rows of the [run sheet](#run-sheet-for-the-next-live-pass), with `scripts/live_pass.py` in Neuro's place, slot 3, `--program-kit`, and the adapter installed with `--probe`, from the fourth launch on also with `--intercept`. Every needed row but Q1 ended as Pass or Look, and Q1 failed on a mistake of the script. D3, D5 and H1 needed a fix to the adapter first. Outputs, logs, recordings and screenshots are in `artifacts/live-pass-2-20261225/`.

| Launch (UTC) | Where | Ended by |
| --- | --- | --- |
| 06:50 | City Ruins as A2: the groups `line` and `pods` | Killed, to log the program presses |
| 07:02 | City Ruins as A2: `pods` again, with that log | Killed, to install the fix for the presses |
| 07:06 | City Ruins as A2: `pods` again, then `fight` and the coast | Killed, to install the fix for the positions |
| 07:25 | The coast as A2: Flyers | The GPU fault, at 07:31 |
| 07:33 | The coast as A2: N1 and F3, then `fishing` | Killed, to get to Chapter Select |
| 07:52 | Desert as 2B with 9S (Chapter Select 03-01), then 17-09 | Killed during the duel at the end of 17-09 |

### Results

| Row | Result | What was seen |
| --- | --- | --- |
| M1 | Look | Ten lines, each on the screen once, and the game went on rendering. The freeze of live pass 1 after such a line did not come back |
| T2 | Pass | The gun hurt a moose that she had named, and the rule `nearest` left the other calm animals alone. The first run failed because the script counted the moose she had shot as calm |
| D1, D3, D5 | Pass | Each Pod came out within 0.2 s. A program on a Pod that was not out fired there. Charge level 1 took two Pods (15.0 s of cooldown each) and level 2 all three (20.0 s each). D3 failed until the fix of [#82](https://github.com/Seritias/neur-automata/pull/82) |
| H1 | Look | All eight programs that no Pod carried were launched by the game, one of them charged, and the Pods carried afterwards what they had before. Three of them did not fire until #82 |
| H4 | Look | With the menu open during a program of the kit, the menu showed the equipped programs. The part that changes a program in the menu was not run |
| Q1 | Fail, by a wrong expectation | The Scanner searched for 20.0 s, stopped by itself, and she was told once: "The Scanner found no hidden items." The script expected a cooldown afterwards, and the game gives it none. The script was corrected and the row not run again |
| A2 | Pass | The gun followed the rules `nearest` and `weakest` on Pod C and Pod B, and Pod B's beam took 2,058 HP. This settles P6 of live pass 1 |
| N1 | Pass | "Laser destroyed Medium Biped. Ready again in 8 s." |
| F3 | Pass | "Taunted 1: Medium Biped. For 15 s it deals and takes 50% more damage." A second taunt was refused, since everything in reach was taunted already |
| L1, L5, H6 | Look | None of the human's five Pod buttons reached the game while Neuro was connected. All of them worked again within a second of a frozen or killed bridge, also in the middle of a charge |
| R2 | Look | `reel_in` with the line out: the catch came in at the bite, "You reeled in: Starfish.", and the gun, which was on, neither cast nor reeled in |
| P2 | Pass | On Passive 9S hurt nothing for 8 s. On Aggressive the first hit came after 21.7 s. The human's setting stayed Balanced, in Settings and in the slot file |
| G10 | Pass | On Hard the lock held for 4 s. Without Neuro it dropped and stayed off. In a first run it dropped after 2.9 s with Neuro connected: the game itself drops a lock once something has stood between the camera and the target for 2 s |
| G3 | Pass | Neuro left during the countdown. It stopped, and she heard on her return that it had not gone off |
| G1 | Look | The self-destruct left 1 HP and destroyed two Small Stubbies. Another one was refused with the time left, and `pod_heal` brought 2B from 1 to 2,265 HP |
| J1 | Look | The question whether 9S or A2 fights: nothing the human pressed took or closed it. Her "9S" was confirmed after 1.4 s and her "No" to "Are you sure?" after 1.2 s, and the first question came back as a new one |
| J5 | Pass | With Neuro gone the human had the choice after 0.3 s. After her return she was asked once more |
| J4 | Pass | F8 gave the choice to the human, who picked A2. She heard "Vedal took the choice over with F8 and picked "A2".", and "Are you sure?" was hers again |
| END | Pass | No fault line in the native log of any launch |

**Shot interception (I1).** It ran twice. Both times a Flyer at the coast had an orb on its way to the android, the gun was on with the rule `attackers`, one bullet was sent at the orb, and the orb was gone from the next snapshot. That is little evidence, because the setup was rarely complete:

- In the launch at 07:06, without `--intercept`, the snapshots show about 80 separate moments with a destroyable orb heading at A2 in five minutes at the coast. All came from Flyers, one or two at a time, and a hit cost about 13 of 9,057 HP.
- With `--intercept`, two more such orbs came from Flyers while the gun was not firing.
- In the duel below 9S sent up to six at a time, and a hit cost 744 HP. The gun was off for most of it and then on with the rule `nearest`, which does not intercept.

**The duel after the choice.** Her "Yes" started it. 9S arrived as a hostile of level 50 with 25,598 HP and no longer counted as the partner. At 2,025 of 9,057 HP she was asked whether to help, with the recovery item among the options, and it brought A2 back up. Then the gun took 22,700 HP from 9S in six seconds, on Hard. The androids of this save are at level 99.

### What the pass changed

- **A program right after a Pod switch was lost.** The game takes no program press in the first update after a switch. The adapter now holds the button until the game takes it (#82).
- **Some machines were invisible to Neuro.** The adapter left out a creature unless all four numbers of its position were finite, but the game never sets the fourth. Both Flyers at the coast had garbage in it. Only x, y and z are checked now.
- **The names of the two shields were swapped.** The game's menu calls id 6 M Shield, which stops shots, and id 7 P Shield, which stops melee hits. Slot 3 carries the M Shield on Pod B. The "P Shield" in the records above this one is the M Shield, and so is the one that W4b launched.
- **Her catch was not loud.** "The line is out" used up the slot for minor news, so "You reeled in: Starfish." was sent silently. A catch of hers no longer shares that slot.
- **The request at low HP came too early after a self-destruct.** 2B lies on the ground for about 10 s after it and can use no item, so the request offered programs only. It now waits until she is up. The repeat of G1 had no hostile left, so this is covered by a test and not by the game.
- Cooldowns measured, uncharged: Laser 11 s, Hammer 10, Blade 20, either shield 21, Decoy 22, Slow 21, Repair 20, Gravity 21, Bomb 12.5. The Scanner has none. Volt was only launched charged, with 15 s, which makes 10 s uncharged.

### Environment

- **GPU fault.** At 07:31:21 UTC the picture froze and the kernel logged `NVRM: Xid 109 … CTX SWITCH TIMEOUT`, as in live pass 1 and in October. Nothing of the mod ran at that moment that had not run for minutes before.
- **Load screen.** Once a key press was missed, the cursor wrapped to the first row, and the next confirm asked whether to load the human's save, with the cursor on No. It was cancelled, nothing was loaded, and the hash of slot 0 is unchanged. Since then every confirm in these menus had its own screenshot.
- **Fishing place.** Flooded City: Coast, from the access point north along the building, past (546, −73, 702), (552, 725) and (570, 795), to the edge of the water at (552, −74, 800). The cast goes along the middle of the camera's view, so tilt the camera down first; a cast that lands beside the water comes straight back. With the keyboard, hold E for a second to sit down; Enter casts and reels in, Escape gets up.

## 2026-12-25: the rule `bullets` and the Bunker (Steam build 26534214)

Two launches of slot 3 as in live pass 2, 13:54 to 14:09, for the two things that changed after it. Logs, recordings and screenshots are in `artifacts/bullets-20261225/`.

| Row | Result | What was seen |
| --- | --- | --- |
| G13 | Pass | Chapter Select 01-05 as 2B. `self_destruct` in 2B's room in the Bunker: the countdown, the explosion, 1 HP, then the two text screens of ending U and the credits. She heard both texts. The game then went on loading and was closed there, so the way back to the title screen was not seen |
| B1 | Pass | The duel with 9S after the choice in 17-09, as A2. In 40 s the gun fired 131 shots at bullets, with up to 15 orange ones within 15 m, and none while there were none or only purple ones |
| B1, picked in the pause menu with Pod B selected | Pass | "Pod A becomes the selected Pod." It was selected within 0.2 s of play resuming |
| END | Pass | No fault line in the native log |

The snapshots do not say which bullets were destroyed. The same duel with and without the rule gives an idea, though each side is one short sample:

| | Rule `bullets` | Gun off |
| --- | --- | --- |
| Seconds of play | 28 | 27 |
| Orange bullets within 15 m, mean while there were any | 6.7 | 10.2 |
| Mean time until a volley was gone | 1.1 s | 1.5 s |
| HP that A2 lost, standing still | 5,123 | 6,288 |
| HP that 9S lost | 9,238 | 0 |

9S lost that HP to shots that missed a bullet, because the bullets come from there.

- **The recovery item was refused at the start of the duel.** A2 came into it with 1,761 HP, and in its first moments `pod_heal` answered that recovery items cannot be used right now. 9S killed A2 four seconds later. In the second duel, a few seconds in, it worked.
- **The fight with Ko-Shi and Ro-Shi (17-08) shows no bullets at level 99.** The boss is down to 2 HP within 20 s.
- **Steam unlocked an achievement,** "Transcendent Being", when ending U was over, because the save has all the others.
- **Black screen.** At the first start Steam's own window opened on the same workspace and took the focus. The game ran on with a black picture. Starting Steam first and moving its window away avoids it.

## 2026-12-25: play session 1 (Steam build 26534214)

The first sessions with a model in Neuro's place in the game itself, 14:28 to 15:11. The [stand-in](#stand-in-for-neuro) played Neuro through an OpenAI-compatible endpoint. The human was a script on a virtual gamepad: it locked on, attacked, dodged now and then, and asked for a heal, a program or another target with fixed lines. So this record says how the mod behaves and nothing about how much fun it is.

Slot 3 was turned into an early character for it: level 16, weapons and Pods at level 1, no chips that help, 16 recovery items, Normal. The bridge ran with `--keep-save-data`. Most of it was the fight against Simone (Chapter Select 04-03, level 15, 31,637 HP). Recordings are in `artifacts/play-session-1/`.

### What went wrong, and what changed

| Seen | Change | Seen again in the game |
| --- | --- | --- |
| Four of her programs ended with "the game did not respond". Three had been pressed within 0.2 s of a hit on 2B, one while another program started. The cooldown had not begun | At first the bridge repeated the press for up to 3 s. That came late and lost every charge. Now the adapter keeps the press until the game launches it (see [native findings](native-findings.md#pod-programs-and-the-table-of-equipped-programs-static-analysis-launches-from-the-changed-table-verified-live-on-2026-12-25)) | Yes, see [below](#the-rest-of-the-day) |
| "The Laser is cooling down, 3 s left.", and then she had to think of it again | A program with at most 10 s left is accepted and waits | M Shield and Hammer waited 9 s and 4 s and fired |
| She said "Shield's queued for the instant the hack finishes" while seven requests had been refused, because 2B was hacking | A program or a recovery item asked for during a hold waits for its end | A Laser asked for in a pause fired when play went on |
| 2B had 446 of 1,770 HP, which is just over a quarter, and the next hit took 1,324 | The request at low HP also comes when another hit like the hardest one of this fight would kill | Yes, at 323 HP after hits of 331 |
| The line about what a program did came up to 19 s late, because fight updates went first | It is told at once and alone | 2 to 3 s after the program |
| "lost 27 HP while the Laser fired": Simone takes no damage from the Laser, and 9S had done it | With the game's own record of a hit that took nothing, the line says "took no HP" | Yes |

### Recovery items and their cooldown

| Attempt | Used | Refused for the cooldown | Under 25% HP | End |
| --- | --- | --- | --- | --- |
| Hard, 1 and 2 | 446 to 1,331 HP | 0 | 0 times | Dead twice, once with 41 s of cooldown left |
| Normal, 1 | 488 to 1,770 HP and 199 to 1,084 HP | 2 | 3 times, 2 of them in the cooldown | Dead once, with 20 s left |
| Normal, 2 | 364 to 806 HP and 323 to 1,650 HP | 2 | 3 times, 1 of them in the cooldown | Dead once, with 39 s left |
| Normal, 3 | 323 to 1,650 HP | 1 | Once before the hacking attacks | Alive |

Three of the four deaths fell into the cooldown.

In all the sessions of that day 10 of 14 deaths did, with 10 to 15 items in stock. The cooldown was then removed.

After Simone's first hacking attack the game closes its own item menus until the end of the fight, and its pause screen shows no menu either. `pod_heal` is refused there like the human's own items. 2B stayed at 1 HP in that part and did not die.

### The rest of the day

15:29 to 18:15, in the same way and with the fixes of the day. Besides Simone: Adam and Eve (05-04), A2 (06-04), a crowd, the Goliath fight in the flight unit (05-02), the flight at the start of the prologue (01-01_1) and 11-01.

| Checked | Result |
| --- | --- |
| A program that a pause, a cutscene or hacking interrupts | It fires when play goes on, at the charge she asked for. After four pauses in one charge it ends with one line. With the bridge killed in the middle of a charge nothing fired, and the human's button worked |
| About 14 programs in fights, and in the last fight against Simone all of hers | Every one went off. During the first 13 s of A2's entrance the game takes neither programs nor Pod switches, and she is told so |
| A Pod switch asked for in a pause | Done 0.1 s after play went on |
| A boss that takes no damage and is alone | The gun keeps shooting, and the line says that it does no damage |
| Items while the game keeps them locked | `pod_heal` says that the game did not allow items, and after 15 s of play it is withdrawn |
| Hacking by Simone | "2B is in a hacking minigame. The Pod waits." within a second, and its end as fast. The fight goes on after it |
| The flight unit in 05-02 | Her gun fired, and so did the missile burst, three times, ready again after 20 s. Boarding, the boss, its health and the landing were told |
| The program kit | Hammer, Volt, P Shield, Slow and Bomb went off one after the other |
| The Scanner | It searched for 19.9 s and stopped by itself |
| An ordinary dodge | Not counted as a perfect one, also with a hostile 1 to 2 m away |

| Seen | Change | Seen again in the game |
| --- | --- | --- |
| "More hostiles: Simone", because the game puts a new creature in her place. The model concluded "Two Simones now" | It counts as the same boss | On the recording |
| The missile burst "is cooling down" in the prologue, where nobody had fired it | "not ready", because the story can lock it too | Yes |
| "Firing the Missile burst from Pod . Pod  becomes the selected Pod." | "Firing the Missile burst." | Not yet |
| "2B left the flight unit" in the Bunker, after a death in the prologue | Not told after a death | Not yet |
| "Vedal destroyed 4 Flyer", which her gun had shot from the flight unit | Hers while she has the guns | Yes, 11 Flyers in the prologue |
| Lines about the human pressing her Pod buttons | Taken out again | |

### Environment

**GPU fault.** Until 15:11 the picture froze three times with `NVRM: Xid 109 … CTX SWITCH TIMEOUT`, after about 5, 5 and 14 minutes of play. The game reports a pause for the 5 s before the kernel's line. In those 5 s and the 2 s before them the mod had pressed nothing. NVIDIA's [issue 1409](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1409) describes the same fault with driver 615 and traces it to `VK_NV_raw_access_chains`. Setting `DXVK_CONFIG="dxvk.enableNvRawAccessChains=False"` did not end it here, and neither did turning off `dxvk.enableDescriptorHeap` as well. Whether DXVK had read those two settings was not checked in these runs; a later freeze had them confirmed in the log, see [below](#the-gpu-freeze-on-linux-xid-109). DXVK ignores the variable without a message when it is longer than 260 characters; `DXVK_CONFIG_FILE` with a path such as `Z:\home\…\dxvk.conf` works, and the log then says "Effective configuration".

## The GPU freeze on Linux (Xid 109)

As of 25 December 2026, 18:00 local time. The kernel logs `NVRM: Xid … 109 … NieRAutomata.ex … CTX SWITCH TIMEOUT`, and the game waits forever in `Present`. All of it is from one machine: RTX 3070, NVIDIA's open kernel modules, Hyprland.

### Observed here

The kernel log has 17 of these freezes since 26 September. Four are from 26 September (driver 610.57.04, Proton 10.0). The table has the others. "Minutes" runs from each launch to the freeze or the end, menus included, taken from Steam's process log.

| DXVK | Proton | Driver | Launches | Minutes | Freezes |
| --- | --- | --- | --- | --- | --- |
| 2.6.2-23 | 10.0-4b | 610.57.04 (11 October) | 25 | 139 | 3 |
| 2.6.2-23 | 10.0-4b | 615.78.08 (22 and 24 October) | 7 | 69 | 3 |
| 3.1.1-97 | Experimental | 615.78.08 (24 October) | 1 | 64 | 1 |
| 3.2.1-11 | Experimental | 615.78.08 (25 December) | 26 | 194 | 6 |
| 3.1.1-66, copied from Proton Hotfix | Experimental | 615.78.08 (25 December) | 14 | 144 | 0 |

- **DXVK 3.1.1-66 looks better on this card.** With 3.2.1 there was one freeze in about 32 minutes. At that rate, 144 minutes without one happen by chance about one time in 90. The fights differed, so this is no strict comparison, and the build 3.1.1-97, 31 commits later, did freeze once in 64 minutes. Its version is inferred: the Proton Experimental tags before and after that day (14 and 27 October) both carry it.
- **The adapter is not needed for it.** The run of 11 October [without the adapter](#freezes-are-environmental-ab-without-the-adapter) froze as well. By its time and the missing recording it is the launch of 14:07, and the kernel has an Xid 109 for it at 14:15:32. A run without the adapter has not been made on build 26534214.
- **Four suspected DXVK features are not needed for it.** The freeze of 15:25:09 on 25 December had a configuration file, and DXVK's log confirms that raw access chains, the descriptor heap, the graphics pipeline library and present timing were off. DXVK then reported "Timeout occured, GPU likely hung" and `VK_ERROR_DEVICE_LOST`.
- DXVK 2.6.2 under Proton Experimental stopped at a white window at the start, so that combination says nothing about the freeze.

### What the adapter does near the renderer

From the source: the adapter does not import or call Direct3D, DXGI or Vulkan, and it holds no device or swap chain. Its "render" hook is on the game's function that lays out text. It calls the original first and then copies the string. The screen line goes through the game's own message window, in the UI step, like a radio line of the game. The only frame timing is a clock that stops the line-of-sight rays after 0.3 ms. The adapter can still change what the game draws, such as more Pod fire, so an influence on how often it freezes is not ruled out.

### Reported by others

- **The same error, many games.** NVIDIA's tracker has it for cards from the RTX 20 to the RTX 50 series and drivers from 580 to 620, for example [Deadlock](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1409), [Fortnite and Halo Infinite](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1628) and [Forza Horizon 6](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1146). The number only says that the card stopped answering, so these can have different causes.
- **This game.** In [DXVK issue 6067](https://github.com/doitsujin/dxvk/issues/6067) a player with an RTX 5060 has it in NieR:Automata; `__GL_SHADER_DISK_CACHE=0` helped there. The issue is about the descriptor heap on RTX 50 cards, which [DXVK 3.2.1](https://github.com/doitsujin/dxvk/releases/tag/v3.2.1) turns off on them. The RTX 3070 is an older generation, and it froze with the heap off. A search of Proton's issues for the error found none about this game. The newest 40 [ProtonDB](https://www.protondb.com/app/524220) reports have no such freeze on NVIDIA drivers 535 to 595; the one report with driver 615 (RTX 4070 Ti SUPER) mentions none either.
- **Driver 580.** In issue 1628 one player had the error in Halo Infinite on an RTX 3060, the same generation as the RTX 3070, with 610.43.03 and 620.85.02 and not with 580.196.07. Another had three hangs in 15 minutes of Fortnite with 620.73.04 and none in 80 minutes with 580.196.07. In issue 1146 580.196.11 did not help with Forza Horizon 6.
- **Newer drivers.** 620.85.02 still has reports of the error. NVIDIA's notes for it say only "Minor bug fixes and improvements".

### DXVK in each Proton version

| Proton | DXVK |
| --- | --- |
| 10.0-4b | 2.6.2-23 |
| 11.0-3 | 2.7.1-504, from a support branch of its own |
| Hotfix of 7 October | 3.1.1-66 |
| Experimental of 8 October | 3.1.1-67 |
| Experimental of 14 and 27 October | 3.1.1-97 |
| Experimental of 12 November | 3.1.1-209 |
| Experimental of 3 December | 3.1.1-240 |
| Experimental of 21 December | 3.2.1-11 |

Between 3.1.1-66 and 3.2.1-11 DXVK reworked how it submits work to the card, turned present timing on by default, merged overlapping buffer loads ([pull request 5958](https://github.com/doitsujin/dxvk/pull/5958), which ended the hang in Deadlock) and began to use `VK_NV_framebuffer_mixed_samples`, which has no switch in the configuration.

### Not known

The likeliest reading is a fault between this game and the NVIDIA driver that some DXVK builds hit less often or not at all. That is a guess: no driver outside 610 and 615 was tried, and neither was another card. Two tests would narrow it down:

1. **Which command hangs.** Start the game with `DXVK_DEBUG=hang` and `DXVK_LOG_PATH`. After a freeze, `NieRAutomata_d3d11.log` lists the last commands between "Potential hang region BEGIN" and "END". The same shader in two freezes would point at one effect of the game.
2. **The driver.** Play at least 100 minutes with driver 580 and an unchanged Proton Experimental.
