# Implementation plan

- [x] Read the Principles section of poteto-mode in full.
- [x] Phase A: Frame. Trace Neuro protocol and NieR runtime options, inspect local Steam installation, define evidence gates.
- [x] Phase B: Design the workflow. Compare native and external approaches, choose data types and boundaries, record decisions.
- [x] Phase C: Run the loop. Implement and verify independently useful units.
  - Ground: read upstream SDK, Randy, companion examples, and native mod sources.
  - Sketch: compare design alternatives and record the selected contract.
  - Agree: proceed autonomously under the user's authorization.
  - Implement: compact context, persistent Pod orders, bridge, simulator, native integration where supported.
  - Scrap: revisit any boundary disproved by source or runtime evidence.
  - Exercise the official Randy against the complete available communication path.
- [x] Phase D: Keep the audit trail. Append decisions and evidence to decisions.tsv throughout.
- [x] Phase E: Verify and hand back. Build, exercise behavior, review limitations, document concrete live-game steps.
  - [x] Verify Randy's registered target IDs against actually delivered combat rows; record enum churn and remaining live-test limits in `artifacts/disclosed-targets/audit.md`.

## Evidence gates

The initial integration must connect to the real upstream Randy, register usable actions, return correlated results, apply actions to a deterministic game simulator, keep context bounded, and release Pod ownership on connection loss. Tests must cover stale targets, mode transitions, reconnects, unavailable capabilities, and dialogue deduplication. A native mod build alone does not prove live targeting. Live features must be labeled separately from simulation and require observed game behavior.

## Throughput checkpoint

Research the Neuro and native boundaries independently. Keep game handles inside the adapter and send bounded snapshots over a local connection. A rerunnable smoke command will start the simulator, integration, and official Randy, then assert actual state changes from the trace. This is the shared verification tool for later LLM testing.

The infrastructure phase passed its narrow checks. The requested integration is incomplete until real game state reaches Randy and a Randy action affects the real Pod.

## Autonomous native completion pass

- [x] Read the Principles section of poteto-mode in full.
- [x] Phase A: Frame. A real native snapshot must contain live player/enemy information, observed dialogue must reach Randy, and a chosen action must change the live Pod. Simulation is not evidence for these predicates.
- [x] Phase B: Design the workflow. Reuse the existing bridge contract. Replace the invalid player-pointer assumption with validated entity discovery; separate read-only telemetry from live input ownership. Skip a second architecture arena over the unchanged transport design. Parallel investigations cover Pod control/aim and dialogue, while the main agent owns the native adapter and live testing.
- [x] Phase C: Run the loop.
  - [x] Retry computer observation/input and load the existing save after backing it up.
  - [x] Discover live entities and player from verified entity-list signatures; capture a reproducible baseline.
  - [x] Deliver bounded live state to Randy and verify registration/context through the actual WebSocket path.
  - [x] Implement and verify the smallest useful real Pod action, including hold and disconnection release.
  - [x] Implement independent targeting and dialogue to the extent runtime evidence supports them.
  - [x] Test transitions and repeat real-game checks after each material native change.
- [x] Phase D: Keep the audit trail. Record accepted changes, rejected hypotheses, and evidence in decisions.tsv.
- [x] Phase E: Verify and hand back. Independently review changed control code; report real-game evidence and only genuine remaining blockers.

Throughput checkpoint: own the game launch/build/install/test loop. Use native diagnostic artifacts to settle memory-layout questions and computer use to verify visible outcomes. Do not ask the user to test intermediate DLLs. Keep saves backed up and do not distribute local game dumps.

Completion scope: a tested development prototype for ordinary ground gameplay, with live context/dialogue and Pod A targeting. At this initial checkpoint, native attitude, line of sight, Pod programs, cinematic dialogue coverage, state gates and simultaneous human melee lock-on were outside the verified surface. Later verification below supersedes the attitude and R010 status. Final evidence includes persistent sampled projectile vectors, a close moose combat pass, ordinary dialogue, F8, pause, and disconnect. All game sessions were quit without saving.

## Current bounded iteration

Current behavior work is verified for observed Small Stubbies: compact aggression codes, exact HP, passive-machine exclusion, and crowd limits. Quiet decision requests and delivered-target-only Randy enums are implemented and tested. Optional equipped Pod A R010 now has native activation, actual main-beam direction, cooldown, human-input suppression and F8 evidence in `artifacts/pod-program/native-pass-6/`; the final suite passes 95 tests. Each actual-game pass ended without saving.

A subsequent bounded two-target pass verified separate primary trajectories and exercised both Laser human-lock overrides while the human target remained alive. The test then lost lock when both actors left the living set; full-duration survival and melee hits remain unverified. The pass1 controls-menu save incident was restored byte-identically and is recorded in docs/verification.md. Human lock context is now verified live through Randy, including passive classification, release and no-fire behavior. A reproduced dialogue-send failure is fixed by retaining prepared lines until successful send; 102 tests, Ruff and official Randy simulator smoke pass. Broader radio/cinematic context coverage still requires a witnessed speech route. Additional inventory, map, minigame or weapon-selection verbs remain deferred; do not expand the action set to fill time.

Focused reliability follow-up: program activation/rejection text now survives a failed Neuro WebSocket send without replaying the game attack. A reproduced failure and passing repeat through actual official Randy are recorded in `artifacts/program-delivery/`; effects are simulated. The current suite passes 108 tests and Ruff. No new game ability or native change was needed. Cross-connection action-ID cache behavior was investigated and left unchanged because upstream semantics do not establish the suspected replay bug.

Current checkpoint is progress. A bounded, asset-verified `em1101` family label was added without changing any existing catalog entry. The disabled-diagnostics writer bug was reproduced and fixed; a startup-only actual-game pass verified fresh telemetry with no diagnostic rewrites and unchanged saves. No new gameplay verb was added. A subsequent audit of the route's raw UI log found two rendered dialogue lines at caller `8ff84e` absent from Randy context. Trace that concrete capture gap before another broad story-route attempt. Full cinematic/flight coverage remains an open gate.

The alternate body capture is now implemented and verified through official Randy in the actual game. Two lines missed in pass3 were delivered once after service reattachment; unknown speakers remain explicit. The same pass verified the new catalog label. The screenshot did not catch text visibility; no cinematic/flight coverage is claimed. All game/services are closed and saves match. This iteration added two narrow fixes and one source-verified name, with no new ability. Keep the full integration goal active; prioritize unresolved core coverage over expanding the feature set.


The next focused iteration replaced fixed-height aim with validated current-build ExLockOn points. Actual moose/human comparisons grounded the layout; controlled Randy actions then verified three real primary trajectories and R010 beam direction using the completed reader. Existing targetability now reflects point availability. There are 113 passing tests, Ruff is clean, and the tested DLL is installed with diagnostics off. All game passes are closed and save hashes match. This is core aiming work, with no new action. The final point pass used the same human/Neuro target and does not add target-separation evidence. Full integration goal remains active; flight/cinematic state transitions remain the next unresolved core coverage.


Input-source iteration completed with a small read-only predicate derived from the original game's primary/program branches. Capabilities, admission, injection and aim now use it; no mode label or new ability was added. There are 114 passing tests and a successful actual-game ground regression with four primary projectiles and a live R010 effect through controlled Randy actions. One earlier stalled pass remains unexplained; rebuilt baseline and guarded retry both completed its route. The current guarded build is installed and game/services are closed. Flight attachment class is identified, but the bounded route did not reach boarding. Keep live flight/cinematic coverage explicit, and do not repeat blocked routes without new navigation evidence. Full integration goal remains active.
