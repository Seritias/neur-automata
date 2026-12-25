# NeuR:Automata

> **Early version.** Some features have not been tested in the game yet, and Neuro's actions and the command-line options still change from one version to the next.
>
> This is an unofficial fan project, not affiliated with Square Enix, PlatinumGames or Vedal.

Neuro-sama plays NieR:Automata as the **Pod**: the floating support robot that follows the android. A human (Vedal) plays the game normally, and Neuro controls the Pod's gun independently of them. She sets what the gun aims at, switches it on and off, selects the Pod, fires the Pods' equipped programs, and hears the game's dialogue as it happens.

The integration has two parts:

- **A native adapter** (`dinput8.dll`) that loads into the game. It reads game state, such as 2B's HP, nearby machines and animals, the human's lock-on target, the quest objective and dialogue. It also drives the Pod's fire and aim.
- **A bridge** (`neur-automata`, Python) that speaks the [Neuro SDK](https://github.com/VedalAI/neuro-sdk) API. It turns game state into short event messages for Neuro and turns her actions into Pod commands.

## What Neuro can do

| Action | Effect |
| --- | --- |
| `pod_target` | Set what the gun and the Laser aim at, a rule or one creature, and switch the gun on. The rules are `locked` (what the human is locked onto, otherwise the nearest hostile) and `bullets` (the gun shoots down orange enemy bullets close to the android and nothing else). A rule stays through pauses, conversations, reloads and disconnects until she changes it. One creature is given by its ID (for example `small-stubby-2`; "Small Stubby 2" works too) or by its name ("moose"; of several, the nearest hostile is taken, or the nearest when none is hostile, and the result says which). It can be a peaceful machine or a calm animal; no rule aims at those. When it is gone, the last rule applies again. |
| `pod_fire` | Switch the gun on or off. On, it fires at the current target. Off, it is silent until she switches it on or sets a target. It starts off, with the rule `locked`. |
| `pod_program` | Fire one of the programs equipped on the Pods, by its name. The Pod that carries it becomes the selected one. The Laser is aimed at Neuro's target. The game aims the others, most of them at the human's lock-on target. Mirage, Wave, Wire and Missile move the android. The Scanner searches for up to 20 s, and Neuro is told how many hidden items there are and where the nearest one is. With more than one Pod, `charge` (0, 1 or 2) lets that many other Pods join, for a stronger program and longer cooldowns. A program with at most 10 s of cooldown left, or asked for during a pause, a cutscene or hacking, fires as soon as it can. |
| `pod_switch` | Select Pod A (gatling gun), B (laser beam) or C (missile launcher). Offered when the android carries more than one. |
| `pod_heal` | Use one of the human's recovery items on the android. `item` is a size in stock (`small`, `medium`, `large` or `full`); without it the smallest is used. It has no cooldown, so the stock is the only limit. Refused at full HP. Asked for during a pause, a cutscene or hacking, the item is used when play goes on. Offered while an item is in stock, outside a flight unit. |
| `pod_status` | Report the surroundings right now: the android's HP, the recovery items in stock, the objective, hostiles with IDs, calm creatures, the Pod's own state, her target and whether the gun is on, what was destroyed since the last fight or report, and what was picked up since the last report. |
| `pod_taunt` | Flash the Pod's light six times, which is the game's own taunt. The creatures within 17 m that the light falls on deal and take 50% more damage for 15 seconds, more with the Taunt Up chip. The gun is silent for the 2 seconds it takes. A peaceful machine or a calm animal turns hostile from it; with `--no-provoke`, the action is refused while one is that close. |
| `pod_light` | Switch the Pod's light on or off. |
| `self_destruct` | Set off the android's self-destruct, which leaves it on 1 HP. As A2 it starts berserk mode instead. Offered while the game's own self-destruct setting is on, and always as A2. It can be used again 10 minutes after it went off. |
| `reel_in` | While the human fishes, with the Pod as the lure: reel in at the next bite. A bite is shorter than Neuro's reaction, so she asks before it and the adapter presses the button. |
| `partner_stance` | Set the combat style of the android who fights beside the player's: Balanced, Close-range, Long-range, Aggressive, Cautious or Passive, the choices of "Partner NPC Combat Style" in the game's settings. Offered while there is a partner. The human's setting stays as it is and applies again when Neuro disconnects. If the setting is changed in the game, that choice replaces hers. |
| `choose` | Answer the dialogue choice on screen with one of its options. `choice_number` says which choice the answer is for. Registered only while a choice is open that is hers. |
| `pod_stand_by` | Do nothing. |

The human always keeps movement, camera, melee and lock-on. On Hard and Very Hard, where the game allows no lock-on, it works while Neuro is connected. While Neuro is connected and the Pod can act, the human's fire, program, Pod-switch and light buttons do nothing. In a flight unit that covers its guns and its missile burst. While fishing, the human casts and reels in with the confirm or attack buttons. The Auto-Use Item chip has no effect in that time; items in the menu work as always. Hacking stays with the human. If the bridge or Neuro disconnects, the buttons work as in the unmodded game again within a second.

Dialogue choices are hers too, quest offers and story decisions included. While one is open, the human's confirm button does nothing and the choice waits for her answer. Then the cursor moves to her option, and the game confirms it a second later. **F8 takes the open choice back:** the human's confirm works again for that one, and she is told what they picked. The next choice is hers again. These stay with the human: the questions at a bed (rest, save, back to the title), the save before the colosseum, shop menus, the partner's combat style and the camera setting. The choice between 9S and A2, which decides which of two endings follows, is hers, and so are the questions of the last ending. **Answering Yes to the final ones deletes all of your save data**, as in the unmodded game, so copy the save folder first if you want to keep it, or start the bridge with `--keep-save-data`. With the game's text in another language than English, every choice stays with the human, because the bridge recognises those questions by their text.

Every result about the Pod except that of `reel_in` also says what is true afterwards: whether the gun is on, what it aims at, and which programs are ready.

Neuro is told:
- when a fight starts: how many hostiles, which kinds and their levels
- during a fight, at most every 5 seconds and only when it changes: 2B at half or a quarter of their HP and who landed the hit, reinforcements, a boss losing another quarter of its health, a program being ready again
- when a fight ends: how long it took, who destroyed what, and how much damage 2B took
- outside a fight, which kinds of peaceful creature have come near, once for each kind
- a boss appearing, 2B falling, the human setting off a self-destruct, a side quest completed, the human patting the Pod, the first cast after sitting down to fish and a catch of hers; these may make her speak, at most twice a minute (2B falling always may)
- objective changes with how far away the objective is and in which direction from the human's view ("about 120 m ahead to the left, up high"), and area changes named after the game's own rooms, with the way to the objective from there
- fast travel, with the access point the human picked
- flight-unit sections, where she runs the flight unit's gun and missile burst while the human steers, and hacking sections, where the Pod rests
- side quests accepted, updated and reported ("updated" is left out right after "accepted")
- what a program of hers did, as soon as that is known, usually 2 to 5 seconds after it fired: the hostiles it hit with their HP before and after, the ones it destroyed, or the HP that Repair gave back. A program whose effect the game does not show gets no line.
- a program or a self-destruct of hers that did not go off, or a Pod that the game did not select for her
- what a recovery item did: the HP before and after, and what is left in stock
- the game selecting another Pod by itself
- while the human fishes: the line going out, what was reeled in and by whom, and a bite that got away
- how many creatures her taunt took, which calm ones it turned hostile, or why it did not run
- what she can use right now: the gun, each Pod with its program and the recovery items, on connecting and every 10 minutes of play
- the option the human picked in a dialogue choice, when it was not her answer
- dialogue: conversations, radio and banter with the speaker's name, and cutscene subtitles. Speakers the game hides (shown as ？？？) stay hidden.

`pod_status` and a decision request also give 2B's level, the partner android's HP and combat style, the distance and direction of the nearest access point, and which creatures fight on 2B's side or currently take no damage.

She is asked for a decision in three cases: a dialogue choice is open, 2B is under a quarter of their HP in a fight, or another hit like the hardest one so far would kill them, while a recovery item can be used or Repair or a shield is ready on any Pod (once she has answered, not again while the HP stays that low), and she has used no action for 5 minutes of play when a fight has run for 10 seconds. `--no-idle-check` turns the last one off.

## Requirements

- NieR:Automata from Steam, build 26534214 (the November 2026 update, PE timestamp `0x6ac89519`). Steam serves the same `NieRAutomata.exe` to Windows and Proton alike. The adapter refuses every other executable, including earlier Steam builds, the `NieRAutomataCompat.exe` that ships with this build, and the Microsoft Store version.
- Python 3.11 or newer.

## Setup

You need NieR:Automata installed in Steam and Python 3.11 or newer (`python3 --version` shows yours). On Debian and Ubuntu, also install `python3-venv`.

1. Install the bridge into a virtual environment. The package brings the built adapter with it.

   ```bash
   python3 -m venv neur-automata
   source neur-automata/bin/activate   # fish: activate.fish; Windows: neur-automata\Scripts\activate
   pip install https://github.com/Seritias/neur-automata/releases/download/v0.1.0/neur_automata-0.1.0-py3-none-any.whl
   ```

   This is version 0.1.0. The [releases](https://github.com/Seritias/neur-automata/releases) page lists the newest one.

   If your Python is too old, install [uv](https://docs.astral.sh/uv/) and run `uv venv --seed --python 3.11 neur-automata` in place of `python3 -m venv neur-automata`. It downloads that Python.

2. Copy the adapter into the game folder. The game must not be running.

   ```bash
   neur-automata install
   ```

3. Linux only: in Steam, right-click NieR:Automata, choose **Properties**, and set the launch options to

   ```
   WINEDLLOVERRIDES="dinput8=n,b" %command%
   ```

   Without them Proton does not load the adapter. If you have other options there, keep them, and put several DLLs into one `WINEDLLOVERRIDES`: `"dinput8=n,b;dxgi=n,b"`.

4. Check the setup:

   ```bash
   neur-automata doctor
   ```

   It ends with `Problems: none`, or with a list of what to do. If it does not see the launch options you have just set, quit Steam and run it again: Steam may not have saved them yet.

`neur-automata` exists only while the virtual environment is active. In a new terminal, run `source neur-automata/bin/activate` first, from the folder where you created it.

`install` finds the game in Steam from a normal package or Flatpak, also in a library on another drive. If it does not find it, or finds several copies, pass the folder that contains `NieRAutomata.exe`: `neur-automata install --game-dir "/path/to/NieRAutomata"`. `doctor` and `uninstall` take the same option. In Steam, **Manage**, then **Browse local files** in the game's right-click menu opens that folder.

**Other mods.** The game loads only one `dinput8.dll`. `install` stops if another mod's is there. Remove that mod, then run `install` again.

**Updating the mod.** Quit the game. With the virtual environment active, run `pip install` with the address of the new version's `.whl` file, then `neur-automata install`.

**When Steam updates the game.** The adapter works only on the build named under [Requirements](#requirements). On any other it does nothing: the game runs without the mod, and Neuro gets no game state and no Pod. `neur-automata doctor` then shows the build as `NOT supported`. Update the mod once a version for the new build exists.

**Uninstalling.** Quit the game, run `neur-automata uninstall`, and clear the launch options. The adapter's log, `neur-automata-native.log`, stays in the game folder; delete it by hand. Then delete the `neur-automata` folder with the virtual environment.

### From source

You also need `git`. `pip` installs the compiler (Zig), on Linux and Windows. All of it takes a minute or two and about 600 MB of disk space.

```bash
git clone https://github.com/Seritias/neur-automata.git
cd neur-automata
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[native]"
python scripts/build_native.py
neur-automata install
```

Then go on with the launch options in step 3 above. To update, quit the game, run `git pull` and repeat the last three commands.

## Playing with Neuro

1. Start the bridge with the address of Neuro's server, for example:

   ```bash
   neur-automata bridge --human Vedal --url ws://192.168.1.20:8000
   ```

2. Start the game from Steam and load a save.

The order does not matter. The bridge waits for the game and for Neuro, and reconnects to either if they restart. It logs `Connected to Neuro endpoint` once it has Neuro, and `Actions registered: pod_target, …` once 2B is in normal gameplay. Leave it running while you play; Ctrl+C stops it. It must run on the computer that runs the game, and uses port 9877 there.

Without `--url`, the bridge uses the `NEURO_SDK_WS_URL` environment variable (bash: `export NEURO_SDK_WS_URL=ws://192.168.1.20:8000`; PowerShell: `$env:NEURO_SDK_WS_URL = "ws://192.168.1.20:8000"`), and without that `ws://127.0.0.1:8000`.

To try it without Neuro, use Randy or Gary: see [Testing without Neuro](#testing-without-neuro).

If the game runs and the bridge registers no actions after you have loaded a save, run `neur-automata doctor`. If it finds no problem, look at `neur-automata-native.log` in the game folder. No such file means that the game did not load the adapter, which on Linux comes from the launch options.

Useful options:

- `--human NAME`: what Neuro calls the person playing (default "the human").
- `--no-provoke`: refuse peaceful machines and calm animals as Neuro's target, and do not tell her about them. By default she can target one by naming it. A peaceful machine that is shot usually turns hostile, and some quests fail when a certain machine is destroyed.
- `--program-kit`: let `pod_program` also fire Laser, Hammer, Blade, P Shield, M Shield, Decoy, Slow, Repair, Bomb, Gravity and Volt when no Pod has them equipped, even if the save does not own them. The selected Pod fires them if it is off cooldown, otherwise another one. The Pod keeps the program the human equipped, and so does the save. Off by default. See [the program kit](docs/design.md#the-program-kit).
- `--keep-save-data`: for tests. In the last ending, Neuro cannot pick Yes in the questions that end with the deletion of your save data. She is still asked.
- `--no-idle-check`: never ask Neuro for a decision because she has been idle.
- `--no-screen-text`: do not show a line in the game when Neuro sets a target or switches the gun. Without this flag the game's radio-subtitle window shows, for example, "Pod target: Medium Biped" for 3 seconds.
- `--record`: record the whole session (game state, SDK traffic, decisions) into a new `recordings/session-…` folder, which is useful when something goes wrong on stream. `--record-dir DIR` records into a folder you choose. Review a recording with `neur-automata review DIR`, or run it through the current bridge with `neur-automata replay DIR`; see [recording](docs/recording.md).

## Troubleshooting

### The picture freezes on Linux with an NVIDIA card

The picture stands still after some minutes of play, and the game no longer reacts. The rest of the desktop still works. To check that it is this fault, run:

```bash
journalctl -k -b | grep 'Xid.*NieR'
```

A line with `Xid`, `109` and `CTX SWITCH TIMEOUT` means that the graphics card stopped answering. The game has frozen this way without the mod too.

1. Stop the game in Steam and start it again. The bridge reconnects by itself. Everything since the last save is lost, so save often.
2. On an RTX 50 card, set Proton Experimental and let Steam update it. Since version 3.2.1, its graphics layer DXVK works around a fault that freezes games on these cards.
3. On an older card, try the DXVK files of Proton Hotfix. On the RTX 3070 used for testing, the game froze about every 32 minutes with the ones of Proton Experimental (3.2.1), and not once in 144 minutes with these (3.1.1-66, October 2026). Install **Proton Hotfix** from the tools in your Steam library and quit the game. Then copy `d3d11.dll` and `dxgi.dll` from its folder `files/lib/wine/dxvk/x86_64-windows` into the folder with `NieRAutomata.exe`. The game itself keeps running with Proton Experimental. To go back, delete the two files.
4. If it still freezes, try NVIDIA's driver branch 580. Some players of other games report that the same fault went away with it, others that it did not. It has not been tried with this game here.

No setup is known to be free of the freeze. On that RTX 3070 it happened with drivers 610.57.04 and 615.78.08, and with both Proton 10.0 and Proton Experimental. See [the evidence](docs/testing.md#the-gpu-freeze-on-linux-xid-109).

## Testing without Neuro

These need the installation [from source](#from-source) and its virtual environment. Randy also needs Node.js 22 with `npm`.

- **Randy** (the SDK's random tester) against the built-in simulator, no game needed: `python scripts/setup_randy.py && python scripts/smoke_randy.py`.
- **Randy or Gary with the real game:** `python scripts/play_randy.py` or `python scripts/play_gary.py`. These launch the game through Steam, record the session and write a report. See [launch](docs/launch.md) and [Gary](docs/gary.md). Gary can also drive the Pod with an LLM of your choice.
- **The stand-in** (`neur-automata standin`) plays Neuro's side of the API with a language model of your choice, against scripted scenes and without the game, and reports how the actions were used. See [testing](docs/testing.md#stand-in-for-neuro).
- `pytest -q -n 4` and `ruff check src tests scripts` for the code, after `pip install -e ".[dev]"`. See [development](docs/development.md).

## Limits

- The adapter's game addresses are specific to Steam build 26534214. It checks the executable and disables itself on any other build. Most testing in the game was on the previous build, 7020666. Two live passes on 26534214 (25 December 2026) confirmed that every hook installs and that the gun, the programs listed below, Pod switching, the taunt, recovery items, self-destruct, fishing, 9S's combat style, dialogue with speakers and dialogue choices work.
- Independent aim is verified in the game for all three Pods (A's gun, B's beam, C's missiles) and the Laser program.
- The Laser, Hammer, Blade, both shields, Decoy, Slow, Repair, Gravity, Volt, Bomb and the Scanner are verified in the game; the other programs use the same path. Conversations, radio, banter and cutscene subtitles (with speakers), and flight-unit and hacking detection are verified. Neuro's control of the flight unit's gun and its missile burst is verified in one flight fight. See [testing](docs/testing.md).
- Whether a machine is aggressive is measured, not guessed from its species. Animals and unclassified machines count as hostile only once a fight with them has started (they are damaged), when a machine's AI is engaged and targeting the android, or when the human locks onto them while Neuro's target is `locked`. Line of sight is checked with the game's own bullet collision, so the rules skip enemies behind walls. A target that takes no damage for 8 s is skipped for a while, and Neuro is told.

See [design](docs/design.md) for how it works, [development](docs/development.md) for the test tooling, [testing](docs/testing.md) for what has been verified in the game, and [roadmap](docs/roadmap.md) for current work.

## Licence

MIT, see [LICENSE](LICENSE). Bundled third-party code and the not-affiliated notice are in [THIRD_PARTY.md](THIRD_PARTY.md).
