# Development

## Building from source

You need `git` and Python 3.11 or newer (`python3-venv` on Debian/Ubuntu). A C++20 compiler named `c++` (such as `g++`) is optional and enables the portable native header tests. Installing the `native` extra downloads Zig (`ziglang`) automatically to cross-compile `dinput8.dll` on Linux or Windows (about 600 MB), and the first run of `scripts/build_native.py` downloads MinHook and `nlohmann/json`.

```bash
git clone https://github.com/Seritias/neur-automata.git
cd neur-automata
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev,native]"
python scripts/build_native.py
neur-automata install
```

On Linux, run NieR:Automata with Proton 10 or newer.

To update a source checkout later, quit the game, run `git pull`, and re-run `pip install -e ".[dev,native]" && python scripts/build_native.py && neur-automata install`.

## Tests and CI

```bash
pytest -q -n 4                 # Python suite + portable C++ tests in tests/native_*.cpp
ruff check src tests scripts
```

`pytest` skips the `tests/native_*.cpp` fixtures if no `c++` compiler is installed.

GitHub Actions splits checks across two workflows:

- `.github/workflows/check.yml` runs `ruff`, `pytest` (compiling the portable C++ tests with AddressSanitizer and UndefinedBehaviorSanitizer), and the simulator smoke test against Randy (the official Neuro SDK random-action tester) on pull requests (Python 3.11) and on release tags or manual runs (Python 3.11 and 3.13). Docs-only PRs skip this workflow.
- `.github/workflows/native.yml` runs when native sources, packaging, or installer files change. It compiles `dinput8.dll` (and checks that the [developer `--move` build](../native/README.md#configuration-and-logs) compiles), packages the wheel, and runs `scripts/check_wheel.py` to verify the DLL's PE exports, bundled license notices, and `install`/`uninstall` against a stub game folder.

Pushing a tag `v<version>` matching `pyproject.toml` publishes the checked wheel and an `install.sh` (generated from `scripts/install.sh`) as a GitHub Release.

## Testing without Neuro

### 1. Built-in simulator and Randy (no game required)

Randy is the official Neuro SDK random-action test server. Running it requires Node.js 22 with `npm`:

```bash
python scripts/setup_randy.py   # one-time download of the pinned Neuro SDK / Randy
python scripts/smoke_randy.py   # runs Randy against the built-in simulator
```

You can also run the built-in simulator directly in place of the game and adapter (connecting to `neur-automata bridge` on port `9877`, while the bridge connects to any Neuro SDK server):

```bash
neur-automata bridge --url ws://127.0.0.1:8000
neur-automata simulate --scene boss   # scenes: mob, boss, walk, choice, taunt, pods, fishing
```

### 2. Randy with the real game

```bash
python scripts/play_randy.py
```

This starts Randy, starts the bridge (with `--keep-save-data`), launches NieR:Automata via Steam, and saves a session recording under `artifacts/native-randy-*`. Stop any running bridge first. Pass `--no-game` to attach to an already running game (required if Steam is installed as a Flatpak), or `--startup-timeout 180` if Steam starts slowly. Ctrl+C stops Randy and the bridge while leaving the game running.

You can inject specific actions through Randy's HTTP port (`1337`). Randy listens on all network interfaces (ports `8000` and `1337`) without authentication, so block them in your firewall on an untrusted network:

```bash
curl http://127.0.0.1:1337/ -H 'Content-Type: application/json' --data \
  '{"command":"action","data":{"id":"target-1","name":"pod_target","data":"{\"target\":\"small-stubby-1\"}"}}'
```

### 3. Gary with the real game

[Gary](https://github.com/Govorunb/gary) is a desktop Neuro SDK v1 server with a built-in random engine (also called Randy), manual action controls, and LLM backends. On Linux, download the pinned AppImage with:

```bash
python scripts/setup_gary.py
.tools/gary/Gary-1.0.2_linux-amd64.AppImage --appimage-extract-and-run
```

Start Gary's local WebSocket server in its UI (keep local bind on; default port `8000`), choose **Randy**, manual controls, or an LLM provider, then run:

```bash
python scripts/play_gary.py --check        # verifies Gary's WebSocket port is listening
python scripts/play_gary.py                # add --no-game if NieR is already running
```

Pass `--url ws://127.0.0.1:PORT` (or set `GARY_URL`) if you changed Gary's port. `play_gary.py` starts the bridge with `--keep-save-data` and forwards bridge and launcher flags such as `--no-game`, `--no-provoke`, `--no-program-kit`, `--movement-programs`, and `--no-hack-pilot`.

Gary releases up to v1.0.6 reject `silent` on `actions/force` and `speech/started`/`speech/ended`, so idle checks, silent follow-up hacking prompts, and out-of-combat spoken dialogue are dropped when using Gary.

### 4. Built-in LLM stand-in (`neur-automata standin`)

`neur-automata standin` is a Neuro SDK server backed by any OpenAI-compatible chat-completions endpoint (default Ollama at `http://127.0.0.1:11434/v1`; pass `--model-url URL` for another endpoint and set `STANDIN_API_KEY` if it requires authentication). It simulates a bounded rolling context with synthetic chat distractors and writes `log.jsonl` and `report.json` on exit. It speaks at about 15 characters per second and reports the end of each sentence with `speech_finished`; a force makes it finish or stop according to its `priority`.

Start three terminals in this order (the scene begins as soon as the simulator connects):

```bash
neur-automata standin --model MODEL --out artifacts/standin-boss
neur-automata bridge --url ws://127.0.0.1:8000
neur-automata simulate --scene boss
```

You can also point the bridge at `standin` while playing the real game (pass `--keep-save-data` to keep the model from choosing Yes on save-deletion prompts). Run `neur-automata standin --help` for tuning flags (`--context-chars`, `--delay`, `--chat-per-minute`, `--unprompted-per-minute`, plus `--listen CMD` for speech-to-text input and `--speak CMD` for text-to-speech output). `scripts/listen.py` provides an optional CPU-only `--listen` command using `sherpa-onnx`; see its docstring for model downloads.

## Session recording

Pass `--record` (saves under `./recordings/session-<timestamp>`) or `--record-dir DIR` to `neur-automata` (`play`) or `neur-automata bridge`. `play_randy.py` and `play_gary.py` record automatically into `artifacts/` and also capture process logs and SHA-256 hashes of the installed game and adapter files. Recording caps default to 4 GiB (`--record-max-mib` changes the limit), and old recordings are never deleted automatically.

- `neur-automata mark DIR "note"` appends a UTC timestamped note to `markers.jsonl` during play.
- `neur-automata review DIR` generates `report.md` and `report.json` (timeline, action and program outcomes, heal usage, dialogue gaps, and coverage warnings).
- `neur-automata replay DIR [--out OUT_DIR]` feeds recorded snapshots and actions through your current bridge on a virtual clock and writes `messages.jsonl`, `metrics.json`, and `metrics.md` into `OUT_DIR` (default: `DIR/replay`) so you can diff Neuro's message stream before and after a bridge change. Pass `--drop-actions` to omit recorded actions.

## Creature name catalog

`src/neur_automata/data/creatures.json` maps game model IDs to enemy and animal names shown to Neuro. `scripts/build_catalog.py [game_dir]` extracts raw labels from an installed game's archives into `native/build/neur-automata-catalog.json` as reference material when updating `creatures.json` (on first run it downloads and compiles `cpk-toolkit` with `g++`, so it needs network access and `g++`).
