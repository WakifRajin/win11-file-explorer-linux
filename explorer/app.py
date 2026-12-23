"""Application start-up."""
import argparse
import os
import signal
import sys
from urllib.parse import unquote, urlparse

from PyQt5.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication

from . import __version__, fs
from .settings import S
from .theme import T
from .widgets import app_stylesheet


class InputWatcher(QObject):
    """Focus rectangles appear only while the keyboard is being used, as on Windows."""

    def eventFilter(self, _, e):
        t = e.type()
        if t == QEvent.KeyPress and e.key() not in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            QApplication.instance().setProperty("kbd", True)
        elif t == QEvent.MouseButtonPress:
            QApplication.instance().setProperty("kbd", False)
        return False


def create_app(argv):
    QCoreApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QCoreApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    args = [argv[0]]
    if os.environ.get("DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
        args += ["-platform", "xcb"]        # window shadows and snapping need X11 or XWayland
    app = QApplication(args)
    app.setApplicationName("File Explorer")
    app.setDesktopFileName("win11-file-explorer")
    app.setStyle("Fusion")
    fs.init_known()
    S.load()
    if S["pins"] is None:
        S.put_quiet("pins", list(fs.KNOWN_ORDER))
    fs.Drives.start()
    T.changed.connect(lambda: app.setStyleSheet(app_stylesheet()))
    T.start(S["theme"])
    app.setFont(T.font())
    if T.icon_theme():
        QIcon.setThemeName(T.icon_theme())      # for the icons of other programs
    QIcon.setFallbackThemeName("hicolor")
    from .jobs import Clip
    Clip.start()
    app.watcher = InputWatcher()
    app.installEventFilter(app.watcher)
    return app


def to_location(text):
    """Command-line argument -> (location, path to select)."""
    if text in fs.VIRTUAL:
        return text, None
    if text.startswith("trash:"):
        return "trash:", None
    url = urlparse(text)
    path = unquote(url.path) if url.scheme == "file" else text
    path = os.path.abspath(os.path.expanduser(path))
    if os.path.isdir(path):
        return path, None
    return (os.path.dirname(path), path) if os.path.lexists(path) else (None, None)


def to_items(texts):
    """Files and folders to point out -> (the folders that hold them, their paths)."""
    folders, items = [], []
    for text in texts:
        loc, sel = to_location(text)
        if loc and not sel and fs.is_path(loc) and loc != "/":
            loc, sel = os.path.dirname(loc), loc        # a folder is shown in its parent, not opened
        if loc and loc not in folders:
            folders.append(loc)
        if sel:
            items.append(sel)
    return folders, items


def when_active(window, then, tries=20):
    """Run then once the window has focus; a dialog opened any earlier would lose the focus to it."""
    if window.isActiveWindow() or not tries:
        then()
    else:
        QTimer.singleShot(50, lambda: when_active(window, then, tries - 1))


def main():
    parser = argparse.ArgumentParser(prog="file-explorer", description="A Windows 11 style file explorer for Linux.")
    parser.add_argument("locations", nargs="*", help="folders to open in tabs, or a file to show in its folder")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--select", action="store_true", help="show the given files and folders selected in the folder they are in")
    how.add_argument("--properties", action="store_true", help="the same, and open their Properties")
    how.add_argument("--make-default", action="store_true", help='open folders with File Explorer, and "Show in folder" in other apps')
    how.add_argument("--undo-default", action="store_true", help="go back to your desktop's own file manager")
    parser.add_argument("--version", action="version", version=f"File Explorer {__version__}")
    opts = parser.parse_args()
    if opts.make_default or opts.undo_default:
        from . import defaults
        return defaults.make_default() if opts.make_default else defaults.undo_default()
    app = create_app(sys.argv)
    from .window import open_window
    if opts.select or opts.properties:
        folders, items = to_items(opts.locations)
    else:
        good = [(loc, sel) for loc, sel in map(to_location, opts.locations) if loc]
        folders, items = [loc for loc, _ in good], [sel for _, sel in good if sel]
    w = open_window(folders, items)
    if opts.properties:
        entries = [e for e in map(fs.make_entry, items) if e]
        if entries:
            when_active(w, lambda: w.properties(entries))
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()
    tick.start(400)
    tick.timeout.connect(lambda: None)      # lets Python notice Ctrl+C
    code = app.exec_()
    S.save()
    return code
