# Optional features for review

These are experiments requested by the user. Each can be kept or removed independently. No approval is needed to continue implementation.

| Feature | Why it might be fun | Current decision | Control |
| --- | --- | --- | --- |
| Pod flashlight | Neuro can light the way or tease the human by switching it off | Implemented in simulator; native field not verified; opt-in | `--extras light` |
| Deliberately provoke creatures | Neuro can choose to provoke wildlife, including the requested moose test | Implemented and exercised in a real moose combat pass, opt-in; passive/unknown targets require this explicit opt-in. Wildlife classification remains unknown. Keep/remove decision open | `--extras provoke`, `pod_engage` |
| Standing target priorities | Neuro can protect the human, finish weak enemies, or choose her own target without rapid calls | Core; native automatic targeting is now verified against measured machine aggression. Passive and unknown creatures are excluded | `pod_order`, `pod_focus` |
| Equipped R010 Laser | Gives Neuro an occasional consequential attack | Native Pod A activation, cooldown, input ownership and main-beam direction verified; opt-in, keep/remove decision open | Install with `--laser`; `pod_program` |
| Switching owned Pods | Lets Neuro choose a weapon style | Defer until ownership/unlock state is verified | No action advertised |
| Dialogue choices | Could give Neuro a voice in the story | Defer; larger change to the human's narrative agency and no proven hook | No action advertised |
| Items, chips, hacking, fishing | Potential later minigame or support roles | Defer; scope and game hooks need separate investigation | No action advertised |
| Creature inspection | Could explain a target's special tactics | Deferred: verified decision fields fit in ordinary context; extracted lore is not reliable live tactical information | No action advertised |
| Basic location awareness | Helps Neuro follow where the human is | Location text is supported; native area-ID join remains unverified. No HK-style map/navigation tools | Context only |

The bridge accepts observed dialogue as context. This does not grant Neuro control of dialogue choices.

The native prototype owns primary Pod fire and, when explicitly installed, equipped R010 Laser input. Other programs, other Pod weapons, and full story/mode coverage remain future work. Independent projectiles keep their launch trajectory; predictive aim for fast moving targets is a possible later refinement, not implemented.

## Decision-timed requests

Default requests now follow an aggressive encounter starting or an active focus expiring while combat continues. A successful order, including hold, keeps the rest of that encounter quiet. Three seconds of calm rearms encounter detection; requests are at least eight seconds after the previous force or successful action. `--force-interval 10` retains periodic random stress testing; `0` disables requests. This changes scheduling, not the available game abilities. In decision mode Randy is asked for a stable `pod_order`; target actions remain available for manual tests. Real Neuro retains the normal action set.

Verified with official Randy on a synthetic two-encounter timeline: two requests and two successful random responses, none during initial peace or stable combat. Actual native machine behavior was verified separately. The SDK has no force-cancel acknowledgement; a genuinely missing action response leaves one pending request until reconnection, avoiding overlapping forces.

R010 uses the existing `pod_program` action and supplies a short activation/rejection message. No extra query or targeting verb was added. The game attack may hit other creatures in its path; its action description makes this clear. Hold cannot undo an already launched Laser, and moving targets can evade its fixed beam. The native game test used manual actions through Randy; default Randy decision requests still choose standing orders.


Core aiming refinement: independent fire now uses the game's ExLockOn point instead of a fixed height above the actor root. Missing point data makes that creature untargetable. This adds no ability or optional agency; it corrects where existing primary/Laser orders aim. Live evidence and limits are recorded in docs/verification.md.

Existing-control correction: primary fire and R010 now respect the original game's separate input-source enable gates. This adds no action or optional feature. It does not expand verified flight/cinematic coverage; those modes remain open verification work.
