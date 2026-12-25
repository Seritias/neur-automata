# Design

```
NieR:Automata ── dinput8.dll ──TCP 127.0.0.1:9877── neur-automata bridge ──WebSocket── Neuro (or Randy/Gary)
                 (native/)      JSON lines           (src/neur_automata/)              NEURO_SDK_WS_URL
```

The native adapter knows game memory and nothing about Neuro. The bridge knows Neuro and nothing about memory. They exchange newline-delimited JSON:

- **Snapshot** (adapter → bridge, every 100 ms). It carries the mode (`world`, `menu`, `paused`, `loading`, …), player HP, up to 128 nearby creatures with exact HP, measured aggression, the human's lock-on target, objective, new dialogue lines, capabilities and Pod feedback. See `src/neur_automata/models.py`. A frame stays under 64 KiB: dialogue takes what the other fields leave, newest lines first.
- **Control** (bridge → adapter, every 100 ms). It carries `takeover`, `fire`, an optional target handle, the requests for a program, for a Pod switch (see [programs and Pods](#programs-and-pods)) and for a recovery item (see [recovery items](#recovery-items)), the ones for a [taunt](#the-taunt) and for reeling in a fishing line (see [fishing](#fishing)), and a line for the human's screen (see [what the human sees](#what-the-human-sees)) and for a [self-destruct](#self-destruct). Each control is a lease of at most one second, and while it runs the human's Pod buttons do nothing (see [the lease](#the-lease)). If the bridge stops sending, the lease runs out within a second. A disconnect ends it immediately.

### Snapshot protocol

Both frames carry `protocol`, which is 8. The number is in `native/protocol.hpp` and `src/neur_automata/models.py`, and it changes whenever one side would misread the other. A new snapshot field that the bridge can do without keeps the number: it has a default in `models.py`, and an older adapter that does not send it goes on working. The other way round, a bridge refuses fields it does not know, so the DLL must not be newer than the bridge.

The adapter sends the fields below. Those about the Pods, her programs, the taunt, the recovery items and fishing decide her actions and what she is told about them, those about the choice decide `choose`, and a `pat` in `player_action` and the presses in `lost_presses` are told to her; the others are recorded but not yet used in anything she is told. `null` means that the adapter could not read the value, or read one the game never uses. The table names the few that are left out at their usual value to keep the frame small.

| Field | Meaning and unit | Unknown | Live pass 1 |
| --- | --- | --- | --- |
| `pods` | One row for each Pod the player owns: `pod` is `A`, `B` or `C`. The active one is in `pod`. | `null` | Confirmed with all three Pods. A save with fewer was not tried. |
| `pods[].program` | Name of the equipped program, `""` for none | `null` | Confirmed |
| `pods[].cooldown_left` | Seconds until the program can fire again, rounded up to 0.1; 0 when it can | `null` | Confirmed |
| `pods[].ready` | Whether the game would take the program now: it is off cooldown, no other program is running or charging (a scan of hers does not count, because it ends for the next program), and the android is not in an action that blocks programs | `null` | Confirmed in live pass 2 |
| `pods[].charge` | Charge level the program has reached while the button is held, 0 to 2. Left out at 0. | `null` | Confirmed |
| `recovery_by_size` | Number of `small`, `medium`, `large` and `full` recovery items. `recovery_items` stays their sum. | `null` for both | Confirmed |
| `enemies[].taunt_left` | Seconds left of a taunt, rounded up to 0.1. Left out at 0, which means not taunted. | `null`, and always for animals | Confirmed for machines |
| `enemies[].taunt_multiplier` | Factor on the damage a taunted enemy deals and takes. Sent only during a taunt. | left out | Confirmed at 1.5; the Taunt Up chip was not tried |
| `enemies[].program_hit` | Name of Neuro's program, when that landed the last hit on the machine. It stays until another hit. | left out, also for animals | Not in live pass 1 |
| `kills[].program` | Name of Neuro's program, when it landed the killing blow | left out | Confirmed in live pass 2, with the Laser |
| `player_action` | `self_destruct` (the countdown, which can be cancelled), `self_destruct_final` (it cannot), `pat`, `berserk`, or `""` for anything else | `null` | Both self-destruct values confirmed. `pat` and `berserk` come from reading the code. |
| `difficulty` | `easy`, `normal`, `hard` or `very_hard` | `null` | `normal` and `hard` confirmed, the other two from reading the code |
| `self_destruct_enabled` | The game's own self-destruct setting. It binds 2B and 9S; A2 can always start berserk mode. | `null` | Confirmed on and off; the exception for A2 comes from reading the code |
| `berserk` | Whether A2's berserk mode is on | `null` | Not in live pass 1; from reading the code |
| `partner.stance_setting` | The game's setting "Partner NPC Combat Style": `Balanced`, `Close-range`, `Long-range`, `Aggressive`, `Cautious` or `Passive`. It is the human's value, also while Neuro's applies. | `null`, also when the adapter cannot give the partner another style | Confirmed in live pass 2 |
| `choice` | The dialogue choice on screen | `null`, also when no choice is open | Confirmed with a two-option choice |
| `choice.menu` | Number that goes up with each menu, so a repeated question is a new one | never | The counter is the adapter's own |
| `choice.question` | The window's text above the options | `""` | Confirmed in live pass 2 |
| `choice.options` | Option texts in order, at most nine of at most 240 bytes | `[]` | Confirmed in live pass 2 |
| `choice.cursor` | Index of the highlighted option | `null`, also until the human first moves the cursor | Confirmed |
| `choice.confirm_delay` | Seconds until the game accepts a confirm, rounded up to 0.1 | `null` | Confirmed |
| `choice.closes_in` | Seconds until the choice closes by itself with the option under the cursor | `null`, also without a time limit | Comes from reading the code. No choice in the game's scripts has a limit |
| `choice.hold` | `free`: the adapter could hold the choice for Neuro. `held`: it does, and the human's confirm does nothing. `taken`: the human took it with F8. `unavailable`: it cannot be held | `unavailable` | The first three confirmed in live pass 2 |
| `dialogue[].menu` | On a line marked `choice`: the `choice.menu` in which that option was picked. Left out on others. | left out | Not in live pass 1 |
| `fishing` | The line, while the android sits and fishes with the Pod as the lure | `null`, also while the android does not fish | Confirmed in live pass 2 |
| `fishing.phase` | `seated` (no line in the water), `out`, `bite`, `spent` (a bite has passed and nothing more bites on this line), `hooked` (the catch is coming in), `landed` (the android has just been given it, for 1.5 s), `returning` (the line is coming in without one) | never | All but `spent` seen in live pass 2 |
| `fishing.catch` | `fish`, `pod_b` or `iron_pipe`, during `hooked` and `landed` | `null`, also before it can be seen | `fish` seen in live pass 2, the other two from reading the code |
| `lost_presses` | How often the human pressed the `program` and the `fire` button while they were Neuro's, since the game started. A button held down is one press, and one that began before the lease is not counted. | `null`, from an adapter that does not count them | Not yet seen in the game |
| `scan` | What the Scanner finds from where the player stands: `nonce` (the program request), `hidden_items` (how many within 5000 m) and `nearest` (distance and direction, in the form of `objective_marker`) | `null`, also whenever no scan of hers runs | Confirmed in live pass 2, where the place had no hidden item |

"Confirmed" is about the memory read, which the probe made in live pass 1. Live pass 2 then sent the fields themselves from a running game.

An adapter that speaks another protocol gets no control. The bridge logs one error that names both protocols and says to run `neur-automata install`, and keeps the connection open without reading it, so the adapter does not reconnect every second. `neur-automata doctor` reads the protocol out of the installed DLL and reports the same without the game. It also reports a DLL that speaks the right protocol but is not the one this version ships, and so does the bridge at its start.

## Bridge modules

| Module | Role |
| --- | --- |
| `gateway.py` | The one adapter connection; validates snapshots, drops stale sessions and refuses an adapter of another protocol. |
| `world.py` | Creature rules, friendly per-scene IDs (`small-stubby-2`), and `WorldTracker`, which turns successive snapshots into events. |
| `controller.py` | Neuro's target, whether her gun is on, and her requests for a program or another Pod; chooses the enemy and produces each Control. |
| `self_destruct.py` | `SelfDestruct`: Neuro's request for one, its cooldown, and whether the one on screen is hers or the human's. |
| `fishing.py` | `Fishing`: follows the fishing line, holds the request to reel in, and names the catch. |
| `partner.py` | The combat style Neuro set for the partner android, and when it ends. |
| `context.py` | `Narrator`: the intro, the fight lines and other news, the capability card, the status report and game text nobody speaks. |
| `outcome.py` | `Outcomes`: what each program she fired did, and the line that says so. |
| `surroundings.py` | When she is told which kinds of peaceful creature are near. |
| `scanner.py` | One event for each scan, and the simulator's scan. |
| `speech.py` | `Speech`: spoken game dialogue as `speech/started` and `speech/ended`, one pair per line. |
| `pod_buttons.py` | When she is told that the human pressed a Pod button that is hers. |
| `taunt.py` | When a taunt is refused or stopped, the request for one, and which hostiles it took. |
| `healing.py` | `Healing`: her requests for a recovery item, one at a time, and the line that says what became of each. |
| `waiting.py` | When a program or a recovery item that she asks for waits instead of being refused. |
| `screen.py` | `ScreenText`: the line the human sees in the game after she changed the target or the gun. |
| `force_scheduler.py` | When to send an `actions/force` in a fight: the critical moment and the idle check. Keeps the one open request. |
| `choices.py` | `ChoiceDesk`: which dialogue choices are Neuro's, the request for one, her answer, and what became of it. |
| `neuro_text.py`, `data/neuro_text.toml` | Every string the bridge itself sends to Neuro and the lines the human sees in the game, and the loader that fills in its placeholders. The other modules hold only the keys. |
| `neuro.py` | SDK protocol: startup, registration, action results, reconnects; ties the rest together. |
| `recording.py`, `review.py` | Session recording and reports. |
| `install.py`, `steam.py` | Game discovery and adapter installation. |

## Target and fire

Two settings drive the gun. `pod_target` sets what it aims at: a rule (`locked`, `bullets`) or one creature. `locked` is what the human is locked onto. Without a lock-on, or while that creature is out of the Pod's range or sight, it is the nearest hostile. A creature with a shield up stays the target while the human is locked onto it. Setting a target also switches the gun on, so picking one is a single decision. `pod_fire` switches it on or off. Both last for the bridge's lifetime. A new bridge starts with the gun off and the rule `locked`. Some things suspend firing without changing either:
- non-gameplay modes (pause, menus, conversations, loading, hacking)
- Neuro being disconnected

**Flight.** In a flight-unit shooting section the same switch runs the flight unit's gun (the Pod's fire button, held bit `0x40`), and `pod_program` fires its missile burst, 32 missiles in all directions (the program button). The human steers and melees. The unit fires where the human steers it, so `pod_target` refuses one creature, and the light is off. Hostiles are reported to 200 m in flight instead of 80 m. A flight fight is narrated and tracked like one on foot. Boarding and landing start the creature picture afresh without a word, so the ground fight neither ends nor counts its rows as kills. Not yet verified in the game.

The Pod is Neuro's from the moment she connects: the bridge takes the lease at once, and the Pod is silent until she sets a target or switches the gun on. No key hands it back to the human; F8 is for [dialogue choices](#dialogue-choices) only.

One creature picked with `pod_target` sits on top of the rule. It is given by its ID or by its name. A name that fits several takes the nearest hostile, and the nearest of the others only when none is hostile; the result says which one it is. While it can't be hit, the rule applies. It stops being the target when it is destroyed, has been missing for 2 s of play, or was hostile when she picked it and becomes peaceful. Neuro is then told that the rule applies again, unless she has picked another enemy by then. Setting a rule also drops it. The target goes to the adapter with the gun off too, and the Laser is bound to it. If the target has vanished by the time a control arrives, the adapter keeps the lease and acts as if there were no target, with fire off, until the next control. An ID is shown only for a creature that `pod_target` accepts at that moment. Randy's list of targets holds the hostile ones among them.

**Peaceful creatures.** `pod_target` also takes a peaceful machine, a calm animal or an idle machine, when she names it. No rule picks one, so naming it is the deliberate step, and there is no separate action for it. The result says that the target is not hostile. She can set the gun on one and then on a hostile with the same action, as with any other target. `neur-automata bridge --no-provoke` makes `pod_target` refuse everything that is not hostile, and leaves peaceful creatures out of what she is told. A peaceful machine that is shot turns hostile, and the others marked as peaceful stay calm (see [native findings](native-findings.md)). An animal hit within 18 m of the android charges about half the time and walks away otherwise. Two quests in the game's own quest log fail when a certain machine is destroyed ("You found the child, but failed to prevent it from being destroyed", "The parade has been wiped out").

### Programs and Pods

The android carries up to three Pods. The type of a Pod decides its gun, and each Pod has one program and a cooldown of its own. Only the selected Pod fires its gun or its program.

`pod_switch` selects a Pod. `pod_program` takes the name of an equipped program and an optional `charge`. The bridge picks the Pod: the selected one if it carries that program and is ready, otherwise another that does and is. `pod_program` is registered again when the equipped programs change, which the human does in the menu. `pod_switch` and `charge` exist only with more than one Pod, and neither exists in a flight unit.

A program with at most 10 s left of its cooldown is accepted, waits in the bridge (`waiting.py`) and fires once it is ready: "The Laser is ready in 7 s and fires then." The same goes for one that she asks for while play is held by a pause, a menu, a conversation, a cutscene or hacking: "On hold: a cutscene is playing. The Laser fires as soon as play goes on and it is ready." Other programs can fire in the meantime.

Such a program has the rest of its cooldown and 5 s more to fire. Only seconds of play count, and none while another program of hers is on its way. After that it is dropped, and Neuro is told why, for example because no hostile is in range. A load, a death or a disconnect of Neuro drops it without a line.

A hold ends a program that is on its way, also in the middle of a charge. The adapter drops the press for good, and the bridge lets the program wait as if she had asked for it during the hold, with the charge she wanted. She is told nothing about that. The same happens when the adapter loses the Pod for a moment without a hold, for example because the lease ran out. A program that is interrupted a fourth time is dropped, and she is told that it did not fire. If a request was taken back before the adapter looked at it, no answer comes. The bridge waits for one for 1 s of play and then goes on.

The game launches a program only at certain moments: in many of the android's actions not before the android may start something else. It also seems to take none while the android stands next to a person with no enemy around. The adapter waits for such a moment, for up to 5 s with the press and up to 5 s with the launch, and a charge is kept meanwhile (see [native findings](native-findings.md#pod-programs-and-the-table-of-equipped-programs-static-analysis-launches-from-the-changed-table-verified-live-on-2026-12-25)). After that it answers `no_activation`, the cooldown has not started, and she is told "Laser did not fire: the game did not respond." If the bridge takes a request back, she reads the bridge's reason for it.

In a control each request is a number that goes up by one, with its contents beside it, and the feedback in the snapshot answers by the same number. The adapter acts on a number once.

| Control | Feedback in `pod_feedback` |
| --- | --- |
| `program_nonce`, `program_pod`, `program`, `program_charge`, `program_kit` | `program_nonce`, `program_status` (`queued`, `charging`, `sent`, `activated`, `rejected`), `program_reason`, `program_charge` (the level it was launched at) |
| `switch_nonce`, `switch_pod` | `switch_nonce`, `switch_status` (`queued`, `activated`, `rejected`), `switch_reason` |

What the adapter does with them, in `native/pod_control.hpp` and the input hook:

- **Switch.** It presses the game's "next Pod" or "previous Pod" input for one frame, and again after 600 ms if the wanted Pod is not out, at most three times. The game ignores the press while the human holds lock-on or a program charges, so the adapter waits for that to end. After 2 s in all it gives up with `switch_failed`. One that Neuro asks for in a pause, a menu, a conversation, a cutscene or hacking, or that one of these interrupts, waits in the bridge until play goes on. A load, a death or a disconnect of Neuro drops it without a line.
- **Program.** It selects the Pod in the same way, then presses the program button. A request names the Pod and the program. If the Pod no longer carries that program, or the android has boarded a flight unit, the request ends with `program_changed` and nothing else is fired in its place. With `program_kit` the Pod does not have to carry it (see [the program kit](#the-program-kit)).
- **Charge.** It holds the button until the Pod's charge level is the one asked for, or as high as the other ready Pods allow, and then lets go. The program goes off as soon as the android's action allows it. A level takes about 2 s, during which the game runs at half speed. While a program only waits for its launch, the adapter keeps the game at full speed; the camera of that program stays on until then. A charging Laser follows Neuro's target. An uncharged one keeps the target it was asked for until it is out, also when a rule prefers another machine or that one goes out of sight in the meantime. The gun does not shoot while the target is out of sight. If the target dies, the Laser is dropped.
- **Scanner.** The Scanner searches for as long as the button is held, so one request holds it for up to 20 s. It has no cooldown. The gun does not fire meanwhile, because a fire press would cancel the search. The adapter lets go early when she asks for another program or Pod, when the gun gets a target it did not have, and when the lease ends. A gun that was already shooting waits. While a scan runs, the game answers the human's menu button with the plain pause screen, as it does during a charge. The pause ends the scan, so a second press opens the menu. The adapter reads the game's own list of hidden items only while such a scan runs. This is in `native/scanner.hpp`.
- **Gun cadence.** At Pod gun level 3 and 4 a held trigger charges a large shot that leaves when the trigger is let go. The adapter holds fire for 150 frames at level 3 and 200 at level 4, then lets go for 90. That goes for all three Pod types. At levels 1 and 2 and in a flight unit it holds fire without a break.

Only the Laser is aimed at Neuro's target. The game aims the others, at the human's lock-on target or around the android. Mirage, Wave, Wire and Missile move the android. The game itself can select another Pod after some programs; Neuro is told of a switch that she did not ask for as the game's.

Launching at another Pod, both charge levels, the scan and a press repeated after a Pod switch ran in live pass 2. The cadence of charged shots has not been looked at in the game.

### The program kit

With `neur-automata bridge --program-kit` Neuro can also fire programs that no Pod has equipped, whether or not the save owns them. The switch is off by default, and without it nothing in this section happens.

The kit is Laser, Hammer, Blade, P Shield, M Shield, Decoy, Slow, Repair, Bomb, Gravity and Volt. `pod_program` offers the ones that no Pod carries, after the equipped ones. Mirage, Wave, Wire and Missile are left out because they take the android over, Scanner because the game handles its input separately, and Spear because it goes on reading the equipped program while it runs. The list is in `native/program_kit.hpp` and `src/neur_automata/program_kit.py`.

The selected Pod fires a kit program if it is off cooldown, otherwise another Pod that is. Its own cooldown is what the program costs. An equipped program is fired only by the Pod that carries it. A Pod without a program fires none of the kit, because during parts of the story the game empties the programs itself.

The game launches whatever id stands in the Pod's entry of its table of equipped programs, and that table is part of what it saves. Two functions of the player's update go by it. One notes a press of the program button together with the id, charges it while the button is down, and drops it. The other launches a noted press once the button is up. The adapter hooks both. While a kit program is pressed, it writes the program's id into the entry right before each of these calls and the human's id back right after it. At every other moment the table holds the human's loadout, so saves, checkpoints, menus and scripts never meet the kit program, and the snapshot reports the human's program throughout.

A kit program is otherwise pressed, charged and let go of like an equipped one. A menu, a conversation or the end of the lease during a charge drops it, as with an equipped one.

The entry cannot be lent when the active Pod is no longer the one she named, when the story has emptied the entry, or when it cannot be read or written. The adapter then takes the program button out of the input before the game reads it, so that the press does not fire the human's program. A press that the game has already noted is not launched.

Neuro is told that a program fired when the launch function reports it. When she is told that it did not, or the bridge disconnects, the adapter clears the noted press in the same input frame and stops the sound or effect that goes with it, so nothing fires afterwards. The code is in `native/program_kit.hpp`, and [native findings](native-findings.md#pod-programs-and-the-table-of-equipped-programs-static-analysis-launches-from-the-changed-table-verified-live-on-2026-12-25) has what it rests on.

In live pass 2 all eight programs that no Pod carried launched this way, and so did a charge. Killing the bridge during a charge put the equipped programs back and left no press behind.

### The partner's combat style

`partner_stance` sets how the android beside the player's fights, with the six names of the game's setting "Partner NPC Combat Style". It costs nothing and lasts until she changes it. The action is registered while a partner is there.

The adapter never writes the setting. The game reads it through one small function, and the adapter hooks that function: under the lease, in ordinary play, it answers the partner's AI with the `partner_stance` of the control, and otherwise with the setting. Every other caller always gets the setting. Those are the settings menu and the AI of the player's other allies, such as machines 9S has hacked, so Neuro's style is for the partner alone. In a flight unit the partner's AI does not use the styles, so the bridge sends none and an action there is answered with "It does not apply yet". So the slot file, the checkpoint and the menu hold the human's value at all times, and the partner follows it again as soon as the lease ends, however it ends.

Hers ends when:
- the setting changes, in the menu or in the conversation in which 9S offers to change it. The bridge compares `partner.stance_setting` between snapshots of ordinary play, and with the last one before a load or another scene. After that the comparison starts over, because another save can hold another value.
- the partner has been away for 2 s of ordinary play, or another one takes their place.

Neuro is told once in both cases. If the human opens the menu and picks the value that is already set, nothing changes and hers stays. In live pass 2 the partner hurt nothing on Passive and attacked on Aggressive. What the other styles do was read from the code.

### Fishing

When the human sits down to fish, the Pod is the lure. `reel_in` is Neuro's part in it. She has the action only while the android fishes.

A bite lasts 1 second on most casts and 3 seconds on the others, and Neuro needs 2 to 5 seconds to answer. So `reel_in` is a request that waits: the adapter presses the button at the next bite. The request is `reel_nonce` in the control, and `reel_nonce`, `reel_status` (`queued`, `activated`, `rejected`) and `reel_reason` in the feedback.

- It can be given at any time while the android fishes, also before the cast. It holds through a pause.
- After a missed one-second bite the game lets nothing more bite on that line. Then the request brings the line in at once, empty.
- It ends when she has reeled in, when the human reels in a catch first, when the android gets up, or when Neuro disconnects. If the game ignores the press for a second, it ends with `no_activation`.

The press is the Pod program button, one of several with which the game casts and reels in. No program fires from the fishing chair. Under the lease the human's program and fire buttons do not cast or reel in either. The confirm, attack, evade and lock-on buttons still do, so the human can always reel in too. Neuro cannot cast: the adapter presses only while a line is out.

Neuro hears that the line is out, what was reeled in and by whom, and that something got away. Two of the three kinds of bite have no sound, and one of those cannot be seen. When such a bite passes, she is not told. A catch is told only once the game has given it to the android, because a hit while it is coming in ends the fishing and loses it. If that line was the one her request was for, she hears that it was not reeled in. The name of a fish is the one in the game's own "… obtained." line. The game shows neither a size nor a value for it.

This was read from the game's code (`native/fishing.hpp`). One catch ran through it in live pass 2, from the cast to the fish. A missed bite, Pod B and the iron pipe have not been seen.

### The taunt

The game's own taunt is a flashing Pod light. An enemy counts a flash when the light comes back on within 60 frames of going dark, the enemy is within 17 m of it and the Pod points at it to within about 37°. A wall does not matter. The fifth flash counted taunts it for 15 s. It then deals and takes 50% more damage, more with the Taunt Up chip. A taunt that runs is not renewed.

The first flash from a dark light only arms the counter, so `pod_taunt` makes six, of 10 dark and 10 lit frames each (`native/taunt.hpp`). `taunt_nonce` in a control asks for them. The feedback is `taunt_nonce`, `taunt_status` (`queued`, `activated` after the last flash, `rejected`) and `taunt_reason`.

- **Gun.** The bridge holds fire from the request to the answer. Neuro's target turns the Pod only while her gun fires, so during the flashes the game aims it: at the human's lock-on target, or else where the camera looks. The adapter waits for 20 frames without fire before the first flash.
- **Light.** The flashes go over the state that `pod_light` or the human left and do not change it. A `pod_light` during the flashes counts after them. If the lease ends in the middle, the flashing stops and the light goes back.
- **Calm creatures.** A taunt turns a peaceful machine or a calm animal hostile. They can be taunted like hostiles, also when nothing else is in range. With `--no-provoke`, one within 17 m has the taunt refused, and one that comes that close during the flashes stops them. The game never taunts a machine that fights for the android, so an ally changes nothing.
- **Refused as well.** While nothing that may be taunted is within 17 m, and while everything there is taunted already.
- **Not possible.** The game keeps the light off in some states. If that lasts 2 s, the request ends with `light_blocked`.
- **What it did.** The bridge counts the machines whose `taunt_left` went up between the request and the answer, and names the calm creatures in range that turned hostile. The snapshot has no taunt for animals, so that is all it knows of one. If a creature in range is still calm at the answer, the line waits up to a second for it.

The flashes were confirmed in live pass 1 through the probe. Where the light points comes from reading the code; rows F1 and F2 in [testing](testing.md#for-live-pass-2) check it. The path from the bridge ran in live pass 2.

### Recovery items

`pod_heal` uses one of the human's recovery items on the android, through the game's own function for it, with the game's HUD line and sound. `item` is a size in stock; without it the smallest one is used. The action is registered while an item is in stock, and again when the sizes in stock change. It is refused where the game closes its own item menus, such as during a scripted event or a self-destruct. It does not exist in a flight unit. In some fights the game keeps items locked for longer, for example from Simone's first hacking attack to her end. After 15 s of play without items (`LOCKED_SECONDS`) the action is taken back until the game allows them again, and the status says "None can be used right now."

The human's stock is the only limit. There is no cooldown: the game has none, and neither does the bridge. An item asked for during a hold waits for its end, like a [program](#programs-and-pods), and is not used if the android is at full HP by then. Full HP is refused because the game's own item menus refuse it there too (see [native findings](native-findings.md#recovery-items-static-analysis-uses-verified-live-on-2026-12-25)).

**The result says what the item did.** The bridge holds back the result of `pod_heal` until the game has answered, which took 0.13 to 0.20 s in play session 1. Before, the result said "queued" and the outcome followed as a message. In all five cases of a second `pod_heal` within 3 s, the stand-in had begun the turn behind it between the two, so it asked for an item without knowing that the first had been used. A request that arrives before she has been told about the one before is refused. One that arrives after that uses another item, however soon it comes. If the game takes longer than 1 s (`HEAL_RESULT_SECONDS` in `neuro.py`), the result says that the item is queued and the outcome follows as a message.

An item is spent for good, so one request uses at most one item:

- A control carries `heal_nonce` and `heal_item`. The adapter takes a number before it calls the game and never takes that number or a lower one again on the same connection, whatever is sent again.
- The adapter then checks the game itself: the android alive and below full HP, the item in stock, and ordinary play without a cutscene, a menu, a choice or hacking. Full HP includes the bonus of the Max HP Up chips.
- The feedback carries `heal_nonce`, `heal_status` (`sent`, `activated` or `rejected`), `heal_reason`, the HP before and after, and how many of the item are left.
- The bridge has one request open at a time. It stops sending a request after 2 s without an answer, or when the game pauses or Neuro disconnects. The request stays open for 22 more snapshots, because an order the adapter already holds can be acted on until then. An answer in that time counts.
- A request that was sent to one connection of the adapter is not sent to the next. Neuro is told that the outcome is not known.

The game's Auto-Use Item chip has no effect while the adapter holds the lease, and works again when the lease ends. In a flight unit, where `pod_heal` does not exist, it works as usual. The human can use items in the menu at any time.

### Self-destruct

`self_destruct` starts the android's self-destruct, as the human does by holding both sticks. The countdown takes about 2 s and can be cancelled; the explosion follows at once and leaves the android on 1 HP. As A2 the countdown ends in berserk mode instead, which drains her HP to 1.

No input bit starts it. The game asks one function whether both sticks are held, and the adapter's hook on that function answers yes for the local player until the countdown is over. The game's own checks all stay in force, and the hook answers yes only while memory shows that they would pass, because other code reads the same function for a hacked machine. The game starts a countdown only on the first frame of a press, so a press it did not take is let go of and given again, for at most 2 s (`native/self_destruct.hpp`).

- **When it is offered.** `self_destruct` is registered while the adapter has the hook, the android is on foot, and either A2 is played or the game's self-destruct setting is on. If the setting changes before she uses it, the result gives that reason.
- **In the Bunker** the explosion is one of the game's endings (U). It is hers there as everywhere else, and the description of the action says so.
- **One at most.** A request has a number, which the bridge sends until the adapter answers. The adapter takes each number once for a connection, and the bridge never sends one again on another connection.
- **Ending early.** When Neuro disconnects, the game pauses or the lease ends, the bridge or the adapter lets go, and the game cancels a countdown. After the countdown nothing can stop it.
- **Cooldown.** 10 minutes (`COOLDOWN_SECONDS` in `self_destruct.py`), from the moment the adapter saw it go off. One that did not go off starts no cooldown, and she is told why.
- **The human's.** She is told once, loud, when the countdown has run for 0.5 s. Her own is not reported this way.
- **HP.** What the explosion or berserk mode costs is not damage by a hostile: no attacker is named for it, and the line at the end of a fight gives it apart from the damage taken.

### The lease

`takeover` in a control gives the adapter a lease on the Pod for at most one second, and the bridge renews it ten times a second. On every input frame under the lease the adapter clears the human's fire, program and Pod-switch bits, then puts in Neuro's own fire, program and Pod-switch presses. The human's program press does not reach the game's press buffer either. The hook counts the human's presses of the program and the fire button that it clears, with the pad and with keyboard and mouse alike: the game rebuilds both words from the devices on every frame, before the adapter writes into them (`LostPresses`). The light button has no input bit, because the game toggles the light's state itself, so the adapter writes the state back to Neuro's setting, or to what it was when the lease began. The light can flicker for a few frames. In flight the light is left alone. All of this is in `native/pod_lease.hpp`.

The lease ends, and the human's buttons work, when:
- a control asks for no takeover, which the bridge sends when Neuro is not connected and outside ordinary play and flight
- the bridge disconnects, or sends no control for a second
- the game leaves ordinary play, bans the Pod's gun, switches off its own input for the Pod, or gives the adapter no input frame for 250 ms
- the adapter hits an unexpected error in its input hook or its connection to the bridge

The game drops the human's lock-on on Hard and Very Hard. While the adapter holds the lease it lifts that one test, so that the rule `locked` and the programs that aim at the lock-on target work there too. The test compares the difficulty with a number in the game's code, and the adapter changes that byte. It puts the byte back when the lease ends and when the DLL is unloaded, and never touches it if the code around it is not what build 26534214 has (`native/lock_on.hpp`). Nothing else about the difficulty changes.

So the human's Pod buttons also work during hacking and wherever the game itself takes the gun away. A connection to Neuro that dies without closing is noticed by the WebSocket ping, after up to 20 s.

### Dialogue choices

The game's scripts ask everything through one message window: story choices, quest offers, "Are you sure?", but also the bed's questions about resting and saving. A choice is Neuro's when all of this holds:
- The adapter can hold it (`hold` is `free` or `held`): pod control is on, its two hooks are in, all options were read, the game's input recorder is idle and the game's text is English.
- The bridge knows the question, and it is not one of `HUMAN_QUESTIONS` in `choices.py`: the bed's three, the save before the colosseum, the camera setting and the partner's combat style (Neuro has `partner_stance`). The list holds the English texts, which is why other languages stay with the human.
- No option opens a shop, whose menu only the human can work: "Shop", or "Request unlocking you-know-what.", which goes straight to the shop that sells achievements.

Everything else is hers: the jukebox, an option that spends money ("Give them 50,000 G."), the ranks and trials of the arenas, and the maintenance shop's chip setup, which replaces the equipped chips at once. So is "Please make your choice." with 9S and A2, near the end of the story. **That answer decides which of the two endings follows:** ending C after A2, ending D after 9S. The human can take it back with F8, as any other choice. The last ending is hers as well: "Accept the Pod's request?", "Knowing that, do you still wish for them to survive?", the questions after a death in the credits such as "GIVE UP HERE?", "ACCEPT OFFER?", whether to leave a message for other players, and the six yes-or-no questions after that. **Yes to all six deletes all save data.** Before the second one the Pod says so ("in exchange, you will lose all of your save data"), and she hears that like any dialogue. `neur-automata bridge --keep-save-data`, for tests, asks her the questions after that warning without a Yes to pick.

The bridge then puts the choice's number into `choice_menu` of every control, and her answer into `choice_option` as an index. That is a lease of its own, because the Pod's ends when a conversation starts. It runs out after a second as well, and a disconnect ends it at once. The number also makes the answer count once: the next choice, also a repeated one, has another number.

Neuro may take 20 seconds to answer, and by then "Are you sure?" with the same "Yes" and "No" can be on screen. So the bridge counts the choices it offers her. The request names the number, and `choose` requires it as `choice_number`, with that number as its only value. An answer with another number is not used: she is told that the choice has closed, and the open one is asked afresh.

`native/choice_hold.hpp` decides each frame, and `native/choice_hooks.hpp` carries it out on the game's UI thread:
- **Held, no answer:** the window's confirm check returns false without asking the game. The human can move the cursor.
- **Her answer:** the cursor goes to her option, and is put back when the human or the mouse pointer moves it. After a second, and once the window accepts a confirm, the check returns true.
- **Cancel:** the game lets a cancel on the last option close most choices without the confirm check (`+35c`). The adapter sets that flag to 0 while it holds the choice and restores it afterwards.
- **F8:** the open choice is the human's until it closes. A key that was already down when the choice opened does not count.
- **Time limit:** the game then never asks its confirm check and takes the option under the cursor when the time is up. The adapter only keeps the cursor on her answer.

The follow-up "Are you sure?" is another choice and goes to her in the same way. If she disconnects and comes back while a choice is open, she is asked again, and an answer that was not confirmed yet is forgotten.

She hears nothing more after an answer that the game confirmed. She is told when the human took the choice with F8 and what they picked (loud), when a choice closed without an answer, and when the game did not confirm hers.

All of this ran in live pass 2 with the choice of Chapter 17-09, except a pause over an open choice and the questions that stay with the human.

**Allies.** Machines fighting for the player (9S's ally hack, story allies, the machine 9S remote-controls) are reported as allies. Nothing targets them: not the rules, `locked`, or one creature named in `pod_target`. The partner android and human-shaped characters such as the Resistance are not in the adapter's list of creatures at all, so nothing can target them either. While 9S remote-controls a machine, the Pod rests as it does during hacking. In flight, by contrast, Neuro runs the flight unit's guns.

**Eligibility.** The rules `bullets` (for the Laser) and `locked` (without a lock-on) aim only at creatures that are positively aggressive, unclassified creatures that are already damaged (a fight has started), or unclassified machines whose AI is engaged and targeting the android. Every machine's AI target defaults to the player, even while it idles or is passive, so the target counts only once the AI has left its idle mode. `locked` additionally accepts the human's locked target unless it is positively peaceful. One creature named in `pod_target` can be anything but an ally. Passive machines are never shot automatically. Many of NieR's machines are peaceful and story-relevant.

**Aim.**
- **Pod A (gun):** the adapter redirects new bullets toward the target's lock-on point, so Neuro and the human can shoot different enemies. This is verified in the game.
- **Pod C (missiles):** the same redirect is applied. This is verified in the game.
- **Pod B (beam):** turning the Pod made the beam curl away, so the adapter instead rewrites the beam's end point inside the laser's own update. It points at Neuro's target and ends 2 m past it. The game's smoothing and hit test then follow. This is verified in the game: the beam hit a Moose beside A2 while A2 faced a wall.
- **Enemy bullets:** with the rule `bullets` and the gun on, the Pod shoots at enemy bullets and at nothing else, and the Laser aims at the nearest hostile. A shot that misses its bullet can still hit the machine behind it. No other rule shoots at bullets. Every 100 ms the adapter lists the enemy shots within 15 m of the android that the gun can destroy. Shots that will pass within 1.5 m of the android within 90 frames come first, the soonest first; the others follow, the nearest first. When a new Pod A bullet spawns, it is sent to where the first unclaimed shot will be, and that shot is claimed until the bullet should arrive. While every shot is claimed, the first one gets another bullet. The adapter checks the list again in every frame and holds fire once the last of those shots is gone. Purple shots, which Pod fire cannot destroy, are counted but never targeted. Only Pod A's gun can do this, so picking the rule also selects Pod A, after a pause or a pending program if there is one. The status report gives the number of bullets close by. The adapter also reports which machine fired most of the shots heading at the android. It follows each shot's shooter (`+da0`) up to the machine, the same way the last hitter is found.
- **Without independent aim** (the aim hooks are unavailable), firing follows the human's aim and fires only while hostiles are near.
- **Line of sight.** The adapter casts the game's own bullet-collision ray from the Pod to each candidate's aim point and reports `visible`. The rules and one picked creature skip what is out of sight. Verified in the game on 2026-10-22.
- **Unreachable targets.** If the line-of-sight ray is unavailable (its code does not match this build), line of sight is not measured. Either way, if the Pod fires at a target for 8 s without hurting it (a machine on a lower level, behind a wall, or a boss that takes no damage while it talks), Neuro is told, and the rules skip that target for 20 s, or until it loses HP. They still pick it when there is no other hostile.

## What Neuro hears

- **On every connection:** an introduction of her role and actions, because a restarted backend starts a fresh model. It names the gun state and the rule as they stand at that moment, so it is true after a reconnect too. The rest of her current setting follows in the capability card. If the game was already running, "The game is running: Vedal is playing A2 in City Ruins (9057/9057 HP)." and the objective come again too.
- **Capability card:** the gun and its target, each Pod with its program and whether it is ready, the recovery items while one can be used, and the partner's combat style if she set one, in under 700 characters. The first one goes out with the first snapshot in ordinary play after connecting, and leaves out the names of the actions because the introduction has just named them. After that it comes every 10 minutes of play, with the names of her actions. Time in a pause, a menu, a cutscene or a load does not count, and a card that falls due in a fight waits for its end. No card goes out while the enemy she picked is missing, until it is back or her rule applies again. If she connects in the middle of a fight, "A fight is running. Hostiles: 2 Small Stubby (level 12)." follows the first card.
- **Fight start:** "Fight started, 3 hostiles: 2 Small Stubby (level 12), Small Biped (level 13)." It has no IDs; `pod_target` takes a name, and `pod_status` lists the IDs.
- **Fight update:** one line for everything that changed: the android at 50% or 25% HP and who landed the hit (within the last 3 s), reinforcements, a boss (or any hostile with 5000 HP or more) losing another quarter, the programs that are ready again, each with its Pod. When hostiles have fallen since the last update, it ends with how many are left. The line describes the state when it is sent. Updates are at least 5 s apart. In the first 30 s of a fight (pauses not counted) there is one, plus one more if the android drops to 25%, so a short fight stays at three lines in nearly every case. Area, objective and quest news, a picked enemy that is gone and shots that never land wait for the same slot during a fight. What a program did, or that it did not fire, is told at once in a line of its own, which does not use up an update. A load or a death drops updates that were still waiting.
- **Program ready:** said once for each cooldown of each Pod seen in play, while hostiles are in range and she could use it: not for a Laser that has no enemy to aim at or a Pod that cannot aim independently. A dip in readiness shorter than 3 s is not a cooldown. The program found ready on first sight, or after a load or a gap in observation, is not news.
- **Scan:** "The Scanner found 3 hidden items. The nearest one is about 40 m ahead to the left." Said once for each scan, at once, also in a fight. She is told of a hidden item only this way.
- **What a program did:** once for each launch, in a silent line about 1.5 to 5 s after it: "Laser hit Medium Biped [medium-biped-3]: 4200 to 1150 HP. Ready again in 9 s." See [program outcomes](#program-outcomes).
- **Fight end:** "Fight over after 21 s. Your Laser destroyed Medium Biped. Your Pod destroyed 2 Small Stubby. Vedal destroyed Small Biped. 2B took 340 damage and has 1323/1663 HP." Who destroyed what comes from the game's own last-hit record, which also names the program; "Also destroyed" covers anyone else, and kills the game has no record for. Kills of a self-destruct that Neuro set off are hers: "Your self-destruct destroyed 2 Small Stubby." Damage is the sum of the HP lost, without healing. Perfect dodges in the fight end the line: "2B made 2 perfect dodges." With a self-destruct in the fight: "2B took 340 damage, lost 1322 HP to the self-destruct and has 1/1663 HP." A load or a death ends a fight without this line.
- **Silent fight:** "2 hostiles left." after 30 s of a fight in which she heard nothing, if hostiles fell since the last line about the fight. News that waited goes with it.
- **Level:** "2B reached level 14." In a fight it waits for the next line about it. A load or another android has a level of its own, so a different level after one is not news.
- **Pause:** "The game is paused." after 20 s, and "The game is no longer paused." as soon as the pause ends, before any other line, whatever follows it but a loading screen. The second goes out only after the first, also when she reconnected in between; "The game has closed." replaces it. While a request to her is open, the first line waits for her answer. Neither uses up a fight update.
- **Hacking:** "9S started hacking. The Pod waits." and "9S finished hacking." For 2B and A2, who cannot hack and are hacked by Simone, "2B is in a hacking minigame. The Pod waits." and "2B's hacking minigame is over." Told at once, also in a fight. The fight goes on after it; the time and the HP that the hacking takes are not in its figures.
- **Taunt:** one line after the flashes: "Taunted 3: 2 Small Stubby, Medium Biped. For 15 s they deal and take 50% more damage.", "The flashes taunted nothing.", or why it did not run. A creature that was calm before is named again: "The taunt turned Medium Biped hostile." It is told at once and does not use up an update. The rows of the status report show a taunted hostile with the seconds left.
- **Changed programs:** "Vedal put Slow on Pod C in place of Bomb." after the menu closes, silent. What a load or the story changes is not told this way.
- **The pat:** "Vedal is patting the Pod." once when `player_action` becomes `pat`. A pat that stops for less than 3 s goes on.
- **The human's Pod buttons:** presses of the program and the fire button do nothing while the Pod is hers, and she is told of them as a fact (`pod_buttons.py`). Nothing fires by itself.
  - **Program button:** "Vedal pressed the Pod program button. No program fired.", or "… 4 times. …" for a burst. It goes out 1 s after the last press, or 2.5 s after the first while the hammering goes on, and then not again for 30 s; presses in that time are dropped. In the recordings the median action after a loud message came 7 s later and nine in ten within 24 s, so hammering on while she decides gives no second line. No line goes out while a program of hers is on its way or waits for its cooldown, nor for presses up to 5 s after that: firing is the answer. While the android fishes the button belongs to the line, so it is not told.
  - **It is loud,** because a press is addressed to her and is about this moment. A silent line would wait until something else makes her speak. It is no force, because a force asks for an action, and leaving the press alone is an answer too. It takes the slot that pats and scans share, so hammering cannot use up the place of a boss or a quest: a second line within the minute is silent.
  - **Fire button:** "Vedal pressed the Pod fire button while your gun is off." Silent, because many players hold that button out of habit. Only in a fight, when her gun is still off 3 s after the press, once in a fight and at most once a minute. In 16 of 71 recorded fights her gun was off for the first 4 s or longer, in most of these until about 6 s in.
  - Two program lines a minute are about 130 characters of the 600 that the plan allows.
- **Loud messages:** the android died, a boss appeared (the game put its boss bar up), the human is setting off a self-destruct, a quest was completed, a scan found something, the human pats the Pod or presses its program button, the first fishing line went out after the android sat down, and a line that she reeled in had a catch on it are sent with `silent: false`, so she may react. A fight that starts with a boss is loud for that reason. At most two loud messages go out in any 60 s; more are sent silent, except a death, which is always loud. Scans, pats, presses and a line going out share one of the two, because the human can repeat them at will. A catch of hers does not share it, so when a line went out and she caught something, a boss that appears in the same minute is told silently. Everything else is silent.
- **Action results:** each, except an accepted `pod_program` and those of `pod_status`, `reel_in` and `choose`, ends with the gun line and the programs with the state of each ("Gun on, rule: locked, shooting Small Stubby [small-stubby-2]. Programs: Laser ready (Pod A), P Shield ready in 12 s (Pod B)."; with one Pod "Pod program: Laser, ready."). The gun line leaves out a hold that the result has just named, as in "Not now: the game is loading." `pod_program` and `pod_switch` answer before the game has acted. For a switch she hears back only if it did not happen, for a program also what it did. `pod_heal` answers with what it did: "Small Recovery used on 2B: from 390 to 805/1663 HP. Left in stock: 2 small, 1 medium." (see [recovery items](#recovery-items)). The adapter reports that for a request it received, and the bridge for one it dropped before sending it.
- **Kills and pickups on request:** `pod_status` ends with what was destroyed since the last fight end or the last `pod_status`, and what was picked up since the last `pod_status`. Pickups are not sent on their own. A load clears both, because it may undo them.
- **Quests:** "Quest accepted: Jean-Paul's Pod.", "Quest updated: …", "Quest complete: …" and "Quest reported: …". The game shows "updated" right after "accepted" for the same quest; that one is not sent.
- **Fast travel:** "2B fast travelled to Resistance Camp." once the load ends, with the access point's name from the game. No "entered" line follows for the same arrival.
- **What counts as a kill:** a row with no HP left, or the game's kill record for it, is a kill at once. A row that only vanishes is held for 2 s and dropped quietly if it comes back with the same ID. Then it counts as destroyed when it was within 50 m and damaged (or within 30 m), but only if it was last seen in ordinary play: a cutscene or a load removes creatures it did not kill. A boss that vanishes at 10% HP or less counts at any distance, since its root can stand far off. While the game is paused or in a menu, tracking stands still: rows that drop out of a paused frame are not missing, and the calm that ends a fight does not count down.
- **Navigation:** an objective line gives the game's text and where the marker is from the human's camera: "Objective: Find 9S (about 120 m ahead to the left)". It is a line of the status report, it is sent when the objective text changes, and it follows an area or fast-travel line ("2B entered Forest Zone. Objective: …") unless she heard the objective within the last 60 s. A marker that moves is not news. The line describes the moment it is sent, so of several changes that waited, only the current objective is told.
  - The adapter reads markers only in the `world` mode. A new objective that arrives in a cutscene, a menu, a pause or a load is told 1.5 s after play resumes, when its marker is there again. An area line does not wait; without a marker it goes out without the objective. The status report in those modes and in a flight unit names the objective without a place.
  - In the world without a marker the line says "not marked on the map". With a marker and no text, which is the case without the game's objective chip, it says "Objective: unknown (about 120 m ahead)".
  - "Up high" and "below" are added when the marker is more than 8 m and more than a tenth of its distance above or below. Within 10 m horizontally the height stands in for the direction: "about 40 m above 2B".
  - The nearest access point has its own line in the status report, with the same wording.
- **Spoken dialogue:** a line with a speaker goes to Neuro as a speech message, not as context: `speech/started` with the speaker, the bare line, `reply: "maybe"` and an estimated duration when the bridge first sees it, and `speech/ended` when it is over. While a line is open she does not start talking, and one that starts cuts her off. During a fight that would leave her no room: in the one against Adam and Eve a line is open for about 80% of the time, and she answered the human up to 32 s late. So what is said during a fight goes to her as silent context instead, at most every 5 s ("Adam: ..."), except in a cutscene. Lines that still wait then go out before the next speech message. The snapshot does not say whether a line has a voice, so every line with a speaker counts as spoken: radio and banter (`say-`), conversations (`npc-`), cutscene subtitles (`sub-`) and Pod talk (`pod-`). The adapter keeps a line in the snapshot for minutes and gives no sign of its end, so the bridge ends a line at the first of: the next spoken line in the same game window (the prefix of its ID), also when that one goes out as context, the game leaving the mode the line started in (a conversation closed, a cutscene ended or skipped, a pause), the line leaving the snapshot, the game closing, or the estimate running out. The estimate is 1 s plus 65 ms per character, at most 30 s, taken from how soon radio lines follow each other in the recordings. A line's ID is the adapter's session plus its line number, so the same text spoken again has a new ID. After 10 s or more in which the bridge did not watch the game, because Neuro was not connected, the lines on screen are left out, spoken or not: the adapter keeps the last 32, which can be many minutes old. The news from before such a gap is dropped too, except the objective and what became of a program of hers. A fight goes on if one of its hostiles is still there. If not, it is forgotten, and another one that is already running is told as running, not as started. When the adapter connects again, lines that still wait to go out as context are dropped, because it brings the recent ones along. A line she was told about is not repeated when Neuro reconnects; the connection closing ends an open line on her side. The adapter's session is new for each of its own connections, so a line it still holds when it reconnects to the bridge is reported again, as it was before speech messages. A line whose speaker arrives after it already went out as context is not also sent as speech.
- **Text nobody speaks:** lines without a speaker (captions, titles, sound-novel text, a speaker code the bridge cannot name) stay context messages under "Game dialogue:", deduplicated, grouped over 5 s with their own size budget and retained until a send succeeds. When the player confirms a dialogue choice, the option they picked rides the same stream as `2B chose: "Help her recover her memories."` (the adapter marks it `choice`). That line is left out when the option was Neuro's answer. See [native findings](native-findings.md#dialogue-choices-static-analysis-verified-live-on-2026-12-25).
- **Peaceful creatures:** "Not hostile nearby: 3 Small Stubby (level 12), Moose (level 20)." One silent line outside a fight when a kind has one of its creatures within 40 m and in sight. It counts all of that kind within 80 m. The same kind is not named again until none has been near for 5 minutes. Lines are at least 45 s apart and name at most four kinds; the others follow in the next line. Only machines marked as peaceful and animals count: an idle machine without the mark attacks once it notices the android. `pod_status` lists the nearest three creatures that are not hostile, with IDs. `src/neur_automata/surroundings.py` decides all of this, and `--no-provoke` turns the line off.

Exact HP is included, and positions are not. The rows of the status report also carry the enemy's level, whether the game shows its boss bar for it, and whether it currently takes no damage (a shield or scripted phase); the rules aim at shielded enemies last. The status report, which is also the state of a force, adds the android's level, the recovery items by size, and whether one can be used. IDs are friendly aliases scoped to the current scene. Aliases are never reused, and native handles are accepted too. Loosely typed IDs work ("Small Stubby 2", the full label), and a bare kind such as "moose" takes the nearest one in range.

### Program outcomes

The line says no more than the snapshots show, because the human hits the same hostiles at the same moment.

| What the snapshots show | Line |
| --- | --- |
| A machine lost HP and its last hit was the program's | "Laser hit Medium Biped [medium-biped-3]: 4200 to 1150 HP." The numbers are its HP in the snapshots around the hits, so another hit in the same tenth of a second is in them. At most three hostiles are listed. |
| The same, and something else hurt it between two hits of the program | "Laser hit Medium Biped [medium-biped-3] for 400 HP.", the sum of the program's own hits. |
| The program's hit finished a machine | "Laser destroyed Small Stubby." |
| No such record, and the Laser's target lost HP within 1.5 s of the launch | "Medium Biped [medium-biped-3] lost 700 HP while the Laser fired: 4200 to 3500 HP." This is the case for animals, for a record that another hit replaced within the tenth of a second, and for recordings made before protocol 8. HP lost later than that gives no line. |
| The Laser's target lost no HP in 3 s of play, or the game recorded a new hit of the Laser on it while it lost none | "The Laser took no HP from Medium Biped [medium-biped-3]." |
| The android's HP rose within 3 s of Repair, and the number of recovery items never fell in that time | "2B got 200 HP back while Repair ran and has 800/1000 HP." |
| Anything else, such as a shield or Slow, or Mirage, Missile and Volt, whose damage the game does not record as theirs | No line, unless she asked for a charge: "P Shield (charge level 2) fired." |

A machine is followed while its row is in every snapshot with the same name and maximum HP, because the game gives the handle of a dead machine to a new one.

A charge that she asked for is in every one of these lines, with the level it reached. "Ready again in 9 s." follows when the Pod's cooldown is known.

The line goes out at once and alone, also in a fight, and does not use up an update. A load or a death drops it.

## What the human sees

The game shows by itself which Pod is out, a program's effect and a used item. It shows nothing when Neuro sets a target or switches the gun, so the adapter posts one line for that in the game's radio-subtitle window, where it stays for 3 s: "Pod target: Medium Biped", "Pod gun: off". Setting a target also switches the gun on, and the target line covers both. Only her own actions give a line. A rule that moves to another hostile or a target that is gone gives none.

The bridge (`screen.py`) waits 2 s after a change. Another change in that time starts the wait again, and the line then shows the last state. It puts the line and a number into the control messages of the next second. Lines are at least 4 s apart, so that one can leave the screen before the next.

The adapter (`native/screen_line.hpp`) accepts at most 80 characters of plain ASCII without `<` and `>`, and shows each number once. It posts from the UI step, and only after half a second of ordinary play with the talk, radio, novel and Pod talk windows idle. A radio conversation comes in parts, and the game's script posts the next one when it sees the window closed, so it gets its turn first. A line that finds no such moment within its second is dropped. When the game has a radio line while Neuro's is on screen, its script closes the window before it posts. The adapter leaves its line out of the dialogue it reports, so Neuro never hears it.

`neur-automata bridge --no-screen-text` turns the lines off.

## Decisions

Neuro acts when she chooses to. The bridge sends an `actions/force` in three cases:

| Force | When | Options | SDK fields |
| --- | --- | --- | --- |
| Dialogue choice | A choice is open that is hers | `choose` | `priority: medium`, ephemeral. The state is the last lines of the conversation |
| Critical moment | In a fight in ordinary play: the android is under 25% HP, or has no more HP than the hardest hit of this fight took, and a defensive program (Repair, P Shield or M Shield) is ready on any Pod, or `pod_heal` would be accepted. After a self-destruct it waits about 10 s, until the android is up again and can use an item | `pod_program` and `pod_heal`, each only if it works right now, and `pod_stand_by` | `priority: high`, ephemeral |
| Idle check | In a fight in ordinary play: it has run for 10 s and she has used no action for 5 minutes of play | `pod_target`, `pod_fire`, `pod_program` and `pod_taunt`, each only if it works right now, and `pod_stand_by` | `priority: low`, `silent`, ephemeral |

The idle check is on by default; `neur-automata bridge --no-idle-check` turns it off. Two critical moments are at least 60 s apart, and so is an idle check from the force before it. Once she has answered a critical moment, the next one in the same fight waits until the HP has been out of that danger. An answer that came to nothing, such as an item the game refused, does not count. The two dangers count separately: after an answer to "another hit would kill" she is asked once more when the HP falls under 25%. A critical moment does not wait for an idle check: it takes the place of one that is still open. Otherwise Neuro handles one force at a time and the SDK can neither withdraw one nor report that it was dropped, so an unanswered force holds back the next one for 5 minutes, also when the game closes in between. A force is answered by any of its options, and the actions it offers stay registered as they are until then. If all of them but `pod_stand_by` are gone, it holds back nothing. After that the bridge takes it as dropped, and an action no longer counts as its answer. A new connection starts without an open force.

A dialogue choice does not wait for another force. It takes the place of an open one, and when it is settled it leaves nothing open and does not delay the next one. `choose` is registered only while the choice waits for her. The bridge withdraws the request by unregistering `choose`, which the SDK allows, when the human takes the choice or it closes, and right before the result of her answer. Without an answer the request is sent again after 5 minutes.

The SDK retries a force whose action failed. An option can stop working between the question and the answer, so the answer to a force has `success: true`, and its message says if nothing happened ("The Repair is cooling down, so this request is dropped."). This is what the SDK specification asks for when a retry is not wanted. The one exception is a `choose` with an option that is not on screen while the choice is still open: it fails, so that she is asked again. The SDK gives up after a limited number of retries and does not say so, so the bridge sends the request again when 30 s pass after a failed answer without another one. An answer with the number of an earlier choice does not fail, because the SDK would then repeat the earlier question. The recording keeps the real outcome in `action_execute`.

`pod_stand_by` is always registered and does nothing, so that a request can be answered with "no".

If the bridge hits an unexpected error, it logs it, hands the Pod back and reconnects. It never exits mid-stream.

## Native adapter

`native/dinput8.cpp` proxies the system `dinput8.dll`. At start it does the following:
1. It waits until the game's code is readable in memory (some builds are encrypted on disk by SteamStub).
2. It picks the address table for the exact build (PE timestamp and image size), or stays inactive when there is none.
3. It locates the entity list and `ProcessButtons` by signature. Pod input is injected only when the game's own state flags show normal gameplay or a flight-unit shooting section (no pause, cutscene, hacking, loading or game over) and the game itself would allow Pod fire. Those flags are re-read on every input frame.
4. It installs MinHook hooks:
   - input, to clear the human's Pod buttons and inject Neuro's fire, program and Pod-switch presses under a lease
   - the read of the two sticks, to start a self-destruct for Neuro
   - the Pod aim setters
   - the bullet update, to redirect Pod A gun and Pod C missile bullets
   - UI text and subtitles, for dialogue capture
   - the message windows' update in the UI step, for F8 and the rest of the hold on a dialogue choice, and to show a line for the human
   - the dialogue window's choice-confirm check, for the option the player picked and to hold a choice for Neuro
   - the getter of the partner's combat style, to answer the partner's AI with Neuro's
   - the R010 Laser update and its aim copies (other programs only need the input hook)
   - the Auto-Use Item chip's function, which does nothing under a lease on foot
5. It connects to the bridge.

All memory reads use `ReadProcessMemory` on the game's own process, so a bad pointer fails a read instead of crashing the game. Offsets and evidence for this build are in [native findings](native-findings.md).

## Example: what Neuro receives in a boss fight

From the simulator's boss scene with a scripted Neuro, on 25 December 2026. The numbers on the left are seconds since the start. "(loud)" marks context sent with `silent: false`.

```text
  6.6  CONTEXT  (loud) Fight started, 1 hostile: Goliath Biped (boss, level 30).
  9.6  ACTION   pod_target {"target": "goliath-biped-1"}
  9.6  RESULT   Gun on, target: Goliath Biped [goliath-biped-1], then rule: locked. Programs: Laser ready (Pod A), P Shield ready (Pod B), Bomb ready (Pod C).
 45.4  CONTEXT  Goliath Biped [goliath-biped-1] is down to three quarters: 22175/30000 HP.
 47.4  ACTION   pod_program {"program": "Laser", "charge": 1}
 47.4  RESULT   Firing the Laser from Pod A at Goliath Biped [goliath-biped-1]. It charges with one more Pod first, for about 2 s. Both Pods then cool down for one and a half times as long as usual.
 52.6  CONTEXT  Laser (charge level 1) hit Goliath Biped [goliath-biped-1]: 21355 to 21094 HP. Ready again in 9 s.
 63.1  CONTEXT  Ready again: Laser (Pod A), P Shield (Pod B).
 69.7  CONTEXT  2B is hurt: 830/1663 HP. Hit by Goliath Biped [goliath-biped-1].
 84.3  CONTEXT  2B is in danger: 390/1663 HP! Hit by Goliath Biped [goliath-biped-1].
 84.3  FORCE    2B is at 390/1663 HP in a fight. Ready to use: P Shield, recovery items (small, medium, large).
                Actions: pod_program, pod_heal, pod_stand_by
                State: 2B: 390/1663 HP, level 28.
                Recovery items: 3 small, 1 medium, 1 large. pod_heal is ready.
                Partner: 9S, 1540/1540 HP, combat style Balanced.
                Objective: Destroy the hostile machine (not marked on the map)
                Hostiles:
                - Goliath Biped [goliath-biped-1]: 15048/30000 HP, 22 m, level 30, boss, attacking 2B, Vedal's lock-on target, your target
                Gun on, target: Goliath Biped [goliath-biped-1], then rule: locked.
                Selected Pod: A (gatling gun), Laser ready.
                Pod B (laser beam), P Shield ready.
                Pod C (missile launcher), Bomb ready.
 87.3  ACTION   pod_heal {"item": "medium"}
 87.5  RESULT   Medium Recovery used on 2B: from 390 to 1221/1663 HP. Left in stock: 3 small, 1 large. Gun on, target: Goliath Biped [goliath-biped-1], then rule: locked. Programs: Laser ready (Pod A), P Shield ready (Pod B), Bomb ready (Pod C).
 89.4  CONTEXT  Goliath Biped [goliath-biped-1] is at half health: 14023/30000 HP.
 91.4  ACTION   pod_program {"program": "P Shield"}
 91.4  RESULT   Firing the P Shield from Pod B. Pod B becomes the selected Pod.
 94.5  CONTEXT  The game switched Pods. The selected Pod is now Pod C (missile launcher).
```
