# Architecture

```text
NieR:Automata ── dinput8.dll ── TCP 127.0.0.1:9877 ── neur-automata bridge ── WebSocket ── Neuro (or test server)
                  (native/)       JSON lines           (src/neur_automata/)    NEURO_SDK_WS_URL
```

The integration splits into two processes with separate responsibilities. The native adapter (`native/dinput8.cpp`, built as `dinput8.dll`) loads into NieR:Automata as a DirectInput proxy, reads game memory, installs MinHook hooks, and enforces safety gates; it knows nothing about Neuro. The Python bridge (`src/neur_automata/`) speaks the [Neuro SDK](https://github.com/VedalAI/neuro-sdk) WebSocket protocol, tracks scene state across snapshots, turns game events into context and speech messages, and sends control commands back to the adapter; it knows nothing about game memory layouts.

## Adapter protocol

The bridge listens on `127.0.0.1:9877` and the adapter connects to it. Both sides exchange newline-delimited JSON at 10 Hz.

- **Snapshots** (adapter to bridge, under 64 KiB) carry the current game mode (`world`, `menu`, `paused`, `cutscene`, `loading`, `hacking`, `flight`, or `dead`), android HP and level, owned Pods with equipped programs and cooldowns, recovery items by size, up to 128 nearby creatures (HP, level, hostility, line-of-sight visibility, boss, shield, and taunt state), nearby enemy bullet counts, partner android state, objective and access-point markers, fishing state, open dialogue choice, new dialogue lines, opened in-game documents, and `pod_feedback` (status and rejection reason for pending program, switch, heal, taunt, and self-destruct requests).
- **Controls** (bridge to adapter) carry the Pod lease flag (`takeover`), gun fire state, optional target entity handle, bullet-interception flag (`intercept`), Pod light state (`light`), partner combat stance (`partner_stance`), nonce-numbered requests (`program_nonce`, `switch_nonce`, `heal_nonce`, `taunt_nonce`, `self_destruct_nonce`), and dialogue choice hold/answer fields (`choice_menu`, `choice_option`).

Both frame types carry a `protocol` version (currently `9`, defined in `native/protocol.hpp` and `src/neur_automata/models.py`). If an installed DLL speaks another protocol, the bridge refuses control and logs an upgrade instruction, and `neur-automata doctor` detects the mismatch offline.

## Safety and the lease model

Pod control uses a **1-second lease** renewed at 10 Hz by incoming Control messages.

- If the bridge disconnects, the adapter releases control immediately. If frames stop arriving, the lease expires within a second and normal player controls resume.
- Input injection runs only when the game's flags report normal gameplay or active flight-unit shooting, Pod fire is allowed by the game, player and Pod handles are valid, and no menu, pause, cutscene, conversation, or hacking screen is open.
- Pressing Interact pauses Neuro's fire and program presses for 0.5 s so interactions are not interrupted.
- All game memory reads go through `ReadProcessMemory` on the game process so stale pointers fail safely instead of crashing.
- Nonce-numbered requests (`program`, `switch`, `heal`, `taunt`, `self_destruct`) execute at most once per nonce on a given adapter connection, and the bridge never resends an in-flight single-use request (`pod_heal` or `self_destruct`) across a new adapter connection. Together these prevent retries or reconnects from double-spending an item or repeating an action.
- While the Pod lease is active, the adapter suppresses the Auto-Use Item chip on foot and, on Hard and Very Hard, patches the single difficulty-check byte that disables lock-on (restoring the byte when the Pod lease ends or the DLL unloads).

## Pod control

- **Targeting and gun state.** `pod_target` selects a rule (`locked` for the player's lock-on target or nearest hostile; `bullets` for destructible orange enemy shots within 15 m, switching to Pod A) or a specific creature by ID or name, and turns firing on. `pod_fire` switches firing on or off without changing the target. For `locked` and named creatures, the bridge resolves the entity handle from Snapshots and sends `target`; for `bullets`, the bridge sets `intercept: true` in Controls and the adapter tracks nearby destructible enemy shots locally each frame. A named creature overrides the rule until it dies or disappears; peaceful machines and calm animals are only targeted when named (and rejected under `--no-provoke`). Allies are never targeted. Line of sight uses the game's bullet-collision ray, and the rules skip a target that takes no damage for 8 s while other hostiles are present.
- **Independent aim.** Pod A bullets and Pod C missiles are redirected at spawn toward the target's lock-on aim point (`ExLockOn` component) without moving the player's camera or lock-on. Pod B's laser beam end point is rewritten inside the beam update hook. Among Pod programs, only Laser aims at Neuro's target; other programs use the game's own targeting.
- **Programs and the program kit.** `pod_program` triggers an equipped program on the Pod carrying it (or a kit program on the selected Pod if ready, otherwise another ready Pod), supporting multi-Pod charging and queuing requests made during a pause, cutscene, or the final 10 s of a cooldown (a Laser request with no target also waits up to 30 s for one). By default (disable with `--no-program-kit`), Neuro can also fire 11 programs (Laser, Hammer, Blade, P Shield, M Shield, Decoy, Slow, Repair, Bomb, Gravity, and Volt) when no Pod has them equipped. Mirage, Wave, Wire, and Missile are excluded because they take over android movement, Scanner because it uses separate input handling, and Spear because it keeps reading the equipped slot while active. The adapter hooks the game's press and launch functions, swapping the requested program ID into the active Pod's table entry right before calling each original function and restoring the player's equipped ID before returning, so saves and menus keep the player's loadout.
- **Flight units and hacking.** In flight-unit shooting sections, `pod_fire` runs the unit's guns and `pod_program` fires its missile burst; specific creature targeting is refused because the unit fires where the player steers. During hacking, the Pod lease ends so the player keeps the fire button for the hacking cursor.
- **Other Pod actions.** `pod_light` writes the desired Pod light state in Controls. `partner_stance` hooks the game's combat-style getter for the partner AI only, leaving the saved setting intact. `pod_heal` calls the game's item-use function. `pod_taunt` pauses the gun and flashes the Pod light six times. `self_destruct` reports both sticks held to the game's local-player check; the game's self-destruct setting binds 2B and 9S, while A2 can always enter berserk mode.

## Dialogue choices

Dialogue choices use a separate 1-second lease (`choice_menu`) because the Pod lease ends when a conversation opens. While the adapter holds the choice (suppressing the player's confirm input), the bridge registers `choose`, requiring a per-menu `choice_number` so delayed replies cannot answer a newer prompt. Once Neuro answers, the bridge sends `choice_option` and the adapter moves the cursor to her option and confirms it a second later so the player can see her pick on screen first. Pressing **F8** releases the current choice back to the player immediately and tells Neuro what they picked.

Bed rest and save prompts, colosseum save prompts, shops, camera settings, and the partner-style prompt are matched by English text in `src/neur_automata/choices.py` and stay with the player. Non-English game text leaves all choices with the player. When `--keep-save-data` is set, the bridge omits the Yes option on the final ending's save-deletion prompts.

## Context and decisions

Bridge-generated text lives in `src/neur_automata/data/neuro_text.toml` (aside from fallback speaker names in `SPEAKERS` in `src/neur_automata/context.py`). In the Neuro SDK, context messages with `silent: true` update Neuro's context without prompting a reply, while `silent: false` invites a reaction.

- **Dialogue and speech.** Lines with a speaker use `speech/started` and `speech/ended` messages outside fights so Neuro avoids talking over dialogue; during combat, they fall back to grouped silent context lines so rapid chatter does not starve her turns, except a radio call that started before the fight, which continues as speech for up to 45 s. Speakerless text (captions, titles, and non-voiced UI lines) goes out as silent context. Speaker names come from the game's English `CharName` table or the fallback `SPEAKERS` map in `context.py`; speakers the game masks as `？？？` stay unnamed to avoid spoiling hidden identities.
- **Throttled combat narration.** Fights emit a start line, updates at most every 5 s on actionable changes (boss quarter-HP drops, reinforcements, or a program coming off cooldown), low-HP updates without that 5 s wait, program outcomes once known, and a fight-end summary. An update that goes out anyway ends with the hostile that has shot at the android in the last 5 s, unless it is the current target or the same update says that it hit the android; the status names it too. When `bullets` was the target in a fight, the summary says for how long and how many shots the gun sent at enemy bullets (`intercept_shots`, which counts shots redirected, not bullets destroyed). A periodic status summary of available tools goes out on connect and every 10 minutes of active gameplay. High-signal events (such as android death, boss appearance, opened documents, quest starts, completions, or failures, Scanner finds, Pod pats, human self-destruct, F8 choice takeovers, fishing catches, and notable action outcomes) go out with `silent: false` within a budget of 2 per minute, except deaths, which are always non-silent.
- **Forced decisions (`actions/force`).** Sent only in three cases (`pod_stand_by` is registered only while a combat prompt is open so Neuro can decline):
  1. Open dialogue choice: `choose` (`priority: medium`).
  2. Critical low HP in combat (under 25% HP or within one hit of the hardest hit taken in the fight) when a recovery item, Repair, or a shield is ready: `pod_heal`, `pod_program`, `pod_stand_by` (`priority: high`).
  3. Combat idle check (5 minutes of active play without an action once a fight passes 10 s): `pod_target`, `pod_fire`, `pod_program`, `pod_taunt`, `pod_stand_by` (`priority: low`, `silent: true`; disabled with `--no-idle-check`).
