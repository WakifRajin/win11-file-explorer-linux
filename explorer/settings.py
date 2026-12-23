"""Persistent preferences: view options, pins, favourites, per-folder views, recents."""
import json
import os
import time

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "win11-file-explorer")
CONFIG = os.path.join(CONFIG_DIR, "settings.json")

DEFAULTS = {
    "theme": "system", "start": "home:",
    "show_hidden": False, "show_ext": True, "checkboxes": False, "compact": False,
    "nav_pane": True, "nav_width": 208, "status_bar": True, "side_pane": "", "side_width": 296,
    "single_click": False, "confirm_trash": False, "show_recent": True,
    "geometry": None, "maximized": False,
    "pins": None, "favorites": [], "recent": [], "views": {}, "nav_open": ["thispc:"],
    "columns": {}, "home_collapsed": [],
}


class Settings(QObject):
    changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._d = dict(DEFAULTS)
        self._timer = None

    def load(self):
        try:
            with open(CONFIG, encoding="utf-8") as f:
                data = json.load(f)
            self._d.update({k: v for k, v in data.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def __getitem__(self, key):
        return self._d[key]

    def __setitem__(self, key, value):
        self._d[key] = value
        self.save_later()
        self.changed.emit(key)

    def put_quiet(self, key, value):
        self._d[key] = value
        self.save_later()

    def save_later(self):
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.timeout.connect(self.save)
        self._timer.start(400)

    def save(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = CONFIG + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._d, f, indent=1)
            os.replace(tmp, CONFIG)
        except OSError:
            pass

    # -- per-folder view memory --------------------------------------------
    def view_for(self, loc):
        return self._d["views"].get(loc)

    def remember_view(self, loc, view):
        views = self._d["views"]
        views.pop(loc, None)
        views[loc] = view
        while len(views) > 600:
            views.pop(next(iter(views)))
        self.save_later()

    def add_recent(self, path):
        items = [r for r in self._d["recent"] if r[0] != path]
        items.insert(0, [path, time.time()])
        self._d["recent"] = items[:60]
        self.save_later()
        self.changed.emit("recent")


S = Settings()
