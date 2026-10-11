# Architecture and design decision

Run `niero bridge` and connect the simulator or native adapter. The bridge connects as a client to Neuro or Randy. A game adapter connects to the bridge's loopback TCP port and streams newline-delimited JSON. The native adapter alone knows process addresses.

Both independent design candidates favored a Python sidecar and small C++ adapter. This keeps protocol changes, context tuning, and Randy testing outside the game process. An all-C++ mod couples those changes to risky native hooks. External key injection cannot provide independent Pod targeting or reliable input ownership.

The chosen data shapes are `Snapshot`, `CreatureCounts`, `Enemy`, `Dialogue`, `PodOrder`, and `Control`. Snapshots carry a connection/session identity, scene identity, and increasing sequence. Adapters must change `scene` when entering a new scene or loading a save. When `scene` is omitted, a changed location also resets orders. Entity IDs include the game's generation-bearing handle. Controls reference the observed session and have a lease of at most one second. The game adapter must reject old sessions and expire control on silence. Neuro's standing order persists between calls but ends on pause, scene change, disconnect, or human override.

The bridge validates protocol 4 integer HP telemetry, current aggression state, and program feedback. Rebuild and reinstall the DLL when upgrading; older native protocol versions are rejected. `Enemy.hostile` retains its legacy name but now means current behavior: aggressive, passive, or unknown. Nearby counts cover all living reported creatures within 80 m before the native 128-row detail cap. Neuro then renders at most seven rows, up to five aggressive, one passive, and one unknown, within a shared 1,100-character budget. Focus, the controller's chosen target, nearest and weakest aggressors are pinned when present; omitted counts come from the full nearby totals. Randy target enums are limited to IDs actually shown. Exact HP reaches Neuro; raw positions stay local. No unseen quest text, walkthrough, or future plot is included.

Unknown and passive creatures never enter automatic targeting. The optional `pod_engage` action can deliberately select either when `--extras provoke` is enabled. Native machine classification is current-build-specific and wildlife remains unknown. The protocol 3 native output and automatic targeting were verified through official Randy in observed Small Stubby encounters. Other machine classes and wildlife retain the limits recorded in the verification report. See [behavior state](behavior-state-design.md) for the classifier evidence, count semantics, and limits.

Human movement, melee targeting, and camera are outside the command contract. Separate Pod targeting is an explicit capability. Native shared-aim mode exposes fire/hold. The experimental Pod A path changes only Pod presentation and strictly filtered gun projectile direction, keeping the human camera and melee targeting outside the write path. Simulator targeting is labeled as simulation.

## Boundaries

- `models.py` validates the adapter contract.
- `controller.py` owns standing orders and selects targets.
- `context.py` budgets combat and dialogue text.
- `gateway.py` owns the one local adapter connection and freshness.
- `neuro.py` owns protocol registration, action results and reconnects.
- `force_scheduler.py` owns decision timing and the single outstanding request.
- `simulator.py` executes the same controls and expires leases.
- `native/` observes and acts only inside the game process.

## Candidate synthesis

Keep the sidecar boundary, generation-aware targets, and capability gates from both candidates. Keep the native candidate's distinction between source evidence and runtime verification. Reject the bridge candidate's AI melee action because the human owns melee. Reject its proposed local-only dialogue rule because the user explicitly wants Neuro to follow dialogue. Keep combat orders small and stable; omit movement and position orders until a verified game hook makes them useful.

Observed dialogue queued during an ordinary same-session area change remains available so Neuro can finish hearing the conversation. A session reload discards that queue and its short recap to avoid carrying dialogue across a restored save.

## Program acknowledgement

A positive program nonce requests one equipped-program use at the current independent target. Python retains that request until matching native `activated` or `rejected` feedback arrives, or the target/order/ownership becomes invalid. `queued` and `sent` are not game-activation evidence. Native attempts consume each nonce within a connection epoch, including rejection, so repeated leases cannot fire again after cooldown. The native hook serializes shared callback state because local input callbacks migrate between game worker threads. It releases that lock before calling the original R010 routine; aim substitution is local to that invocation.

Protocol 4 adds `pod_feedback.program_nonce`, `program_status` (`idle`, `queued`, `sent`, `activated`, `rejected`), and bounded `program_reason`. Terminal feedback produces one short context message. An already started Laser keeps its original target binding while ownership remains valid; hold cancels pending use and primary fire, but cannot undo a launched game attack. Native R010 support is opt-in and remains subject to the verification record.
