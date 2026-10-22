# Native runtime findings

Evidence from Steam build 7020666 (PE timestamp `60d3a8bf`, image size `18e9000`), under Proton 10.0. The tested `NieRAutomata.exe` has SHA-256 `042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8`. Addresses below are RVAs relative to the loaded executable. They are not portable offsets for arbitrary releases. SteamStub encrypts the on-disk `.text` section, so signature scans work only on the loaded, decrypted image.

This page records the original reverse-engineering work: entities, Pod A fire and aim, lock-on points, the R010 Laser, dialogue, machine aggression and input sources. It does not cover Pod B's beam, Pod C's missiles, programs other than R010, area codes, radio speakers, or game-mode flags other than flight. For those, the offsets are in `native/dinput8.cpp` and its headers, and the live evidence is in [testing](testing.md).

## Verified live

- Entity-list pointer/count globals: `101c430` / `101c420`, discovered by loaded-code signatures. Descriptors are 16 bytes. Entity metadata: object ID `+28`, flags `+2c`, generation handle `+30`, behavior `+48`.
- Local character: active entity named `Player`, `Pl0000` RTTI, finite position. The old global `1020948` is not a player pointer in this build.
- Character position `+50`, HP `+858`, base max HP `+85c`, player max-HP bonus `+16948`. The observed 2B value was 1663/1663 and matched the HUD.
- Selected Pod handles at player `+10810/+10814/+10818`, index `+10820`. Normal Pod owner is **`+c80`**, not `+3f74` (the latter belongs to another branch).
- `ProcessButtons` at `524040`, controller at player `+ca0`, fire held/pressed flags at controller `+738/+73c`, bit `40`. Primary control changes that bit after the original function rebuilds input. Programs use their separate program bit and tracked buffer. Real Randy fire produced visible Pod shots; hold cleared the bit. Movement remained usable while firing.
- A controlled bridge termination cleared the game's fire bit from `64` to `0` in approximately 23 ms in one measured pass. The independent lease limit is one second.
- Ordinary conversation text was visibly verified with 9S and forwarded through Randy. Text-render function `12eac0`: callsite `8ffb38` is the normal dialogue body, `8d1e51` is its speaker, `9a1316` is the displayed quest objective. Generic menu text is excluded from Neuro context. Optional diagnostic logging can record it locally.
- `cUINormalMessageWindow` at `14071b8`, child pointer `+378`: nonnull through dialogue and choices, retained during pause, null after closing. Control is suspended while this panel exists. The child enabled bit alone is not a valid conversation predicate.
- F8 high-bit rising-edge detection releases ownership and clears the actual fire bit; retested in the final native session.
- The alternate field-dialogue body wrapper returns at `8ff84e` and uses the same text setter as `8ffb38`. It carries radio and banter. Two previously omitted lines then reached official Randy in the game.
- Main pause stops local input callbacks. Game modes now come from the game's own flag words (`native/game_mode.hpp`). Pause, loading, cutscene, flight, hacking and game over were verified live later (see [testing](testing.md)).

## Aiming investigation

The first scoped-player hook at `4b2cf0` was rejected: it does not execute for the ordinary world Pod gun in the observed state. Its fire-object handle at player `+15b64` remained zero. Player vector `+16cd0` is similarly an inactive branch in the observed state.

The actual Pod aim setters are `637910(Pod*, Vec4*)` and `6379c0(Pod*, Entity*)`. The former sets a one-frame latch at Pod `+c88` and a point at `+c90`. The entity setter stores a handle at `+c84`; it does not calculate a point. Virtual `+298` / `667860` performs turning, but is not itself the handle consumer. The setters are Pod-local boundaries and do not require changing the human's camera or melee lock-on. See the narrowed static trace in `artifacts/mode-gates/target-point-evidence.md`.

Debugger substitutions of the turning call and the point setter executed, but did not damage a moose down a bank. That result does not distinguish obstruction from a separate projectile direction path. A prolonged breakpoint probe subsequently stalled the game update; the unsaved session was terminated. Compiled observation is used for subsequent passes.

`BehaviorBullet` vtable `c584d8`, update `66de00`, type at `+c84`, shooter handle at `+da0`, position at `+50`, travel vector at `+df0`. Live ordinary Pod gun bullets use model `40002`, kind 1, attack type `+dc0 = 0`, and speed 1.2. The shooter is the local player, not the Pod. Other player weapon/loadout variants are not comprehensively characterized.

The initial world-velocity-only correction failed: update `6ace60` derives `+df0` from local direction `+e00` through matrix `+c0`. Matrix `+100` is the inverse. Both forward and inverse relationships were verified numerically in live memory. The final hook runs after original update, converts the desired initial world direction through the inverse matrix, and updates local and world direction once per generation. It requires active leased fire, Pod A, matching local owner, exact bullet class/model/kind/attack type, active state, measured speed, and spawn within three units of the Pod. It preserves speed and uses normal collision/damage; it never edits HP or moves the player.

145 later flight samples aligned with the selected moving moose while diverging from the human aim, with examples at 170–178 degrees. This proves persistent independent trajectory, unlike a hook counter. That distant moving target took no damage in the sampled interval. A subsequent close pass reduced a selected moose from 1707 HP to 52 with no human attack input. 9S was present and can contribute damage. A screenshot showed why an earlier stationary target was obstructed: it stood below rocks at the crater edge. No line-of-sight bypass or homing was added. A later two-target pass verified separation from the human's lock-on (see [testing](testing.md)). Moving-target accuracy remains unverified.

The fixed root-position-plus-1 m approximation has been replaced with the current build's `ExLockOn` point. Lookup `3fd850` uses a component type ID from `3f40b0`; `ExLockOn` vtable `c834b0` links directly to that ID getter. Point function `3fd8a0` chooses cached `+d0` when `+c8` is set, or transforms local `+20` by the selected model-node matrix. The integration reproduces those reads and math without calling game functions from its hooks. Missing components, nodes, unreadable data or invalid coordinates stop aimed fire. The original actor-root 80 m proximity check remains; the creature row's existing `targetable` field now requires a valid point too. It does not establish line of sight.

Actual read-only samples matched the human's moose aim in 32 of 34 locked frames; the other two differed by at most 0.171 m during motion. Two Engels actors had points roughly 87–96 m above the previous approximation. With the completed replacement, three actual Small Stubby shots matched independently decoded points within 2.8 mm and retained their speed/direction across 239 later samples. R010 activation and 16 main-beam direction samples also passed. This last pass selected the same human and Neuro target. It verifies the point replacement, not new target-separation or giant-boss damage coverage. Details and rerunnable audit are in `artifacts/mode-gates/point-pass-3/aim-audit.json` and `artifacts/mode-gates/audit_points.py`.

Wildlife object IDs `2a010/2a011` are moose, `2a000/2a001` boars. Line of sight remains unknown. Standing orders never shoot passive creatures, and shoot unclassified ones only under the rules in [design](design.md#orders). The optional `pod_engage` action can select either. Range-based candidates must not be described as proven visible enemies.

## Enemy shots (static analysis, not yet verified live)

Enemy shots are `BehaviorBullet` (vtable `c584d8`) like Pod shots and sit in the same entity list; many entries are idle pool members. Side `+dc8` is 0 for enemy shots and 1 for player-side ones; state `+674` is 1 while flying and 2 while dying; `+c84` is the kind, `+dc0` the attack type. The per-frame shot-down check `584920` returns early unless shot-down HP `+10a8` is at least 1 and the optional range gates `+11b0`/`+1670` (distance to the player) pass; a Pod gun hit (attack type 0) costs 1 HP, and at 0 the shot plays its disappear effect and dies. The hit filter `7c5560` consults the hurtbox receiver (`[+1048]`, count `+1050`): allow-list `+2c8` and deny-list `+2d8`, one bit per attack type. Attack type `0x3d` always gets an allow-list without type 0, so the gun cannot destroy those shots (purple, by the renderer's colour index; the colour itself is unconfirmed). Position `+50`, world velocity per frame `+df0` scaled by `+e58`, spawn position `+1520`, homing target `+da4` while timer `+e38` is above 0, shooter `+da0`. `native/projectiles.hpp` holds the classification and the intercept geometry.

## Wildlife aggression (static analysis, not yet verified live)

Wildlife derives from `BaAnimal`, not `EmBase`: the moose is `Baa010` (vtable `c84e30`), the boar `Baa000` (vtable `c847b0`). Their action state is at `+670`, dispatched through per-class jump tables (moose `4fcb00`, boar `4fb890`). The moose charges in 7 and kicks in 8, the boar charges in 5; both square up in 6. The moose flinches in `0x11` and dies from `0x12`, the boar flinches in `0x12` and dies from `0x13`; `0x17` and up are ridden. A hit from the player within 18 m sets a counter flag (moose `+2c6c`, boar `+2c68`) half the time, and the animal charges when the flinch ends. Pod bullets credit the player, so Pod fire can provoke this. `+2bec` marks hostile spawns. The target handle (moose `+2dd0`, boar `+2e20`) defaults to the player or partner even while calm, so it counts only during an attack action. `native/combat_state.hpp` (`animal_combat`) classifies only proven calm states as passive and leaves unread states unknown. Calm moose samples from earlier passes (states `0xc` and 4) agree; no attack state has been sampled live yet.

## Local evidence

`artifacts/native-pass-2/` contains native traces, correlated Randy actions, dialogue forwarding, the disconnect result, debugger probes and save hashes. Raw loaded game code and actor dumps remain ignored local research artifacts. Save files remained byte-for-byte unchanged after each completed pass recorded there.

## Machine aggression

The native adapter validates `EmBase` inheritance through bounded MSVC RTTI before reading shared machine fields. `+598` contains behavior flags; `+5f40` is the AI mode. NPC flag `80000`, or mode 0 with flag `800`, is passive. Mode 2 with no inhibition bits in `e00` is aggressive. Other combinations remain unknown. Script `changeNPC` at `57e400` sets the NPC bit and resets mode; the central mode-2 transition clears `400|800` at `6a666f`, and the eligibility predicate at `5d7270` checks mode 2 and those inhibition flags.

Live Small Stubby observations falsified target-presence as an aggression test: passive machines tracked the player for 40 seconds with mode 0 and flag `800`. A deliberate Pod pulse changed mode to 2 with flags clear, followed by attacks that reduced player HP. Untouched machines stayed passive. Later passes saw the same modes on Medium Bipeds and Flyers (see [testing](testing.md)). This supports the shared classifier, but does not prove every derived machine class or every scripted encounter. Wildlife uses different layouts and remains unknown.

Current combat focus uses target handle `+5eb4` and active cache `+5eb8`, requiring generation-valid resolution and matching secondary behavior. The persistent handle alone is insufficient. The AI target defaults to the player even while a machine idles in mode 0, so a machine counts as attacking the player only when its mode is not 0 (`native/combat_state.hpp`). Five idle Medium Bipeds showed this live. A passive machine is never attacking. An unresolved focus reports `attacking_player=null`.

All living reported creatures within 80 m are counted before the 128-row native cap. The shared selector pins active focus and nearest, weakest and protect candidates before filling the remaining rows. A portable 500-creature test verifies winner preservation and deterministic truncation. This synthetic scaling test does not claim a 500-creature live encounter. See `artifacts/behavior-state/machines/findings.md` and `tests/native_selection.cpp`.

## Native input-source permission

The supported build's `ProcessButtons` derives primary bit `0x40` through enabled controller sources at `+0x720/+0x724/+0x728` (`5243cd..524495`). Program bit `0x10` uses only `+0x720/+0x728` (`5242f6..524379`). These unnamed source enables are permission gates, not evidence of a human press or a flight/cinematic mode. The integration now reads the three contiguous fields through `native/input_sources.hpp` and uses the corresponding permission for capabilities, takeover admission, input injection, primary aim and program aim. Failed reads grant neither permission. The existing queued/sent program cleanup remains in place.

This prevents the hook from supplying a button when every source for that button is disabled at the read. A persistent primary-source loss clears the order at the next snapshot. A source pulse ending between snapshots can let an unexpired primary order resume; no new latch or cross-thread atomic guarantee is claimed. The original game may impose additional restrictions beyond these outer source branches.

## Flight

Attachment creation code validates `BehaviorFlightUnit` before assigning player `+0x15b60/+0x15b64`. The type was resolved through current vtable `c4e520` and RTTI descriptor `f93a20`. A bounded route pass recorded 1,676 ground-player samples with `(0,0)` but did not reach boarding. Evidence: `artifacts/mode-gates/flight-type.md`, `flight-pass-1/result.md`, `process-buttons.txt`, and `input-synthesis.md`.

The prologue flight unit uses a different attachment, so `+0x15b60` alone misses it. The adapter also reads the game's STA shooting flag `0x1000`, which the game recomputes every frame from the player's vehicle attachments. Flight is reported when either signal is set, and Pod input is blocked. This was verified live. The STA word read `0x1200` or `0x3200` through the whole prologue flight section (see [testing](testing.md)).
