# Niero-sama

A Neuro SDK integration for a human playing NieR:Automata with Neuro as their Pod companion.

This is a development build tested in the real Steam game under Proton. **Randy receives live creatures, player health, the current objective, and ordinary 9S dialogue. It can fire or hold the Pod. Experimental Pod A targeting produces projectiles separately from the human's aim.** A close moose test reduced its HP from 1707 to 52; 9S was present and may have contributed damage. The optional R010 Laser also uses a separate target point through its main beam stage. F8 and bridge disconnect release control. See [verification](docs/verification.md) for measured evidence and remaining limits.

Neuro gives standing orders, so one call can influence several seconds of play. By default, new decisions are requested when a fight starts or her focus expires; stable exploration and combat remain quiet. She can focus a target, protect the human, finish weak enemies, hold fire, and use an equipped program when supported by the adapter. The human owns movement, melee, lock-on, and camera. The optional flashlight action is separately switchable. Unavailable native capabilities do not appear as actions.

Combat context uses exact current/max HP, game-derived names, current aggression (`aggro=yes/no/?`), and the current order. Supported machine AI states distinguish passive from aggressive behavior; wildlife remains unknown. Automatic orders only attack positively aggressive creatures. Counts cover the nearby crowd while at most seven complete detail rows fit a 1,100-character budget. Combat start/end updates are prompt, and dialogue has a separate budget and ordered backlog. See [behavior and context](docs/behavior-state-design.md) for evidence and limits, and [creature names](docs/context-upgrade.md) for naming uncertainty. Line of sight remains unknown. Simulator dialogue is synthetic and labeled as simulation.

## Try it with Randy

Python 3.11+, Git, Node.js, and npm are required. No LLM key is needed.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python scripts/setup_randy.py
python scripts/smoke_randy.py
```

The smoke command starts the **upstream Randy**, the bridge, and the simulator. It checks simulated effects and writes logs and a JSON summary under `artifacts/`. It refuses occupied ports and stops only the processes it started. For a native session, use the launcher below.

```bash
# After installing the native DLL with Pod control enabled:
python scripts/play_randy.py
# Optional experimental neutral wildlife selection when independent aim is installed:
python scripts/play_randy.py --extras provoke --independent-aim
# With the optional Laser installation described below:
python scripts/play_randy.py --extras provoke --independent-aim --laser
```

The launcher checks the installed DLL/config and pinned Randy, asks Steam to start the game with its configured Proton version, and records a timestamped session under `artifacts/`. Each session includes exact game/SDK traffic, native text and mode diagnostics, file fingerprints, bounded logs, and an automatic review report. See [playthrough recording](docs/recording.md) for notes, storage limits and review commands. On Linux, Steam's launch options must include `WINEDLLOVERRIDES="dinput8=n,b" %command%` to load the adapter. It stops its Randy and bridge processes when the game exits; Ctrl+C leaves the game running. See [launch options](docs/launch.md).

Randy chooses random schema-valid arguments when forced. It also retries rejected actions automatically after 500 ms, including actions submitted manually through its HTTP endpoint. `--randy` restricts forced choices to actions its schema generator can use sensibly. You can inject a specific target through Randy's HTTP endpoint.

```bash
curl http://127.0.0.1:1337/ -H 'Content-Type: application/json' --data \
  '{"command":"action","data":{"id":"focus-demo","name":"pod_focus","data":"{\"target\":\"machine-2\"}"}}'
```

## Try it with Gary

[Gary](https://github.com/Govorunb/gary) supports manual actions, a random engine, and OpenAI-compatible LLM providers. Install the pinned local app, start its server on port 8000, then use the shared recorded launcher:

```bash
python scripts/setup_gary.py
.tools/gary/Gary-1.0.2_linux-amd64.AppImage --appimage-extract-and-run
# In Gary: start the server with the top-left power button, then in a terminal:
python scripts/play_gary.py --extras provoke --independent-aim --laser
```

See [Gary setup and LLM configuration](docs/gary.md). Randy remains available unchanged. Gary's credentials and engine selection stay in its own app.

To connect a real Neuro server directly, change the endpoint and omit `--randy`.

```bash
niero bridge --url ws://127.0.0.1:8000 --record-dir artifacts/neuro-playthrough
# NEURO_URL also configures the endpoint. Use --force-interval 0 for spontaneous actions only.
```

Do not expose Randy's ports to a public network. Its HTTP endpoint deliberately permits arbitrary test messages.

## Native development

```bash
python -m pip install -e '.[native]'
python scripts/doctor.py
python scripts/build_native.py
python scripts/install_native.py --enable-pod-control
python scripts/play_randy.py
# Remove this project's DLL/config after closing the game.
python scripts/install_native.py --uninstall
```

The installer discovers Steam libraries, refuses to replace unrelated DLLs, and records hashes for removal. Set the required Proton `dinput8` override in Steam launch options as shown above. This project has been tested on the local Steam build 7020666; other builds need their own validation. Optional R010 Laser control is verified on Pod A. Enable it with `install_native.py --enable-pod-control --independent-aim --laser`; `play_randy.py --laser` checks that this configuration is installed. Other native programs and flashlight control remain unavailable. See [native instructions](native/README.md) and [live findings](docs/native-findings.md).

The diagnostic can write a local loaded-code dump because Steam's on-disk code is encrypted. Keep that file private and out of Git. The read-only analysis tool identifies the source-backed input and entity signatures.

```bash
python scripts/analyze_loaded.py --exe /path/to/NieRAutomata.exe \
  --text-dump /path/to/niero-loaded-text.bin

# Native connection check without Randy or Neuro running
python scripts/probe_native.py
```

## Development and decisions

```bash
pytest -q
ruff check src tests scripts
```

- [Research and source links](docs/research.md).
- [Architecture and transport contract](docs/architecture.md).
- [Optional feature decisions](docs/feature-decisions.md), with keep/remove choices.
- [Decision trail](decisions.tsv).
- [Live validation steps](docs/live-validation.md).

The simulator is a control and protocol test environment. It does not model NieR's damage balance, collision, Pod cooldowns, or story scripting. The specific native gameplay and dialogue results above were verified in the real game; broader state gates, other Pod weapons, moving-target accuracy, and sustained human melee combat need further testing. A bounded two-target lock-on window is documented in the verification report.

Creature rows can mark the human’s current lock with `human=yes`. This helps Neuro coordinate targeting; it does not change the creature’s aggression classification. The marker stays within the existing compact context budget.
