#!/usr/bin/env bash
# Adds File Explorer to the applications menu for the current user. No root needed.
#   ./install.sh            add the menu entry
#   ./install.sh --default  also open folders with it, and "Show in folder" in other apps
#   ./install.sh --desktop  also put a shortcut on the desktop
#   ./install.sh --remove   undo all of these
# --default and --desktop can be given together.
set -euo pipefail

here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
entry="$data/applications/win11-file-explorer.desktop"
icon="$data/icons/hicolor/scalable/apps/win11-file-explorer.svg"
# xdg-mime ignores an app whose command has a space in its path, so start it through a link.
link="$HOME/.local/bin/win11-file-explorer"
shortcut="$(xdg-user-dir DESKTOP)/win11-file-explorer.desktop"

if [[ "${1:-}" == "--remove" ]]; then
    [[ ! -x "$link" ]] || "$link" --undo-default || true
    rm -f "$entry" "$icon" "$link" "$shortcut"
    update-desktop-database "$data/applications" 2>/dev/null || true
    echo "Removed. Your settings remain in ~/.config/win11-file-explorer."
    exit
fi

if ! python3 -c 'import gi, PyQt5.QtSvg' 2>/dev/null; then
    echo "Missing packages. Install them with:" >&2
    echo "  sudo apt install python3-pyqt5 python3-pyqt5.qtsvg python3-gi" >&2
    exit 1
fi

mkdir -p "$(dirname "$entry")" "$(dirname "$icon")" "$(dirname "$link")"
ln -sfn "$here/file-explorer" "$link"
cp "$here/icon.svg" "$icon"
sed "s|^Exec=win11-file-explorer|Exec=$link|" "$here/packaging/win11-file-explorer.desktop" > "$entry"
update-desktop-database "$data/applications" 2>/dev/null || true
gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "File Explorer is in your applications menu."

if [[ " $* " == *" --default "* ]]; then
    "$link" --make-default
fi

if [[ " $* " == *" --desktop "* ]]; then
    install -m 755 "$entry" "$shortcut"
    # GNOME opens a desktop shortcut only when it is marked as trusted.
    gio set "$shortcut" metadata::trusted true || echo "Right-click the shortcut and choose Allow Launching." >&2
    touch "$shortcut"       # makes the desktop notice the mark
    echo "The shortcut is on your desktop."
fi
