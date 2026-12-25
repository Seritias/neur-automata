# Recording a playthrough

The game launcher records automatically:

```bash
.venv/bin/python scripts/play_randy.py --human Vedal
```

For Gary, start its local server, then use the same options with `scripts/play_gary.py`. See [Gary setup](gary.md). The launcher prints a directory such as `artifacts/native-gary-20260927T180000Z-12345`. Keep that **whole directory** when asking for an investigation. It contains game text and any notes you add; it stays local unless you share it.

After closing the game, the launcher stops its own services and creates `report.md` and `report.json`. Closing Gary disconnects the bridge and releases Pod control, but the bridge keeps recording game observations and attempts to reconnect. Ctrl+C stops the integration and finishes the recording; it leaves the game running. When attaching with `--no-game`, use Ctrl+C when you finish.

Add a note from another terminal when something looks wrong:

```bash
.venv/bin/neur-automata mark artifacts/native-gary-YOUR-SESSION "9S spoke near the camp; I didn't see that line in Gary"
```

The note records the current UTC time. Include “about 30 seconds ago” if you add it after the event. Notes do not affect gameplay. Regenerate the report during or after a session with:

```bash
.venv/bin/neur-automata review artifacts/native-gary-YOUR-SESSION
```

For a separately managed Neuro-compatible endpoint:

```bash
.venv/bin/neur-automata bridge --url ws://127.0.0.1:8000 --record-dir artifacts/my-playthrough --keep-save-data
```

Use a new directory each time. This direct bridge command records protocol traffic, but only the game launcher adds installed-file fingerprints and captures native/child process logs.

## What the bundle contains

| File | Evidence |
| --- | --- |
| `recording/events-*.jsonl` | Every validated game snapshot received, native observations, connection changes, exact outgoing SDK messages, incoming actions, decisions, control attempts and send outcomes |
| `recording/status.json` | Recording limits, segment ranges, written/dropped counts and final status |
| `session.json` | Backend, options, timestamps, source/native DLL/config/catalog/executable fingerprints |
| `native.log` | A bounded slice of the native log starting at this launcher run |
| `bridge.log`, `randy.log`, `game.log` | Bounded process diagnostics; `randy.log` is empty for externally managed Gary |
| `auxiliary-status.json`, `result.json` | Auxiliary log omissions/errors, launcher outcome and game identity |
| `markers.jsonl` | Your timestamped notes, if any |
| `report.md`, `report.json` | Neuro's use of recovery items, the times under 25% HP and the deaths with the items in stock, timeline, action/control/program evidence, dialogue forwarding gaps, unknown creature labels, raw UI candidates and coverage warnings |

Snapshot records include exact HP, creature identity/aggression/targetability, human target, objective, available controls, and native Pod feedback. Once per second, native diagnostic events add player position, mode predicate inputs, source permission words, installed hooks, selected Pod state, missing catalog entries and read/loss counters. These samples are taken after the referenced snapshot, not atomically with it.

Raw UI observations include hooked text our dialogue filters do not recognize, its caller RVA and promotion outcome. Caller RVAs differ between game builds; the hash of `NieRAutomata.exe` in `session.json` tells which build a launcher recording came from. Subtitle selection failures are recorded separately. This lets us investigate a new dialogue channel or a mistaken mode decision without feeding diagnostic noise into Neuro's limited context. Unknown UI text includes menus and HUD labels: it is a candidate for inspection, not automatically missing narrative.

## Reading the evidence correctly

Every event has UTC time and Python monotonic time. Snapshot session/sequence and controller revision link decisions to game state. Successful context sends retain dialogue IDs, and each `speech/started` that went out retains the ID of its line (`speech_delivery`). Program nonces link a program request to native feedback. Native events additionally carry process ID, native sequence and game tick time; native and Python monotonic clocks are different.

`out` means the WebSocket send completed. It does **not** establish that Gary/Neuro processed the message. `control` means the TCP writer drained, not that the game applied the command. Firing counters and program feedback provide separate observations; HP loss by itself cannot identify who caused the damage. The report retains these distinctions.

Native recording sees only the installed hooks and sampled fields. It cannot guarantee capture of every visible subtitle, spoken line, quest event or NPC, and cannot reconstruct a bridge outage. Repeated UI text is coalesced within two seconds; native observation traffic is limited to 8 KiB/s, with reserved queue space for promoted story events. Overflow, failed reads and discarded observations have counters. A report without a clean close, with drops, or with incomplete auxiliary logs says so.

## Replaying a recording

`replay` runs a recording through the bridge in your checkout, with no game and no Neuro connection:

```bash
.venv/bin/neur-automata replay artifacts/native-gary-YOUR-SESSION --out /tmp/before
```

It prints a table and writes three files to `--out` (default: `replay/` inside the session directory), overwriting earlier results:

| File | Content |
| --- | --- |
| `messages.jsonl` | Every message Neuro would have received, with its time in seconds from the start of the recording |
| `metrics.json` | Characters by message type, loud messages, forces by kind, messages in each fight, and the windows in which each action was available |
| `metrics.md` | The printed table |

The same recording and code always give the same files, so `diff` on two `messages.jsonl` files shows what a change does to Neuro's text. The "Recording" columns measure what the recorded bridge sent, with the same definitions.

How it works:

- The live `NeuroSession` handles the recorded snapshots, native events and connections on a virtual clock. It ticks when the recorded bridge ticked (`control_attempt`), and every 0.1 s while no fresh game state arrives.
- Neuro's recorded actions are injected at their recorded times, because the recorded game state already shows what the Pod did on them. The summary counts the actions that the current bridge answers differently, and `metrics.json` lists them. `--drop-actions` leaves them out. The gun then stays off, and an unanswered force holds back the later ones.
- Recordings made before `pod_target` and `pod_fire` are translated, by the table at the top of `replay.py`: `pod_order hold` becomes `pod_fire` off, another `pod_order` becomes `pod_target` with the rule `locked`, `pod_focus` becomes `pod_target` with that enemy, and `pod_scan` becomes `pod_status`. A `pod_target` with one of the removed rules `attackers`, `nearest` and `weakest` is replayed with `locked`. The summary counts the recorded actions, how many of them were translated, and the actions injected.
- The type of a context message is the key of the entry in `neuro_text.toml` that its first line came from, without the "context." in front, so a new entry gets its own row by itself. The bridge records the key in `context_delivery`, and the kind of each force in `force_delivery`. Recordings from before that are sorted by their first words. A message can hold several lines, and the first one decides.
- "Context characters a minute" counts context messages only. Text that reaches Neuro another way has its own rows: the state and query of each force, the message of each action result, and the description of each action every time it is registered. Moving text from a context message into one of these does not make the total smaller.
- Spoken dialogue is sent as speech messages. "Speech characters a minute" counts the speaker and the text of each `speech/started`, and "Context and speech characters a minute" is the sum that the plan's budget is about. "Spoken lines never ended" counts `speech/started` messages without a `speech/ended`; a line is left that way only when Neuro's connection closes while it is open, which ends it on her side.
- In the table by message type, "story dialogue" is the spoken lines plus the context messages for game text nobody speaks, so a recording from before the speech messages compares with its replay. In `metrics.json` the two stay apart, under `speech` and `context.by_type`.
- "Messages per fight" leaves out story dialogue, which `metrics.json` counts separately. A fight includes the 2 seconds after it ends, when its last message goes out.

A replay cannot show how the game or Neuro would have reacted to a change. A recording of protocol 4 to 7 is read as protocol 8, and its dialogue choices stay the human's. For protocol 4 and 5 the replay ignores that the human could take the Pod with F8 then, and says in how many snapshots they had it. The output names snapshot fields that the recording predates, events the recorder dropped, and metrics the recording cannot support.

## Storage and performance

JSON encoding and disk writes run on a bounded writer thread. The default recording cap is **4 GiB**, enough for a stream of eight hours, in roughly **16 MiB** segments; auxiliary logs have separate smaller caps. Recordings so far took 2 to 5 MiB a minute. `--record-max-mib` changes the cap. At the cap, earlier data is retained, the launcher warns, and gameplay continues; subsequent observations are not recorded. Existing sessions are never automatically deleted, so disk use across sessions still accumulates.

The launcher reports disk failures; a sudden crash may leave a partial final line, which review skips and counts. Reports can be regenerated from complete lines. No screenshots, audio, video, save files, provider keys or environment dumps are collected by this recorder. Gary's own model configuration and internal reasoning are managed by Gary; record a note naming your chosen engine/model if useful for a test.

`--trace FILE` writes the same events to one file for short diagnostic scripts. It has no segments and no `status.json`, so use `--record-dir` or `--record` for playthroughs. `--record-max-mib` caps it too.
