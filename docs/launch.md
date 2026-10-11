# Launch a native Randy session

After building and installing the native adapter with Pod control enabled, launch the game, official pinned Randy, and bridge with one command from the repository root:

```bash
python scripts/play_randy.py
```

The launcher finds the Steam game through its manifest and asks Steam to launch it on Linux. Steam selects the configured Proton version and runtime. It checks the installed `dinput8.dll`, config, and installation manifest before starting. To prepare an installation, run `python scripts/setup_randy.py`, then `python scripts/install_native.py --enable-pod-control` after building the DLL. The launcher does not install files or change Steam settings. The Windows branch starts `NieRAutomata.exe` directly, but this launch flow has only been checked on Linux.

On Linux, NieR's Steam Properties → General → Launch Options must include the DLL override below. It is already configured on the development machine. Keep any other options you need.

```text
WINEDLLOVERRIDES="dinput8=n,b" %command%
```

Use `--game-dir /path/to/game` when discovery does not match your setup. Select a different Proton version in Steam's Compatibility settings; the old `--proton` direct-launch path is no longer supported. Use `--no-game` to run Randy and the bridge beside a game you launched yourself. `--extras provoke` enables deliberate attacks on passive or unclassified creatures through `pod_engage`; this may start a fight. Automatic orders still exclude them. `--extras light` enables the optional flashlight action when supported. Experimental aim also requires an installed config made with `install_native.py --enable-pod-control --independent-aim`; pass `--independent-aim` to require that config. Independent native aim remains experimental. Optional R010 Laser requires an installation made with `--enable-pod-control --independent-aim --laser`; adding `--laser` to the launcher verifies that configuration. The installed configuration determines whether the action is available; reinstall without `--laser` to remove it.

By default, Randy receives one low-priority Pod order request when an aggressive encounter starts, or when a focused target expires while aggressive creatures remain. A successful order, including hold, settles that encounter. A new encounter requires three continuous calm seconds, and requests are at least eight seconds apart. Decision requests offer Randy only the stable `pod_order` action. Set `--force-interval 10` for periodic Randy stress testing, or `--force-interval 0` to observe snapshots without requesting actions. The terminal checks that snapshots identify the **native** adapter, then shows game state, context sent to Randy, available actions, Randy choices, and action results. The timestamped `artifacts/native-randy-*` directory contains numbered `recording/events-*.jsonl` segments, recorder status, process logs, a session-specific native log slice, build/config fingerprints, and `report.md`/`report.json` after shutdown. See [playthrough recording](recording.md) for timestamped notes, limits and review commands. If snapshots arrive without actions, the launcher prints a diagnostic to check game mode and capabilities. It refuses occupied ports 8000, 1337, and 9877 or an already running game unless `--no-game` is selected.

Press Ctrl+C to stop the Randy and bridge processes started by the launcher. The game is left running on Ctrl+C; normal game exit stops those services. Save your game through NieR's normal save system: the launcher does not save progress.

The Steam request process is separate from the game. The terminal reports when it finds the actual NieR process and receives native snapshots. A Steam request exiting successfully is not evidence that the game started. Startup waits up to 90 seconds for the game process and a native connection; use `--startup-timeout 180` if Steam needs longer. If startup times out, check Steam for a login, download, or launch dialog. If the game starts without native snapshots, check its Steam DLL override and `niero-native.log`. The adapter currently also labels the title screen as `loading`; load a save to enable Pod actions.

The previous direct-Proton launcher could start Steam with NieR's app ID inherited in its environment. Steam then tracked its own UI as part of the game, and Stop could restart that UI. If a session from the old launcher is still stuck, exit Steam completely with `steam -shutdown`, then retry the launcher. Do not run the old direct-Proton command again. This recovery closes Steam, so first finish any other Steam games.

Current protocol 4 installations include `niero-catalog.json`, extracted from the installed game during `install_native.py`. Upgrading from an older adapter requires rebuilding and reinstalling it; the launcher checks for that mismatch before starting. Exact HP, current-aggression codes, nearby counts, and bounded creature rows are printed in the launcher console. The classifier and count fields were verified through the installed DLL and official Randy in observed Small Stubby encounters; wildlife remains unknown. See [current behavior state](behavior-state-design.md) and the historical [creature context report](context-upgrade.md).

## Gary and LLM testing

Start Gary's local server, then use `python scripts/play_gary.py` with the same game and recording options. This uses the shared launcher without starting Randy or occupying its port 1337. The bridge uses normal Neuro schemas for Gary; provider/model selection happens in Gary. See [Gary setup](gary.md).
