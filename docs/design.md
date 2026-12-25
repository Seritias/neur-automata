# Design

```
NieR:Automata ── dinput8.dll ──TCP 127.0.0.1:9877── neur-automata bridge ──WebSocket── Neuro (or Randy/Gary)
                 (native/)      JSON lines           (src/neur_automata/)              NEURO_SDK_WS_URL
```

The native adapter knows game memory and nothing about Neuro. The bridge knows Neuro and nothing about memory. They exchange newline-delimited JSON:

- **Snapshot** (adapter → bridge, every 100 ms). It carries the mode (`world`, `menu`, `paused`, `loading`, …), player HP, up to 128 nearby creatures with exact HP, measured aggression, the human's lock-on target, objective, new dialogue lines, capabilities and Pod feedback. See `src/neur_automata/models.py`. A frame stays under 64 KiB: dialogue takes what the other fields leave, newest lines first.
- **Control** (bridge → adapter, every 100 ms). It carries `takeover`, `fire`, an optional target handle and a program nonce. Each control is a lease of at most one second. If the bridge stops sending, the adapter hands the Pod back to the human within a second. A disconnect hands it back immediately.

### Snapshot protocol

Both frames carry `protocol`, which is 5. The number is in `native/protocol.hpp` and `src/neur_automata/models.py`, and it changes whenever a field is added, removed or read differently.

The adapter sends the fields below, which are recorded but not yet used in anything Neuro is told. `null` means that the adapter could not read the value, or read one the game never uses. The table names the few that are left out at their usual value to keep the frame small.

| Field | Meaning and unit | Unknown | Live pass 1 |
| --- | --- | --- | --- |
| `pods` | One row for each Pod the player owns: `pod` is `A`, `B` or `C`. The active one is in `pod`. | `null` | Confirmed with all three Pods. A save with fewer was not tried. |
| `pods[].program` | Name of the equipped program, `""` for none | `null` | Confirmed |
| `pods[].cooldown_left` | Seconds until the program can fire again, rounded up to 0.1; 0 when it can | `null` | Confirmed |
| `pods[].charge` | Charge level the program has reached while the button is held, 0 to 2. Left out at 0. | `null` | Confirmed |
| `recovery_by_size` | Number of `small`, `medium`, `large` and `full` recovery items. `recovery_items` stays their sum. | `null` for both | Confirmed |
| `enemies[].taunt_left` | Seconds left of a taunt, rounded up to 0.1. Left out at 0, which means not taunted. | `null`, and always for animals | Confirmed for machines |
| `enemies[].taunt_multiplier` | Factor on the damage a taunted enemy deals and takes. Sent only during a taunt. | left out | Confirmed at 1.5; the Taunt Up chip was not tried |
| `player_action` | `self_destruct` (the countdown, which can be cancelled), `self_destruct_final` (it cannot), `pat`, `berserk`, or `""` for anything else | `null` | Both self-destruct values confirmed. `pat` and `berserk` come from reading the code. |
| `difficulty` | `easy`, `normal`, `hard` or `very_hard` | `null` | `normal` and `hard` confirmed, the other two from reading the code |
| `self_destruct_enabled` | The game's own self-destruct setting. It binds 2B and 9S; A2 can always start berserk mode. | `null` | Confirmed on and off; the exception for A2 comes from reading the code |
| `choice` | The dialogue choice on screen | `null`, also when no choice is open | Confirmed with a two-option choice |
| `choice.menu` | Number that goes up with each menu, so a repeated question is a new one | never | The counter is the adapter's own |
| `choice.options` | Option texts in order, at most nine of at most 240 bytes | `[]` | The text hook was already in use; this list has not run in the game |
| `choice.cursor` | Index of the highlighted option | `null`, also until the human first moves the cursor | Confirmed |
| `choice.confirm_delay` | Seconds until the game accepts a confirm, rounded up to 0.1 | `null` | Confirmed |

"Confirmed" is about the memory read, which the probe made in live pass 1. The snapshot fields themselves have not yet been sent by a running game.

An adapter that speaks another protocol gets no control. The bridge logs one error that names both protocols and says to run `neur-automata install`, and keeps the connection open without reading it, so the adapter does not reconnect every second. `neur-automata doctor` reads the protocol out of the installed DLL and reports the same without the game. It also reports a DLL that speaks the right protocol but is not the one this version ships, and so does the bridge at its start.

## Bridge modules

| Module | Role |
| --- | --- |
| `gateway.py` | The one adapter connection; validates snapshots, drops stale sessions and refuses an adapter of another protocol. |
| `world.py` | Creature rules, friendly per-scene IDs (`small-stubby-2`), and `WorldTracker`, which turns successive snapshots into events. |
| `controller.py` | Neuro's target, whether her gun is on, and her program request; chooses the enemy and produces each Control. |
| `context.py` | `Narrator`: the intro, batched event messages, the status report and game text nobody speaks. |
| `speech.py` | `Speech`: spoken game dialogue as `speech/started` and `speech/ended`, one pair per line. |
| `force_scheduler.py` | When to send the one `actions/force`, the rescue request. |
| `neuro_text.py`, `data/neuro_text.toml` | Every string the bridge itself sends to Neuro, and the loader that fills in its placeholders. The other modules hold only the keys. |
| `neuro.py` | SDK protocol: startup, stable registration, action results, reconnects; ties the rest together. |
| `recording.py`, `review.py` | Session recording and reports. |
| `install.py`, `steam.py` | Game discovery and adapter installation. |

## Target and fire

Two settings drive the gun. `pod_target` sets what it aims at: a rule (`attackers`, `locked`, `nearest`, `weakest`) or one enemy. `pod_fire` switches it on or off. Both last for the bridge's lifetime. A new bridge starts with the gun off and the rule `nearest`. Some things suspend firing without changing either:
- non-gameplay modes (pause, menus, conversations, loading, hacking)
- the human's override key (F8 by default)
- Neuro being disconnected

**Flight.** In a flight-unit shooting section the same switch runs the flight unit's gun (the Pod's fire button, held bit `0x40`), and `pod_program` fires its missile burst, 32 missiles in all directions (the program button). The human steers and melees. The unit fires where the human steers it, so one enemy is refused by `pod_target` and by `pod_engage`, and the light is off. The ownership rules below are unchanged. Hostiles are reported to 200 m in flight instead of 80 m. A flight fight is narrated and tracked like one on foot: "Combat!", reinforcements, boss health, kills and "Combat over", with the same loud rules. Boarding and landing start the creature picture afresh without a word, so the ground fight neither ends nor counts its rows as kills. The combat-over tally leaves out "while your Pod was shooting them", since the unit fires where the human steers. Not yet verified in the game.

Neuro owns Pod fire from the moment she connects: the bridge claims the fire button at once, so the human's fire button does nothing and the Pod is silent until she switches the gun on. The human always keeps the program button, except during the moment Neuro's own program press is in flight. F8 hands everything back to the human.

One enemy picked with `pod_target` sits on top of the rule. It is given by its ID or by its name; a name that fits several enemies takes the nearest, and the result says which. While that enemy can't be hit, the rule applies. It stops being the target when it is destroyed, has been missing for 2 s, or becomes peaceful. Neuro is then told that the rule applies again. Setting a rule also drops it. With the gun off, the target goes to the adapter only while a program she requested is queued or sent, which is what the Laser is bound to. A target the adapter no longer lists ends the whole lease, and the human's fire button would then work until the next control. An ID is shown only for a creature that `pod_target` or `pod_engage` accepts at that moment, and Randy's list of targets holds the same ones.

**Allies.** Machines fighting for the player (9S's ally hack, story allies, the machine 9S remote-controls) are reported as allies. Nothing targets them: not the rules, `locked`, one enemy picked with `pod_target`, or `pod_engage`. While 9S remote-controls a machine, the Pod rests as it does during hacking. In flight, by contrast, Neuro runs the flight unit's guns.

**Eligibility.** The rules aim only at creatures that are positively aggressive, unclassified creatures that are already damaged (a fight has started), or unclassified machines whose AI is engaged and targeting the android. Every machine's AI target defaults to the player, even while it idles or is passive, so the target counts only once the AI has left its idle mode. `locked` additionally accepts the human's locked target unless it is positively peaceful. `pod_engage` (opt-in) can target anything. Passive machines are never shot automatically. Many of NieR's machines are peaceful and story-relevant.

**Aim.**
- **Pod A (gun):** the adapter redirects new bullets toward the target's lock-on point, so Neuro and the human can shoot different enemies. This is verified in the game.
- **Pod C (missiles):** the same redirect is applied. This is verified in the game.
- **Pod B (beam):** turning the Pod made the beam curl away, so the adapter instead rewrites the beam's end point inside the laser's own update. It points at Neuro's target and ends 2 m past it. The game's smoothing and hit test then follow. This is verified in the game: the beam hit a Moose beside A2 while A2 faced a wall.
- **Enemy shots (experimental, opt-in):** with `enable_intercept`, the gun on and the target `attackers`, the Pod also shoots down enemy shots heading at the android. Every 100 ms the adapter lists enemy shots that the gun can destroy and that will pass within 1.5 m of the android within 90 frames. When a new Pod A bullet spawns, it is sent to where the soonest unclaimed shot will be, and that shot is claimed until the bullet should arrive. Purple shots, which Pod fire cannot destroy, are counted but never targeted. The adapter also reports which machine fired most of the shots heading at the android. It follows each shot's shooter (`+da0`) up to the machine, the same way the last hitter is found. Neuro hears when a barrage starts (see below) and, when combat ends, how many shots her Pod fired at enemy fire. Not yet verified in the game.
- **Without independent aim** (the aim hooks are unavailable), firing follows the human's aim and fires only while hostiles are near.
- **Line of sight.** The adapter casts the game's own bullet-collision ray from the Pod to each candidate's aim point and reports `visible`. The rules, one picked enemy and engage skip creatures out of sight. Verified in the game on 2026-10-22.
- **Unreachable targets.** If the line-of-sight ray is unavailable (its code does not match this build), line of sight is not measured. Either way, if the Pod fires at a target for 8 s without hurting it (a machine on a lower level, behind a wall), Neuro is told, and the rules skip that target for 20 s.

## What Neuro hears

- **On every connection:** an introduction of her role and actions, because a restarted backend starts a fresh model. After a reconnect it ends with her gun setting, if she has changed it from the start.
- **Events,** batched over 1.5 s, or sent immediately when urgent: combat started (with up to six hostiles), reinforcements, kills (noting which were her targets), her picked enemy gone, combat over (with a kill tally), 2B hurt (50%) or in danger (25%), 2B fallen, objective, F8 taken/returned, Pod switches, program results, the program ready again. The big moments are sent with `silent: false` so she may react:
  - danger and death
  - F8
  - fights with four or more hostiles or a boss-sized enemy
  - boss kills
  - a barrage of enemy shots, with interception installed (see below)
  - "The Pod's Laser is ready again." (in the flight unit, "The flight unit's Missile burst is ready again."), once per cooldown seen in play. It is sent only while hostiles are in range, and only while she could use the program: not while the human has the Pod, and not for a Laser that has no enemy to aim at or a Pod that cannot aim independently. A dip in readiness shorter than 3 s is not a cooldown and is ignored. The program found ready on first sight, or after a load or a gap in observation, is not news.
- **Quests and levels:** "Quest accepted: Jean-Paul's Pod.", "Quest updated: …", "Quest complete: …", "Quest reported: …", and "2B reached level 28." when the same character levels up in place.
- **Moments:** the human's perfect dodges, at most one mention per 20 s. The status report and the rescue request name the nearest access point for saving.
- **Fast travel:** "2B fast travelled to Resistance Camp." once the load ends, with the access point's name from the game. No "entered" line follows for the same arrival.
- **Kill credit:** a kill says whose blow finished it, from the game's own last-hit record: "(your shot finished it)" when a bullet the adapter sent for Neuro, or the Pod beam under her lease, landed it, and "(your target; Vedal finished it)" when the human finished her target.
- **What counts as a kill:** a row with no HP left, or the game's kill record for it, is a kill at once. A row that only vanishes is held for 2 s and dropped quietly if it comes back with the same ID. Then it counts as destroyed when it was within 50 m and damaged (or within 30 m), but only if it was last seen in ordinary play: a cutscene or a load removes creatures it did not kill. A boss that vanishes at 10% HP or less counts at any distance, since its root can stand far off. While the game is paused or in a menu, tracking stands still: rows that drop out of a paused frame are not missing, and the calm that ends a fight does not count down.
- **Pickups:** "obtained" popups (items, chips, money) collect into one quiet line at most every 20 s, such as "2B picked up: Iron Ore x2, 30 G."
- **Navigation and hits:** an objective line says where its marker is from the human's view ("Objective: Find 9S (about 120 m ahead to the left)"), in announcements, the status report and the rescue request; the camera axes are verified in the game. "Hurt", "in danger" and "fallen" name the enemy that landed the last hit, when it was within the last 3 s.
- **Barrages (with `--intercept`, not yet verified in the game):** a barrage starts when 3 or more shots that the Pod can destroy have been heading at the android for 0.3 s. It ends after 3 s without one. A barrage is said once, at once and loud, and at most every 30 s, only during a fight on foot while the Pod can intercept and the human has not taken it. The line names the machine that fired most of the shots, if its row is in the snapshot, and counts the purple shots among them: "Goliath Tank [goliath-tank-1] is firing a barrage at 2B: 12 shots incoming, 4 your Pod can't stop. With the gun on and the target attackers, your Pod shoots down the rest." If the shooter is unknown, the line starts "Enemy fire is heading at 2B". With the gun on, the target `attackers` and no enemy picked, the line ends "Your Pod is shooting down the rest." (or "shooting them down"). Purple shots alone are never a barrage, because the Pod can't stop them and the human sees them coming anyway.
- **Spoken dialogue:** a line with a speaker goes to Neuro as a speech message, not as context: `speech/started` with the speaker, the bare line, `reply: "maybe"` and an estimated duration when the bridge first sees it, and `speech/ended` when it is over. While a line is open she does not start talking. The snapshot does not say whether a line has a voice, so every line with a speaker counts as spoken: radio and banter (`say-`), conversations (`npc-`), cutscene subtitles (`sub-`) and Pod talk (`pod-`). The adapter keeps a line in the snapshot for minutes and gives no sign of its end, so the bridge ends a line at the first of: the next spoken line in the same game window (the prefix of its ID), the game leaving the mode the line started in (a conversation closed, a cutscene ended or skipped, a pause), the line leaving the snapshot, the game closing, or the estimate running out. The estimate is 1 s plus 65 ms per character, at most 30 s, taken from how soon radio lines follow each other in the recordings. A line's ID is the adapter's session plus its line number, so the same text spoken again has a new ID. A line she was told about is not repeated when Neuro reconnects; the connection closing ends an open line on her side. The adapter's session is new for each of its own connections, so a line it still holds when it reconnects to the bridge is reported again, as it was before speech messages. A line whose speaker arrives after it already went out as context is not also sent as speech.
- **Text nobody speaks:** lines without a speaker (captions, titles, sound-novel text, a speaker code the bridge cannot name) stay context messages under "Game dialogue:", deduplicated, grouped over 5 s with their own size budget and retained until a send succeeds. When the player confirms a dialogue choice, the option they picked rides the same stream as `2B chose: "Help her recover her memories."` (the adapter marks it `choice`; the other options are not sent). See [native findings](native-findings.md#dialogue-choices-static-analysis-verified-live-on-2026-12-25).
- **Peaceful creatures:** mentioned only when `--provoke` lets her act on them.

Exact HP is included, and positions are not. Rows also carry the enemy's level, whether the game shows its boss bar for it, and whether it currently takes no damage (a shield or scripted phase); the rules aim at shielded enemies last. The status report and the rescue request add the android's level and recovery-item count. A boss counts as notable whatever its HP. IDs are friendly aliases scoped to the current scene. Aliases are never reused, and native handles are accepted too. Loosely typed IDs work ("Small Stubby 2", the full label), and a bare kind such as "moose" takes the nearest one in range.

## Decisions

Neuro acts when she chooses to; the bridge asks for a decision in one case only. If the android drops to critical health while a support program (Repair or a shield) is ready, she gets a medium-priority `actions/force` that offers `pod_program` and `pod_stand_by`. It is dropped if the program was used or swapped, or the human holds the Pod, by the time it can be sent, and if it cannot be sent within 10 s. It keeps 2 s clear of her last action and of the last request, and it can't be sent while an earlier request is still unanswered. A request stays open until a decision succeeds (`pod_target`, `pod_fire`, `pod_program`, `pod_engage` or `pod_stand_by`; `pod_status` and `pod_light` don't count), the game closes or the connection drops, because a backend queues a second force behind an open one and answers both, late.

`pod_stand_by` is always registered and does nothing, so that a request can be answered with "no".

If the bridge hits an unexpected error, it logs it, hands the Pod back and reconnects. It never exits mid-stream.

## Native adapter

`native/dinput8.cpp` proxies the system `dinput8.dll`. At start it does the following:
1. It waits until the game's code is readable in memory (some builds are encrypted on disk by SteamStub).
2. It picks the address table for the exact build (PE timestamp and image size), or stays inactive when there is none.
3. It locates the entity list and `ProcessButtons` by signature. Pod input is injected only when the game's own state flags show normal gameplay or a flight-unit shooting section (no pause, cutscene, hacking, loading or game over) and the game itself would allow Pod fire. Those flags are re-read on every input frame.
4. It installs MinHook hooks:
   - input, to inject Pod fire and program presses under a lease
   - the Pod aim setters
   - the bullet update, to redirect Pod A gun and Pod C missile bullets
   - UI text and subtitles, for dialogue capture
   - the dialogue window's choice-confirm check, for the option the player picked
   - the R010 Laser update and its aim copies (other programs only need the input hook)
5. It connects to the bridge.

All memory reads use `ReadProcessMemory` on the game's own process, so a bad pointer fails a read instead of crashing the game. Offsets and evidence for this build are in [native findings](native-findings.md).

## Example: what Neuro received in a live session

Excerpt from the 2026-10-11 live pass ([testing](testing.md)), from before `pod_target`, `pod_fire` and `pod_status`: the gun then had `pod_order` and `pod_focus`, and a combat status was sent during fights. Actions were injected through Randy. "(loud)" marks context sent with `silent: false`. The pass also predates speech messages: 9S's line would now arrive as `speech/started`.

```text
CONTEXT  The game is running: Vedal is playing 2B in City Ruins (1663/1663 HP).
         Objective: Board the flight units.
ACTION   pod_order {"order":"nearest"}
RESULT   Standing order: nearest. The Pod shoots the nearest hostile.
CONTEXT  (loud) Vedal took manual control of the Pod (F8). Your orders are paused until they hand it back.
CONTEXT  Game dialogue:
         9S: "You want to adjust my combat style?"
CONTEXT  (loud) Vedal handed the Pod back to you. Resuming your order: nearest.
CONTEXT  Not hostile nearby (pod_engage could provoke them):
         - Moose [moose-4]: 2511/2511 HP, 39 m, animal, calm
ACTION   pod_engage {"target":"moose-4"}
RESULT   Focusing Moose [moose-4]. When it is gone the Pod returns to your standing order (nearest).
         Attacking it may start a fight.
CONTEXT  Combat! 1 hostile near 2B (1663/1663 HP):
         - Moose [moose-4]: 2502/2511 HP, 63 m, your target
         Your Pod order: nearest, focusing Moose [moose-4].
ACTION   pod_program {}
RESULT   Laser queued at Moose [moose-4].
CONTEXT  Laser fired at Moose [moose-4].
CONTEXT  Combat status. 2B: 1159/1663 HP.
         Hostiles:
         - Moose [moose-4]: 1332/2511 HP, 6 m, your target
         Your Pod order: nearest, focusing Moose [moose-4].
         Pod program: Laser, ready.
CONTEXT  2B is hurt: 751/1663 HP.
CONTEXT  Laser fired at Moose [moose-4].
         Your focus target Moose [moose-4] was destroyed. Back to your standing order: nearest.
CONTEXT  Combat over. 2B: 785/1663 HP. 1 hostile destroyed, 1 of them while your Pod was shooting them.
```
