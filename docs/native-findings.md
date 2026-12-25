# Native runtime findings

Evidence from Steam build 7020666 (PE timestamp `60d3a8bf`, image size `18e9000`), under Proton 10.0. The tested `NieRAutomata.exe` has SHA-256 `042e9fef839eb1c7722cee971d5f50c132b018ec02aa0d4ae38dbc62d5a9daa8`. Addresses below are RVAs relative to the loaded executable; the adapter no longer supports that build, and `native/addresses.hpp` has the addresses it uses on build 26534214. They are not portable offsets for arbitrary releases. SteamStub encrypts the on-disk `.text` section, so signature scans work only on the loaded, decrypted image.

This page records the original reverse-engineering work: entities, Pod A fire and aim, lock-on points, the R010 Laser, dialogue, machine aggression and input sources. It does not cover Pod B's beam, Pod C's missiles, programs other than R010, or game-mode flags other than flight. For those, the offsets are in `native/dinput8.cpp` and its headers, and the live evidence is in [testing](testing.md).

## Verified live

- Entity-list pointer/count globals: `101c430` / `101c420`, discovered by loaded-code signatures. Descriptors are 16 bytes. Entity metadata: object ID `+28`, flags `+2c`, generation handle `+30`, behavior `+48`.
- Local character: active entity named `Player`, `Pl0000` RTTI, finite position. The old global `1020948` is not a player pointer in this build.
- Character position `+50`, HP `+858`, base max HP `+85c`, player max-HP bonus `+16948`. The observed 2B value was 1663/1663 and matched the HUD.
- Selected Pod handles at player `+10810/+10814/+10818`, index `+10820`. Normal Pod owner is **`+c80`**, not `+3f74` (the latter belongs to another branch).
- `ProcessButtons` at `524040`, controller at player `+ca0`, fire held/pressed flags at controller `+738/+73c`, bit `40`. Primary control changes that bit after the original function rebuilds input. Programs use their separate program bit and tracked buffer. Real Randy fire produced visible Pod shots; hold cleared the bit. Movement remained usable while firing.
- A controlled bridge termination cleared the game's fire bit from `64` to `0` in approximately 23 ms in one measured pass. The independent lease limit is one second.
- Ordinary conversation text was visibly verified with 9S and forwarded through Randy. Text-render function `12eac0`: callsite `8ffb38` is the normal dialogue body, `8d1e51` is its speaker, `9a1316` is the displayed quest objective. Generic menu text is excluded from Neuro context. Optional diagnostic logging can record it locally.
- `cUINormalMessageWindow` at `14071b8`, child pointer `+378`: nonnull through dialogue and choices, retained during pause, null after closing. Control is suspended while this panel exists. The child enabled bit alone is not a valid conversation predicate.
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

Wildlife object IDs `2a010/2a011` are moose, `2a000/2a001` boars. Line of sight is measured only by the raycast (see "Line of sight" below). The target rules never aim at passive creatures, and at unclassified ones only under the rules in [design](design.md#target-and-fire). `pod_target` can name either. Range-based candidates must not be described as proven visible enemies.

## Dialogue speakers (static analysis, verified live on 2026-10-22 except a masked line)

Radio and banter lines are composed by `8b8320(window, text, opts, append)` from an mruby options hash: entries at `[opts+8]`, count `[opts+10]`, stride `0x18`, key text at `[[entry]+28]`. A string value is `[[[entry+10]]+28]` under the `sys::String` descriptor (vtable `c27338`); a bool (type 1) is the byte at `entry+10`. The speaker code is `xti` when given, otherwise the suffix of `id`; `mask` makes the game show ？？？. The composer only appends `[tags]\x07text\r` to the window's raw buffer (`+28`, size `+30`), and the page being drawn starts at `+13c`, so a record of each message's byte range identifies the speaker of the drawn page. The voice tag the adapter used before is the message id: present on every line with an id, voiced or not, and it names the speakers the game hides (about 200 lines, often with an `xti` such as `(adam)`). The game's English names are in the CharName table `fb5aa0`, language slot 1 (`+30`), 16-byte entries `{hash, name handle}` sorted by hash, keyed by the CRC-32 of the lowercased code with the top bit cleared. `n02` is the stock machine voice.

The game's scripts post radio lines only through `automess_ex` and `comumess_ex` in the library `global_ac2e8923_scp.bin`. Both call `window_close` first, so a line already in the window gives way. Both then post through `window_mess`, which ends with `sleep while window_open?(type)`; `window_open?` (`334fa0`) is true while the window's state (`+170`) is above 0. The window's update sets the state to 0 inside the UI step, and the script sees that on its next frame. A line put into the window before then keeps the script waiting until that line ends. The library's `automess_strong`, after which `automess_ex` skips its line while the window is open, has no caller in the scripts of `data002.cpk` and `data012.cpk`. All of this was read in the scripts and the code.

## Dialogue choices (static analysis, verified live on 2026-12-25)

The dialogue window `14071b8` is a static `cUINormalMessageWindow` (vtable `cf8cf0`). Its choice menu lives in the parts object at `+380`. Virtual `+d8` (`8fc100`) sets the option count, `+e0` (`8fbd20`) sets option *i*'s text on two parts (text calls return at `8fbd8d` and `8fbdc4`), and `+e8` (`8cc450`) highlights the cursor; the menu's nine slots are bottom-aligned, slot = *i* - count + 9. The shared message update `977ee0` runs the menu while `+170` is 5: on its first frame it sets every option in index order, then the cursor to -1. Up, down and mouse hover move the cursor `+168`, an index from the base `+164`; the option count is `+160`. Cancel moves the cursor to the last option, and a second cancel there closes the window when `+35c` allows it. The confirm check `88a490` is true only with a cursor (not -1) and the decide press, or cancel on the last option when `+358` allows it. The window then closes (`890050`: `+170` = 0, `+178` = 1) and keeps the cursor until the next message resets it (`89eb16`).

The adapter hooks `88a490`. When it returns true for the dialogue window in state 5, the picked option is the text set for index `+168` - `+164`; the texts come from the `8fbd8d` calls of that menu (`native/choices.hpp`). Script commands that force the window closed (`890050` called directly) never pass through the check, so they report nothing.

The 2026-10-24 session (`native-gary-20261024T214014Z-112444`) drew every option of a menu in one frame, both callsites in index order, which fits the setup loop. Its picks are known from what followed: "Help her recover her memories." (then "Photographs" accepted), "Agree to the request." ("11B's Memento"), Pascal's pacifism and then the aliens (each option left the next menu), and "Agree to help." ("Family Squabble"). The system yes/no prompts ("Do you want to save?") use the same window and are reported too.

Live pass 1 on 2026-12-25 confirmed the fields the adapter reads for an open choice: `+170` is 5, `+160` the count, `+164` the base (0, the only value seen), `+168` the cursor (-1 until the first move), and `+2ec` the seconds until a confirm is accepted, falling from 0.4 to 0. The picked option was reported too.

From the game's files and build 26534214, read on 2026-12-25 and not yet seen live:

- The scripts' `sele_ex` opens this window. All 250 or so of its prompts were listed: story choices, quest offers and their follow-ups, but also "Do you want to save?" at a bed, the shop lead-in ("Shop", "Ask for Advice", "Never Mind"), the save before the colosseum, and the questions of the last ending. `podsele_ex` and `novsele_ex` open the Pod-talk and novel windows instead.
- The window's text is drawn again right before the options, 0 to 24 ms in the 2026-10-24 session.
- The game asks the confirm check only without a time limit. With a duration (`+2d0`, counted in `+2d4`) or an advance time (`+2c4`, counted in `+2c8`) the window closes by itself and keeps the cursor it has. No script gives a choice either.
- Most prompts set `+35c`, so two cancels close them without the confirm check.
- The game's text language is the global `f65a40`: 0 Japanese, 1 English, then the others.
- The last ending's scripts are for the phases `0xf10` and `0xf31`, and also ship in the archive of phase `0x300`.

## Current room (static analysis, verified live on 2026-10-22)

The area code (`1487584`) is copied from the save at every spawn and afterwards changes only when the player crosses an area volume, so after Chapter Select it can still hold City Ruins' 0 in the Forest. The game's own "where is the player" function `7e66f0` uses the room instead. In the streamed open world (`11d6d84` = 1) the player's streaming cell is `f498b0`/`f498b4` (valid `f498bc`, enabled `f498c4`); the cell code is `0x10000` plus both coordinates as two BCD digits each (`7bab40`), and the static table at `f518b0` (9 rooms of 16 inclusive ranges, stride `0x84`) maps it to a room: `0x100` City Ruins, `0x110` the camp, `0x120` factory, `0x130` amusement park, `0x140` Pascal's village, `0x150` desert, `0x160` forest, `0x170` flooded city. Closed areas load one room into the first loaded-room slot `12ff410` (`0x500` Tower, `0x501` Copied City, `0x550` Bunker, `0x5a0`-`0x5a2` resource units). Room names follow NierDocs' room list, checked against strings in each room archive. `native/location.hpp` reproduces the lookup; the bridge keeps the area code's finer name (Forest Castle) only when it lies in the room's region.

## Bosses, levels, shields and player stats (static analysis; levels and stats verified live on 2026-10-22, the boss bar on 2026-10-24)

The big boss bar is a fixed HUD object at `1408eb0`. While the pointer at `+280` is set, the bar is showing; `+274` and `+278` hold the handles of the one or two bosses it tracks. The game drops the bar when the boss dies or EmBase `+2c048` (it wants a bar) goes to 0. Its name comes from `CORE_ENEMY_%04d` in `messcore.mcd`, chosen by model `+5b8` and variant `+590` (`89fa60`); the adapter only uses that choice to resolve the three ambiguous catalog labels (Adam/Eve, Boku-Shi/So-Shi, Emil/Hegel). EmBase level is `+28030` (1-99): `setLevel` stores it and sets max HP from the level table, the damage routine scales by the level difference, and the boss bar prints it. Damage application `665e60` zeroes damage or restores HP under a barrier `+5fa8`, flag `0x40000000` in `+598`, or actions `0x89`/`0x58` at `+670`; the hit-stun invincibility timer `+5f28` flickers in ordinary fights and is not reported. The player's level is Pl0000 `+14bc`, recomputed from EXP (global `1487560`). Inventory slots are 12 bytes, `{id, ?, count}`, at `147f3b4` (0-255) and `1480254` (256-455); the game counts the first slot holding an id, and ids 0-3 are the four recovery items. `native/enemy_intel.hpp` holds the pure parts.

In a live Engels fight on 2026-10-24, the bar held the Engels's handle while it was fought and dropped it while the game was paused. The Engels's root stayed 82-87 m from the platform the android fought from, so it kept dropping out of the 80 m creature range. A boss under the bar is therefore reported and shootable at any distance.

## Enemy shots (static analysis, not yet verified live)

Enemy shots are `BehaviorBullet` (vtable `c584d8`) like Pod shots and sit in the same entity list; many entries are idle pool members. Side `+dc8` is 0 for enemy shots and 1 for player-side ones; state `+674` is 1 while flying and 2 while dying; `+c84` is the kind, `+dc0` the attack type. The per-frame shot-down check `584920` returns early unless shot-down HP `+10a8` is at least 1 and the optional range gates `+11b0`/`+1670` (distance to the player) pass; a Pod gun hit (attack type 0) costs 1 HP, and at 0 the shot plays its disappear effect and dies. The hit filter `7c5560` consults the hurtbox receiver (`[+1048]`, count `+1050`): allow-list `+2c8` and deny-list `+2d8`, one bit per attack type. Attack type `0x3d` always gets an allow-list without type 0, so the gun cannot destroy those shots (purple, by the renderer's colour index; the colour itself is unconfirmed). Position `+50`, world velocity per frame `+df0` scaled by `+e58`, spawn position `+1520`, homing target `+da4` while timer `+e38` is above 0, shooter `+da0`. The snapshot's `incoming.shooter` is the machine behind most incoming shots: each shot's `+da0` is followed through weapons (`+c80`) to an `EmBase` or animal, as for the last hitter. `native/projectiles.hpp` holds the classification and the intercept geometry.

## Wildlife aggression (static analysis, verified live on 2026-10-22)

Wildlife derives from `BaAnimal`, not `EmBase`: the moose is `Baa010` (vtable `c84e30`), the boar `Baa000` (vtable `c847b0`). Their action state is at `+670`, dispatched through per-class jump tables (moose `4fcb00`, boar `4fb890`). The moose charges in 7 and kicks in 8, the boar charges in 5; both square up in 6. The moose flinches in `0x11` and dies from `0x12`, the boar flinches in `0x12` and dies from `0x13`; `0x17` and up are ridden. A hit from the player within 18 m sets a counter flag (moose `+2c6c`, boar `+2c68`) half the time, and the animal charges when the flinch ends. Pod bullets credit the player, so Pod fire can provoke this. `+2bec` marks hostile spawns. The target handle (moose `+2dd0`, boar `+2e20`) defaults to the player or partner even while calm, so it counts only during an attack action. `native/combat_state.hpp` (`animal_combat`) classifies only proven calm states as passive and leaves unread states unknown. Calm moose samples from earlier passes (states `0xc` and 4) agree; no attack state has been sampled live yet.

## Local evidence

`artifacts/native-pass-2/` contains native traces, correlated Randy actions, dialogue forwarding, the disconnect result, debugger probes and save hashes. Raw loaded game code and actor dumps remain ignored local research artifacts. Save files remained byte-for-byte unchanged after each completed pass recorded there.

## Machine aggression

The native adapter validates `EmBase` inheritance through bounded MSVC RTTI before reading shared machine fields. `+598` contains behavior flags; `+5f40` is the AI mode. NPC flag `80000`, or mode 0 with flag `800`, is passive. Mode 2 with no inhibition bits in `e00` is aggressive. Other combinations remain unknown. Script `changeNPC` at `57e400` sets the NPC bit and resets mode; the central mode-2 transition clears `400|800` at `6a666f`, and the eligibility predicate at `5d7270` checks mode 2 and those inhibition flags.

Only the machine that is hit loses the peaceful mark. The damage handler (`5859f0`) puts a machine with flag `800` in mode 0 into mode 1, and the next AI update makes that mode 2. The same handler alerts machines within 20 m (`808e60`, `621720`), but only when the machine that was hit has no flag `800`, and `621720` skips every machine that has it. In three captures from the previous build (`artifacts/behavior-state/`) the Small Stubbies next to one that was shot stayed peaceful for the 13 to 18 s that the captures ran on. A machine with the NPC flag stays passive in this classification when it is hit. The adapter reports it like any other peaceful machine, although the game's own lock-on refuses it.

Live Small Stubby observations falsified target-presence as an aggression test: passive machines tracked the player for 40 seconds with mode 0 and flag `800`. A deliberate Pod pulse changed mode to 2 with flags clear, followed by attacks that reduced player HP. Untouched machines stayed passive. Later passes saw the same modes on Medium Bipeds and Flyers (see [testing](testing.md)). This supports the shared classifier, but does not prove every derived machine class or every scripted encounter. Wildlife uses different layouts; see Wildlife aggression above.

Current combat focus uses target handle `+5eb4` and active cache `+5eb8`, requiring generation-valid resolution and matching secondary behavior. The persistent handle alone is insufficient. The AI target defaults to the player even while a machine idles in mode 0, so a machine counts as attacking the player only when its mode is not 0 (`native/combat_state.hpp`). Five idle Medium Bipeds showed this live. A passive machine is never attacking. An unresolved focus reports `attacking_player=null`.

All living reported creatures within 80 m (or under the boss bar) are counted before the 128-row native cap. The shared selector pins active focus and nearest, weakest and protect candidates before filling the remaining rows. A portable 500-creature test verifies winner preservation and deterministic truncation. This synthetic scaling test does not claim a 500-creature live encounter. See `artifacts/behavior-state/machines/findings.md` and `tests/native_selection.cpp`.

## Quest notices (static analysis, not yet verified live)

The text renderer `12eac0` has exactly 79 direct callsites. Quest notices come from two: `8ff8d4` in `cUICenterMessageWindow` draws `"<name>" accepted.`, `"<name>" complete.` and `Reported "<name>".` (it also carries other center messages such as `Repairs completed.`), and `900b40` in the HUD log builder draws `"<name>" updated!`. Both draw once per notice. The level-up popup (`UIPlLevelUp`) and the area banner (`UIEventAreaName`, via `12e6a0`) never reach `12eac0`; level-ups show in the player level `+14bc` instead. The reward dialog `8ffa4f` also carries every save prompt and is not used.

## Partner android (static analysis, verified live on 2026-10-22)

The game's buddy getter `7bc040` resolves the local player handle (`124315c`) and reads the partner's handle at player `+1647c`; animals' target choice (`488fb0`) and the location manager use the same field. An earlier moose trace shows the target alternating between 2B's and 9S's handles, which fits. The partner is a `Pl0000` with the usual HP fields `+858`/`+85c` and model `+5b8`.

## The partner's combat style (static analysis, not yet verified live)

Addresses here are those of build 26534214. The setting "Partner NPC Combat Style" is one int at `1495a14`, next to the difficulty (`1495a10`). Its getter `9cab30` is a load and a return. Its setter `9cbe90` is called by the settings menu (`985d8f`) and by the script function `Pl0000.setBuddyAiType` (`4e9dd0`), which the conversation about 9S's combat style uses.

A scan of the code for calls found nine of the getter: five one-line predicates (`49d20d` to `49d34d`), three in `6b3d70` (`6b3dec`, `6b3e1b`, `6b40e9`), and `8aa26e`, where the settings menu loads its row. The predicates first check for the models of 2B, 9S and A2, and the partner's AI uses them. `6b3d70` belongs to the player's other allies: the `EmBase` AI `6ac7b0` calls it for a creature with the ally flag `+28228`, and it acts on those with `+62a4` set or type `0x20100`. The game's setting steers them too (Passive clears their target), and the adapter leaves that to the setting. Nothing else in the code refers to the int by itself; it is otherwise copied with the block around it. No call keeps a value in a volatile register across the getter.

The menu formats `CORE_AI_%02d` with the value plus one, and the English texts name the six values. The effects come from the code that uses the predicates on foot, `51f4f0` and the functions around it. In a flight unit the partner's update `521ba0` returns before that code. The flight code `4c2e10` and `50cf20` reads only the Passive predicate, which holds back a timed volley there.

| Value | Name | What the partner does |
| --- | --- | --- |
| 0 | Balanced | Beyond 10 m of the target, until within 6 m, stays by the player and shoots; closer, goes up to it. Attacks for 4 s with pauses of 3 to 5 s. |
| 1 | Close-range | Always goes up to the target and does not shoot |
| 2 | Long-range | Keeps at least 10 m from the target and shoots |
| 3 | Aggressive | Always goes up to the target, attacks for 8 s with pauses of 1 s, also shoots, and looks for the next target at once |
| 4 | Cautious | Attacks for 2 s with pauses of 8 to 12 s |
| 5 | Passive | Does not look for a target. Whether an attack already under way stops at once is open. |

The int is saved with the slot, not with the system settings. The slot image is `399c0` bytes at `145c2d0`, so the value is at offset `0x39744` of `SlotData_n.dat`. `9c9f90` starts a slot save, which closing the settings menu also does, `9c9d30` copies the live image to the checkpoint buffer `1422278`, and `9c6660`, the retry from a checkpoint, keeps the current settings.

## Perfect dodges and access points (static analysis; the access point verified live on 2026-10-22, perfect dodges not yet)

On foot, `478120` turns an ordinary dodge (player action `0x12`) into a perfect one (`0x13`) and requests a 0.1x slow motion from the time manager `1243e68` (active `+0`, speed `+14`), which Pod programs also use; `0x8e` is the perfect dodge in shooting sections and `0x24` the dodge counter. Access point markers are the location manager's pool `+54c0` (icon type 7, filled by `80e530`), in the same record layout as the goals; live, the vending-machine terminal next to A2 read 3.3 m ahead-right. `native/moments.hpp` holds the dodge latch.

Hack results are not reported. The static model (a success bit `0x800000` in `11df06c` during the result phase, and a success counter at `[f505a8]+7ff4`) did not hold in the game on 2026-10-22: in the one hack traced at 20 Hz the flags read `0xc8000000` in phases 5 and 6, never the success bit, and the counter stayed at 2504 across both hacks of the session. `11df06c` holds `0x80000000` at rest; bits `0x01000000` and `0x08000000` toggled around the start of the minigame and are the lead for a second attempt.

## Fast travel (static analysis, not yet verified live)

The hap `FastTravel` object is a static instance at `fb2db0`. Its field `+70` (`fb2e20`) points to the interned name of the access point being travelled to, such as `ft_RC`. The node holds a pointer to the name text at `+28` and its CRC-32 at `+20`. `FastTravel.travel` (`352bd0`) stores it, whether the pause map's destination list or a hap script asks for the trip. The update `2fa7d0` sets STA `0x80` once the fade-out ends, reads the name while the bit is set, and clears the bit after the load. The field keeps the last destination afterwards, so the adapter reports it only while the bit is set. Names that start with `re_` are scripted story moves (into the Tower, and `re_SC_2Bdie`), so the adapter reports only `ft_` names. The English names are `CORE_MAP_TRANS_0001` to `0022` in `messcore.mcd`, in the order of the id table that `866530` uses to look a name up. `world.ACCESS_POINTS` copies them. The game shows "???" for Pascal's Village until the `UI_namePV` flag is set, and the bridge does the same.

The game decides whether to name Pascal's Village from one hap scene flag, `UI_namePV`. This is static analysis, not yet verified live. The fast-travel list (`866530`, `8666b0`), the map's area names (`8660a0`, `866230`) and the area code name (`8645d0`) all check it, and show "???" until it is set. Scene flags live in the static `hap::SceneState` object at `fb5300`. Its vector begins at `u64 [fb5398]` and holds `u64 [fb53a0]` entries of `0x20` bytes, sorted by hash. Entry `+10` points to the flag's interned name, and the name's CRC-32 is at `+20`. A flag is set when its hash is in the vector; there is no value to read. `SceneStateSystem.has` (`338330`) searches it the same way. The CRC-32 of `UI_namePV` is `0x14ccef58`. The adapter does the same binary search on every snapshot and sends `pascal_named` (true, false, or null when a read fails). The bridge says "an unnamed village" unless `pascal_named` is true, so a failed read hides the name too. Before a save is loaded the vector is empty, which reads as not set.

## Kill credit (static analysis, verified live on 2026-10-22)

EmBase's hit handler `5859f0` keeps the last accepted hit: direct hitter `+5f80`, and a copy of the hit record from `+280a0` with attack type `+280a4`, flags `+280d0` (bit `0x400` for bullets and beams, never melee), hitbox owner `+28104` (the bullet, or the Pod's laser) and direct attacker `+28108`. The copy changes only on the next accepted hit and freezes at death. Pod A gun and Pod C missile bullets name the player as the direct attacker, so Pod fire and sword hits share it; the hitbox owner tells them apart. Pod B's beam names the player too: `5e6160` creates it with the Pod as its owner (beam `+cc8`), and `6345c0`, which the player calls for each Pod it creates, sets the player instead. Its hitbox owner is the beam itself, the handle at Pod `+1cf0`, and the adapter credits a kill by that. Exact damage shares would need hooks on the damage routines `665e60`/`6662d0`; the adapter only credits the killing blow.

The adapter also reads the record of every reported machine for each snapshot, to say whether the last hit was a program's. This part is from reading build 26534214 and is not yet verified live. No program that deals damage names the Pod as the attacker. What tells most of them from the sword is the attack type, which their code sets to a fixed number:

| Program | Type `+280a4` | Hitbox owner `+28104` | Direct attacker `+28108` | Bit `0x400` | Set in |
| --- | --- | --- | --- | --- | --- |
| Laser | `0x28` | player | player | no | `6f6600`, attack slot at `6f7274` |
| Spear | `0x29` | the spear | player | no | `6768a0` |
| Hammer | `0x2a` | player | player | no | `676e80` |
| Blade | `0x2b` | the Pod | player | no | `6f8e70` |
| Bomb | `0x2e` | the bomb | player | yes | `6f3ac0`, `610360` |
| Wave | `0x4b` | its bullet | player | yes | `6f0fb0`, `60f310` with kind `0x15` |
| Wire | `0x2f` | the wire | player | yes | `4d2c40`, `63d930`, with power 0: no damage |
| Mirage | 8 | player | player | no | the player's action `0xa7` (`4d1670`, `528c70`) |
| Missile | `0xe` | player | player | no | the player's actions `0xaa` and `0xab` (`4d0a70`, `4d0470`) |
| Volt | no record | | | | `6009f0` lowers the machine's HP itself, once every 60 frames and never below 1 |
| Gravity, Slow | no hit | | | | `63d3c0`, `63d700`, with power 0 |

- **The android's own attacks:** the sword (`638210`) and the body (`4f3d50`) use types from 8 to `0x19`, `0x31`, `0x32`, `0x35`, `0x36` and `0x56`. Mirage and Missile share two of those, so they cannot be told from the sword.
- **Shots:** no caller found passes a type from `0x28` to `0x2e` for a shot of the player, apart from the Bomb and an unused program with `0x2d`. The type of a Pod gun's bullet follows from a kind in a data table (`3fd480`, `60f310`), so whether one has the Wave's kind cannot be read from the code.
- **Machines:** some use the same types (`6bd050` has `0x28`, `6bc070` has `0x2e`) and name themselves as the attacker.

A hit is therefore a program's when the direct attacker is the player and the type is one of the first six, and it is Neuro's when she launched that program within the last 8 s (`native/program_credit.hpp`). That holds for the Pods that join a charge as well, because they fire the same program. The record holds one hit, so a hit that lands before the next snapshot replaces it. The Laser also creates a bullet of power 0 (`627460`) that names the Pod; if it writes a record, that one hides the Laser's and the hit is not credited.

In the 24 October recordings 12 of the 13 Lasers landed as one drop of 430 to 700 HP, 11 of them 0.5 to 0.6 s after `activated` and one after 1.3 s, and one took nothing from its target.

## Pickups (static analysis; the callsites already appear in live recordings)

Every pickup popup is posted by `7f7de0(id, notify, …)` through `8c0a40`; shop purchases and quest rewards run with `notify` off and show nothing. The text renderer draws "<item> obtained.", "<item> used." and "<item> capacity full." from callsite `900430` (earlier recordings show "Iron Ore capacity full." there) and "<N> G obtained." from `96d06c` (seen live as "30 G", "100 G"; the game sums money picked up over a short window). Item names are already in the drawn text. There is no rarity field; the item table's menu category at `+198` only marks key items (6). Weapons and Pod programs use a full-screen dialog instead.

## Objective marker and the last hit (static analysis, verified live on 2026-10-22)

Map markers live in the static location manager `1250e80`, as `StaticArray<sLocation, 150>` pools (data pointer `+8`, count `+10`, inline storage `+20`). The "Current Destination" goals are the pool at `+a980`, filled by `HapGoalLocationAction` (`3dd7e0`). Each 0x30-byte record holds the world position at `+0`, a shown flag at `+20`, an area radius at `+24` and a special-world flag at `+2c`; the minimap shows a record when `+20` is set and `+2c` matches `STA & 0x400000` (`8fd550`). A goal bound to a character is kept at that character's position by its script. The HUD shows no distance. The camera's view matrix is at `[101377e0]+c0`: screen right is its first row, camera backward its third. The player's hit handler `474fb0` stores the hitter's handle at `+103a0` and counts accepted hits at `+106ec` (mod 8); a bullet leads to its shooter (`+da0`) and a weapon to its owner (`+c80`).

## Line of sight (static analysis, verified live on 2026-10-22)

The game keeps no per-enemy visibility flag; lock-on and AI cast rays when they need to. `7ba470(hit, from, to, filter)` forwards to `1ba940` with the collision world `*(12437b8)` and returns 1 for the closest hit. Its callee closure is pure maths: no allocation, locks, thread-local state or callbacks. `from` must be 16-byte aligned; the hit record holds the distance at `+20` and the blocking object at `+28`. The filter is five dwords: excluded collider, group mask, include and exclude surface masks, front faces only. Pod and player bullets sweep each frame with `{0, ffffffff, ff000040, 0, 1}` (`5e27a5`) and end at the hit, which is why a Pod firing at a machine below a bridge never hurts it. Only level scenery, breakables, NPCs and similar objects add colliders (`7bb610`); enemies, wildlife and bullets do not, so a target never blocks its own ray. The player update casts a ray in the same call just before `ProcessButtons`, so casting from that hook matches the game's own phase. The world exists per scene: gate on `world+28 == 1` and a collider list at `+50`. Cost grows with the segment's bounding box, so rays go in pieces of at most 8 m.

## Allied machines (static analysis; ordinary machines verified live on 2026-10-22, a hacked ally not yet)

Machines that fight for the player all get `+28228 = 1` from one setter (`6077a0`): 9S's ally hack, allied layout spawns and the always-allied `Em1080`. Hacked allies also hold an ally-list index at `+2ad18` (-1 otherwise). When an ally picks an enemy to fight, the game sets its AI mode `+5f40` to 2 (`6ac3d0`), which the machine classifier reads as aggressive, and the game blocks damage to allies only under a debug flag, so Pod fire would hurt them. The machine 9S remote-controls has `+28254 = 1` (`+2ad04` while control ends); the player then has `+12a68 = 1` with the machine's handle at `+12a6c`. The game's own lock-on candidate rule (`7e2c60`) refuses all of these. The adapter reports such machines as allies (never hostile, never a target) and treats remote control like hacking, so the Pod rests. A failed read of these fields leaves the machine's aggression unknown rather than guessing a side.

## Pod programs and the table of equipped programs (static analysis, not yet verified live)

Addresses here are build 26534214's.

- **The table.** `14949f8` holds one program id per Pod type. It lies inside the block `145c2d0..1495c90` that the game saves.
- **The press.** `529080` (`program_press`) is called once per player update, from `528c70`, for the android the human controls. With the program held bit (`ctrl+0x738 & 0x10`) down, no noted press and a Pod off cooldown, it notes the press: `+15ea0 = 1` and `+15ea8 =` the entry of the active Pod's type. With the bit up it drops the press after one more call, but only while the entry equals `+15ea8`. The charge and its effects go by `+15ea8`.
- **The launch.** `4795b0` (`program_launch`) is called by the player's action handlers, later in the same frame. It launches when `+15ea4` is set (a copy of `+15ea0`), the bit is up and the entry equals `+15ea8`, and returns 1. For the programs of the kit it sets action `0xa6`, whose start (`4975b0`) clears `+15ea0` at once.
- **Other readers.** `4cfe30` and `4fa960` compare the entry with `+15ea8` during the launch pose and then set the timer `pod+3b80`, which nothing reads except its own countdown. `6e8c70` is Spear's update. `5cfe50` and `49d370` ask only for the Scanner. `50fde0` times something about a target within the equipped program's range, and `89bac0` asks only whether the entry is empty. The rest draw menus and the program icon, or write the entry. None of them needs the kit program's id.
- **Saving.** `MiscState.save` (`3ac7a0`) and the save menus only request a save (`9c9f90`). The copy (`9c8900`) runs in the main loop's step `75fb40`, after that step has run the scene task and waited for it, and the player's update belongs to the scene task. The checkpoint copies (`9c9d30`, back with `9c6660`) are called from script functions and scene nodes. No direct call leads from `529080` or `4795b0`, or from the two player updates around them, to any of these. That scripts never run beside the entity jobs is a reading of the code and not a measurement.

The input hook runs at the end of the player's frame, and its buttons are read in the next one. The save step lies between the two.

## Native input-source permission

The supported build's `ProcessButtons` derives primary bit `0x40` through enabled controller sources at `+0x720/+0x724/+0x728` (`5243cd..524495`). Program bit `0x10` uses only `+0x720/+0x728` (`5242f6..524379`). These unnamed source enables are permission gates, not evidence of a human press or a flight/cinematic mode. The integration now reads the three contiguous fields through `native/input_sources.hpp` and uses the corresponding permission for capabilities, takeover admission, input injection, primary aim and program aim. Failed reads grant neither permission. The existing queued/sent program cleanup remains in place.

This prevents the hook from supplying a button when every source for that button is disabled at the read. A persistent primary-source loss clears the order at the next snapshot. A source pulse ending between snapshots can let an unexpired primary order resume; no new latch or cross-thread atomic guarantee is claimed. The original game may impose additional restrictions beyond these outer source branches.

## Flight

Attachment creation code validates `BehaviorFlightUnit` before assigning player `+0x15b60/+0x15b64`. The type was resolved through current vtable `c4e520` and RTTI descriptor `f93a20`. A bounded route pass recorded 1,676 ground-player samples with `(0,0)` but did not reach boarding. Evidence: `artifacts/mode-gates/flight-type.md`, `flight-pass-1/result.md`, `process-buttons.txt`, and `input-synthesis.md`.

The prologue flight unit uses a different attachment, so `+0x15b60` alone misses it. The adapter also reads the game's STA shooting flag `0x1000`, which the game recomputes every frame from the player's vehicle attachments. Flight is reported when either signal is set. This was verified live. The STA word read `0x1200` or `0x3200` through the whole prologue flight section (see [testing](testing.md)).

### Flight-unit input

A static pass on 2026-10-24 (`artifacts/research/flight-unit-input.md`) found that the flight unit reads no input itself. The player object drives it from the same `ProcessButtons` (`524040`) outputs the Pod uses, and a live session (`artifacts/native-gary-20261024T200613Z-41109`, the Goliath and Engels flight fight) showed `ProcessButtons` running every frame in flight, the Pod still selected and the source enables at `[1,0,0]`, as on foot. In that fight `+0x15b60` stayed 0: the boarding action `4a8230` sets the shooting-section field `+0x16a50` and keeps the unit's handle at `+0x15b64`.

- **Gun.** The shooting-section fire update `521e60` reads the held bit `ctrl+0x738 & 0x40` through `498440`, the Pod gun's own predicate. It is gated by STOP `0x200000`, STOP2 `0x20000000` and GAME `0x100000`, like the Pod gun, and STA `0x2000` blocks it. In form 0 (`+0x16a70 == 0`) held fire also moves the player into action `0x8d`, which cancels a melee or evade, so the adapter injects fire in form 0 only while the action (`+0x670`) is `0x84`, `0x86` or `0x8d`. Form 1 fires without an action change.
- **Burst.** The action handlers for `0x84`, `0x86`, `0x87` and `0x8d` start the burst (action `0x8b`) when the program press buffer `ctrl+0x780` is positive (`499420`), the program blocker `+0x1784c` and the lock `+0x1752c` are 0, and the selected Pod's program cooldown (`+0x16a30/+0x16a34`, indexed by `+0x10820`) is over. The adapter sends the same press as for a Pod program (the `0x10` edge plus `+0x780 = +0x790`), waiting while the human melees or evades. The burst counts as started when the action is `0x8b` or the cooldown has started. `pod+0x39b4` never changes in flight, so the Pod program's signal cannot be used.
- **Aim.** The unit's bullets (attack type `0x24`) and missiles (`0x27`, model `0x30810`) match neither the bullet redirect nor the laser hooks, so they fly where the human steers. The adapter sends no target in flight.
- **Range.** The flight fight's machines stand far off. In the live session Engels (29923 HP) was reported only at 74-80 m, and the rest of the fight was beyond the 80 m creature range. Creatures are now reported to 200 m in flight.

Not yet verified in the game: the flight-unit fire and burst injection, and the 200 m range. Also unverified: whether the prologue's flight unit sets `+0x16a50`, and so whether its section counts as a shooting section.
