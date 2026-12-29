<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/neur-automata-banner-dark.svg">
  <img src="docs/images/neur-automata-banner-light.svg" width="830" alt="NeuR:Automata">
</picture>
</p>

Neuro-sama plays NieR:Automata as the Pod, the floating support robot that follows 2B. You play the game normally while Neuro runs the Pod's gun, programs, recovery items, taunt, self-destruct, hacking minigame, and dialogue choices over the [Neuro SDK](https://github.com/VedalAI/neuro-sdk).

The mod has two parts: a native `dinput8.dll` adapter that loads into the game, and a `neur-automata` Python bridge that talks to Neuro's WebSocket server.

Unofficial fan project, not affiliated with Square Enix, PlatinumGames, or Vedal.

## Controls

Neuro runs the Pod's gun and targeting, active Pod selection, Pod programs, the Pod light and taunt, recovery items, self-destruct and berserk mode, the partner android's combat style, the hacking minigame ship, dialogue choices, and what becomes of hacked machines. During a hacking minigame, Neuro gives high-level orders and the mod's autopilot flies, aims, shoots, and dodges to carry them out.

You keep movement, camera, melee, evade, lock-on, menus, saving, and fishing. Remote-controlling hacked machines and a few side-view or special story hacking sequences stay yours too. On Hard and Very Hard, the mod enables lock-on while Neuro is connected so her targeting and lock-on programs work.

While Neuro is connected, your Pod buttons do nothing, your hacking-ship controls go to Neuro's autopilot (until you press **F8**), and the Auto-Use Item chip is paused (you can still use items from the menu). If the bridge or Neuro disconnects, normal Pod and hacking controls return within a second (up to 20 seconds if the network drops silently without closing the connection).

When the game text is in English, Neuro answers story decisions and quest prompts while bed, save, shop, jukebox, camera, and partner-style menus stay yours. With non-English game text, all dialogue choices stay yours. After a successful hack, Neuro picks Detonate, Subjugate, or Remote Control, in any language. Press **F8** to take back an open choice or the hacking ship, and press **F8** again to hand control back to Neuro.

## Actions

| Action | Effect |
| --- | --- |
| `pod_target` | Aim the gun and the Pod programs that take a target at your lock-on target, destructible orange enemy bullets, or a specific creature by ID or name, and turn firing on. Naming a peaceful machine or calm animal targets it unless `--no-provoke` is set. |
| `pod_fire` | Switch the Pod's gun on or off (starts off). |
| `pod_program` | Fire an equipped Pod program, or any of the 13 programs in the default program kit even when no Pod has them equipped (disable with `--no-program-kit`). Supports multi-Pod charging when carrying more than one Pod. In flight units, fires the missile burst. |
| `pod_switch` | Switch between Pod A (gatling gun), Pod B (laser beam), and Pod C (missiles). |
| `pod_heal` | Use a recovery item from your stock. |
| `pod_taunt` | Flash the Pod light to taunt nearby enemies so they deal and take more damage. |
| `pod_light` | Turn the Pod's light on or off. |
| `self_destruct` | Trigger self-destruct to drop to 1 HP. Respects the game's self-destruct setting. |
| `berserk` | Start berserk mode when available. |
| `partner_stance` | Set the partner android's combat style without changing your saved setting. |
| `hack_attack` | During a hacking minigame, order the ship to attack an enemy type on the board. |
| `hack_move` | During a hacking minigame, move the ship around an arena or pick a path in larger story hacks. |
| `hack_open` | In larger story hacks, fly to a node and open it. |
| `choose` | Pick an option in an open dialogue choice, or what becomes of a hacked machine (Detonate, Subjugate, or Remote Control). |
| `pod_status` | Read current HP, recovery items, objective, hostiles with IDs, calm creatures, and Pod readiness. |
| `pod_stand_by` | Decline a combat decision prompt (only offered while prompted in a fight). |

Neuro also receives game dialogue (conversations, radio, banter, and cutscene subtitles with speaker names), in-game documents opened on screen, fight starts and summaries, low-HP and boss-health updates, your recovery-item use, area and objective changes, quest updates, fast-travel destinations, fishing catches, program and hack outcomes, and reached endings. The bridge prompts her for a decision on open choices, hacking-minigame orders, critical low-HP moments in combat when healing or a shield is ready, and during a fight, either early on if she has never used the gun or after 5 minutes of active play without an action (`--no-idle-check` disables both).

## Requirements

- **NieR:Automata on Steam, build `26534214`** (the November 2026 update). Steam ships the same `NieRAutomata.exe` on Windows and Proton. The adapter checks the executable and disables itself on any other build, such as older Steam builds, `NieRAutomataCompat.exe`, or the Microsoft Store version. Tested on Linux via Proton; Windows uses the same adapter binary but has not been playtested yet.
- **Linux:** Proton 10 or newer (including Proton Experimental) and `curl`. The installer manages `uv` and Python automatically.
- **Windows:** Python 3.11 or newer (`python --version` or `py --version`).

## Installation

### Linux

Quit NieR:Automata, then run (without `sudo`):

```bash
curl -LsSf https://github.com/Seritias/neur-automata/releases/latest/download/install.sh | sh
```

This installs `uv` if missing, installs `neur-automata` as a `uv` tool for your user, and copies the adapter into your Steam game folder. Re-run the same command with the game closed to update. Open a new terminal if `neur-automata` is not yet on your `PATH`.

To uninstall, quit the game, run `neur-automata uninstall`, then `uv tool uninstall neur-automata`, and delete `neur-automata-native.log` from the game folder.

### Windows

With NieR:Automata closed, download the `.whl` file from the [latest release](https://github.com/Seritias/neur-automata/releases/latest) and install it into a virtual environment in Command Prompt (replace the filename with the file you downloaded):

```bat
python -m venv neur-automata
neur-automata\Scripts\activate
pip install path\to\neur_automata-<version>-py3-none-any.whl
neur-automata install
```

In PowerShell, run `Set-ExecutionPolicy -Scope Process RemoteSigned` before `.\neur-automata\Scripts\Activate.ps1` in each terminal. Activate the virtual environment in each new terminal before running `neur-automata`. To update, quit the game, activate the virtual environment, `pip install` the new `.whl`, and run `neur-automata install`. To uninstall, quit the game, run `neur-automata uninstall`, delete `neur-automata-native.log` from the game folder, and remove the `neur-automata` virtual environment folder.

### Verifying and custom game folders

Check your setup anytime with `neur-automata doctor` (you should see `Problems: none`). If Steam auto-detection misses the game or finds multiple copies, pass `--game-dir` with the folder containing `NieRAutomata.exe` (open it in Steam through **Manage**, then **Browse local files**). `install`, `doctor`, `uninstall`, and `play` all accept `--game-dir` and do not save it, so pass it each time (on Linux, `install.sh` still installs or updates the `neur-automata` command when auto-detection fails, so run `neur-automata install --game-dir ...` right afterward):

```bash
neur-automata install --game-dir "/path/to/NieRAutomata"
```

For building from source, see [docs/development.md](docs/development.md#building-from-source).

## Playing with Neuro

### Linux

Run `neur-automata` (an alias for `neur-automata play`) pointed at Neuro's WebSocket server, for example:

```bash
neur-automata --url ws://192.168.1.20:8000
```

This installs or updates the adapter if needed, starts NieR:Automata through Steam (or connects if it is already running with the current adapter), and runs the bridge. Press Ctrl+C to stop the bridge while leaving the game running. To start the game yourself instead, run `neur-automata bridge` with the same options (except `--game-dir`).

### Windows

With the virtual environment active, start the bridge pointed at Neuro's WebSocket server, and launch NieR:Automata from Steam in either order:

```bat
neur-automata bridge --url ws://192.168.1.20:8000
```

### Options and connection details

The bridge runs on the same machine as the game, listens for the adapter on local port `9877`, and reconnects if either side restarts. It logs `Connected to Neuro endpoint` once connected to the server and `Actions registered: pod_target, ...` once you load into gameplay. If you omit `--url`, it reads `NEURO_SDK_WS_URL` and falls back to `ws://127.0.0.1:8000`.

Options shared by `neur-automata` (`play`) and `neur-automata bridge` (`play` also accepts `--game-dir`):

- `--human NAME`: name Neuro uses for the player (default: `"Vedal"`, or `NEUR_AUTOMATA_HUMAN`).
- `--no-provoke`: refuse peaceful machines and calm animals as targets, refuse a taunt while one is within 17 m, and do not announce them when they come near (`pod_status` still lists them). By default Neuro can target them by name, which can turn peaceful machines hostile and fail some quests.
- `--no-program-kit`: limit Neuro to Pod programs that a Pod has equipped. By default she can also fire 13 programs that no Pod has equipped, without changing your saved loadout (see [docs/architecture.md](docs/architecture.md#pod-control) for the list).
- `--movement-programs`: let Neuro also fire Mirage, Wave, Wire, and Missile when no Pod has them equipped. These four move the android (any of them you equip yourself can always be fired). Cannot be combined with `--no-program-kit`.
- `--no-hack-pilot`: keep manual control of the ship during the hacking minigame (Neuro still chooses Detonate, Subjugate, or Remote Control after a hack succeeds unless you press F8).
- `--keep-save-data`: keep Neuro from picking dialogue choices that put your save files at risk (you can still press F8 to choose them yourself).
- `--no-idle-check`: disable combat inactivity prompts.
- `--record` / `--record-dir DIR`: save a session recording (game state, SDK traffic, and decisions) into `./recordings/session-<timestamp>` or `DIR`, for troubleshooting with `neur-automata review` or `neur-automata replay`.

To test the mod using Neuro SDK test servers (Randy or Gary), the built-in simulator, or a local LLM stand-in, see [docs/development.md](docs/development.md#testing-without-neuro).

## Troubleshooting

- **No gameplay actions register after loading a save.** Run `neur-automata doctor`, then check `neur-automata-native.log` in the game folder for build-mismatch or hook errors. If no log file exists on Linux, check the `Proton:` line in `neur-automata doctor` (the version the game last ran with) and switch NieR:Automata to **Proton 10 or newer** in Steam (**Properties**, then **Compatibility**); older Proton versions require `WINEDLLOVERRIDES="dinput8=n,b" %command%` in Steam launch options.
- **Another mod already provides `dinput8.dll`.** The game loads only one `dinput8.dll`, and `neur-automata install` stops rather than overwriting another mod's file. Check whether the other mod also works under another filename (such as `dxgi.dll`) and rename it; otherwise remove it first.
- **Steam updated NieR:Automata.** Because the adapter checks the exact build, a game update disables the mod instead of crashing the game. `neur-automata doctor` reports the build as `NOT supported` until an updated release is available.
- **Picture freezes on Linux with an NVIDIA GPU (`Xid 109`).** If the video freezes while the desktop keeps responding and `journalctl -k -b | grep 'Xid.*NieR'` shows `Xid 109` (`CTX SWITCH TIMEOUT`), the GPU driver timed out (this also happens without the mod). No setup is known to prevent the freeze completely, so save often. On RTX 50 cards, try Proton Experimental (DXVK 3.2.1+). On older RTX cards, try installing **Proton Hotfix** in Steam and copying `d3d11.dll` and `dxgi.dll` (tested with DXVK 3.1.1-66) from `<steamapps>/common/Proton Hotfix/files/lib/wine/dxvk/x86_64-windows` next to `NieRAutomata.exe`; delete both DLLs to revert.

## Documentation and license

- [docs/architecture.md](docs/architecture.md): adapter and bridge protocol, lease safety model, targeting, dialogue choices, and Neuro context behavior.
- [docs/development.md](docs/development.md): building from source, running tests, testing with Neuro SDK test servers or a local LLM stand-in, and session recording and replay.
- [native/README.md](native/README.md): native `dinput8.dll` config, safety invariants, and porting to new Steam builds.

Licensed under the MIT License ([LICENSE](LICENSE)). Third-party notices and bundled licenses are in [THIRD_PARTY.md](THIRD_PARTY.md).
