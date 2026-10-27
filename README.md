# NeuR:Automata

Neuro-sama plays NieR:Automata as the **Pod**: the floating support robot that follows the android. A human (Vedal) plays the game normally, and Neuro controls the Pod's gun independently of them. She picks standing orders and focus targets, fires the Pod's equipped program, and hears the game's dialogue as it happens.

The integration has two parts:

- **A native adapter** (`dinput8.dll`) that loads into the game. It reads game state, such as 2B's HP, nearby machines and animals, the human's lock-on target, the quest objective and dialogue. It also drives the Pod's fire and aim.
- **A bridge** (`neur-automata`, Python) that speaks the [Neuro SDK](https://github.com/VedalAI/neuro-sdk) API. It turns game state into short event messages for Neuro and turns her actions into Pod commands.

## What Neuro can do

| Action | Effect |
| --- | --- |
| `pod_order` | Standing order: `hold`, `assist` (shoot what the human is locked onto, else the nearest hostile), `nearest`, `protect` (hostiles attacking the android first) or `weakest`. It persists through pauses, conversations, reloads and disconnects until she changes it. |
| `pod_focus` | Shoot one specific hostile by its ID (for example `small-stubby-2`; "Small Stubby 2" works too, and so does a bare "moose" when only one is around). When it is gone, the Pod returns to the standing order. |
| `pod_program` | Use the equipped Pod program once. The Laser is aimed at Neuro's target. Other programs (Hammer, Spear, Repair, the shields, …) use the game's own targeting. Wire, Missile and Scanner are never used because they move the android or have special input handling. |
| `pod_scan` | Report the surroundings right now: the android's HP, the objective, hostiles and calm creatures with IDs, and the Pod's own state. |
| `pod_engage` | Optional (`--provoke`): deliberately attack a peaceful machine or a calm animal. |
| `pod_light` | Switch the Pod's light on or off. |

The human always keeps movement, camera, melee and lock-on. **F8** takes the Pod back from Neuro, and pressing it again returns it. To use another key, install with `neur-automata install --override-key F9`.

Neuro is told about the things worth reacting to:
- combat starting (with a short list of hostiles, their levels, and the boss the game shows a health bar for), kills (including which ones her Pod was shooting and whose blow finished them) and combat ending
- 2B getting hurt or falling, and which enemy landed the hit
- a boss dropping to half, a quarter and almost nothing
- objective changes with how far away the objective is ("about 120 m, up high"), and area changes named after the game's own rooms
- fast travel, with the access point the human picked
- flight-unit sections, where she runs the flight unit's gun and missile burst while the human steers, and hacking sections, where the Pod rests
- moose and boars squaring up or charging, machines fighting on the human's side (the Pod never shoots those), and enemies that currently take no damage
- the human taking the Pod with F8, and the occasional perfect dodge
- what 2B picks up, in one quiet line now and then
- side quests accepted, updated and completed, and 2B levelling up
- program results
- dialogue: conversations, radio and banter with the speaker's name, and cutscene subtitles. Speakers the game hides (shown as ？？？) stay hidden.

A scan or a decision request also gives 2B's level, recovery items, the partner android's HP and the nearest access point.

She is not sent a constant stream of telemetry. She is asked for a decision when the game starts (and again at the first fight if she still has no order) and, rarely, when a big fight starts.

## Requirements

- NieR:Automata from Steam, build 7020666: the current public release, content depot 524221 with manifest 4633942970953135000. Steam serves this same `NieRAutomata.exe` (PE timestamp `0x60d3a8bf`) to Windows and Proton alike. Other builds, including the Microsoft Store version, are refused by the adapter.
- Python 3.11 or newer.
- To build the DLL: `pip install -e '.[native]'`, which installs a Zig cross-compiler. Building works on Linux and Windows.

## Setup

**Quickest (Windows or Linux):**
1. Download the `.whl` file from the latest release on GitHub (Releases). Before the first release, or for an unreleased fix, use the `neur-automata-wheel` artifact from the latest successful **Check** run (Actions tab) instead. It arrives as a `.zip`; extract it.
2. Install the `.whl` file inside into Python 3.11+, using its full name: `pip install neur_automata-0.1.0-py3-none-any.whl`.
3. Run `neur-automata install`, then `neur-automata doctor` to check the setup.

The wheel contains the bridge and the prebuilt adapter DLL, so nothing has to be compiled.

**From source:**

```bash
git clone https://github.com/Seritias/neur-automata.git
cd neur-automata
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[native]"
python scripts/build_native.py     # builds native/build/dinput8.dll
neur-automata install              # copies the adapter into the game folder
neur-automata doctor               # checks the setup and lists anything to fix (--json for details)
```

`neur-automata install` finds the Steam installation automatically; pass `--game-dir` otherwise. It refuses to overwrite a `dinput8.dll` that belongs to another mod: remove that mod first (or move its `dinput8.dll` away), then run `neur-automata install` again. `neur-automata uninstall` removes exactly the files it installed.

**Linux / Steam Deck (Proton):** set NieR's Steam launch options to `WINEDLLOVERRIDES="dinput8=n,b" %command%`. On Windows nothing else is needed.

## Playing with Neuro

```bash
neur-automata bridge --human Vedal --url ws://<neuro-server>:<port>
```

`--url` works the same in every shell. Without it, the bridge uses the `NEURO_SDK_WS_URL` environment variable (PowerShell: `$env:NEURO_SDK_WS_URL = "ws://host:port"`; cmd: `set NEURO_SDK_WS_URL=ws://host:port`; bash: `export NEURO_SDK_WS_URL=ws://host:port`).

Then start the game from Steam and load a save. The bridge waits for the game and for Neuro, and reconnects to either if they restart. Neuro gets her actions once 2B is in normal gameplay.

Useful options:

- `--human NAME`: what Neuro calls the person playing (default "the human").
- `--provoke`: allow `pod_engage` against peaceful machines and animals. It is off by default because many peaceful machines matter to the story.
- `--experimental-plans`: replace standing orders with fight plans (see below).
- `--record`: record the whole session (game state, SDK traffic, decisions) into a new `recordings/session-…` folder, which is useful when something goes wrong on stream. `--record-dir DIR` records into a folder you choose. Review a recording with `neur-automata review DIR`; see [recording](docs/recording.md).

Shot interception is experimental and off by default; the [roadmap](docs/roadmap.md) lists what is still unverified. To turn it on, install with `neur-automata install --intercept`. Under the `protect` order, the Pod then shoots down orange enemy shots heading at the android. When a barrage starts mid-fight, Neuro hears which machine is firing it and how many shots the Pod can and can't stop. If her order is not `protect`, she is also asked whether to switch to it.

### Experimental: fight plans

With standing orders, Neuro names a targeting rule once, and the Pod fires on it for the rest of the session. In recorded sessions the Pod fired for about 90% of every fight on roughly one decision every four fights, and it hit the nearest enemy 75–95% of the time whatever the order was. Her choice was hard to see. `--experimental-plans` replaces `pod_order` with `pod_plan`. Its model is the Neuro Skyrim integration: choices that are concrete and specific to the situation, which automation then carries out.

- The Pod is Neuro's from the start and shoots whatever is closest until she picks a plan.
- When a fight starts with something worth deciding (a boss, a pack of three or more of one kind, the human's lock-on target, or whatever just hit the android), the "Combat!" message lists options built from it and invites a reply:

  ```text
  Your options, any time (pod_plan):
  - boss: Take on Goliath Biped [goliath-biped-1] first (6677 HP).
  - swarm: Clear out the 3 Small Stubby units, weakest first.
  - back_up: Back Vedal up on Small Stubby [small-stubby-2].
  - closest: Shoot whatever is closest. (your plan now)
  - hold: Stop shooting and leave it to Vedal for now.
  ```

- When something new comes up mid-fight, such as a boss arriving or an enemy landing a hit, she hears that option once, with the same invitation.
- A plan takes effect at once and holds until she picks another, across fights too. She can switch tactics, stop with `hold` or start again whenever she likes. A plan's first target (the boss, the hitter, the pack) goes first. After that the Pod keeps to the plan: the boss or the toughest one first, whatever last hit the android, the weakest first, the human's lock-on target, or the closest.
- "Combat over" also counts last hits: "Last hits: your Pod 3, Vedal 2."
- Big fights and bosses still bring a decision request, now with the same options. `pod_focus`, `pod_program` and F8 work as before.

## Testing without Neuro

- **Randy** (the SDK's random tester) against the built-in simulator, no game needed: `python scripts/setup_randy.py && python scripts/smoke_randy.py`.
- **Randy or Gary with the real game:** `python scripts/play_randy.py` or `python scripts/play_gary.py`. These launch the game through Steam, record the session and write a report. See [launch](docs/launch.md) and [Gary](docs/gary.md). Gary can also drive the Pod with an LLM of your choice.
- `pytest -q` and `ruff check src tests scripts` for the code.

## Limits

- The adapter's game offsets are specific to Steam build 7020666. It checks the executable and disables itself on any other build.
- Independent aim is verified in the game for all three Pods (A's gun, B's beam, C's missiles) and the Laser program.
- The Laser and P Shield programs are verified in the game; other programs use the same path. Conversations, radio, banter and cutscene subtitles (with speakers), and flight-unit and hacking detection are verified. Neuro's control of the flight unit's guns is not yet verified in the game. See [testing](docs/testing.md).
- Whether a machine is aggressive is measured, not guessed from its species. Animals and unclassified machines count as hostile only once a fight with them has started (they are damaged), when a machine's AI is engaged and targeting the android, or when the human locks onto them while Neuro's order is `assist`. Line of sight is checked with the game's own bullet collision, so standing orders skip enemies behind walls. A target that takes no damage for 8 s is skipped for a while, and Neuro is told.
- Story choices stay with the human.

See [design](docs/design.md) for how it works, [development](docs/development.md) for the test tooling, [testing](docs/testing.md) for what has been verified in the game, and [roadmap](docs/roadmap.md) for current work.

## Licence

MIT, see [LICENSE](LICENSE). Bundled third-party code and the not-affiliated notice are in [THIRD_PARTY.md](THIRD_PARTY.md).
