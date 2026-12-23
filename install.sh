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
service="$data/dbus-1/services/org.freedesktop.FileManager1.service"

# Make the session bus read its service files again, and stop a running copy of our service.
refresh_service() {
    local bus=(gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method) pid
    "${bus[@]}" org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
    pid="$("${bus[@]}" org.freedesktop.DBus.GetConnectionUnixProcessID org.freedesktop.FileManager1 2>/dev/null | sed 's/.* //; s/[^0-9]//g')" || true
    if [[ -n "$pid" ]] && tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q 'file-explorer --service'; then
        kill "$pid"
    fi
}

if [[ "${1:-}" == "--remove" ]]; then
    if [[ "$(xdg-mime query default inode/directory)" == "win11-file-explorer.desktop" ]]; then
        xdg-mime default org.gnome.Nautilus.desktop inode/directory
        echo "Folders open with the GNOME file manager again."
    fi
    if grep -qs 'win11-file-explorer --service' "$service"; then
        rm -f "$service"
        refresh_service
    fi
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
cat > "$entry" <<DESKTOP
[Desktop Entry]
Type=Application
Name=File Explorer
Comment=Browse files and folders
Exec=$link %U
Icon=win11-file-explorer
Terminal=false
Categories=System;FileTools;FileManager;
MimeType=inode/directory;
Keywords=files;folders;explorer;windows;
StartupWMClass=File Explorer
Actions=this-pc;recycle-bin;

[Desktop Action this-pc]
Name=This PC
Exec=$link thispc:

[Desktop Action recycle-bin]
Name=Recycle Bin
Exec=$link trash:
DESKTOP
update-desktop-database "$data/applications" 2>/dev/null || true
gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "File Explorer is in your applications menu."

if [[ " $* " == *" --default "* ]]; then
    xdg-mime default win11-file-explorer.desktop inode/directory
    if [[ -e "$service" ]] && ! grep -q 'win11-file-explorer --service' "$service"; then
        echo "Left \"Show in folder\" alone: another program already set it in $service" >&2
    else
        mkdir -p "$(dirname "$service")"
        printf '[D-BUS Service]\nName=org.freedesktop.FileManager1\nExec=%s --service\n' "$link" > "$service"
        refresh_service
    fi
    echo "Folders now open with it."
fi

if [[ " $* " == *" --desktop "* ]]; then
    install -m 755 "$entry" "$shortcut"
    # GNOME opens a desktop shortcut only when it is marked as trusted.
    gio set "$shortcut" metadata::trusted true || echo "Right-click the shortcut and choose Allow Launching." >&2
    touch "$shortcut"       # makes the desktop notice the mark
    echo "The shortcut is on your desktop."
fi
