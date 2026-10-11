# Roadmap (October 2026)

This plan follows a review of the prototype left by the previous agent. It starts with what works, then what keeps the integration from being usable in a real stream.

## What works

- **Bridge and protocol.** The Neuro SDK client, action results, reconnects, the single-force rule, the recorder and the Randy/Gary launchers are solid. It had 149 tests at review time.
- **Native telemetry** on Steam build 7020666. This covers player HP, nearby creatures with game names and exact HP, passive/aggressive state for machines, the human's lock-on target, the quest objective and ordinary NPC conversation text.
- **Native control.** Leased Pod fire and hold go through `ProcessButtons`. F8 gives the Pod back to the human, and control is released when the bridge disconnects.
- **Independent aim** for Pod A's gun, done by redirecting newly spawned bullets toward the game's own lock-on point. Optional R010 Laser use is aimed the same way.

## What gets in the way of a real session

1. **Orders do not survive normal play.** Any pause, menu, conversation, load or death resets Neuro's order to `hold`, and so does switching away from Pod A. In a real playthrough her Pod would be silent most of the time.
2. **Context is telemetry spam.** The combat table is re-sent every 6 s whenever any distance changes. The SDK's best practices warn against exactly this. Nothing tells her when an enemy dies, when 2B is hurt or killed, or when the human takes over.
3. **Action registration churns.** Every pause or conversation unregisters and re-registers every action. The SDK asks for a stable action set.
4. **Context is hard to read.** It is full of codes such as `aggro=? t=yes v=?`, its fields are always unknown (visibility, location), its IDs are opaque (`e-1021e00`), and names carry noise like "(variant unknown)".
5. **Coverage gaps in game modes.** Cutscenes, flight-unit sections and hacking are not detected. There is no area name. Radio and cutscene subtitles are unverified. Pods B and C cannot aim independently. Only R010 is supported as a program.
6. **A suspected interaction bug.** Talking to NPCs reportedly failed while Neuro owned the Pod.
7. **Deployment is Linux/Randy-centric.** It needs an install-flag soup, `g++` and network access for the name catalog, and a Proton launch flow. There is no simple "connect to real Neuro on Windows" path, and the SDK's `NEURO_SDK_WS_URL` convention is ignored.
8. **Docs are evidence logs, not user docs.**

## Milestone 1: companion behaviour that holds up in a session (Python, offline)

- Register one stable action set per connection. Reject calls with clear, actionable messages when the game state does not allow them.
- Standing orders persist for the whole session. Pause, menus, dialogue, loading, death and F8 *suspend* actuation, and play resumes with the same order. A focus is a temporary override that reverts to the standing order once the target is gone.
- Order vocabulary: `hold`, `assist` (2B's lock-on target, else nearest), `nearest`, `protect`, `weakest`, plus `pod_focus`, `pod_engage` and `pod_program`. When the selected Pod cannot aim independently, fall back to firing along 2B's aim while hostiles are present.
- Event-driven context: combat start/end, kills (flagged when the target was Neuro's), 2B HP thresholds and death, objective changes, Pod switches, F8 takeover/return, and program results. During long fights, a low-rate status line. The detailed table goes to forces and encounter starts only.
- Readable Markdown context with friendly per-scene target IDs (`small-stubby-2`).
- Forces only when a decision helps: the first encounter without an order, then rate-limited notable encounters.
- Support `NEURO_SDK_WS_URL`. Add a configurable human name.

## Milestone 2: native coverage (static research on the loaded-code dump, then one consolidated game pass)

- Investigate and fix the NPC-interaction block.
- Detect cutscenes, flight units, hacking and death so the native mode is truthful and no input is injected in those states.
- Report the current area name.
- Pods B and C: independent aim if their projectile paths allow it. Otherwise the Milestone 1 shared-aim fallback applies.
- Equipped programs beyond R010, with shared aim at minimum.
- Verify radio subtitles and cutscene subtitles.

## Milestone 3: ship it

- One install command with all verified features on by default. Windows game discovery. A catalog build that works without `g++`.
- One `niero` command for real Neuro, with a clear console status.
- Rewrite the README. Move the old evidence logs to `docs/history/`.
- Optional OBS browser-source overlay showing what Neuro's Pod is doing.

## Testing policy

Python changes are covered by unit tests and the Randy simulator smoke. The real game is used only at milestone boundaries, in one consolidated pass per milestone, with saves backed up first (`~/niero-save-backups/`).

## Status (2026-10-11)

**Milestone 1: done and verified live.**
- Persistent orders, focus override and the new order vocabulary.
- Event-driven Markdown context with friendly IDs.
- A stable action set and the decision-request policy.
- `NEURO_SDK_WS_URL`, `--human` and `--quiet`.

**Milestone 2: implemented.**
- **Verified live:**
  - Game-flag modes for world, menu, pause and loading, plus the game's own Pod-fire gate.
  - Area names for coded areas (Resistance Camp 160, factory 200/210). The value 0 appears in City Ruins and the Forest alike, so it names nothing.
  - Fire without the press buffer.
  - The generalized program path, tested with the Laser and P Shield.
  - Pod switching (Alt+arrows) and its narration; Pod C missiles and Pod B's beam aimed at Neuro's target.
  - Machine aggression for Medium Bipeds and Flyers (AI mode 0 idle, mode 2 engaged), not only Small Stubbies.
  - The Interact buffer surviving under Neuro's control.
  - The Pod light (opt-in).
  - Radio and banter capture with speakers (prologue).
  - Cutscene mode, and cutscene subtitles with speakers (Chapter 13-01: 9S, Popola, Devola).
  - Flight-unit detection through the game's STA shooting flag (prologue).
  - The android's death and the game-over narration.
- **Static analysis only** (`artifacts/research/`):
  - Prerendered movie subtitles (realtime cutscene subtitles are verified).
  - Hacking detection.
  - Programs other than the Laser and P Shield.
- **Reworked after a live failure:** Pod B's beam ignored the Pod's turned facing. It is now steered by rewriting the beam's end point in the laser update, which is verified.

**Milestone 3: done.**
- `niero install/uninstall/doctor` with Windows Steam discovery and the shipped name table.
- The OBS overlay.
- Rewritten README and docs.
- Repository pushed to GitHub, with CI on Python 3.11.

**Open:**
- Witness a hacking minigame. With the virtual pad (`scripts/game_pad.py`) 9S hacks, but only the instant hack has appeared, at level 99 and at level 28 alike, so level is not the cause. Lock-on didn't take the nearby machine. A scripted hack (for example the tower sequence) is the likely way in.
- Radio speakers: the voice tag must sit right before its line (`<VO_…>` or `<VOIN_…>`, then `\x07`, then the text, seen live). Re-check an unvoiced machine line in the game.
- Area names in open zones: the game's area value is 0 in City Ruins and in the Forest alike, so 0 names nothing. Real codes (Resistance Camp 160, factory 200/210) match their places. A better source would name the open zones.
- Boss aggression: bosses rely on the engaged-AI and damaged rules.
- Windows end-to-end run with the game. The bridge's full test suite passes on Windows in CI, and text files are UTF-8 everywhere, but the game has only run under Linux/Proton.
