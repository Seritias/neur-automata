# Native NieR:Automata adapter

The Windows x64 `dinput8.dll` proxy has been exercised under Proton 10.0 with Steam build 7020666. It connects to the local Python bridge on `127.0.0.1:9877` and reports native snapshots. With `enable_pod_control` installed, a leased Randy order can fire the selected Pod or hold fire. In a live session, Randy-triggered fire produced visible shots, hold cleared the fire bit, and movement remained usable. A forced bridge disconnect cleared the fire bit from `64` to `0` in approximately 23 ms in one measured pass. The one-second lease is an additional bound, not the observed disconnect time.

The adapter also reported the active player, HUD-matching HP, observed wildlife, a displayed quest objective, and ordinary 9S conversation. The conversation reached Randy. A visible conversation panel suspends Pod control; generic menu text is excluded from Neuro context. The current world gate requires recent local input callbacks, a living identified player, and a valid owned Pod. Pause behavior was observed, but cutscene, flight, hacking, death, and transition coverage is incomplete. F8's high-bit rising edge was retested and released ownership and the actual fire bit.

Independent Pod A aim is **experimental but now exercised in game**. Pod-local setters turn the Pod, and newly emitted, strictly filtered local gun bullets get a separate initial trajectory. Sampled bullets continued toward the selected moose while pointing up to 178 degrees away from human aim. A close combat pass reduced the selected moose from 1707 HP to 52; 9S may have contributed damage, so HP alone is not used as attribution. Human camera and lock-on memory are not modified. A bounded two-target pass preserved human lock A while sampled ordinary bullets and R010 targeted B. Full-beam lock persistence with a surviving A and actual human melee hits remain unverified.

Independent targeting is restricted to Pod slot A and the observed ordinary gun projectile class, kind, attack type, speed and spawn proximity. It does not make bullets home or pass through terrain. Other weapons, loadouts, long-range moving targets and game modes require further validation. Optional R010 Laser support is available for equipped Pod A on this build. Install with `--enable-pod-control --independent-aim --laser`. It intercepts both primary fire and R010 input while Neuro owns them; F8 returns both to the human. Other programs and flashlight remain unavailable.

Protocol 3 classifies `Enemy.hostile` as current aggression, despite the legacy field name. The machine classifier uses the current Em mode and flags; known passive and aggressive machines are separated, while unclassified combinations and wildlife remain unknown. Unknown and passive creatures are excluded from automatic orders. `--extras provoke` enables deliberate `pod_engage` against passive or unclassified creatures, which may start a fight. Line of sight remains unknown, and `visible: null` is not evidence that a creature can be hit. Live verification with official Randy confirmed passive Small Stubbies were excluded from automatic fire, an explicitly provoked target became aggressive, and combat-start/end context reached Randy. Other machine subclasses still need broader coverage. See [current behavior state](../docs/behavior-state-design.md) for the classifier conditions and observation evidence.

## Build and run

```bash
python scripts/setup_randy.py
python scripts/build_native.py
python scripts/install_native.py --enable-pod-control
python scripts/play_randy.py
```

The installer extracts the English creature-name catalog from the installed game, refuses to replace unrelated files, and records hashes of its DLL, config and catalog. The first catalog build needs network access and `g++`; pinned extraction tools are cached in the ignored build directory. The launcher verifies those hashes and the pinned Randy checkout, starts Randy and the bridge, then asks Steam to launch NieR with its configured Proton runtime. Set Steam launch options to `WINEDLLOVERRIDES="dinput8=n,b" %command%`. It writes timestamped logs and a trace under `artifacts/`. The game must be saved through NieR's normal save system. See [launcher options](../docs/launch.md).

For the aim experiment, install with `--enable-pod-control --independent-aim` and launch with `python scripts/play_randy.py --independent-aim`. Add `--extras provoke` only if deliberate attacks on passive or unclassified creatures are intended. The `--independent-aim` launcher flag checks the installed config; broader weapon and mode compatibility is not implied.

After closing the game, remove this project's adapter with `python scripts/install_native.py --uninstall`. The native DLL writes `niero-native.log` beside the game executable. Optional diagnostic loaded-code dumps are local research artifacts and must stay out of Git.

## Evidence and limits

The native trace and correlated Randy actions are in `artifacts/native-pass-2/`. [Native runtime findings](../docs/native-findings.md) records the verified offsets, dialogue callsites, Pod owner, and aim investigation for build 7020666. They are development findings for this exact build, not portable offsets for other releases. [Verification](../docs/verification.md) distinguishes gameplay observation from bridge acknowledgments, and [live validation](../docs/live-validation.md) lists the remaining checks.

The creature feed uses protocol 4 exact HP, current-aggression state, and nearby counts. Native totals cover living creatures within 80 m before the 128-row detail cap. Rebuild and reinstall the adapter when upgrading from an older protocol version. See [current behavior state](../docs/behavior-state-design.md) for bounded context semantics and the historical [context upgrade report](../docs/context-upgrade.md) for naming ambiguity and earlier live evidence.

## Optional R010 Laser

The program sends one game input edge and preserves the game's buffered press while that request remains valid. It distinguishes a queued request from an observed activation and rejects ignored input without retry. A new primary-fire start waits for the pending Laser result; established primary fire can continue. Scoped copies steer both the initial and main-beam stages without changing shared player aim or lock-on fields. Hold stops primary fire and cancels pending use; an already launched Laser continues toward its original target point. It does not home after launch.

Protocol 4 adds program nonce/status/reason feedback. The native path was verified through manual actions sent via official Randy, including rapid focus/program calls, duplicate action ID, native activation, actual beam-effect direction, cooldown, human special-input suppression and F8 release. This does not establish all game modes, multiple charged Pods, other programs, or sustained human melee combat. See [verification](../docs/verification.md). Reinstall without `--laser` to disable this optional capability.

The existing `human_target` snapshot field reports a validated active lock on a living nearby creature. Its `human=yes` context marker was verified through Randy while the creature remained passive. This telemetry never changes aggression classification.

## Playthrough observations

New installations enable `record_observations`. The bounded hook queue records raw text and promotion outcomes; the socket worker sends these plus sampled mode/input/Pod evidence to the bridge without adding them to Neuro context. The shared Randy/Gary launcher records and reviews them automatically. See [recording](../docs/recording.md) for rates, caps, evidence semantics and coverage limits. Existing verbose UI logs and binary entity dumps remain separate development diagnostics.
