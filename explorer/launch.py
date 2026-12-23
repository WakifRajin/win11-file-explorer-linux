"""Opening files with other programs."""
import os
import shutil
import subprocess

from gi.repository import Gio, GLib

RUNNABLE = {"application/x-executable", "application/x-pie-executable", "application/x-sharedlib", "application/vnd.appimage", "application/x-iso9660-appimage"}


def content_type(path):
    try:
        info = Gio.File.new_for_path(path).query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
        return info.get_content_type() or "application/octet-stream"
    except GLib.Error:
        return Gio.content_type_guess(path, None)[0] or "application/octet-stream"


def is_program(path):
    """A native program or launcher that would run code when opened."""
    if not os.path.isfile(path):
        return False
    if path.endswith(".desktop"):
        return True
    return os.access(path, os.X_OK) and content_type(path) in RUNNABLE


def run_program(path):
    if path.endswith(".desktop"):
        info = Gio.DesktopAppInfo.new_from_filename(path)
        if info is None:
            raise OSError("This shortcut is not valid.")
        info.launch([], None)
    else:
        spawn([path], os.path.dirname(path))


def spawn(cmd, cwd=None):
    subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def default_app(path):
    return Gio.AppInfo.get_default_for_type(content_type(path), False)


def apps_for(path):
    ctype, seen, out = content_type(path), set(), []
    first = default_app(path)
    for a in ([first] if first else []) + list(Gio.AppInfo.get_recommended_for_type(ctype)):
        if a.get_id() not in seen and "file-explorer" not in (a.get_id() or ""):
            seen.add(a.get_id())
            out.append(a)
    return out


def all_apps():
    apps = [a for a in Gio.AppInfo.get_all() if a.should_show() and (a.supports_files() or a.supports_uris())]
    return sorted(apps, key=lambda a: a.get_display_name().casefold())


def app_icon_name(app):
    icon = app.get_icon()
    if isinstance(icon, Gio.ThemedIcon):
        return icon.get_names()[0]
    if isinstance(icon, Gio.FileIcon):
        return icon.get_file().get_path() or ""
    return ""


def open_with(app, paths):
    files = [Gio.File.new_for_path(p) for p in paths]
    if app.supports_files():
        app.launch(files, None)
    else:
        app.launch_uris([f.get_uri() for f in files], None)


def terminal(folder):
    if shutil.which("gnome-terminal"):
        spawn(["gnome-terminal", f"--working-directory={folder}"], folder)
        return True
    for t in ("x-terminal-emulator", "konsole", "xfce4-terminal", "kitty", "alacritty", "xterm"):
        if shutil.which(t):
            spawn([t], folder)
            return True
    return False


def set_wallpaper(path):
    s = Gio.Settings.new("org.gnome.desktop.background")
    uri = Gio.File.new_for_path(path).get_uri()
    s.set_string("picture-uri", uri)
    if "picture-uri-dark" in s.list_keys():
        s.set_string("picture-uri-dark", uri)
