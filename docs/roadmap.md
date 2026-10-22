# Roadmap (October 2026)

This plan followed a review of the prototype left by the previous agent. Milestones 1 and 3 are done, and Milestone 2 is implemented. The Status section below lists what was verified in the game, and the Open list names what remains.

## Starting point

The prototype had a solid bridge and protocol with 149 tests, native telemetry on Steam build 7020666, leased Pod fire with F8 and disconnect release, and independent aim for Pod A's gun and the R010 Laser. It was not usable in a real session. Any pause, menu, conversation, load or death reset Neuro's order to `hold`. Context was a combat table re-sent every 6 s, full of codes such as `aggro=? t=yes v=?`, with no events for kills, damage or takeovers. Every pause re-registered every action. Cutscenes, flight and hacking were not detected, and there were no area names. Pods B and C could not aim independently, and R010 was the only program. Talking to NPCs reportedly failed while Neuro owned the Pod. Setup needed Linux, Randy and many install flags, and the docs were evidence logs. The milestones below addressed each of these.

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
- One `neur-automata` command for real Neuro, with a clear console status.
- Rewrite the README and the docs for users.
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
  - Hacking detection (9S's minigame in the desert, Chapter 03-01).
  - The android's death and the game-over narration.
- **Static analysis only** (`artifacts/research/`):
  - Prerendered movie subtitles (realtime cutscene subtitles are verified).
  - Programs other than the Laser and P Shield.
- **Reworked after a live failure:** Pod B's beam ignored the Pod's turned facing. It is now steered by rewriting the beam's end point in the laser update, which is verified.

**Milestone 3: done.**
- `neur-automata install/uninstall/doctor` with Windows Steam discovery and the shipped name table.
- The OBS overlay.
- Rewritten README and docs.
- Repository pushed to GitHub, with CI on Python 3.11 and 3.13.

## Static reverse-engineering pass (2026-10-22)

A static pass over the decrypted executable with REA (Ghidra) added these, all **not yet verified in the game**:
- Wildlife aggression, enemy levels, the boss under the boss bar, shields, allied machines (never shot), the room-based location, the objective direction, the last hitter, kill credit, pickups, perfect dodges, the nearest access point, the partner's HP, side quests and level-ups. These are on by default.
- Shot interception, the game's own speaker names and line of sight. These are opt-in install flags.

A second model re-derived the default-on reads from the binary and confirmed them, except the camera's forward sign used for directions. `scripts/probe_findings.py` checks most new reads against the running game in one pass; the partner, recovery items and pickups are checked against the game's own HUD and menus instead.

**Open:**
- Radio speakers: the voice tag is the game's own message id, so it sits right before every line that has one; `n02` is the stock machine voice, now named "Machine". The game shows no name in radio and banter windows and hides some speakers on purpose (`mask`, shown as ？？？, about 200 lines including Adam, Eve and A2), but the voice tag still names them, so the context can spoil a hidden identity. Reading the game's own `xti` and `mask` options needs a hook on the message composer `8b8320`; see `artifacts/research/speakers.md`.
- Area names in open zones: the adapter now reports the game's room id, which names the open zones (see native findings, "Current room"). Verify live, starting with the Forest after Chapter Select.
- Boss aggression: a boss under the game's boss bar now counts as hostile (see native findings, "Bosses, levels, shields and player stats"); verify the bar's handles live.
- Windows end-to-end run with the game. The bridge's full test suite passes on Windows in CI, and text files are UTF-8 everywhere, but the game has only run under Linux/Proton.
