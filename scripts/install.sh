#!/bin/sh
# Installs or updates neur-automata for the current user and puts the adapter into the game.
# scripts/release_install_script.py fills in the address of the release's wheel.
set -eu

main() {
    wheel='@WHEEL_URL@'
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
    play="neur-automata"
    case ":$PATH:" in
        *":$bin:"*) ;;
        *) # Fails when an earlier run did it already; only a new terminal reads the change.
           uv tool update-shell >/dev/null 2>&1 || true
           play="neur-automata in a new terminal, or here: $bin/neur-automata"
           PATH="$bin:$PATH" ;;
    esac

    # --force replaces a `neur-automata` command that pip put into the same folder.
    uv tool install --force "$wheel"
    if ! "$bin/neur-automata" install; then
        echo "neur-automata is installed, but not in the game yet. Once that is solved," \
            "run: $bin/neur-automata install" >&2
        exit 1
    fi
    echo "To play, run $play"
}

# At the end, so that a download that breaks off runs nothing.
main
