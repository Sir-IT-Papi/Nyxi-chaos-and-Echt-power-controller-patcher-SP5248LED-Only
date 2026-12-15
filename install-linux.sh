#!/usr/bin/env bash
# Install NYXI Chaos Tool for the current user so it starts from the app menu with a click.
#   bash install-linux.sh             install (or update)
#   bash install-linux.sh --desktop   also put a shortcut on the desktop
#   bash install-linux.sh --remove    uninstall
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$DATA/nyxi-tool"
APPS="$DATA/applications"
ICONS="$DATA/icons/hicolor/256x256/apps"
DESKTOP_FILE="$APPS/nyxi-tool.desktop"
PY="${PYTHON:-python3}"

say() { printf '\033[1m%s\033[0m\n' "$*"; }

if [ "${1:-}" = "--remove" ]; then
    rm -rf "$DEST" "$DESKTOP_FILE" "$ICONS/nyxi-tool.png"
    desk="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
    rm -f "$desk/nyxi-tool.desktop"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    say "Removed NYXI Chaos Tool."
    exit 0
fi

# ---- prerequisites: Python 3.9+ with Tk
if ! command -v "$PY" >/dev/null; then
    say "python3 is not installed.  Arch: sudo pacman -S python tk   Debian/Ubuntu: sudo apt install python3 python3-tk"
    exit 1
fi
if ! "$PY" -c 'import sys; assert sys.version_info >= (3, 9)' 2>/dev/null; then
    say "Python 3.9 or newer is needed (found $("$PY" --version 2>&1))."
    exit 1
fi
if ! "$PY" -c 'import tkinter' 2>/dev/null; then
    say "Python's Tk support is missing.  Arch: sudo pacman -S tk   Debian/Ubuntu: sudo apt install python3-tk"
    exit 1
fi
PYPATH="$(command -v "$PY")"

# ---- copy the app (so the downloaded folder can be deleted)
mkdir -p "$DEST" "$APPS" "$ICONS"
rm -rf "$DEST/nyxitool"
cp -r "$SRC/nyxitool" "$DEST/"
cp "$SRC/nyxi-tool.py" "$DEST/"
cp "$SRC/packaging/nyxi-tool.png" "$ICONS/nyxi-tool.png"
find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} +

cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=NYXI Chaos Tool
GenericName=Controller firmware tool
Comment=Custom firmware for NYXI Chaos / ECHTPower controllers
Exec=$PYPATH $DEST/nyxi-tool.py
Path=$DEST
Icon=nyxi-tool
Terminal=false
Categories=Utility;
StartupWMClass=nyxi-tool
EOF
chmod +x "$DESKTOP_FILE"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q "$DATA/icons/hicolor" 2>/dev/null || true

if [ "${1:-}" = "--desktop" ]; then
    desk="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
    mkdir -p "$desk"
    cp "$DESKTOP_FILE" "$desk/nyxi-tool.desktop"
    chmod +x "$desk/nyxi-tool.desktop"
    command -v gio >/dev/null && gio set "$desk/nyxi-tool.desktop" metadata::trusted true 2>/dev/null || true
    say "Desktop shortcut added: $desk/nyxi-tool.desktop"
fi

say "Installed. Open your app menu and click \"NYXI Chaos Tool\"."
echo "  Files: $DEST"
echo "  Update: run this script again from a newer download.  Remove: bash install-linux.sh --remove"
if ! command -v pkexec >/dev/null; then
    echo "  Note: flashing asks for your password through pkexec (Arch: sudo pacman -S polkit)."
fi
