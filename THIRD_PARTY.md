# Third-party components

This project's own code is under the MIT License in [LICENSE](LICENSE). It is an unofficial fan project, not affiliated with or endorsed by Square Enix, PlatinumGames, or Vedal. NieR:Automata and Neuro-sama belong to their respective owners.

The game and its assets are not included in this repository. Extracted game binaries, memory dumps, and save files must not be distributed.

The Neuro wire protocol is implemented from the [official specification](https://github.com/VedalAI/neuro-sdk/blob/3957516556cf2185b3bdc21f1d3d6660e54186aa/API/SPECIFICATION.md). `scripts/setup_randy.py` downloads the official SDK/Randy at that revision into `.research/neuro-sdk` for testing, and `scripts/setup_gary.py` downloads the pinned [Gary v1.0.2](https://github.com/Govorunb/gary/releases/tag/v1.0.2) Linux AppImage into `.tools/gary/` (verified by SHA-256). Neither is copied into this repository, and their licenses stay with those downloads.

The native build downloads these pinned C/C++ dependencies into the gitignored `native/build/` directory and verifies their SHA-256 hashes:

- [nlohmann/json 3.11.2](https://github.com/nlohmann/json/tree/v3.11.2), MIT License. The single-header source includes its copyright and license notice.
- [MinHook 1.3.4](https://github.com/TsudaKageyu/minhook/tree/v1.3.4), BSD 2-Clause License with additional notices for included disassembly code. The build downloads its `LICENSE.txt` alongside the sources.

[Zig 0.14.1](https://ziglang.org/download/0.14.1/release-notes.html) (installed by `pip` via the `native` extra as `ziglang==0.14.1`) provides the cross-compiler and Windows C/C++ runtime libraries. Preserve applicable compiler-runtime notices when distributing binary builds.

The DLL compiles in MinHook and `nlohmann/json`. Their notices ship with every wheel as `neur_automata/data/licenses/minhook.txt` (MinHook `LICENSE.txt` at v1.3.4) and `neur_automata/data/licenses/nlohmann-json.txt` (`nlohmann/json` `LICENSE.MIT` at v3.11.2).

Reverse-engineering research referenced [AutomataMP](https://github.com/praydog/AutomataMP/tree/7f70c5cadcb0531f11b3b4fdf377a430b466a55c), [2BHook](https://github.com/Martymoose98/2BHook), [NieRHook](https://github.com/Asiern/NieRHook), and [NAMS multiplayer](https://gitlab.yasupa.de/nams/mp). This project does not distribute their SDKs.

Python dependencies are declared in `pyproject.toml` and installed through `pip`. Keep their distribution metadata and license notices when packaging an application.

The installer copies the shipped creature name table (`src/neur_automata/data/creatures.json`) into the game folder as `neur-automata-catalog.json`.

`scripts/build_catalog.py` is a development tool that extracts raw labels from an installed game. It downloads SHA-256-pinned [cpk-toolkit](https://github.com/darkruss48/cpk-toolkit/tree/ad5f0b8ab446dadf50ee4d50f139fa777fda357c) and [Automata_MCD_Patcher](https://github.com/WoefulWolf/Automata_MCD_Patcher/tree/a5a8e71950839938e27cb3c70d58b77727cb8ac6) into `native/build/` and compiles `cpk-toolkit` with a local `g++`. These research utilities are not vendored or bundled for redistribution; their source snapshots contain no license grant. Game archives and decoded UI resources are not packaged with the integration.
