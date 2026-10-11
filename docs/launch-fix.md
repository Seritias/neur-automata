# Steam launch failure, 2026-09-26

The old launcher called Proton directly and reported the Proton PID as the actual game. Its process check matched `NieRAutomata.exe` anywhere in a command line, including the Python Proton wrapper and Wine's Steam helper.

The first reported failure logged `fatal stalled cross-thread pipe (pipe is disconnected)` and exited after publishing only loading snapshots. The exact cause of that initial Steam pipe disconnection is not established. The retry left a Proton wrapper and Wine Steam processes running without a game window. Live inspection then found the Linux Steam client and its webhelper carrying `SteamAppId=524220`, `SteamGameId=524220`, and the game's Wine prefix. Steam's gameprocess log recorded webhelper as an app 524220 process. This explains the false already-running check and provides a mechanism for Stop closing Steam's own UI.

The repair uses `steam -applaunch 524220`, strips inherited game identity and compatibility variables from that request, and lets Steam supply the configured runtime. This follows [Valve's intended Steam-managed Proton usage](https://github.com/ValveSoftware/Proton#introduction). Actual game identity requires the game executable as argv0, a Wine preloader, and a PID start time. A Steam request exiting successfully does not end the session. Startup has a deadline for finding the game and receiving native snapshots. `--proton` now explains how to select a compatibility tool in Steam instead. The installed DLL and Steam launch options were unchanged.

The stuck session was cleared with a graceful `steam -shutdown`. Verification used the user's exact command, `.venv/bin/python scripts/play_randy.py --extras provoke --independent-aim`.

- Cold Steam launch displayed the title screen and loaded the existing save. Native telemetry reached world mode. Randy received the objective and moose context, and its `hold`, `weakest`, and `pod_engage` calls received successful results. This pass checks launch and communication; it does not add a new projectile or damage attribution claim.
- A second launch with Steam already open displayed the title screen and reconnected the native adapter. Ctrl+C released all three service ports while leaving the actual game running. A duplicate launch was correctly refused, and `--no-game` reattached successfully.
- Both games were closed without saving. Steam's main PID remained 345357 across both game exits. All three `.dat` save files matched their before-test SHA-256 hashes. No game or owned Randy/bridge process remained afterward.
- The Python suite passed 33 tests, including 11 new launcher cases. Ruff passed.

The title screen currently reports native mode `loading`, because the adapter has no player there. A native connection is not proof of rendered gameplay, so the live checks also inspected the actual game window. Steam's UI/webhelper restarted during accessibility inspection in the first run; its main client survived, and this run does not establish a fix for unrelated Steam UI crashes. The Steam Stop button itself was not exercised after repair.

Evidence is in `artifacts/launch-fix/verification.json`, `launch-chain.json`, and `steam-tracked-ui.txt`. Runtime traces are in `artifacts/native-randy-20260926T140102Z-345216`, `native-randy-20260926T140619Z-351101`, and `native-randy-20260926T140659Z-352120`.

The Fix Root Causes principle led to changing the launch boundary instead of adding retries around direct Proton startup. Prove It Works required visible game sessions, real Randy traffic, relaunch, cleanup, and save hashes. Review's suggested pre-launch identity baseline was unnecessary here because preflight refuses every existing actual game; a concurrent manual Steam launch would be the same single game session and is never terminated by the launcher.
