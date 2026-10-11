# Verification record

Local verification on 2026-09-26 used Linux, Steam build 7020666, and Proton 10.0. The installed executable SHA-256 is `042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8`. Findings for this build are not compatibility claims for other releases.

| Component | Evidence | Status |
| --- | --- | --- |
| Protocol and controller | `pytest -q`; loopback WebSocket tests | Tested locally |
| Official Randy and simulator | `scripts/smoke_randy.py`; `artifacts/randy-smoke-20260926T113333Z/summary.json` | Simulated effects and disconnect behavior verified |
| Native DLL and telemetry | `artifacts/native-pass-2/` and [runtime findings](native-findings.md) | Loaded under Proton; player, HUD-matching HP, Pod owner, wildlife, and objective observed |
| Native dialogue | Visible 9S conversation, native event, bridge trace, and Randy forwarding in `artifacts/native-pass-2/` | Verified for ordinary conversation; broader radio/cutscene coverage pending |
| Native Pod fire and hold | Correlated Randy actions, game fire bit, and visible Pod shots in `artifacts/native-pass-2/` | Verified in observed ground gameplay |
| Dialogue control gate | Conversation panel state and fire suppression in live session | Verified for observed ordinary conversation |
| Bridge disconnect release | Fire bit `64` to `0` in approximately 23 ms in one measured pass | Verified in that pass; one-second lease bound remains |
| Independent Pod A aim | `independent-aim-evidence.json`: 145 sampled local bullets aligned to the target, including 170–178° away from human aim; close moose HP 1707→52 | Separate trajectories and a bounded two-target human-lock window verified; full-beam survival and melee hits unverified |
| Optional R010 Laser | `artifacts/pod-program/native-pass-6/`: one activation, actual beam-effect direction, cooldown, human-input suppression and F8 | Verified on observed Pod A ground gameplay; other programs/flashlight unavailable |
| F8 override | `override-fixed-evidence.json`; final native session | Ownership and actual firing bit released |
| Windows without Proton | No Windows game session available | Untested |

The native trace's `source` field distinguishes game observations from simulator snapshots. A bridge `action/result` confirms order acceptance; input feedback and visible game behavior provide the separate fire evidence. Aim feedback only shows that the setter path ran; redirected-bullet counters record writes. The separate sampled flight vectors establish that the final local-direction correction persists after game updates. The earlier velocity-only correction failed this test despite a coincident HP drop. Wildlife hostility and line of sight remain unknown, and full cutscene, flight, hacking, death, and transition gates need broader testing.

The loaded-code addresses, dialogue callsites, and Pod aim investigation are documented in [native findings](native-findings.md). Raw code dumps, actor dumps, traces, and save backups are local ignored artifacts. Save files were byte-for-byte unchanged after each completed pass recorded in `artifacts/native-pass-2/`. The earlier read-only probe and cleanup record remain in `artifacts/native/`.

The one-command launcher was exercised through actual game load, forced random Randy actions, manually specified actions via Randy, and game exit. Final native session: `artifacts/native-randy-20260926T112644Z-253826/`. Native probe data and save checks: `artifacts/native-pass-2/`. The game was quit without saving; `save-after-pass-6.json` matches all three original save files. Diagnostic dumps were disabled in the final installed config.

Final aggregate: `artifacts/native-pass-2/final-summary.json`. Automated suite: 22 tests passed; Ruff passed; Windows x64 native DLL rebuilt successfully. Static `doctor.py` reports installation facts and does not claim to run a gameplay verification.

## Protocol 3 behavior and crowd verification (2026-09-26 evening)

- Automated suite:57 passed, including a portable C++ 500-creature selection test; Ruff clean; native Windows DLL built and installed.
- Official Randy simulator smoke:`artifacts/behavior-state/randy-smoke-20260926T164950Z/summary.json` verifies correlated manual actions, random actions, dialogue and disconnect on the simulator.
- Actual game sessions:`artifacts/native-randy-20260926T162638Z-451034/` and `artifacts/native-randy-20260926T165153Z-467115/`. Controlled actions were sent through official Randy. Automatic orders left passive machines alone; explicit engagement provoked one, after which automatic orders attacked only the aggressive target.
- Final summary:`artifacts/behavior-state/final-machine-summary.json`:405→27HP before removal;13 automatic-fire controls,0 invalid targets; native fire counter0→116. Other nearby machines retained their initial HP and passive status. Damage totals can include9S; no assertion of Pod-exclusive damage.
- The final run confirms immediate combat-start/end context reached Randy during the short fight. Earlier six-second throttling missed the whole fight and was fixed, regression-tested and rechecked live.
- Saves remained unchanged; `artifacts/behavior-state/saves-after-final.json` matches all three baseline hashes. Game quit after each completed pass.

Live aggression evidence covers observed Small Stubbies (`Em0000`), with RTTI and unsupported-state fallback for other machines. Wildlife remains unknown. Crowd-scale guarantees come from synthetic selection/rendering tests, not a500-creature live encounter. This behavior pass did not test native Pod programs; later R010 evidence is recorded below.

## Decision prompt verification

Automated suite: 68 tests passed, Ruff clean. `artifacts/prompt-policy/randy-live/summary.json` records an actual official Randy/bridge WebSocket run over synthetic snapshots: no request in initial peace, one at each of two encounter onsets (4.05 s and 19.15 s), two successful random `nearest` orders, no repeated request during either stable encounter despite target-enum churn. This verifies scheduling and SDK communication; it does not claim native game effects from synthetic snapshots. Pause, override, stale state, focus expiry consumed by receive, successful hold, reconnect spacing and a fast response while send yields are covered by emitted-message tests.

The existing periodic simulator smoke also passed after the scheduler change: `artifacts/prompt-policy/randy-smoke-20260926T171601Z/summary.json` covers random Randy input plus manually specified focus, program and hold through Randy, simulated effects, dialogue forwarding and disconnect release. All owned services exited afterward.

## Delivered-target disclosure verification

Automated suite: 74 tests passed; Ruff clean.

The actual official-Randy trace `artifacts/native-randy-20260926T173417Z-492975/bridge.jsonl` contains 24 combat-context sends and 22 action-schema registrations. An offline audit of every target enum against the most recently sent rows in the same session and scene found zero undisclosed IDs, including while rows rotated between context updates. Seventeen registrations contained target IDs; five contained none. The pass had two manual action calls and no force requests, so it does not verify force-trigger behavior. Details and representative trace line pairs are in [the disclosure audit](../artifacts/disclosed-targets/audit.md). The same-session/scene disclosure, failed-send, reconnect, and scene-change paths have regression coverage; this live session does not exercise those failure/transition cases.

## Protocol 4 R010 Laser verification

The final automated suite passed 95 tests, Ruff was clean, and the portable C++ fixtures exercised the native selection and program lifecycle decisions. The Windows x64 DLL built successfully. Protocol 4 simulator smoke with official Randy passed at `artifacts/pod-program/randy-smoke-20260926T175535Z/summary.json`, including explicit activation feedback. That smoke is simulation evidence.

The successful native session is `artifacts/native-randy-20260926T185030Z-544838/`. `artifacts/pod-program/native-pass-6/` contains its scenario, raw geometry, actual beam-effect samples, native log, audit and save hashes. Manual actions were sent through official Randy; these were not random program choices. The first fire order and program nonce arrived together. Native emitted one special edge, observed one activation, and deferred the competing new primary start. A duplicate SDK action ID did not produce another activation. Actual cooldown reached zero; a human key1 press was suppressed under Neuro ownership, and another activated the Laser after F8.

Forty-six active samples covered the initial and main-beam stages. Twenty samples resolved the main beam effect through the game's effect pool, validated its selected-Pod owner, and read its direction vector. That vector matched the substituted target point. Shared player aim was unchanged across every logged scoped-copy call. The moving moose's HP fell from 1707 to 1146; primary shots and 9S may contribute, so this is not Laser-exclusive damage evidence. The beam is fixed after emission; movement can carry a target away from it.

Earlier failed passes are retained. They found a fixed-thread assumption (the game uses multiple input workers), missing buffered-press handling, competition between simultaneous primary/special starts, and an omitted later aim calculation. Pass4 activated but turned toward human aim in its main stage; it was not counted as a successful aim test. Pass6 checks the actual beam effect as well as Pod direction. The later two-target pass below exercised both human lock-on override copy sites. Human melee-hit attribution remains unverified.

All six game passes were closed without saving; all three save-file hashes matched the baseline. Full flight, hacking, cinematic, death and transition coverage, other Pod weapons/programs, and multiple charged Pods remain outside this result.

The final installed build has entity/code diagnostics disabled. Laser remains explicitly enabled in its native configuration for this experiment; reinstall without `--laser` to disable it.

## Two-target human lock verification

`artifacts/independent-lockon/pass-3/` records actual session `artifacts/native-randy-20260926T191848Z-565363/`. The human held Q on Small Stubby A while controlled manual actions through official Randy selected disclosed Small Stubby B. The independent review is `pass-3/review.md`. These were not autonomous Randy choices.

All 26 samples while A remained in the living-actor set preserved human lock A. Two owned primary bullets were within 0.05 degrees of B, versus 26–46 degrees from A. Both initial and main-stage human-lock R010 copy sites used B while sampled shared player aim was unchanged around those calls. The first actual beam-effect sample still had living A/B and human lock A, with the beam directed at B. A and B were only 3.87 degrees apart from that beam, so this beam sample alone is weaker evidence than the combined projectile and scoped-copy observations.

The harness's later assertion failed because both creatures had left the living-actor set and the game cleared its lock. The raw failed status is retained. Sixteen later beam samples use explicitly marked last-observed positions; they do not prove live tracking or full-beam lock persistence. This pass does not prove exclusive Laser damage, a human melee hit, or the skipped final hold. No additional ability was introduced for this test.

Pass1 and pass2 stopped before firing because a second disclosed target was unavailable. Pass1 detected an unexpected two-byte slot-file write during controls-menu inspection. A pre-existing backup matching the exact pre-test hash was restored with the game closed; `pass-1/result.md` documents the incident and restoration. All three saves match the original baseline after restoration and remained unchanged through passes2–3.

## Human lock context implementation

The existing `human_target` snapshot field now reports a validated active human lock on a live nearby creature. Native and Python selectors preserve it within their existing caps; its context row gains `human=yes`. Locking a passive or unknown creature does not change aggression or make it eligible for independent automatic orders. Tests cover crowds, target eligibility and incomplete/out-of-range rows. The suite passes 98 tests and Ruff; the updated native DLL builds. Live end-to-end verification passed in `artifacts/dialogue-coverage/pass-2/human-context.json`, actual session `artifacts/native-randy-20260926T193435Z-577217/`. Holding Q on a passive Small Stubby populated the native target and delivered `human=yes` to Randy without changing `aggro=no`. Release cleared the native field and subsequent context marker; no fire command was sent. The game was closed and all three save hashes stayed unchanged. No new radio/cinematic speech route was exercised in this pass, so that coverage remains unverified.

## Dialogue send failure verification

`artifacts/dialogue-delivery/before.json` reproduces a lost line when the WebSocket send fails after message preparation. The queue now retains prepared dialogue until `context_sent` runs after a successful send. Reconnection retries retained lines immediately; successful delivery prevents another attempt, and a new game session drops old pending speech. The 32-line backlog, 512-ID history and two-second cadence are unchanged. These bounds intentionally do not retain unlimited dialogue through a long outage, and local WebSocket send success is not an SDK receipt acknowledgement.

The final suite passes 102 tests and Ruff. Actual `NeuroSession.tick` tests cover dialogue-send failure/reconnection, dialogue success followed by combat-context failure, old-session acknowledgements and bounded queue overflow. `artifacts/dialogue-delivery/after.json` shows one retried line and no duplicate after success. The official Randy simulator smoke also passes at `artifacts/dialogue-delivery/randy-smoke/randy-smoke-20260926T194225Z/summary.json`; this is protocol/simulated-effect evidence, not additional native dialogue coverage. The game is closed and native diagnostic flags are disabled.

## Program notice reconnect verification

A deterministic fault injected at the program-context send reproduced a lost activation notice. The actual official-Randy run in `artifacts/program-delivery/randy-before/` recorded one simulated Laser activation, two WebSocket connections and zero received activation notices. The controller had already consumed terminal feedback before the failed send.

`NeuroSession` now retains one session-tagged program notice until a successful local send. It survives WebSocket reconnection, waits for fresh game state, and expires on a different native session. A retained notice delays observation of a subsequent result until its slot clears. The change never reissues a program command or restores ownership.

The identical scenario passes in `artifacts/program-delivery/randy-after/`. Official Randy received one activation notice after reconnection; the simulator recorded one activation, with hold and released ownership afterward. These are manually specified actions through Randy and synthetic game effects, not additional native Laser evidence. Six regression cases cover activation/rejection, failed versus successful notice delivery, missing snapshots and changed native sessions. The complete suite passes 108 tests and Ruff is clean. No game was launched for this Python-only change. Final process/save checks in `artifacts/program-delivery/final-state.json` confirm the game is closed and all three original save hashes match.

## Catalog variant and disabled diagnostics

The route in `artifacts/dialogue-coverage/pass-3/` did not reach the intended radio/cinematic segment. It exposed an uncataloged `em1101` actor. Its installed DAT shares all 13 gameplay CSV slots with `em1100`; exact hashes now authorize this one catalog relationship. The displayed family name comes from Unit Data and keeps the existing “variant unknown” qualification. Missing or changed optional assets preserve the model-ID fallback. No general model masking or class-name inference was added.

The actual catalog build in `artifacts/dialogue-coverage/catalog-result.json` preserves all 122 existing rows and adds one family-qualified row. The first implementation incorrectly required a standard-category family label, excluding the real boss row; that extra condition was removed and the actual shape added to regression coverage. The 123-row catalog is installed. The subsequent actual field-dialogue pass below also witnessed this label in live Randy context.

The same route reproduced `niero-entities.json` changing every second with its dump option disabled. The periodic writer now checks that option. With the rebuilt installed DLL, the startup-only actual-game check in `artifacts/dialogue-coverage/diagnostics-after/summary.json` received 82 native snapshots over 8.19 seconds while the file's timestamp, hash and recorded tick stayed unchanged. This verifies disabled diagnostic writes; no save was loaded and no Pod action was requested. The game was closed and all three save hashes matched the original baseline. The complete suite passes 112 tests, including portable native fixtures, and Ruff is clean.

## Alternate field-dialogue body capture

The pass3 raw UI log contained two lines submitted through caller `8ff84e` that never entered native dialogue or Randy context. Loaded-code analysis established an alternate part-1 dialogue body wrapper calling the same text setter as the existing `8ffb38` path. The fix accepts just this return RVA, reusing the existing bounded queue and deduplication. Menu, choice and objective text filters are unchanged. Speaker attribution remains unknown where the source has not been established.

The repeated ground route in `artifacts/dialogue-coverage/pass-4/` captured both lines once. The first launcher was interrupted before they occurred; its signal source was not established. After reattaching services to the same actual game, the native queue delivered both lines once to official Randy. This proves capture, retention and delivery after reattachment, not immediate connected delivery. The screenshot missed their brief display window, so visibility remains unverified. The same session verified the new “Engels (variant unknown)” label with 29923/29923 HP in native and Randy context.

No action was forced or submitted and no fire command was issued. Both owned services and the game were closed after testing. All three original save hashes match; no restoration was required. The rebuilt DLL is installed with diagnostics off. The suite remains at 112 passing tests and Ruff clean. Full radio/cinematic, flight and other unsupported mode coverage remains open.


## Game-derived aim points

`artifacts/mode-gates/point-pass-1/` compared the current `ExLockOn` component with human aim through read-only process samples. Thirty-two of 34 locked moose samples matched exactly; two differed by up to 0.171 m during motion. Ground samples also decoded Small Stubby and Engels points. The two Engels aim points were roughly 87–96 m above the previous root-plus-1 m approximation. This is point-layout evidence, not giant-boss damage or flight-mode coverage.

The replacement reads the component table, validates its exact current-build class, and calculates its cached or animated node point without calling engine code. Existing actor generation, health and root-distance checks remain; identity is rechecked after the point read. Invalid point data suppresses aimed fire and makes the existing creature `targetable` field false. Native fixtures cover cache/root/node paths, matrix transformation, missing components and nodes, lookup sentinels, unreadable memory and invalid floats. The full suite passes 113 tests, Ruff is clean, and the Windows DLL builds.

Actual session `artifacts/native-randy-20260926T212741Z-655133/` exercised controlled actions through official Randy. Its receive log contains the focus result, Laser activation and the updated 391/405 HP aggressive creature row. Three emitted primary bullets aimed within 2.8 mm of independently decoded points, versus 25.3–25.8 cm from the old approximation. All three preserved speed and direction across 239 later projectile samples. Sixteen actual main-beam samples matched a scoped target direction within 0.01 degrees. Human lock survived all 22 active samples while its target was alive, and all three logged scoped calls left shared player aim unchanged. The target went from 405 to 350 HP during the short pulse; 9S was present, so this is not exclusive Pod damage attribution.

The human and Neuro selected the same target in this final pass. It does not extend the separate-target evidence recorded above. The cached-point branch was covered by fixtures but was not observed live. Pass2 stopped before firing because its test required a second disclosed target before the next context update; that failed result is retained. Pass3 also retained an empty setup directory from an incorrect trace-path argument; the successful run read its path from launcher output. No further game restart was needed for that correction.

The rerunnable audit is `artifacts/mode-gates/audit_points.py`; its result is `point-pass-3/aim-audit.json`. Every game pass was closed without saving and all three original save hashes match. The tested DLL is installed with diagnostic flags off. Flight, cinematic gates, broad creature coverage and human melee-hit attribution remain open.


## Input-source guard and stalled-pass comparison

Primary and R010 now respect their distinct original input-source enable branches. Missing or unreadable source data disables both. The native fixture checks all eight source combinations, noncanonical nonzero values, a failed read and a missing controller. Existing queued/sent ownership-loss and nonce behavior is unchanged and covered by the program fixtures. Independent source/caller review found no concrete issue. The complete suite passes **114 tests**, Ruff is clean, and the Windows DLL builds.

The first guarded ground pass (`artifacts/mode-gates/input-pass-1/`) stopped at a dark, unresponsive world screen before any attack action. The bridge withdrew capabilities when input callbacks stopped. Linux/Wine backtraces did not establish the cause. A rebuilt version of the pre-guard source completed the same route, and the guarded retry also completed it. The rebuilt baseline had a different binary hash from the earlier tested DLL; source reconstruction and the limitation are recorded in `input-baseline-pass/notes.md`. These two successful passes do not prove the earlier stall unrelated to the mod.

Actual session `artifacts/native-randy-20260926T230914Z-720402/` then executed controlled manual actions through official Randy. Independent read-only capture recorded four owned primary projectiles and 16 main-beam samples from the selected Pod. After hold, all 356 remaining geometry samples past a 150 ms grace period had primary fire cleared. Randy received the focus result, Laser activation and an aggressive 391/405 HP creature row. The observed target went from 405 to 335 HP during the pulse; 9S was present, so damage is not exclusively attributed to the Pod. Human and Neuro used the same target. This is ordinary ground regression evidence, not random Randy decision quality or new target-separation proof.

All live source triples were `(1,1,1)`: no real disabled-source transition was witnessed. Source-denial behavior is grounded in disassembly and fixtures; flight/cinematic coverage remains open. The earlier route pass resolved no positive flight transition either. The audit is `artifacts/mode-gates/audit_input_regression.py`, with results in `input-pass-2/audit.json`. The tested guarded DLL is installed, diagnostics are off, and the game and owned services are closed.

## Playthrough recorder and Gary

The session recorder writes bounded JSONL segments off the bridge loop, records snapshots once at receipt, and separates WebSocket/control attempts from completed sends and native feedback. Unit coverage includes rotation, cap retention, malformed data, writer failure, shutdown, auxiliary log caps, partial-line recovery, dialogue-ID matching and action/control/program joins. The complete suite passes 149 tests and Ruff. The native observation queue fixtures and Windows DLL build pass; the installed DLL/config match the current build.

Actual Gary v1.0.2 plus Steam NieR was exercised in `artifacts/session-recording/native-gary-20260926T233840Z-741534/`. The session recorded 5,793 native snapshots and 18,251 total records (10.3 MB), closed cleanly, and reported no Python/native queue or transport drops. Gary received exact HP, objective, a nearby Moose row, a valid nearest order result, and both observed 9S conversation lines. Both dialogue IDs link to successful context sends. Raw UI records separately captured the combat-style choices. These are actual-game observations; the Gary engine was random, not an LLM. No firing/program effect was asserted by this pass.

The pass exposed Gary's parameterless `pod_program` encoding (`data: "null"`) and valid `startup`/`actions/reregister_all` messages. The parser now accepts absent/null arguments only for the known parameterless action and handles action re-registration without discarding the standing order. A subsequent check against the actual Gary app, using the explicitly labeled simulator, accepted Gary's exact null program message and observed simulated Laser activation: `artifacts/session-recording/gary-protocol-check/result.json`. Official Randy also passed its random/manual simulator exercise using the recorder: `artifacts/randy-smoke-20260926T233739Z/summary.json`. No real LLM/provider call was made.

The actual-game run began before three final follow-ups: Gary protocol compatibility above, exclusion of separately named wildlife from the native missing-machine-catalog list, and auxiliary-status/report enhancements. Raw evidence is retained; in particular, `ema010` in that original diagnostic report is a now-corrected Boar catalog false positive. The report was regenerated and auxiliary status reconstructed from that run's result.json with an explicit provenance note.

One playthrough concern is logged for investigation: several attempts to talk to 9S did not open dialogue while Pod ownership was active, then succeeded after F8 human override. This is not yet a controlled demonstration that Laser ownership caused it. A Laser-enabled/disabled repeat with identical standing orders is the next diagnostic step; no speculative gameplay fix was applied. Use F8 to return control when an interaction does not respond. The initial Steam client window also obstructed focus; closing that client window let the game receive input.

Final cleanup is recorded in `artifacts/session-recording/final-state.json`: game and test services closed, native observations enabled, verbose UI/entity dump options off.

The final shared-launcher shutdown path also passed a no-game lifecycle check: `artifacts/session-recording/launcher-lifecycle/summary.json` records clean SIGTERM shutdown, closed recorder, auxiliary-status and automatic reports. It is not gameplay evidence.
