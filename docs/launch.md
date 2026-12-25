# Test launcher (Randy or Gary with the real game)

`scripts/play_randy.py` starts the SDK's official Randy, then the bridge, then asks Steam to launch NieR. It records everything to a timestamped `artifacts/native-randy-*` directory. `scripts/play_gary.py` does the same with an already running [Gary](gary.md) server instead of Randy.

Install [from source](../README.md#from-source) first, launch options included. Randy also needs `git` and Node.js 22 with `npm`. Run these in the `neur-automata` folder with its virtual environment active:

```bash
python scripts/setup_randy.py      # once: downloads the official Randy
python scripts/play_randy.py --human Vedal
```

The launcher starts the bridge itself, so stop a bridge that already runs. It prints game state, the context sent to the backend, actions and results as they happen. It refuses to start if ports 8000, 1337 or 9877 are busy or the game is already running. Use `--no-game` to attach to a running game instead. The launcher starts the game with the `steam` command. Steam as a Flatpak has none, so start the game from Steam yourself and use `--no-game`.

- Ctrl+C stops Randy and the bridge but leaves the game running. Closing the game stops them too.
- Randy answers forced requests with random valid choices. You can also inject a specific action through its HTTP port:

  ```bash
  curl http://127.0.0.1:1337/ -H 'Content-Type: application/json' --data \
    '{"command":"action","data":{"id":"target-1","name":"pod_target","data":"{\"target\":\"small-stubby-1\"}"}}'
  ```

- `--no-provoke` refuses peaceful machines and calm animals as a target. Randy is never offered one, but an injected `pod_target` can name it.
- `--program-kit` lets Neuro fire [programs that no Pod has equipped](design.md#the-program-kit).
- `--startup-timeout 180` gives Steam more time. If the game starts but no snapshots arrive, run `neur-automata doctor` and look at `neur-automata-native.log` in the game folder.

After the game closes, the launcher writes `report.md`/`report.json` next to the recording. Add notes while playing with `neur-automata mark <session dir> "what happened"`. See [recording](recording.md).

Do not expose Randy's ports beyond localhost: its HTTP endpoint accepts arbitrary messages.
