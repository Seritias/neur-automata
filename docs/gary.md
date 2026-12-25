# Gary backend

Gary is the maintained Tauri desktop replacement for the old Python Gary. This integration uses its legacy Neuro SDK v1 WebSocket server; it does not use Randy's process, CLI flags, or port 1337.

Run the pinned official Linux build setup without installing system packages:

```bash
python scripts/setup_gary.py
.tools/gary/Gary-1.0.2_linux-amd64.AppImage --appimage-extract-and-run
```

In Gary, select the server controls, leave its local bind setting enabled, confirm the Server port (the v1.0.2 default is `8000`), and start the server. Select **Randy** for automatic random actions, use the manual action UI, or configure an LLM only when you intend to use one. This project neither supplies credentials nor downloads models.

Then start the bridge, which listens for the native adapter on its separate loopback port `9877`:

```bash
python scripts/play_gary.py --check
python scripts/play_gary.py --human Vedal
# Add --no-game only when NieR is already running.
```

For a changed Gary Server port, pass its exact endpoint, for example `--url ws://127.0.0.1:8123`. `GARY_URL` supplies the same default. The native adapter is fixed to separate loopback port `9877`. The wrapper delegates all other common-launcher arguments, including `--no-game`, `--no-provoke`, `--artifacts DIR`, game launch, and recorder lifecycle. It starts neither Gary nor a second backend process.

Gary v1 has no documented headless server-start CLI. Its UI must be running and its server must be started before the wrapper can connect. `--check` makes only a TCP listener check and does not create a game session. The normal wrapper opens the bridge WebSocket session; Gary then shows the game connection and available actions. Gary defaults to `127.0.0.1`; enabling its all-interfaces option exposes an unauthenticated development server, so keep the local bind unless remote access is required.

The shared launcher was verified with a live native session: Gary received context containing HP, objective, nearby Moose state, and action results. Gary's Random engine can invent string target IDs for target-taking actions; the bridge rejects those IDs safely. Use Gary's manual controls or an LLM when testing target selection. Schema-less `pod_program` accepts Gary's absent, `null`, and JSON-string `"null"` action data; parameterized actions still require an object.

The setup script pins Gary `v1.0.2` (`4b4ccadd802c49e756ec545abf1405c59310cee4`) and verifies the official AppImage SHA-256 before an atomic local install. Its source defines a root (`/`) v1 WebSocket route, a default port of `8000`, and a GUI-started server. See the [official release](https://github.com/Govorunb/gary/releases/tag/v1.0.2) and [source README](https://github.com/Govorunb/gary/blob/v1.0.2/README.md).

## What Gary does not take

Gary checks every message against its own copy of the SDK's format and drops one with a field or a command it does not know. The bridge gets no reply to that; Gary reports it as an invalid message. Up to v1.0.6, the newest release on 2026-12-25:

- `silent` in `actions/force` is unknown. The bridge sends it only when it is true, so the requests for a dialogue choice and for a critical moment arrive, and the idle check does not.
- `speech/started` and `speech/ended` are unknown, so an LLM in Gary does not get spoken lines outside of fights. Gary's main branch takes both since 2026-11-14, but not `silent` yet.

## Switching to an LLM

Open the engine dropdown currently labeled **Randy**, select your provider, and use its **Configure** control. For OpenRouter, enter your API Key and Model; for a local OpenAI-compatible service, use its running server's URL and loaded model. Keep credentials in Gary. Select that engine and resume it; **Act** requests one decision, while **Auto-act** enables Gary's automatic scheduling. The bridge itself requests a decision only when the android is in danger and a Repair or shield is ready. No provider credentials or model have been configured by this integration.

Both backends use the same [session recorder](recording.md). For the initial LLM pass, add a marker naming the provider/model and note any missed dialogue or questionable action while playing. Tests performed here used Gary's random engine and manual setup, not a real LLM.
