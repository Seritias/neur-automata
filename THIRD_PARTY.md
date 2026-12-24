# Third-party components

This project's own code is under the MIT licence in [LICENSE](LICENSE). It is an unofficial fan project, not affiliated with or endorsed by Square Enix, PlatinumGames or Vedal. NieR:Automata and Neuro-sama belong to their owners.

The game and its assets are not included in this repository. Local loaded-code dumps and saves must not be distributed.

The Neuro wire protocol is implemented from the [official specification](https://github.com/VedalAI/neuro-sdk/blob/3957516556cf2185b3bdc21f1d3d6660e54186aa/API/SPECIFICATION.md). `scripts/setup_randy.py` downloads the official SDK/Randy at that revision for testing. Randy source is not copied into this repository. Its licensing stays with that checkout.

The native build downloads these pinned components into an ignored build directory. The build script verifies download SHA-256 values.

- [nlohmann/json 3.11.2](https://github.com/nlohmann/json/tree/v3.11.2), MIT license. The single-header source includes its copyright and license notice.
- [MinHook 1.3.4](https://github.com/TsudaKageyu/minhook/tree/v1.3.4), BSD 2-Clause license with additional notices for included disassembly code. The build downloads its `LICENSE.txt` alongside the sources.
- [Zig 0.14.1](https://ziglang.org/download/0.14.1/release-notes.html) provides the cross compiler and Windows C/C++ runtime libraries. Preserve applicable compiler-runtime notices when distributing binary builds.

The DLL compiles in MinHook and nlohmann/json. Their notices ship with every wheel as `neur_automata/data/licenses/minhook.txt` (MinHook `LICENSE.txt` at v1.3.4) and `neur_automata/data/licenses/nlohmann-json.txt` (nlohmann/json `LICENSE.MIT` at v3.11.2). `scripts/check_wheel.py` fails if the bundled MinHook notice differs from the pinned download.

Research used [AutomataMP](https://github.com/praydog/AutomataMP/tree/7f70c5cadcb0531f11b3b4fdf377a430b466a55c), [2BHook](https://github.com/Martymoose98/2BHook), [NieRHook](https://github.com/Asiern/NieRHook), and [NAMS multiplayer](https://gitlab.yasupa.de/nams/mp). This project does not distribute their SDKs. Source-backed signatures and structure observations are cited in the research notes.

Python dependencies are declared in `pyproject.toml` and installed through pip. Keep their distribution metadata and license notices when packaging an application.

The installer copies the shipped name table (`src/neur_automata/data/creatures.json`) into the game folder as `neur-automata-catalog.json`. It needs no network access or compiler and does not read the game's assets.

`scripts/build_catalog.py` is a development tool that rebuilds labels from an installed game. It downloads SHA-256-pinned [cpk-toolkit](https://github.com/darkruss48/cpk-toolkit/tree/ad5f0b8ab446dadf50ee4d50f139fa777fda357c) and [Automata_MCD_Patcher](https://github.com/WoefulWolf/Automata_MCD_Patcher/tree/a5a8e71950839938e27cb3c70d58b77727cb8ac6) into the ignored build directory and compiles cpk-toolkit with a local `g++`. These research utilities are not vendored or bundled for redistribution; their source snapshots contain no license grant. Archives, decoded UI resources, and full story descriptions are not packaged with the integration.
