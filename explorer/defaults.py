"""Makes File Explorer the current user's program for folders, and undoes it.

Two settings are involved: the default app for folders, and the D-Bus service that other programs
use for "Show in folder" (see service.py).
"""
import os
import shutil
import signal
import subprocess
import sys

from gi.repository import Gio, GLib

APP_ID, FOLDER = "win11-file-explorer.desktop", "inode/directory"
SERVICE = "org.freedesktop.FileManager1"
# The Debian package brings a ready service file. It is linked, not copied: when the package is removed
# the link leads nowhere, the session bus skips it, and the desktop's own file manager answers again.
PACKAGED = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "dbus", SERVICE + ".service")


def service_path():
    return os.path.join(GLib.get_user_data_dir(), "dbus-1/services", SERVICE + ".service")


def is_ours(path):
    if os.path.islink(path):
        return os.readlink(path) == PACKAGED
    try:
        with open(path, encoding="utf-8") as f:
            return "win11-file-explorer --service" in f.read()
    except OSError:
        return False


def drop_association(path):
    """Take File Explorer out of the folder entries in a mimeapps.list, leaving the rest as it is."""
    kf, changed = GLib.KeyFile(), False
    try:
        kf.load_from_file(path, GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS)
    except GLib.Error:
        return False
    for group in ("Default Applications", "Added Associations"):
        try:
            apps = [a for a in kf.get_value(group, FOLDER).split(";") if a]
        except GLib.Error:
            continue
        if APP_ID in apps:
            changed = True
            rest = [a for a in apps if a != APP_ID]
            if rest:
                kf.set_value(group, FOLDER, ";".join(rest) + ";")
            else:
                kf.remove_key(group, FOLDER)
    if changed:
        kf.save_to_file(os.path.realpath(path))
    return changed


def refresh_bus():
    """Make the session bus read its service files again, and stop a running copy of our service."""
    def call(method, args=None):
        return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method, args, None, 0, 5000, None)
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        call("ReloadConfig")
        pid = call("GetConnectionUnixProcessID", GLib.Variant("(s)", (SERVICE,))).unpack()[0]
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"file-explorer\0--service" in f.read():
                os.kill(pid, signal.SIGTERM)
    except (GLib.Error, OSError):
        pass        # no session bus, or nothing is answering at the moment


def make_default():
    info = Gio.DesktopAppInfo.new(APP_ID)
    command = info and shutil.which(info.get_executable())
    if not command:
        print("File Explorer is not in your applications menu yet. Run install.sh first.", file=sys.stderr)
        return 1
    subprocess.run(["xdg-mime", "default", APP_ID, FOLDER], check=True)
    path = service_path()
    if os.path.lexists(path) and not is_ours(path):
        print(f'Left "Show in folder" alone: another program already set it in {path}', file=sys.stderr)
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.lexists(path):
            os.remove(path)
        if os.path.exists(PACKAGED):
            os.symlink(PACKAGED, path)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"[D-BUS Service]\nName={SERVICE}\nExec={command} --service\n")
        refresh_bus()
    print("Folders now open with File Explorer.")
    return 0


def undo_default():
    if drop_association(os.path.join(GLib.get_user_config_dir(), "mimeapps.list")):
        print("Folders open with your desktop's own file manager again.")
    if is_ours(service_path()):
        os.remove(service_path())
        refresh_bus()
    return 0
