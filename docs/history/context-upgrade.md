# Historical creature context upgrade (protocol 2)

This page preserves the protocol 2 rollout and its verification record. Current protocol 3 aggression semantics, nearby totals, shortlist limits, and remaining native wire checks are documented in [behavior state](behavior-state-design.md).

That protocol 2 feed used integer current/max HP for the player and nearby creatures. A missing or inconsistent maximum was reported as unknown instead of manufacturing a percentage. `weakest` compared current HP: 40/50 HP was a better finishing target than 200/1000 HP. The native/bridge wire format at the time was protocol 2; upgrading required rebuilding and reinstalling the DLL together with the bridge.

Creature identities come from the installed game's Unit Data assets: `data002.cpk → core/coregm.dat → EmList.bxm` joins `EmID → Type → UIID`, and `data009.cpk → ui/ui_pause_us.dat → messpause.mcd` supplies localized short labels such as Small Stubby and Medium Biped. English labels are extracted locally during installation. No game archive or full Unit Data descriptions are distributed. The parser research used [NieR format documentation](https://github.com/ArthurHeitmann/NierDocs/blob/master/docs/cpkAndDttContents/cpkAndDttContents.md), [cpk-toolkit](https://github.com/darkruss48/cpk-toolkit), [nier_cli](https://github.com/ArthurHeitmann/nier_cli), and [Automata_MCD_Patcher](https://github.com/WoefulWolf/Automata_MCD_Patcher).

A model ID is not always an exact creature variant: multiple Unit Data entries can share it. Unique names are used directly. Ambiguous models use their standard-category family labels with “variant unknown”; unresolved models keep an identifier. Alternative quest identities and story paragraphs are not sent to Neuro. Existing measured wildlife identifiers still identify Moose and Boar.

The protocol 2 feed included distance, exact HP, attitude when measured, the current order and objective. It prioritized the focus target, kept complete creature rows, capped the crowd, and counted omitted rows. Known non-hostile creatures were included. Combat context stayed within 1,100 characters; dialogue retained its separate queue and budget. Empty location names were omitted.

At the time of this report, native hostility, active aggression and line of sight were unmeasured. Native creatures therefore appeared as “Attitude unknown.” Wildlife received a general advisory that it is usually peaceful, not a claim that a particular creature was calm. Automated priorities excluded unknown attitudes; the opt-in `pod_engage` could deliberately target them. A static NPC-mode bit had been found, but its meaning was then considered insufficient to establish current combat intent.

No inspection action was added: the useful verified fields fit in the regular feed, while the extracted descriptions can expose story details and do not establish current equipment or behavior. No map actions were added. The localization contains area labels, but a reliable current-area identifier has not been established; basic live location remains deferred.

Verification used the real Steam build with the official Randy, plus 47 automated tests and a protocol 2 simulator smoke. The native pass is `artifacts/native-randy-20260926T143548Z-372236/`; it delivered named Small Stubbies, exact creature HP, current objective and player HP, and accepted 20 random Randy calls, including three deliberate engagements. Raw process reads independently matched the reported machine handles to object/model `0x20000` and HP 405/405 or 378/378 (`artifacts/context-upgrade/live-model-join.json`). The DLL loaded 110 usable names from 122 catalog IDs; unresolved entries retain model identifiers.

An actual delivered excerpt was:

```text
world. 2B 1663/1663 HP.
Pod order: focus on e-1021e00.
Current objective: Board the flight units.
No confirmed targetable hostiles nearby.
pod_engage can deliberately shoot an unclassified creature and may start a fight.
Attitude unknown Small Stubby (variant unknown) [e-1021e00]: 405/405 HP, 54 m.
Attitude unknown Small Stubby (variant unknown) [e-1022200]: 378/378 HP, 68 m.
Attitude unknown Small Stubby (variant unknown) [e-1022000]: 405/405 HP, 70 m.
```

The pass verified information delivery and accepted orders, not a new damage/accuracy result: no sampled creature HP decreased during this pass. The existing close-range combat evidence remains in `docs/verification.md`.

Startup exposed a separate maximum-HP issue: before the player runs, the game briefly stores boosted HP in the field that later holds base HP. The adapter now withholds the maximum until that player generation has entered gameplay, avoiding a double-counted chip bonus. The launcher's console also preserves the full bounded context instead of cutting off creature rows after 500 characters. Terminating the launcher now cleans up its owned Randy and bridge processes; it still leaves the game running for the user.

Location, verified native attitude, loadout disambiguation, and broad catalog coverage across encounters remain future work. No additional action or map UI was introduced.

The final startup regression pass (`artifacts/native-randy-20260926T144636Z-379493/`) observed 117 pre-game samples with current HP 1663 and unknown maximum, then 389 world samples at 1663/1663. SIGTERM cleanup stopped only the owned Randy and bridge while leaving the game alive, then the test game was separately terminated. All three save-file hashes were unchanged after both passes. Final installed diagnostics are disabled. One accidentally overlapping simulator attempt is excluded from evidence; the simulator was rerun alone afterward.

## Verified asset variant (current catalog)

One encountered model, `em1101`, is absent from Unit Data. Its gameplay CSVs match the cataloged `em1100` DAT. The generator accepts this exact relationship only when both researched DAT hashes match and the parent has one unambiguous localized name. It keeps all exact catalog rows and uses “Engels (variant unknown)” through the existing family-label formatter. Optional asset failure leaves the model-ID fallback intact. Evidence and the actual catalog comparison are in `artifacts/dialogue-coverage/em1101-identity.md` and `catalog-result.json`. This is a single verified exception, not a model-ID masking rule.
