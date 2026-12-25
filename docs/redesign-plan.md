# Redesign plan: Neuro as the Pod

Proposal, 24 December 2026, accepted the same day with the review comments applied. It replaces the Open list in [roadmap.md](roadmap.md). It was built on 24 and 25 December, up to and including the parts of M4 that were picked. Only what live pass 1 covered has run in the game: the port, the gun, the Laser, dialogue and a set of native probes. The sections below are the plan as it was made, corrected where the build differs. [design.md](design.md) describes what the code does.

## Summary

Today Neuro's main decision is which enemy the Pod's gun shoots. The recordings show why that does not feel like playing: the gun fires almost all the time whatever she picks, most fights end before she has decided anything, and the human can ignore the Pod completely. Hollow Knight shipped the same design for Evil, and on stream nobody treated the targeting rule as a decision.

The plan makes the whole Pod hers. While she is connected, the human's buttons for the gun, the programs, the Pod switch and the light do nothing, so what she does not do does not happen. The gun stays one of her tools and stops being her job: nothing prompts her about it any more, and it is joined by things that weigh more.

1. Programs. She chooses which Pod program fires, when, at whom, and with how many Pods.
2. The gun. It follows her last instruction: what it shoots (a targeting rule or one enemy) and whether it fires. It is silent until she first sets a target or turns it on.
3. Supplies. She can use a recovery item on the android, with a cooldown of its own so that it does not trivialise fights.
4. Taunt. She can enrage the enemies in front of the android with the game's own taunt. For 15 seconds they deal and take more damage.
5. Self-destruct. She can set off the android's self-destruct, which leaves it on 1 HP.
6. Story choices. When the game offers a dialogue choice, the options go to her and she picks. F8 lets the human take one choice back.
7. Information. She is told what the human reads on the HUD: the objective and its direction, enemy HP, the android's HP and items.

What she hears shrinks to match: one line when a fight starts, one when it ends, a short update only when something she can act on changes, and the story dialogue in full.

Steam patched the game in November and the adapter does not load on the new build. The desktop's install is now on that build, and the adapter is ported to it before any new native work, so that each lever is verified once.

Most of the work is checked without the game: a replay tool over the 70 recorded sessions, a small stand-in for Neuro that runs offline, and one scripted, time-boxed live pass per milestone. Under three hours of scripted live time are planned in total, against 8.2 hours spent so far.

## Findings from the recordings

The numbers come from the last long session (24 October, 64.8 minutes, the Gary stand-in with a local Qwen model) unless stated.

| Measure | Value |
|---|---|
| Fights | 29, median 21 s (quartiles 13 s and 51 s, longest 162 s) |
| Time fighting | about 19 minutes of 65 |
| Pod firing while hostiles were present | 90% of the time |
| Human locked on while hostiles were present | 9% of the time |
| Laser cooldown | about 11 s |
| Neuro's actions | 23 in the hour: 7 orders, 11 program presses (4 refused), 3 focus calls, 2 scans |
| Forced decisions | 11 |
| Context sent to her | 529 messages, 951 characters a minute |
| Context by type | story dialogue 36%, combat status 19%, combat events 14%, "destroyed" lines 12%, pickups 4% |

The order rarely changes anything a viewer can see. The gun fires 90% of the time under every order, and Pod bullets do little damage, so swapping "nearest" for "weakest" among four small machines looks the same on screen. The gun is a poor main job for that reason. It is still worth keeping as a tool: in Hollow Knight Evil used the same kind of rule to bargain with Vedal ("I keep teetering between different tactics to keep you on edge"), and a gun the human cannot fire makes holding it back a decision.

A fight is shorter than a decision. The stand-in took a median of 17 s to answer a forced request and 80 s from a force to a decision. Neuro is faster than a local Qwen (Vedal says the current model reacts at "human reaction times" when it does not stop to think), but she is also talking to him and to chat. A decision that has to be made again in every 21-second fight will mostly arrive late. In the 24 October sessions, 5 of 13 forced order choices re-set the order that was already active.

Her strongest tool sat unused. At an 11 s cooldown, 19 minutes of fighting has room for roughly 90 Laser shots. She fired 7. The Laser is the one thing the Pod does that visibly removes a health bar.

## Her other game integrations

Transcripts and source for four integrations were read for this plan ([sources](#sources)).

| Game | What she owned | What Vedal and the audience reacted to | What fell flat |
|---|---|---|---|
| Outer Wilds (NeuroPilot) | The ship's autopilot. Manual flight was locked. | Every trip was a request she could grant, delay or turn into a crash. Vedal: "a really cool experience. Haven't really had anything like that before." | Commands that needed timing ("Disengage! ... No!"). The crash gag by the third stream. |
| Cyberpunk 2077 (official) | All dialogue and SMS choices, quickhacks, AI driving | Her dialogue choices: the clips found are about those. | Quickhacks: "I am literally just using the first one I see." No clip found is about them or about driving. |
| Hollow Knight (official) | A companion that fires on its own, a targeting rule, the map (taken from the player) | Withholding fire at 1 HP, trading the targeting rule for Geo, the map. | The targeting rule as a tactic. Vedal: "You do, like, no damage." |
| Skyrim (Vituha) | The whole character, through commands that run for 10 to 60 s | One command producing a long visible stretch; free expressive verbs such as `spin`. | Getting stuck in menus and forced prompts. |

Hollow Knight is the closest case, and it is the current Pod design: auto-fire plus a sort order. The sort order only mattered on stream when Evil bargained with it. The map lockout was a one-off for that game and did not return for Silksong; this plan does not copy it.

## Design rules

Each rule is drawn from the evidence above; the reports give the quotes.

1. Give her something the human cannot get without her. Locked flight in Outer Wilds is what produced requests and bargains. Here it is the Pod.
2. One decision should produce seconds to minutes of visible effect. Never ask her for timing.
3. Automation carries out her instruction and does not replace her. The gun keeps doing what she last said while she talks. Until she has given an instruction it is silent, and the human cannot fire it.
4. Her actions should land on the human, as help he needs or as cost he feels, and the same action should be able to do both.
5. Scarce things make decisions. A cooldown or a limited stock gives a choice weight. Unlimited power gets repetitive.
6. Ask for a decision only when the game really has one, and keep fights unforced.
7. Tell her what the human is reading: dialogue, HP, the objective.
8. Errors say what would work. Names match what the human says out loud.
9. A failure of the mod does not interrupt the game. If the bridge or Neuro drops out, the adapter's lease runs out within a second and the buttons work as in the unmodded game. Nothing more is built for playing without her: with the mod broken, the stream stops to fix it.

### Wording

Text for her says what a control does, what it costs, what it can be used on and what it does to the human. NeuroPilot and the Hollow Knight integration do this well ("to help or hinder the player"). Two things stay out: instructions on when to use something, and anything that scripts her personality, such as a suggestion to tease, troll or be funny.

The current intro for the program shows where the line is: "It costs nothing and recharges after a short wait, so use it whenever it's ready in a fight. It matters most against tough enemies and groups, but using it on anything does no harm."

- "It costs nothing" stays. It is information.
- "use it whenever it's ready" goes. It tells her when.
- "using it on anything does no harm" is reworded, because it can be read as "it does no damage". The point is that small enemies are fair targets too.

After: "pod_program fires a Pod program. Programs cost nothing; the Pod that fired needs a cooldown (Laser: about 11 s). Laser is a beam at your target. It works on any enemy, small ones included."

Whether a line is on the right side is a judgement call, so no automated test checks it. All text the integration itself sends her (the intro, action names and descriptions, force queries, context and result templates, but not game dialogue) lives in one file, `neuro_text.toml`, and each milestone ends with your review of what changed in it.

## Limits on Neuro's side

- Her context size is unpublished and small. The plan budgets characters per minute and measures the budget in replay.
- She decides in seconds, longer while she is speaking. No action may depend on sub-second timing.
- She handles a stable set of about 8 to 13 actions and fixates when two actions are near-duplicates.
- Mentioning an action makes her more likely to use it.
- Without any prompt she can drift away from the game. The SDK's answer is a force; the plan keeps two kinds (below).
- The SDK gained two features in November 2026. `speech/started` and `speech/ended` keep her from talking over voiced lines; the bridge adopts them in M1. `silent` forces are for decisions not worth commenting on; the idle check uses one, and the stand-in runs show whether that is worth keeping.

## The design

### Ownership

| Pod function | Today | After |
|---|---|---|
| Gun | The human's until her first order, then hers, with a forced prompt in most fights | Hers alone. One action sets what it shoots and switches it on, another switches it on or off. Silent until she first sets a target or turns it on. Nothing forces a gun decision. |
| Programs | Both can press; she fires the one equipped program | Hers alone. She chooses among the programs equipped on Pods A, B and C. |
| Active Pod | The human's | Hers alone. Switching Pods changes the gun type and the program. |
| Light and taunt | The light is hers | Hers alone. Flashing the light at an enemy is the game's taunt. |
| Recovery items | The human's | Both. She can use one on the android, with a cooldown of her own. |
| Self-destruct | The human's | Both. She can set it off, with a cooldown of her own. |
| Dialogue choices | The human's; she is told the result | Hers. F8 hands the open choice to the human. |
| Movement, camera, melee, evade, lock-on, menus, saving | The human's | The human's |

"Hers alone" means the human's button for it does nothing while she is connected. No setting shares it and no key takes it back. The adapter acts only while it holds a lease from the bridge, renewed ten times a second and valid for at most one second, so the buttons work again only when the bridge or Neuro has disconnected.

In flight-unit sections her gun setting runs the flight unit's guns, which fire where the human steers, and `pod_program` fires its missile burst, as today. Hacking sections are the exception: what fires there is the hacking cursor, and that button stays the human's.

### Actions

Twelve actions and `pod_stand_by`, which exists for forces. An action is registered while the game can take it: `pod_heal` with an item in stock, `reel_in` while the android fishes, `choose` while a choice is hers. `pod_program` and `pod_heal` are registered again when the programs or the sizes in stock change.

| Action | Parameters | What happens | How long it lasts |
|---|---|---|---|
| `pod_program` | `program`: one of the programs she can fire now; `charge`: 0, 1 or 2 | The Pod holding that program becomes active if it is not already, and the program fires. The Laser goes to her target; lock-on programs go to the human's lock-on. `charge` is how many other Pods that are ready fire the same program with it. | The effect, then the cooldown of each Pod used |
| `pod_target` | `target`: a rule (`attackers`, `bullets`, `locked`, `nearest`, `weakest`) or one creature by ID or name | The gun and the Laser aim by that rule or at that creature, and the gun is switched on. A rule stays until she changes it. One creature lasts until it dies, then the last rule applies again. | Until changed |
| `pod_fire` | `on`: bool | On, the gun fires at the current target. Off, it is silent until she switches it on or sets a target. | Until changed |
| `pod_switch` | `pod`: `A`, `B`, `C` | Changes the active Pod, and with it the gun type | Until changed |
| `pod_heal` | `item`: optional size | Uses a recovery item from the human's stock on the android | Instant; ready again after 60 s |
| `pod_taunt` | none | The Pod flashes its light at the enemies in front of the android within 17 m. This is the game's own taunt: a taunted enemy deals and takes 50% more damage, or more if the human has the Taunt Up chip. | 15 s |
| `self_destruct` | none | The android self-destructs as if the human held both sticks: a 2 s countdown on screen, then an explosion that leaves the android on 1 HP. As A2 it starts berserk mode instead. In the Bunker the explosion is ending U. | About 2 s; ready again after 10 minutes |
| `pod_status` | none | Returns the android's HP and items, enemies with names, IDs, HP and taunts, each program's readiness, and the objective's direction and distance | Query |
| `pod_light` | `on`: bool | The Pod's light | Until changed |
| `choose` | `option`, `choice_number` | Answers the dialogue choice on screen | Offered only through a force |
| `partner_stance` | `stance`: one of the game's six combat styles | Sets how the android beside the player's fights, in place of the human's setting | Until changed, or until the partner leaves |
| `reel_in` | none | Reels in the fishing line at the next bite | Until the line is in |

`pod_order` and `pod_focus` merge into `pod_target` and `pod_fire`. The four targeting rules stay as values of `target` (`assist` is renamed `locked`, `protect` is renamed `attackers`), and the `hold` order becomes `pod_fire` off. `pod_scan` becomes `pod_status`. PR #41's `pod_plan` is not taken up. `pod_engage` merges into `pod_target` too: naming a peaceful machine or a calm animal makes it the target, unless the bridge runs with `--no-provoke`. No rule shoots peaceful machines or calm animals, as now, and with `--no-provoke` `pod_taunt` is refused while one is in range, because a taunt turns it hostile.

Notes on these:

- A charge takes 2 s for each extra Pod, and the game runs at half speed while it builds. Each Pod that joins gets a longer cooldown: one and a half times for two Pods, double for three. With one Pod there is nothing to charge and the parameter is not offered.
- Mirage, Wave, Wire and Missile are performed by the android itself: it dashes, is pulled to the target or rides the Pod for a second or two. The first phase kept such programs from her. With programs hers alone nobody else can fire them, so she may, and each description names the movement.
- The 60 s on `pod_heal` is a starting value. It is there so that she cannot keep the android alive through anything, and the first play session tunes it. The 10 minutes on `self_destruct` are a starting value too.
- The game has a setting that switches self-destruct off for 2B and 9S. The action goes through the game's own checks, so that setting still applies.
- On Hard and Very Hard the game switches lock-on off. The adapter switches it back on while she is connected, because the `locked` rule and the lock-on programs aim through it. Nothing else about the difficulty changes.
- The Auto-Use Item chip, which spends a recovery item by itself at 30% HP, has no effect while she is connected. Healing during a fight is hers, or the human's through the menu.

A result states what changed and which programs are ready, because that is the moment she is paying attention. `pod_program` answers before the game has fired, so it only confirms the request. What the program did follows in a line of its own: "Laser hit Medium Biped [medium-biped-3]: 4200 to 1150 HP. Ready again in 9 s."

### Context messages

| Kind | When | Silent | Size |
|---|---|---|---|
| Story dialogue, radio, subtitles | As spoken, through the speech messages | n/a | Unchanged from today |
| Fight start | Hostiles turn aggressive | yes | One line: who, how many, levels |
| Fight update | Only when something she can act on changes: the android crosses 50% or 25% HP, a program becomes ready while enemies remain, a boss loses a quarter, reinforcements arrive. At most one every 5 s. | yes | One line |
| Fight end | Last hostile gone | yes | One line: duration, who destroyed what, damage the android took |
| Events worth a reaction | Android died, a boss appeared, quest completed, the human pats the Pod, the human presses the Pod program button, the human starts a self-destruct, the human takes a dialogue choice with F8 | no, within a budget of 2 a minute | One line |
| Area, objective and quest changes | On change | yes | One line, with the objective's direction |
| Capability card | On connect, then every 10 minutes of play | yes | Under 700 characters |

Dropped: the 20-second combat status, one line per destroyed enemy, and pickup lines. `pod_status` returns them on request.

Target: under 600 characters a minute averaged over the recorded sessions with story dialogue untouched, down from 951, and at most three messages for a fight shorter than 30 s.

### Forces

| Force | Trigger | Options | Priority |
|---|---|---|---|
| Dialogue choice | The game shows a choice | `choose` | medium |
| Critical moment | The android is under 25% HP in a fight, she has an item or a defensive program ready, and no force went out in the last 60 s | `pod_heal`, `pod_program`, `pod_stand_by` | high, ephemeral |
| Idle check | A fight has run for 10 s and she has used no action for 5 minutes of play | her combat actions and `pod_stand_by` | low, silent, ephemeral |

`pod_stand_by` does nothing and exists so that a force can be answered with "no". The start-of-fight, first-fight, notable-enemy and barrage forces are removed. The query text of each force states the situation and nothing else.

While a dialogue choice is open the human's confirm button does nothing. Her answer moves the cursor to her option, where the human sees it, and confirms it a second later. There is no time limit. F8 hands the open choice to the human, and she is told what he picked. That is all F8 does. Shop, bed and save prompts stay with the human. The game's scripts ask most of them in the same window, so the bridge knows them by their text.

The idle check is the one piece here that rests on the SDK documentation alone. Hollow Knight ran with no forces at all and Evil kept acting, with Vedal talking to her throughout. The idle check is a setting, and the stand-in runs decide its default.

### The human's side

- The human has no override for the Pod. F8 hands him the dialogue choice that is open, and nothing else.
- Each of her actions shows in the game itself: the Pod on the HUD changes, the program's effect plays, the HUD prints "Small Recovery used", the gun stops, a taunted enemy glows red.
- The menu stays his. He decides which program each Pod carries, and he can use items there.
- If the bridge or Neuro disconnects, his buttons work as in the unmodded game until she is back.

### The first hours of a new save

A new save has Pod A with Laser and nothing else for hours. Mirage, Hammer, Blade, Spear, P Shield and M Shield are sold at Maintenance Shops for 10,000 G each; other programs come from side quests and later routes, and Pods B and C are optional finds. Until then `pod_program` has one option, `charge` has none and `pod_switch` has none.

The static analysis found a way around this: the game does not check ownership when a program launches, so the adapter can let her fire programs the save does not have yet. That is built behind a switch, `--program-kit`, which is off by default (task 2.10).

## Game build

Steam updated NieR:Automata on 6 November 2026, its first patch since 2021 (Steam build 26534214, which adds Chinese and Korean). The adapter then loaded only on build 7020666, and 134 addresses in `native/` belonged to that build. NAIOM, the input mod, broke on the same update and has a preview release for the new build. NierAutomataAP, an Archipelago randomiser, supports only the new one.

Decided on 24 December: the adapter is ported to the new build, before any new native lever is built. The desktop's state since then:

- The install is on build 26534214. The update was a 115 MB download and went through with the DLC ticked and 164 GB free, so the reported demand for 366 GB of free space did not occur here.
- The complete old build is archived at `/run/media/cdrive/neur-automata/NieRAutomata-7020666/` (41 GB), and the saves were backed up before the update.
- The new executable is no longer wrapped by Steam's DRM, so it can be analysed straight from disk. The old one had to be dumped from the running game.
- A second executable, `NieRAutomataCompat.exe`, ships next to it. Proton starts `NieRAutomata.exe`.
- With the current adapter installed, the new build starts and the adapter stays inactive: it finds its input hook by signature, then stops at the build check.

The new executable is a full rebuild of nearly the same source. A static comparison of the two builds (`port-addresses.md`) gives a new value for each of the 134 addresses in `native/` and for the 61 addresses the new levers need, each one checked by reading the old and new code side by side. Functions moved by many different amounts, so every address has its own entry. All ten hooked functions kept their arguments and their first bytes, and no struct offset the adapter uses moved. The speaker-name table gained a ninth language at its end, which leaves the English slot where it was.

What remains is milestone P: putting the table into the adapter and one live run. It goes alongside the bridge work, which does not depend on the build.

## Native work

Two static passes over the 7020666 executable looked for the way to build each new lever (`rea-pod-verbs.md` and `rea-items-choices-hud.md`, see [sources](#sources)). Every address in the reports is for the old build and goes through the address table before it is used. Live pass 1 ran the checks in the last column on 25 December through the probe; [its results](testing.md#2026-12-25-live-pass-1-steam-build-26534214) say what held. Open after it: Auto-Use Item off (the test save has no such chip equipped), where the taunt's light points, and the Pod switch after the game's own switch.

| Lever | How it is built | Live check |
|---|---|---|
| Lockout | The input hook clears the human's fire, program, Pod-switch and light inputs while the adapter holds the lease. The gun part exists today; the bridge now claims it from the moment she connects. | Live pass 1 for the gun, live pass 2 for the rest |
| Pod switch | A one-frame press of the game's "next Pod" input, repeated until the active-Pod index is the wanted one; after three tries the action reports that it could not switch. The game ignores the press while the human holds lock-on or a program is charging, so the request waits up to 2 s. | Press next and previous, once after a program launch; 3 min |
| Program on another Pod | Switch, then the existing program press. Cooldowns are kept per Pod. | With the switch |
| Charged program | Hold the program button and read the Pod's charge level, which rises every 2 s up to the number of other Pods that are ready. Every program but Scanner charges. | One charge with two Pods; 3 min |
| Program the save does not own | Write the program's id into the active Pod's entry of the equipped-program table, press, and restore the entry once the launch has been seen. Restored too early, the program button stays stuck; never restored, the human's loadout has changed, so a menu, save or load restores first. | One write test; 5 min. Whether the HUD icon follows is unknown. |
| Recovery item | The game's own item-use function, then its HUD line and sound. The function checks nothing, so the adapter checks that the android is alive and not at full HP, the item is in stock, and no cutscene, menu, choice or hacking is running. The cooldown is kept by the bridge. | One use; 2 min |
| Auto-Use Item off | The adapter skips the game's auto-use function while it holds the lease | Drop under 30% HP with the chip equipped; 2 min |
| Lock-on on Hard | The player's lock-on update reads the difficulty in one place and drops the lock at Hard and above. The adapter skips that test while it holds the lease. This comes from reading that one function in the old build; the other difficulty tests in the player code are about damage and aim assist. | Lock on at Hard; 3 min |
| Taunt | Six flashes of the Pod's light with gaps under a second, at enemies within 17 m and inside the light's cone. The adapter already writes the light state. A taunted enemy carries a 15 s timer and a damage multiplier that the adapter can read. The gun pauses during the flashes. In live pass 1 one run of flashes taunted all three machines within 8 m. | Flash at one enemy and read its timer; 3 min. Open: whether the light can follow her target or only the human's camera. |
| Gun cadence | At Pod level 3 and 4 a held trigger charges a large shot that fires on release. The adapter never releases, so these shots never happen. With the gun on, the adapter copies the cadence of the game's own Auto-Fire chip: 150 frames held, 90 released. Live pass 1 showed that 150 frames fully charge the level-3 shot and that the level-4 shot needs about 180, so at level 4 the adapter holds for 200. | One fight at Pod level 3 |
| Dialogue choice | The adapter already hooks the choice window. There it reads the options, holds back the human's confirm, writes the cursor to her option each frame and confirms. F8 stops all of that for the open choice. | A read-only log at one choice, then one held choice and one F8; 10 min |
| Self-destruct | No input bit starts it. A new hook on the function that reads the two-stick input answers "held" for the local player through the first phase, about 125 frames. Every check the game makes stays in force. The recording of live pass 1 shows the explosion within 0.1 s of the second phase. | One full run and one stopped early; 3 min |
| What the human does | Patting the Pod, the two phases of a self-destruct (a 2 s countdown that can be cancelled, then the explosion) and A2's berserk are player actions with known ids | Read during the pass |
| A line of text on screen | The game's radio-subtitle window takes free text and shows it for 3 s. The call has to come from the UI step while the story windows are idle, and the line is filtered out of the adapter's own text capture. | One line; 2 min |

The passes also corrected the first phase's notes:

- After Blade, the shields, Decoy and Repair the game switches to the next idle Pod by itself. The adapter must report that switch as the game's. Live pass 1 saw no switch after a P Shield launched through the table write; an ordinary launch is checked in live pass 2.
- `programs.hpp` marks Mirage and Wave as programs that leave the android alone. They do not.
- The input hook runs on any of up to six worker threads. Item use is safe there, because the game's own Auto-Use Item runs in the same kind of job. Anything that touches a window goes through the UI-step hook.
- Easy mode has chips that fire, launch programs and switch Pods by themselves, and they press the buttons after the adapter's hook has run. The mod is not meant for Easy, and nothing is built against them.

One lead is left. The game raises a flag shortly before an attack hits the android; live pass 1 logged it through seven melee hits and never saw it set.

## Testing

Five kinds of check, cheapest first. A change uses the cheapest one that can show it works.

| Check | Covers | Cost | When |
|---|---|---|---|
| ruff, pytest, fast native tests | Logic | Seconds | Every PR |
| Replay | What she would hear and when, over recorded sessions | Under a minute | Every PR that changes context, forces or actions |
| Stand-in | How a small model uses the actions under a context budget | Minutes, no game | Once per milestone, and when action wording changes |
| Scripted live pass | Native behaviour in the real game | 45 to 75 minutes | Once per milestone |
| Play session | Whether it is fun | 30 to 45 minutes of your time | After M2 and after M3 |

### Replay

`neur-automata replay <recording>` feeds the 10 Hz snapshots of a recorded session through the current bridge on a virtual clock and writes the messages, forces and registered actions she would have received. It prints characters a minute by message type, messages per fight, loud messages a minute, forces, and the windows in which each action was available (program ready with a hostile present, android under 25% with an item in stock). Old recordings cannot show the effect of new actions, so replay answers "what does she hear and what could she have done", and the stand-in and the live pass answer the rest.

### Stand-in

`neur-automata standin` is a small Neuro-API server with a language model behind it. It keeps a deliberately small rolling context, mixes in distractor chat lines, and answers after a delay. It runs against a replay, against the scripted simulator (extended with a short mob fight, a long boss fight, a quiet walk and a dialogue choice), or against the live game. The model is any OpenAI-compatible endpoint; the default is a local model through Ollama on the desktop's GPU, which is not installed there yet. Gary's README says models under about 20B understate her, so a 12B model is the pessimistic case and a 27B model, slow on this GPU but fine offline, the realistic one. Gary stays installed but is no longer part of the routine.

### Live pass rules

These exist because the first phase spent 8.2 hours in the game.

- A live pass happens at the end of a milestone, or when a native unknown blocks the next one. A bridge-only change never gets one.
- The checklist is written into [testing.md](testing.md) before the game starts. Each item names the save slot, the action, the expected observation and the evidence to keep.
- The pass has a time box. An item that fails gets one retry, then it is written down and moves to the next pass.
- Native changes are batched so that one build covers a whole milestone.
- Every pass is recorded and joins the replay corpus.
- Slot 0 is never loaded. Saves are backed up first and the game is quit without saving. Audio stays muted.

### Pull requests and review

Each task below is one pull request, written by an Opus 5.6 delegate and reviewed once by Gemini 4 Neon, with the checks run locally because Actions is out of minutes. A pull request that changes `neuro_text.toml` says so in its description, and the changes of a milestone are put to you together at its end.

## Milestones

Each numbered task is one pull request. "Replay" means the seven Gary sessions of 24 October.

### M0: instruments and cleanup

This milestone needs no game.

| # | Task | Done when |
|---|---|---|
| 0.1 | `replay` command with the metrics above | Replaying a session with today's bridge gives per-type character counts within 5% of what the recording holds, and the baseline table is in testing.md |
| 0.2 | `standin` server, plus four simulator scenes (mob fight, boss fight, quiet walk, dialogue choice) | A stand-in run over the boss scene completes offline and reports actions used, invalid calls, repeats and decision delay |
| 0.3 | One file for the text sent to Neuro: every string the integration itself sends her moves into `neuro_text.toml`, wording unchanged | Replay output is identical before and after |
| 0.4 | Cleanup | PR #41 closed, the SDK copy updated to the November release, roadmap.md pointing here, stale branches and worktrees removed |

### M1: the new surface on the current adapter

Bridge only. This milestone removes about as much code as it adds.

| # | Task | Done when |
|---|---|---|
| 1.1 | Remove the four old forces and the 20-second status. `pod_target` and `pod_fire` replace `pod_order` and `pod_focus`; the controller keeps its rules. The bridge claims the gun from the moment she connects, silent until she turns it on. | Tests for the removed paths are gone and the rest pass |
| 1.2 | `pod_status` (from `pod_scan`) and `pod_stand_by` | Simulator scenes pass |
| 1.3 | Fight start, update and end lines; the loud budget; results that carry state; the capability card; no pickup or per-kill lines | Replay: under 600 characters a minute with story dialogue unchanged, and at most three messages for a fight under 30 s |
| 1.4 | Critical-moment force and idle check | Replay: no other force fires; the critical force fires on the recorded low-HP moments |
| 1.5 | Intro and action descriptions rewritten as described under [Wording](#wording) | Your review of `neuro_text.toml` |
| 1.6 | Speech messages for voiced lines | Replay shows story lines as speech messages and no longer as context |

After 1.6, one stand-in run over the replays and the simulator is saved as the reference for M2.

### P: port to the current Steam build

Native only. It runs alongside M0 and M1 and changes no behaviour.

| # | Task | Done when |
|---|---|---|
| P.1 | Pseudocode corpus for the new executable, and an address table from the old build to the new one for every address in `native/` and every address the new levers need | Done on 24 December: `artifacts/research/restart-1224/port-addresses.md` and `port-26534214/addresses.tsv` |
| P.2 | The adapter holds one address struct per build and picks it by the executable's timestamp and size; struct offsets stay shared. Nine expected-bytes checks get per-build values. The text-channel switch and the laser return addresses, which have no check of their own, become tables in the same struct. The installer and `doctor` accept the new executable's hash, name the installed build and reject `NieRAutomataCompat.exe`. | Native tests pass for both tables, including one that every field is set and no address appears twice |
| P.3 | Probe build: read-only samplers for the fields in [Native work](#native-work) and debug commands for its write tests, behind `install --probe`, driven by `neur-automata poke` | Builds; the fast native tests pass |
| P.4 | After live pass 1, remove the old build's table, since nothing can test it any more | Done on 25 December: `native/addresses.hpp` holds build 26534214 only, and the native tests pass |

**Live pass 1** (75 minutes at most, on the new build, slots 2 and 3). Thirty minutes for what only a live run can show about the port: every hook installs and the game stays stable, the gun, the Laser and the Pod B beam land where ordered, dialogue and speaker names arrive correctly labelled, and the values read from memory are sane, checked with `scripts/probe_findings.py` and a short fight. Ten minutes for M1: the gun silent at connect with the human's trigger dead, then `pod_fire` on and off, `pod_target` and the critical force. Thirty minutes for the live checks listed under [Native work](#native-work). Five minutes for shot interception.

It ran on 25 December in 57 minutes: [results](testing.md#2026-12-25-live-pass-1-steam-build-26534214). The port held. The Pod B beam, shot interception and the M1 rows were not exercised and move to live pass 2.

### M2: new Pod actions

Native and bridge. One adapter build covers the whole milestone. All of it is built, and none of it has run in the game yet.

| # | Task | Done when |
|---|---|---|
| 2.1 | Snapshot protocol 5: the active Pod, every Pod's program, cooldown and charge level, recovery items by size, taunted enemies, the human's pat and self-destruct, and the dialogue options when a choice opens. The bridge reports a stale installed DLL (issue #22). | Native tests; the simulator sends the new fields |
| 2.2 | Pod switch; `pod_switch`; `pod_program` with a `program` choice across Pods | Simulator; live pass 2 |
| 2.3 | Lockout: the human's program, Pod-switch and light buttons do nothing while she is connected, and F8 no longer returns the Pod | Live pass 2 |
| 2.4 | `pod_heal` with its cooldown; Auto-Use Item off | Live pass 2 |
| 2.5 | Charged programs | Live pass 2 |
| 2.6 | `pod_taunt` | Live pass 2 |
| 2.7 | Gun cadence: release for charged shots | Live pass 2 |
| 2.8 | Lock-on on Hard | Live pass 2 |
| 2.9 | `self_destruct` with its cooldown | Live pass 2 |
| 2.10 | Programs the save does not own, behind `--program-kit`, if the write test in live pass 1 held | Live pass 2 |

**Live pass 2** (60 minutes at most, slot 3, Desert chapter 03-01). Each new action once in a real fight, driven through Randy's inject port from a script. Then the gates: a reconnect, pause, a menu and a cutscene. Then ten minutes with the stand-in connected. Fifteen of the minutes are for [what live pass 1 left](testing.md#for-live-pass-2).

**Play session 1** (yours, 30 to 45 minutes) with the stand-in as Neuro. This is the first point at which the question "is it fun" can be answered, and what you report decides the order of M3.

### M3: story and navigation

Built before play session 1. The choice, the objective and the line for the human have run in live pass 2; a side-quest offer has not.

| # | Task | Done when |
|---|---|---|
| 3.1 | `choose`: a force built from the options on screen, the cursor held on her answer, and F8 as the human's override | Simulator dialogue scene; live pass 3 |
| 3.2 | The objective and the nearest access point in `pod_status` and on change | Replay; live pass 3 |
| 3.3 | Quest offers as choices, if they use the same window | Live pass 3 |
| 3.4 | A line in the radio-subtitle window for those of her actions the game does not show by itself: a new target, the gun turned on or off | Live pass 3 |

**Live pass 3** (45 minutes at most). A side-quest offer, a story choice reached through Chapter Select, one choice taken with F8, a cutscene, and a walk to an objective.

**Play session 2.**

### M4: optional levers

Built on 25 December. All three ran in live pass 2:

- 9S's stance (`partner_stance`). The game keeps the partner's combat style in one global, the setting "Partner NPC Combat Style". See [design](design.md#the-partners-combat-style).
- The Scanner, as one more program of `pod_program`. She is told how many hidden items it found and where the nearest one is.
- Fishing (`reel_in`).

Dropped: sending the Pod to a position. The game's mode for it is a teleport, the Pod points at nothing there, and the human cannot glide meanwhile.

Open, each until there is evidence that it is cheap or wanted:

- Free text from her inside the game: a subtitle line she writes herself, or the route NierAutomataAP uses on the new build, a mail in 2B's mailbox with a sender, a title and a body.
- Loading next to NAIOM, which is also a `dinput8.dll` and can chain-load a second one.
- Getting it ready for someone else's machine: a Windows run, install notes, the Neuro and Evil character ids.

## Leftovers from the first phase

- Old checkout on the desktop (`~/niero-sama`): same commit as this repository and no uncommitted work. Its git-ignored `artifacts/` (929 MB of recordings and research), `.research/` and `.tools/` are now in this repository's folder, and this repository has its own virtualenv. What remains there is a virtualenv, caches and nine worktrees on merged or closed branches, all clean. It can be deleted.
- The Pi has this repository on `feat/fight-plans` (clean) and the pre-rewrite `~/Projects/niero-sama` with nine stale worktrees. One T3 worktree there held an uncommitted "directed mode" experiment in the old package; it is saved as `artifacts/research/restart-1224/directed-mode-experiment.patch`. Its idea, a gun the human keeps until she takes it, is dropped.
- PR #41 (fight plans) is superseded: it replaces five targeting orders with seven targeting plans. Close it. Its enemy-kind naming and last-hit tally are reused in the fight-end line.
- PR #33 (stale room) stays closed.
- Issue #22 (stale installed DLL after an upgrade) becomes more likely to bite as the snapshot format changes in M2, so it is scheduled there.
- Shooting down enemy bullets ran twice in live pass 2, each time with a single orb of a Flyer, and the orb was gone. Since 25 December it is a target of its own, the rule `bullets`, and the Pod does it under no other rule.

## Product decisions

Made on 24 December 2026 unless noted.

- The Pod is hers alone: gun, programs, Pod switch and light, with no shared mode and no key that takes it back.
- Flight-unit sections stay with her too. Her gun setting runs the flight unit's guns and `pod_program` its missile burst.
- The gun is silent until her first instruction. Setting a target switches it on, so that picking one is a single decision; `pod_fire` off silences it (decided on 25 December).
- The Pod may be set on peaceful machines and animals by default (decided on 25 December). She does it by naming one in `pod_target`; no rule picks one. `--no-provoke` turns it off.
- Her dialogue choice binds, with no time limit. F8 hands the open choice to the human and does nothing else.
- She may fire the programs that move the android.
- She can set off a self-destruct, with a 10-minute cooldown to start. The game's own setting that switches self-destruct off still applies, so the human can take it from her in the options.
- `pod_heal` has a 60 s cooldown to start. Both cooldowns are tuned in play session 1. `neur-automata review` lists for each session how the healing cooldown met the moments of danger (decided on 25 December).
- No action of hers is refused to protect the human from its consequences. The self-destruct works in the Bunker too, and choices that spend money, pick an arena rank or replace the chips are hers. So are the questions of the last ending, which delete all save data after six times Yes. Beds, saves and shops stay with the human, because those are the human's own menus (decided on 25 December).
- No jukebox music and no animal bait for her outside fights (decided on 25 December).
- Lock-on is on at Hard and above whenever she is connected, with no setting.
- Programs the save does not own sit behind `--program-kit`, off by default.
- If the bridge or Neuro disconnects, the human's buttons work as in the unmodded game within a second.
- No HUD chip is taken from the human, and the Auto-Use Item chip has no effect while she is connected.
- The mod is not built for Easy mode.

## Sources

All under `artifacts/research/restart-1224/` (git-ignored, local):

- `realtime-others.md`: Outer Wilds, Cyberpunk 2077 and Hollow Knight, from source and stream transcripts.
- `skyrim.md`: the Skyrim integration.
- `sdk-ecosystem.md`: the Neuro SDK since August, her constraints, other integrations, test stand-ins.
- `native-levers.md`: what the adapter does today and what each new lever would take. The two static passes correct it in places.
- `nier-mods.md`: other NieR:Automata mods and the game's own assist features.
- `rea-pod-verbs.md`, `rea-items-choices-hud.md`: static analysis of the executable for the new levers.
- `port-addresses.md`, `port-26534214/addresses.tsv`, `port-26534214/migrate.py`: the address table from build 7020666 to 26534214 and the script that produced it.
- `stats.py`: the script behind the recording numbers.
