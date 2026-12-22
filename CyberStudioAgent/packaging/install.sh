#!/bin/sh
# CyberStudio installer for macOS and Linux.
# It needs Python 3.9 or newer. It installs nothing else and uses no network.
#
#   sh install.sh               install, or upgrade an earlier install
#   sh install.sh --uninstall   remove the program; your bodies and their files are kept
#
# Where things go, and the variable that moves each one:
#   the program    ~/.cyberstudio/venv         CYBERSTUDIO_PREFIX=~/.cyberstudio
#   the command    ~/.local/bin/cyberstudio    CYBERSTUDIO_BIN_DIR=~/.local/bin
#   your bodies    ~/.cyberstudio/workspaces   created on first use; this script never touches them
# CYBERSTUDIO_PYTHON picks the Python to use. CYBERSTUDIO_WHEEL picks the wheel when it is not next to this script.
set -eu

HERE=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
PREFIX=${CYBERSTUDIO_PREFIX:-"$HOME/.cyberstudio"}
BIN_DIR=${CYBERSTUDIO_BIN_DIR:-"$HOME/.local/bin"}
VENV="$PREFIX/venv"
LINK="$BIN_DIR/cyberstudio"

say() { printf '%s\n' "$*"; }
fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
    if [ -f "$VENV/pyvenv.cfg" ]; then
        rm -rf "$VENV"
        say "Removed the program in $VENV."
    else
        say "No install found in $VENV."
    fi
    if [ -L "$LINK" ] && [ "$(readlink "$LINK")" = "$VENV/bin/cyberstudio" ]; then
        rm -f "$LINK"
        say "Removed the command $LINK."
    fi
    say "Your bodies are still in $PREFIX/workspaces. Delete that folder yourself if you no longer want them."
    say "If you connected an AI app, take the cyberstudio server out there too:"
    say "  Claude desktop app: Settings, Developer.  ChatGPT desktop app: Settings, MCP servers.  Claude Code: claude mcp remove cyberstudio"
    exit 0
fi
[ $# -eq 0 ] || fail "unknown option '$1'. Use no option to install, or --uninstall."

new_enough() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }

PY=""
if [ -n "${CYBERSTUDIO_PYTHON:-}" ]; then
    new_enough "$CYBERSTUDIO_PYTHON" || fail "CYBERSTUDIO_PYTHON=$CYBERSTUDIO_PYTHON is not a Python 3.9 or newer."
    PY=$CYBERSTUDIO_PYTHON
else
    for candidate in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python3.9 python; do
        if command -v "$candidate" >/dev/null 2>&1 && new_enough "$candidate"; then
            PY=$(command -v "$candidate")
            break
        fi
    done
fi
[ -n "$PY" ] || fail "Python 3.9 or newer was not found. Install it from python.org (on a Mac, 'xcode-select --install' also brings one), then run this again."

WHEEL=${CYBERSTUDIO_WHEEL:-}
if [ -z "$WHEEL" ]; then
    for candidate in "$HERE"/cyberstudio-*.whl; do
        [ -f "$candidate" ] && WHEEL=$candidate
    done
fi
[ -n "$WHEEL" ] && [ -f "$WHEEL" ] || fail "no cyberstudio-*.whl next to this script. Keep install.sh in the folder it came in."

mkdir -p "$PREFIX"
if ! "$VENV/bin/python" -c '' >/dev/null 2>&1; then
    # No install yet, or one whose Python has since been removed from the machine.
    "$PY" -m venv --clear "$VENV" || fail "$PY could not create a virtual environment. On Debian or Ubuntu: sudo apt install python3-venv"
fi
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-index --no-deps --force-reinstall "$WHEEL" \
    || fail "installing $WHEEL into $VENV failed."
VERSION=$("$VENV/bin/cyberstudio" --version) || fail "the installed command does not start."

mkdir -p "$BIN_DIR"
LINKED=1
if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
    LINKED=0   # something else called cyberstudio is already there; it is not ours to replace
else
    ln -sf "$VENV/bin/cyberstudio" "$LINK"
fi

say ""
say "$VERSION is installed."
say "  Program  $VENV"
if [ "$LINKED" = 1 ]; then
    say "  Command  $LINK"
    CMD=cyberstudio
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) CMD=$LINK
           say "           $BIN_DIR is not on your PATH, so the lines below use the full path."
           say "           To type just 'cyberstudio', add this line to ~/.zshrc or ~/.bashrc:  export PATH=\"$BIN_DIR:\$PATH\"" ;;
    esac
else
    CMD="$VENV/bin/cyberstudio"
    say "  Command  $CMD"
    say "           $LINK already exists and is not from this installer, so it was left alone."
fi
say "  Bodies   $PREFIX/workspaces (created on first use)"
say ""
say "Next:"
say "  $CMD run --open       the 3D workspace in your browser"
say "  $CMD connect          which AI apps are on this machine"
say "  $CMD connect all      add CyberStudio to Claude, ChatGPT and Claude Code, and say what was written"
say ""
say "Everything CyberStudio shows is simulation. Practice numbers come from a practice model, not from physics or a real robot."
