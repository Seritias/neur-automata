# NeuR:Automata

Neuro-sama plays NieR:Automata as the Pod, the floating support robot that follows 2B, 9S, or A2. You play the game normally while Neuro runs the Pod's gun, programs, recovery items, taunt, self-destruct, and dialogue choices over the [Neuro SDK](https://github.com/VedalAI/neuro-sdk).

The mod has two parts: a native `dinput8.dll` adapter that loads into the game, and a `neur-automata` Python bridge that talks to Neuro's WebSocket server.

Unofficial fan project, not affiliated with Square Enix, PlatinumGames, or Vedal.

## Controls

Neuro runs the Pod's gun and targeting, active Pod selection, Pod programs, the Pod light and taunt, recovery items, self-destruct (or berserk mode as A2), the partner android's combat style, fishing reel-in, and dialogue choices.

You keep movement, camera, melee, evade, lock-on, menus, saving, and hacking. On Hard and Very Hard, the mod enables lock-on while Neuro is connected so her targeting and lock-on programs work.

While Neuro is connected, your Pod buttons do nothing and the Auto-Use Item chip is paused (you can still use items from the menu). If the bridge or Neuro disconnects, normal Pod controls return within a second.

When the game text is in English, Neuro answers story decisions and quest prompts while bed, save, shop, camera, and partner-style menus stay yours. Press **F8** to take back an open dialogue choice at any time. With non-English game text, all choices stay yours.

> **Save-data warning:** Neuro also answers the last ending's questions, which delete all save data if answered Yes, just like the unmodded game. Back up your save folder first or run the bridge with `--keep-save-data`.

## Actions

| Action | Effect |
| --- | --- |
| `pod_target` | Aim the gun (and the Laser Pod program) at your lock-on target, destructible orange enemy bullets, or a specific creature by ID or name, and turn firing on. Naming a peaceful machine or calm animal targets it unless `--no-provoke` is set. |
| `pod_fire` | Switch the Pod's gun on or off (starts off). |
| `pod_program` | Fire an equipped Pod program and switch to the Pod that carries it. Supports multi-Pod charging when carrying more than one Pod. In flight units, fires the missile burst. |
| `pod_switch` | Switch between Pod A (gatling gun), Pod B (laser beam), and Pod C (missiles). |
| `pod_heal` | Use a recovery item from your stock. |
| `pod_taunt` | Flash the Pod light to taunt nearby enemies so they deal and take more damage. |
| `pod_light` | Turn the Pod's light on or off. |
| `self_destruct` | Trigger self-destruct to drop the android to 1 HP (or start berserk mode as A2). Uses a 10-minute cooldown; the game's self-destruct setting applies to 2B and 9S, while A2 can always enter berserk mode. |
| `partner_stance` | Set the partner android's combat style without changing your saved setting. |
| `reel_in` | While you fish with the Pod as the lure, reel in at the next bite. |
| `choose` | Pick an option in an open dialogue choice. |
| `pod_status` | Read current HP, recovery items, objective, hostiles with IDs, calm creatures, and Pod readiness. |

Neuro also receives game dialogue (conversations, radio, banter, and cutscene subtitles with speaker names), fight starts and summaries, low-HP and boss-health updates, area and objective changes, quest updates, fast-travel destinations, and program outcomes. The bridge prompts her for a decision on open dialogue choices, critical low-HP moments in combat when healing or a shield is ready, and after 5 minutes of active play without an action during a fight (`--no-idle-check` disables the idle prompt).

## Requirements

- **NieR:Automata on Steam, build `26534214`** (the November 2026 update). Steam ships the same `NieRAutomata.exe` on Windows and Proton. The adapter checks the executable and disables itself on any other build, such as older Steam builds, `NieRAutomataCompat.exe`, or the Microsoft Store version. Tested on Linux via Proton; Windows uses the same adapter binary but has not been playtested yet.
- **Python 3.11 or newer** (`python3 --version` on Linux; `python --version` or `py --version` on Windows). On Debian and Ubuntu, also install `python3-venv`.

## Installation

1. Create a virtual environment and install the release wheel, which bundles both the Python bridge and the built `dinput8.dll` adapter:

   ```bash
   python3 -m venv neur-automata       # Windows: python -m venv neur-automata
   source neur-automata/bin/activate   # fish: activate.fish; Windows cmd: neur-automata\Scripts\activate; PowerShell: .\neur-automata\Scripts\Activate.ps1
   pip install https://github.com/Seritias/neur-automata/releases/download/v0.1.0/neur_automata-0.1.0-py3-none-any.whl
   ```

   Check the [releases](https://github.com/Seritias/neur-automata/releases) page for newer versions. If your system Python is older than 3.11, install [uv](https://docs.astral.sh/uv/) and run `uv venv --seed --python 3.11 neur-automata` instead of creating the venv with `python3`.

2. With NieR:Automata closed, install the adapter into the game folder:

   ```bash
   neur-automata install
   ```

   If Steam auto-detection misses the game or finds multiple copies, pass `--game-dir` with the folder containing `NieRAutomata.exe` (open it in Steam through **Manage**, then **Browse local files**). `doctor` and `uninstall` accept the same flag:

   ```bash
   neur-automata install --game-dir "/path/to/NieRAutomata"
   ```

3. **Linux (Proton) only:** in Steam, right-click NieR:Automata, open **Properties**, and set the launch options to:

   ```text
   WINEDLLOVERRIDES="dinput8=n,b" %command%
   ```

   Keep any other launch options you already have. If you override multiple DLLs, combine them in one `WINEDLLOVERRIDES` value, such as `"dinput8=n,b;dxgi=n,b"`.

4. Check the installation:

   ```bash
   neur-automata doctor
   ```

   You should see `Problems: none`. If `doctor` does not see newly added Steam launch options yet, restart Steam so it saves its config and run `doctor` again.

Activate the virtual environment in each new terminal before running `neur-automata`.

To update, quit the game, activate the virtual environment, `pip install` the new release `.whl`, and run `neur-automata install`. To uninstall, quit the game, run `neur-automata uninstall`, clear the Steam launch options, delete `neur-automata-native.log` from the game folder, and remove the `neur-automata` virtual environment folder. For building from source, see [docs/development.md](docs/development.md#building-from-source).

## Playing with Neuro

1. Start the bridge pointed at Neuro's WebSocket server:

   ```bash
   neur-automata bridge --human Vedal --url ws://192.168.1.20:8000
   ```

2. Launch NieR:Automata from Steam and load a save.

Start order does not matter. The bridge runs on the same machine as the game, listens for the adapter on local port `9877`, and reconnects if either side restarts. It logs `Connected to Neuro endpoint` once connected to the server and `Actions registered: pod_target, ...` once you load into gameplay. If you omit `--url`, it reads `NEURO_SDK_WS_URL` and falls back to `ws://127.0.0.1:8000`. Press Ctrl+C to stop it.

Bridge options:

- `--human NAME`: name Neuro uses for the player (default: `"the human"`). Can also be set via `NEUR_AUTOMATA_HUMAN`.
- `--no-provoke`: refuse peaceful machines and calm animals as targets, refuse a taunt while one is within 17 m, and do not announce them when they come near (`pod_status` still lists them). By default Neuro can target them by name, which can turn peaceful machines hostile and fail some quests.
- `--program-kit`: let Neuro fire 11 combat and utility Pod programs even when no Pod has them equipped, without changing your saved loadout (see [docs/architecture.md](docs/architecture.md#pod-control) for the list).
- `--keep-save-data`: remove the Yes option on the final ending questions that delete all save data.
- `--no-idle-check`: disable combat inactivity prompts.
- `--no-screen-text`: hide the brief in-game subtitle lines showing target and gun changes (for example, `Pod target: Medium Biped`).
- `--record` / `--record-dir DIR`: save a session recording (game state, SDK traffic, and decisions) into `./recordings/session-<timestamp>` or `DIR`, for troubleshooting with `neur-automata review` or `neur-automata replay`.

To test the mod using Neuro SDK test servers (Randy or Gary), the built-in simulator, or a local LLM stand-in, see [docs/development.md](docs/development.md#testing-without-neuro).

## Troubleshooting

- **No gameplay actions register after loading a save.** Run `neur-automata doctor`, then check `neur-automata-native.log` in the game folder for build-mismatch or hook errors. If no log file exists on Linux, Proton did not load `dinput8.dll`; verify your Steam `WINEDLLOVERRIDES` launch options.
- **Another mod already provides `dinput8.dll`.** The game loads only one `dinput8.dll`, and `neur-automata install` stops rather than overwriting another mod's file. Remove the conflicting mod first.
- **Steam updated NieR:Automata.** Because the adapter checks the exact build, a game update disables the mod instead of crashing the game. `neur-automata doctor` reports the build as `NOT supported` until an updated release is available.
- **Picture freezes on Linux with an NVIDIA GPU (`Xid 109`).** If the video freezes while the desktop keeps responding and `journalctl -k -b | grep 'Xid.*NieR'` shows `Xid 109` (`CTX SWITCH TIMEOUT`), the GPU driver timed out (this also happens without the mod). No setup is known to prevent the freeze completely, so save often. On RTX 50 cards, try Proton Experimental (DXVK 3.2.1+). On older RTX cards, try installing **Proton Hotfix** in Steam and copying `d3d11.dll` and `dxgi.dll` (tested with DXVK 3.1.1-66) from `<steamapps>/common/Proton Hotfix/files/lib/wine/dxvk/x86_64-windows` next to `NieRAutomata.exe` (no `WINEDLLOVERRIDES` change needed for DXVK); delete both DLLs to revert.

## Documentation and license

- [docs/architecture.md](docs/architecture.md): adapter and bridge protocol, lease safety model, targeting, dialogue choices, and Neuro context behavior.
- [docs/development.md](docs/development.md): building from source, running tests, testing with Neuro SDK test servers or a local LLM stand-in, and session recording and replay.
- [native/README.md](native/README.md): native `dinput8.dll` config, safety invariants, and porting to new Steam builds.

Licensed under the MIT License ([LICENSE](LICENSE)). Third-party notices and bundled licenses are in [THIRD_PARTY.md](THIRD_PARTY.md).
