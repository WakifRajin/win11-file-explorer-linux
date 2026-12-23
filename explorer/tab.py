"""One tab: its location, history, loading, sorting and grouping."""
import os
import time

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, QTimer, pyqtSignal
from gi.repository import Gio, GLib

from . import fs
from .itemview import ItemView, Section
from .settings import S

DEFAULT_VIEW = dict(mode="details", sort="name", desc=False, group="", columns=["name", "mtime", "type", "size"])


def default_view(loc):
    v = dict(DEFAULT_VIEW, columns=list(DEFAULT_VIEW["columns"]))
    if loc == "trash:":
        v["columns"] = ["name", "origin", "deleted", "size", "type"]
    elif loc == "gallery:":
        v.update(mode="gallery", sort="mtime", desc=True, group="month")
    elif loc.startswith("search:"):
        v.update(mode="content", columns=["name", "mtime", "type", "size", "folder"])
    elif loc == fs.known_path("Downloads"):
        v.update(sort="mtime", desc=True, group="mtime")
    elif loc in (fs.known_path("Pictures"), fs.known_path("Videos")):
        v["mode"] = "large"
    return v


class Loader(QRunnable):
    class Signals(QObject):
        batch = pyqtSignal(int, list)
        done = pyqtSignal(int, list, object)

    def __init__(self, token, loc, hidden, tab):
        super().__init__()
        self.token, self.loc, self.hidden, self.tab, self.s = token, loc, hidden, tab, self.Signals()

    def run(self):
        loc, out, error = self.loc, [], None
        stale = lambda: self.tab.token != self.token  # noqa: E731
        try:
            if loc.startswith("search:"):
                q, base = fs.split_search(loc)
                fs.search(q, base, self.hidden, stale, lambda b: self.s.batch.emit(self.token, b))
            elif loc == "trash:":
                out = fs.list_trash()
            elif loc == "gallery:":
                out = fs.gallery(stale)
            else:
                out = fs.list_dir(loc)
        except OSError as exc:
            error = exc
        self.s.done.emit(self.token, out, error)


class Tab(QObject):
    located = pyqtSignal(object)         # self, whenever title, address or buttons may change
    counted = pyqtSignal(object)         # self, when contents or selection changed
    failed = pyqtSignal(object, str, object)

    def __init__(self, loc, parent):
        super().__init__(parent)
        self.view = ItemView()
        self.loc, self.back, self.fwd = "", [], []
        self.entries, self.token, self.loading = [], 0, False
        self.collapsed = {}
        self.cfg = default_view("")
        self.select_next, self.rename_next = [], False
        self.monitor, self.last_load = None, 0.0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.later = QTimer(self, singleShot=True)
        self.later.timeout.connect(self.refresh)
        self.slow = QTimer(self, singleShot=True, interval=350)
        self.slow.timeout.connect(self._still_loading)
        v = self.view
        v.selection_changed.connect(lambda: self.counted.emit(self))
        v.section_toggled.connect(self._collapsed)
        v.sort_clicked.connect(self._header_sort)
        v.column_toggled.connect(self._toggle_column)
        self.navigate(loc)

    # -- navigation ---------------------------------------------------------
    def navigate(self, loc, history=True, select=()):
        if fs.is_path(loc) and len(loc) > 1:
            loc = loc.rstrip("/")
        if loc == self.loc:
            self.select_next = list(select)
            return self.refresh()
        if self.loc and history:
            here = (self.loc, self.view.verticalScrollBar().value(), [e.path for e in self.view.selected()][:200])
            if not (self.loc.startswith("search:") and loc.startswith("search:")):
                self.back.append(here)
            self.fwd.clear()
        came_from = self.loc
        self.loc = self.view.loc = loc
        self.select_next = list(select)
        if not select and fs.is_path(came_from) and fs.is_path(loc) and came_from.startswith(loc.rstrip("/") + "/"):
            child = came_from[len(loc.rstrip("/")) + 1:].split("/")[0]      # going up highlights where we were
            self.select_next = [os.path.join(loc, child)]
        self.scroll_next = 0
        key = "search:" if loc.startswith("search:") else loc
        self.cfg = {**default_view(loc), **(S.view_for(key) or {})}
        self.entries = []
        self.collapsed = {k: True for k in S["home_collapsed"]} if loc == "home:" else {}
        self._watch()
        self._load(fresh=True)
        self.located.emit(self)

    def go_history(self, step):
        """step -1 = back one, 1 = forward one; larger steps jump."""
        src, dst = (self.back, self.fwd) if step < 0 else (self.fwd, self.back)
        for _ in range(min(abs(step), len(src))):
            target = src.pop()
            dst.append((self.loc, self.view.verticalScrollBar().value(), [e.path for e in self.view.selected()][:200]))
            back, fwd = self.back, self.fwd
            self.navigate(target[0], history=False, select=target[2])
            self.back, self.fwd = back, fwd
            self.scroll_next = target[1]
        self.located.emit(self)

    def parent_loc(self):
        if self.loc.startswith("search:"):
            return fs.split_search(self.loc)[1]
        if self.loc == "thispc:" or self.loc in fs.VIRTUAL:
            return None
        if fs.Drives.for_mount(self.loc) or self.loc == "/":
            return "thispc:"
        return os.path.dirname(self.loc) or "/"

    # -- loading ----------------------------------------------------------------
    def refresh(self):
        self.later.stop()
        self._load(fresh=False)

    def refresh_soon(self, ms=250):
        if not self.later.isActive():
            self.later.start(max(ms, int(self.last_load * 8000)))

    def _load(self, fresh):
        self.token += 1
        if self.loc in ("home:", "thispc:", "network:"):
            self.loading = False
            self._show(keep=not fresh)
            return
        self.loading, self.started = True, time.monotonic()
        self.fresh = fresh or (self.loading and getattr(self, "fresh", False))
        self.batches = []
        if fresh:
            self.view.set_sections([], False, "", keep=False)
            self.slow.start()
        job = self.job = Loader(self.token, self.loc, S["show_hidden"], self)
        job.s.batch.connect(self._batch)
        job.s.done.connect(self._loaded)
        self.pool.start(job)

    def _still_loading(self):
        if self.loading and not self.view.flat:
            self.view.message = "Working on it..."
            self.view.viewport().update()

    def _batch(self, token, entries):
        if token == self.token:
            self.batches += entries
            if self.fresh:
                self.entries = self.batches
                self._show()

    def _loaded(self, token, entries, error):
        if token != self.token:
            return
        self.slow.stop()
        self.loading = False
        self.last_load = time.monotonic() - self.started
        fresh, self.fresh = self.fresh, False
        if error is not None:
            if not fresh and fs.is_path(self.loc) and not os.path.isdir(self.loc):
                here = self.loc                     # the open folder was removed: fall back to what is left
                while here != "/" and not os.path.isdir(here):
                    here = os.path.dirname(here)
                self.navigate(here, history=False)
                return
            self.entries = []
            self.view.set_sections([], False, "This folder can't be opened.", keep=False)
            self.counted.emit(self)
            self.failed.emit(self, self.loc, error)
            return
        self.entries = self.batches if self.loc.startswith("search:") else entries
        self._show()
        if fresh and self.scroll_next:
            self.view.verticalScrollBar().setValue(self.scroll_next)
        self.scroll_next = 0

    def _watch(self):
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None
        if fs.is_path(self.loc):
            try:
                self.monitor = Gio.File.new_for_path(self.loc).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
                self.monitor.connect("changed", lambda *_: self.refresh_soon())
            except GLib.Error:
                pass

    # -- presenting ----------------------------------------------------------------
    def _section(self, title, entries, mode, empty=""):
        return Section(title, entries, mode, self.collapsed.get(title, False), empty)

    def _show(self, keep=True):
        loc, cfg, v = self.loc, self.cfg, self.view
        header, note = False, ""
        if loc == "home:":
            sections = self._home()
        elif loc == "thispc:":
            drives = fs.Drives.entries()
            sections = [self._section("Devices and drives", [d for d in drives if not d.extra.get("remote")], "drives")]
            remote = [d for d in drives if d.extra.get("remote")]
            if remote:
                sections.append(self._section("Network locations", remote, "drives"))
        elif loc == "network:":
            remote = [d for d in fs.Drives.entries() if d.extra.get("remote")]
            sections = [self._section("Network locations", remote, "drives", "Type an address such as smb://server/share in the address bar to connect.")]
        else:
            items = [e for e in self.entries if S["show_hidden"] or not e.hidden]
            items = fs.sort_entries(items, cfg["sort"], cfg["desc"])
            header = cfg["mode"] == "details"
            if cfg["group"]:
                sections = [self._section(t, es, cfg["mode"]) for t, es in fs.group_entries(items, cfg["group"], cfg["desc"] if cfg["group"] == cfg["sort"] else cfg["group"] in ("mtime", "ctime", "deleted", "month"))]
            else:
                sections = [Section("", items, cfg["mode"])]
            if self.loading:
                note = "Working on it..."
            elif loc.startswith("search:"):
                note = "No items match your search."
            elif loc == "gallery:":
                note = "Pictures you add to your Pictures folder appear here."
            else:
                note = "Recycle Bin is empty." if loc == "trash:" else "This folder is empty."
        v.columns, v.sort_key, v.sort_desc = cfg["columns"], cfg["sort"], cfg["desc"]
        v.set_sections(sections, header, note, keep)
        if self.select_next and not self.loading:
            found = v.select_paths(self.select_next)
            if found and self.rename_next:
                QTimer.singleShot(0, v.begin_rename)
            self.select_next, self.rename_next = [], False
        self.counted.emit(self)

    def _home(self):
        def entry(path, kind, tag=""):
            e = fs.make_entry(path)
            if e:
                e.kind = kind
                e.name = fs.loc_title(path) if kind == "place" else e.name
                if tag:
                    e.extra["tag"] = tag
            return e
        quick = [x for x in (entry(p, "place", "\0q") for p in S["pins"] or []) if x and x.is_dir]
        favs = [x for x in (entry(p, "recent", "\0f") for p in S["favorites"]) if x]
        for x in favs:
            x.extra["accessed"] = x.atime
        recent = fs.recent_files([tuple(r) for r in S["recent"]]) if S["show_recent"] else []
        for x in recent:
            x.kind = "recent"
        return [self._section("Quick access", quick, "quick", "Pin folders here for quick access."),
                self._section("Favorites", favs, "recent", "After you've favorited some files, we'll show them here."),
                self._section("Recent", recent, "recent", "After you've opened some files, we'll show the most recent ones here.")]

    def _collapsed(self, key, on):
        self.collapsed[key] = on
        if self.loc == "home:":
            S.put_quiet("home_collapsed", [k for k, v in self.collapsed.items() if v])

    # -- view options ---------------------------------------------------------------
    def configurable(self):
        return self.loc not in ("home:", "thispc:", "network:")

    def configure(self, **changes):
        if not self.configurable():
            return
        self.cfg = {**self.cfg, **changes}
        S.remember_view("search:" if self.loc.startswith("search:") else self.loc, self.cfg)
        self._show()
        self.located.emit(self)

    def _header_sort(self, key):
        desc = not self.cfg["desc"] if self.cfg["sort"] == key else key in ("mtime", "ctime", "atime", "size", "deleted")
        self.configure(sort=key, desc=desc)

    def _toggle_column(self, key):
        cols = list(self.cfg["columns"])
        cols.remove(key) if key in cols else cols.append(key)
        self.configure(columns=cols)

    def close(self):
        self.token += 1
        self.later.stop()
        self.slow.stop()
        if self.monitor:
            self.monitor.cancel()
        self.view.deleteLater()
        self.deleteLater()


