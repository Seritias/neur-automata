#!/bin/sh
# Installs or updates neur-automata for the current user and puts the adapter into the game.
# scripts/release_install_script.py fills in the address of the release's wheel.
set -eu

main() {
    wheel='@WHEEL_URL@'
    terminal_path=$PATH
    if [ "$(id -u)" = 0 ]; then
        echo "Run this as the user who plays the game, without sudo." >&2
        exit 1
    fi
    uv_bin="${UV_INSTALL_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}"
    if ! command -v uv >/dev/null && [ ! -x "$uv_bin/uv" ]; then
        echo "uv, which installs Python programs, is missing. Installing it to $uv_bin."
        # Not in a pipe, where a failed download would go unnoticed.
        installer=$(curl -LsSf https://astral.sh/uv/install.sh)
        printf '%s\n' "$installer" | sh
    fi
    command -v uv >/dev/null || PATH="$uv_bin:$PATH"

    bin=$(uv tool dir --bin)
    case ":$PATH:" in
        *":$bin:"*) ;;
        *) # Fails when an earlier run did it already.
           uv tool update-shell >/dev/null 2>&1 || true
           PATH="$bin:$PATH" ;;
    esac

    # --force replaces a `neur-automata` command that pip put into the same folder.
    uv tool install --force "$wheel"
    if ! "$bin/neur-automata" install; then
        echo "The command neur-automata is installed, but the adapter was not copied into the" \
            "game. The lines above say what to do. If this terminal does not know the command" \
            "neur-automata, open a new one or type $bin/neur-automata instead." >&2
        exit 1
    fi
    play="neur-automata"
    # An open terminal misses changes to its PATH, and a virtual environment can hold an old version.
    # -ef compares the files, because uv can name the folder ~/.local/share/../bin.
    if [ ! "$(PATH=$terminal_path; command -v neur-automata)" -ef "$bin/neur-automata" ]; then
        play="neur-automata in a new terminal, or here: $bin/neur-automata"
    fi
    echo "To play, run $play"
}

# At the end, so that a download that breaks off runs nothing.
main
