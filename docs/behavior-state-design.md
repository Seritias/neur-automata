# Current aggression and encounter context

Protocol 3 treats `Enemy.hostile` as current aggression, despite the legacy field name. `true` means the adapter positively classified the creature as aggressive, `false` means passive, and `null` means unknown. The value describes behavior, not species or fixed disposition. Machines can change from passive to aggressive; species names never imply aggression.

Unknown and passive creatures are excluded from automatic `nearest`, `protect`, `weakest`, and `focus` targeting. `--extras provoke` exposes `pod_engage`, an explicit action that can target a passive or unclassified creature and may start a fight. All target paths still require a living creature within 80 m that is targetable and not explicitly invisible. `visible: null` means visibility is unknown; it is not proof of line of sight.

## Native evidence and limits

The current machine classifier reads the Em base mode at offset `+0x5f40`. Mode 0 with flag `0x800` is passive. Mode 2 with no bits in `0xe00` is aggressive. NPC flag `0x80000` is passive. Other combinations remain unknown. This is current-build-specific memory research, not a portable game API. Wildlife remains unclassified until it has separate evidence.

In a live observation, a machine stayed in mode 0 for 40 seconds while its target pointer was populated and it did not attack. After a Pod pulse, its HP fell, the mode changed to 2 with flags clear, and the player took damage. An untouched creature stayed passive. These observations support the distinction between a populated target pointer and current aggression. Protocol 3 was verified through the installed DLL, bridge, and official Randy in two controlled Small Stubby encounters. Automatic orders ignored the passive crowd, then selected only the deliberately provoked aggressive machine. The final run delivered both combat onset (377/405 HP, `aggro=yes`) and combat end to Randy during a fight shorter than the ordinary six-second update interval. These were manually selected actions sent through Randy, rather than random choices. Wildlife still remains unknown.

## Counts and bounded detail

`Snapshot.nearby_counts` carries aggressive, passive, and unknown totals for all living reported creatures within 80 m. The native adapter computes these totals before the 128-row detail cap. It chooses detail rows with focus and nearest, weakest, and protect candidates first, then passive and unknown samples, then remaining aggressive creatures by distance. These counts describe the measured nearby set even when the detail rows omit creatures.

Neuro renders at most seven complete detail rows within 1,100 characters: up to five aggressive, one passive, and one unknown. It pins the active focus and controller-selected target, and includes the nearest and lowest-HP aggressive candidates when present. Rows carry exact HP, distance, `aggro=yes/no/?`, targetability, and visibility. Randy's focus and engage ID enums use only IDs in the rows that fit the context budget. Normal Neuro actions keep stable string schemas.

The context feed reports counts before details and counts omissions by state. Dialogue has its own queue and budget. Neither context nor target selection claims that an entity is visible through walls; line-of-sight measurement remains future work.

Combat-start and combat-end context bypass the ordinary six-second refresh, with a one-second event-rate limit. A synthetic 500-creature native selection test and Python crowd tests cover bounded display, winner retention and disclosed target IDs. Latest live evidence: `artifacts/behavior-state/final-machine-summary.json` and session `artifacts/native-randy-20260926T165153Z-467115/`. The game was quit without saving; all three save-file hashes matched the baseline.
