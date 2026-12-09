#!/usr/bin/env bash
# Install Nova Cathedral for the current user.
# Safe to run again. Does not ask for an administrator password.
#
# Test overrides:
#   NOVA_INSTALL_SKIP_VENV=1
#   NOVA_INSTALL_SKIP_SYSTEMCTL=1
#   NOVA_INSTALL_SKIP_DATA=1
#   NOVA_SYSTEMD_USER_DIR   directory that receives the unit files
#   NOVA_CONFIG_DIR         directory that receives the env file
#   NOVA_BIN_DIR            directory that receives the nova symlink
#   NOVA_APPLICATIONS_DIR   directory that receives the desktop file
#   NOVA_DATA_DIR           runtime data directory (default: ~/cathedral)

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$REPO/.venv"
PYTHON="$VENV/bin/python"
UNIT_DIR="${NOVA_SYSTEMD_USER_DIR:-$HOME/.config/systemd/user}"
CONFIG_DIR="${NOVA_CONFIG_DIR:-$HOME/.config/nova-cathedral}"
BIN_DIR="${NOVA_BIN_DIR:-$HOME/.local/bin}"
APP_DIR="${NOVA_APPLICATIONS_DIR:-$HOME/.local/share/applications}"
DATA_DIR="${NOVA_DATA_DIR:-$HOME/cathedral}"
TEMPLATES="$REPO/Cathedral/nova/system/user"

say() { printf '%s\n' "$*"; }

if [[ "$(id -u)" -eq 0 ]]; then
    say "Run ./install.sh as your own user, not as root." >&2
    exit 1
fi

render() {
    local src="$1" dest="$2"
    NOVA_ROOT="$REPO" NOVA_PYTHON="$PYTHON" python3 - "$src" "$dest" << 'PY'
import os, sys
src, dest = sys.argv[1], sys.argv[2]
text = open(src, encoding="utf-8").read()
text = text.replace("@NOVA_ROOT@", os.environ["NOVA_ROOT"])
text = text.replace("@NOVA_PYTHON@", os.environ["NOVA_PYTHON"])
with open(dest, "w", encoding="utf-8") as fh:
    fh.write(text)
PY
}

if ! python3 - << 'PY'
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2
PY
then
    say "The window needs the system GTK libraries. The daemon can still be installed."
    say "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1"
fi

if [[ "${NOVA_INSTALL_SKIP_VENV:-}" == "1" ]]; then
    say "Skipping the virtual environment."
else
    if [[ -d "$VENV" ]] && ! grep -q 'include-system-site-packages = true' "$VENV/pyvenv.cfg"; then
        say "Recreating .venv so the window can see the system GTK libraries."
        rm -rf "$VENV"
    fi
    if [[ ! -x "$PYTHON" ]]; then
        if ! python3 -m venv --system-site-packages "$VENV"; then
            say "Could not create a virtual environment." >&2
            say "Install the venv package, then run this script again:" >&2
            say "  sudo apt install python3-venv" >&2
            exit 1
        fi
    fi
    "$PYTHON" -m pip install --upgrade pip
    "$PYTHON" -m pip install -r "$REPO/requirements.txt"
    if ! "$PYTHON" -m pip install -r "$REPO/requirements-optional.txt"; then
        say "Optional web-search packages were not installed. Nova still runs without them."
    fi
fi

if [[ "${NOVA_INSTALL_SKIP_DATA:-}" == "1" ]]; then
    say "Skipping the data directory."
elif [[ -e "$DATA_DIR" ]]; then
    say "Keeping existing data in $DATA_DIR"
else
    mkdir -p \
        "$DATA_DIR/memory" \
        "$DATA_DIR/logs" \
        "$DATA_DIR/mythos" \
        "$DATA_DIR/models/voices" \
        "$DATA_DIR/knowledge" \
        "$DATA_DIR/evolution" \
        "$DATA_DIR/bridge/nova_to_claude" \
        "$DATA_DIR/bridge/claude_to_nova"
    say "Created $DATA_DIR"
fi

mkdir -p "$CONFIG_DIR" "$UNIT_DIR" "$BIN_DIR" "$APP_DIR"
ENV_FILE="$CONFIG_DIR/env"
if [[ ! -f "$ENV_FILE" ]]; then
    cat > "$ENV_FILE" << 'EOF'
# Optional settings for the Nova user services.
# Nova answers from local Ollama with none of these set.
# ANTHROPIC_API_KEY=
EOF
    chmod 600 "$ENV_FILE"
    say "Wrote $ENV_FILE"
else
    say "Keeping existing $ENV_FILE"
fi

render "$TEMPLATES/nova-cathedral.service" "$UNIT_DIR/nova-cathedral.service"
render "$TEMPLATES/nova-gui.service" "$UNIT_DIR/nova-gui.service"
render "$TEMPLATES/nova-cathedral.desktop" "$APP_DIR/nova-cathedral.desktop"
say "Wrote user services in $UNIT_DIR"

CLI_TARGET="$REPO/Cathedral/nova/cli/nova_cli.py"
CLI_LINK="$BIN_DIR/nova"
if [[ -e "$CLI_LINK" && ! -L "$CLI_LINK" ]]; then
    say "Leaving $CLI_LINK in place (it is not a symlink)."
else
    ln -sfn "$CLI_TARGET" "$CLI_LINK"
    say "Linked $CLI_LINK"
fi

if ! command -v piper >/dev/null 2>&1 && ! command -v espeak-ng >/dev/null 2>&1 && ! command -v espeak >/dev/null 2>&1; then
    say "Voice is quiet until piper or espeak-ng is installed."
    say "  sudo apt install espeak-ng"
fi

if ! command -v ollama >/dev/null 2>&1; then
    say "Ollama is not installed. Nova's answers come from it."
    say "  https://ollama.com/download    then:  ollama pull llama3.2:1b"
fi

if [[ "${NOVA_INSTALL_SKIP_SYSTEMCTL:-}" == "1" ]]; then
    say "Skipping systemctl."
    exit 0
fi

if ! systemctl --user show-environment >/dev/null 2>&1; then
    say "No systemd user session is running, so the services were written but not enabled."
    say "When you are logged into the desktop, run:"
    say "  systemctl --user daemon-reload"
    say "  systemctl --user enable --now nova-cathedral.service"
    say "  systemctl --user enable --now nova-gui.service"
    exit 0
fi

systemctl --user daemon-reload
systemctl --user enable nova-cathedral.service nova-gui.service
systemctl --user restart nova-cathedral.service
if ! systemctl --user is-active --quiet nova-cathedral.service; then
    say "The daemon did not stay up. Recent log:" >&2
    journalctl --user -u nova-cathedral -n 40 --no-pager >&2 || true
    exit 1
fi

if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    systemctl --user restart nova-gui.service || \
        say "The window did not start. See: journalctl --user -u nova-gui -n 40"
else
    say "No display in this shell. The window will open with your graphical session."
    say "Or start it now from a desktop terminal: systemctl --user start nova-gui"
fi

say "Nova's daemon is running."
say "  status:  systemctl --user status nova-cathedral nova-gui"
say "  logs:    journalctl --user -u nova-cathedral -n 80"
say "To keep the daemon up after you log out:"
say "  loginctl enable-linger $USER"
