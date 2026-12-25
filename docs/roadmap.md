# Roadmap (October 2026)

The prototype was reworked in three milestones. The Status section records what each delivered and what was verified in the game, and the Open list names what remains.

The plan for the next phase is [redesign-plan.md](redesign-plan.md), accepted on 24 December 2026. It replaces the Open list below.

## Status (2026-10-11)

**Milestone 1: done and verified live.**
- Persistent orders, focus override and the new order vocabulary.
- Event-driven Markdown context with friendly IDs.
- A stable action set and the decision-request policy.
- `NEURO_SDK_WS_URL` and `--human`.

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
- Rewritten README and docs.
- Repository pushed to GitHub, with CI on Python 3.11 and 3.13.

## Static reverse-engineering pass (2026-10-22)

A static pass over the decrypted executable with REA (Ghidra) added these, first from static analysis alone:
- Wildlife aggression, enemy levels, the boss under the boss bar, shields, allied machines (never shot), the room-based location, the objective direction, the last hitter, kill credit, pickups, perfect dodges, the nearest access point, the partner's HP, side quests and level-ups. These are on by default.
- Shot interception, the game's own speaker names and line of sight. Shot interception is an opt-in install flag; the other two are on by default.

A second model re-derived the default-on reads from the binary and confirmed them. A live session on 2026-10-22 then confirmed most of them in the game, including the camera's forward sign; hack results were dropped because the game disproved their static model (see [testing](testing.md)). `scripts/probe_findings.py` checks most new reads against the running game in one pass; the partner, recovery items and pickups are checked against the game's own HUD and menus instead.

**Open:**
- Entity handles are reused with the same generation, so a new machine can inherit a dead one's alias (seen live on 2026-10-22). Kill credit already forgets a handle once it is alive again.
- Verify live: shot interception, and with it the barrage line, the barrage request and the shooter's name (`+da0` resolved to the firing machine). Check that 3 shots held for 0.3 s tells a barrage from stray fire.
- Verify live: perfect dodges, quests and level-ups, and a masked speaker line.
- Radio speakers come from the game's message composer and its own English names by default, verified live on 2026-10-22. A masked line (one the game shows as ？？？) is still unverified live. If the composer hook cannot install, the adapter falls back to the voice tag, which names speakers the game hides (about 200 lines, including Adam, Eve and A2).
- Verify live: Neuro's flight-unit gun and missile burst, and flight creature rows to 200 m.
- Verify live: fast travel names the access point. Travel City Ruins to Resistance Camp from the pause map, then to a Park Ruins point, the Bunker, and a Factory point (`ft_RMI`/`ft_RMI2`, which take their own branch in the game). Each trip must give one "fast travelled to" line and no "entered" line for the same arrival, even if the room settles after the load ends. Also check `pascal_named`: false on a save before the village is named (the fast-travel list shows "???" there, and Neuro hears "an unnamed village"), true on the slot 3 100% save.
- Pod A's reach against a boss beyond 80 m: bosses under the boss bar are now reported at any distance, but no shot has yet been seen to land past 80 m.
- Windows end-to-end run with the game. The bridge's full test suite passed on Windows in December 2026, before CI dropped its Windows job, and text files are UTF-8 everywhere, but the game has only run under Linux/Proton.
