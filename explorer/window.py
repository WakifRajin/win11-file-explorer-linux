"""The File Explorer window."""
import os
from urllib.parse import unquote, urlparse

from PyQt5.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PyQt5.QtGui import QFontMetrics, QGuiApplication, QKeySequence, QPainter
from PyQt5.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QPlainTextEdit, QShortcut, QStackedWidget, QToolTip, QVBoxLayout, QWidget
from gi.repository import Gio, GLib

from . import dialogs, fs, launch, ops
from .addressbar import AddressBar, SearchBox
from .icons import art
from .itemview import MODE_ORDER
from .jobs import Clip, Jobs
from .navpane import NavPane
from .settings import S
from .sidepane import SidePane
from .tab import Tab
from .tabstrip import TabStrip
from .theme import T
from .widgets import Check, FlatButton, FluentDialog, FluentMenu, FluentWindow, TextField, message

MODES = [("xl", "Extra large icons", "v_xl"), ("large", "Large icons", "v_large"), ("medium", "Medium icons", "v_medium"), ("small", "Small icons", "v_small"),
         ("list", "List", "v_list"), ("details", "Details", "v_details"), ("tiles", "Tiles", "v_tiles"), ("content", "Content", "v_content")]
SORTS = [("name", "Name"), ("mtime", "Date modified"), ("type", "Type"), ("size", "Size"), ("ctime", "Date created")]

windows = []


class MountOp(Gio.MountOperation):
    """Asks for a password in our own dialog when a drive or server needs one."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.connect("ask-password", self._ask)

    def _ask(self, _op, text, user, domain, flags):
        d = FluentDialog("Enter credentials", self.window, art("network", 16), width=400)
        d.text(text)
        fields = {}
        for flag, name, value in ((Gio.AskPasswordFlags.NEED_USERNAME, "User name", user), (Gio.AskPasswordFlags.NEED_DOMAIN, "Domain", domain), (Gio.AskPasswordFlags.NEED_PASSWORD, "Password", "")):
            if flags & flag:
                f = fields[name] = TextField(value or "")
                f.setPlaceholderText(name)
                if name == "Password":
                    f.setEchoMode(QLineEdit.Password)
                d.body.addWidget(f)
        keep = Check("Remember my credentials")
        if flags & Gio.AskPasswordFlags.SAVING_SUPPORTED:
            d.body.addWidget(keep)
        ok = d.button("OK", True, True)
        d.button("Cancel")
        for f in fields.values():
            f.returnPressed.connect(ok.click)
        if d.run():
            if "User name" in fields:
                self.set_username(fields["User name"].text())
            if "Domain" in fields:
                self.set_domain(fields["Domain"].text())
            if "Password" in fields:
                self.set_password(fields["Password"].text())
            self.set_password_save(Gio.PasswordSave.PERMANENTLY if keep.isChecked() else Gio.PasswordSave.NEVER)
            self.reply(Gio.MountOperationResult.HANDLED)
        else:
            self.reply(Gio.MountOperationResult.ABORTED)


class Grip(QWidget):
    """Draggable edge between the navigation pane and the files."""

    def __init__(self, pane):
        super().__init__()
        self.pane, self.grab = pane, None
        self.setFixedWidth(5)
        self.setCursor(Qt.SplitHCursor)

    def paintEvent(self, _):
        QPainter(self).fillRect(2, 0, 1, self.height(), T.divider)

    def mousePressEvent(self, e):
        self.grab = (e.globalX(), self.pane.width())

    def mouseMoveEvent(self, e):
        if self.grab:
            w = max(120, min(520, self.grab[1] + e.globalX() - self.grab[0]))
            self.pane.setFixedWidth(w)
            S.put_quiet("nav_width", w)

    def mouseReleaseEvent(self, _):
        self.grab = None


class Bar(QWidget):
    """Thin vertical separator in the toolbar."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(9, 24)

    def paintEvent(self, _):
        QPainter(self).fillRect(4, 2, 1, 20, T.stroke)


class StatusBar(QWidget):
    H = 26

    def __init__(self, window):
        super().__init__(window)
        self.win, self.text = window, []
        self.setFixedHeight(self.H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 8, 1)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.b_details = FlatButton("v_details", "", "Displays information about each item in the window", size=14, height=22, mono=True, pad=6)
        self.b_large = FlatButton("v_large", "", "Displays items by using large thumbnails", size=14, height=22, mono=True, pad=6)
        for b, mode in ((self.b_details, "details"), (self.b_large, "large")):
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, m=mode: window.tab.configure(mode=m))
            lay.addWidget(b)

    def show_state(self, parts, mode, usable):
        self.text = parts
        for b, m in ((self.b_details, "details"), (self.b_large, "large")):
            b.setChecked(mode == m and usable)
            b.setEnabled(usable)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setFont(T.font(11))
        x, fm = 14, QFontMetrics(T.font(11))
        for t in self.text:
            w = fm.horizontalAdvance(t)
            p.setPen(T.text2)
            p.drawText(x, 0, w + 4, self.H, Qt.AlignVCenter, t)
            x += w + 14
            p.fillRect(x, 7, 1, 12, T.stroke)
            x += 14


class ExplorerWindow(FluentWindow):
    NAV_H, CMD_H = 48, 48

    def __init__(self, locations=(), select=()):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMinimumSize(520 + 2 * self.SHADOW, 360 + 2 * self.SHADOW)
        self.setAcceptDrops(False)
        self.tabs, self.at, self.closed_tabs = [], 0, []
        self._build()
        self._shortcuts()
        self.links = [(S.changed, self._setting), (Clip.changed, self._clip), (Jobs.finished, self._job_finished),
                      (ops.Undo.changed, self._sync_commands), (fs.Drives.changed, self._drives_changed)]
        for sig, slot in self.links:
            sig.connect(slot)
        windows.append(self)
        for loc in locations or [S["start"]]:
            self.add_tab(loc, select=select)
        self._place()
        self._clip()

    def _place(self):
        area = QGuiApplication.primaryScreen().availableGeometry()
        w, h = S["geometry"] or (1130, 660)
        w, h = min(w, area.width() - 40), min(h, area.height() - 40)
        m, step = self.SHADOW, 28 * ((len(windows) - 1) % 8)
        self.setGeometry(area.x() + (area.width() - w) // 2 - m + step, area.y() + (area.height() - h) // 2 - m + step, w + 2 * m, h + 2 * m)
        if S["maximized"]:
            self.setWindowState(Qt.WindowMaximized)

    # ------------------------------------------------------------- building
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.strip = TabStrip(self)
        self.strip.picked.connect(self.pick_tab)
        self.strip.closed.connect(self.close_tab)
        self.strip.added.connect(lambda: self.add_tab(S["start"]))
        self.strip.moved.connect(self._move_tab)
        self.strip.command.connect(self._tab_command)
        outer.addWidget(self.strip)

        self.nav_row = QWidget()
        self.nav_row.setFixedHeight(self.NAV_H)
        row = QHBoxLayout(self.nav_row)
        row.setContentsMargins(8, 0, 10, 0)
        row.setSpacing(4)
        self.b_back = FlatButton("back", "", "Back (Alt + Left Arrow)", height=34, mono=True, pad=11)
        self.b_fwd = FlatButton("forward", "", "Forward (Alt + Right Arrow)", height=34, mono=True, pad=11)
        self.b_up = FlatButton("up", "", "Up (Alt + Up Arrow)", height=34, mono=True, pad=11)
        self.b_refresh = FlatButton("refresh", "", "Refresh (F5)", height=34, mono=True, pad=11)
        self.b_back.clicked.connect(lambda: self.tab.go_history(-1))
        self.b_fwd.clicked.connect(lambda: self.tab.go_history(1))
        self.b_up.clicked.connect(self.go_up)
        self.b_refresh.clicked.connect(self.refresh)
        for b, step in ((self.b_back, -1), (self.b_fwd, 1)):
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _, b=b, s=step: self._history_menu(b, s))
        for b in (self.b_back, self.b_fwd, self.b_up, self.b_refresh):
            row.addWidget(b)
        self.address = AddressBar()
        self.address.go.connect(self.go)
        self.address.typed.connect(self.go_typed)
        self.search = SearchBox()
        self.search.search.connect(self._search)
        self.search.cleared.connect(self._search_cleared)
        row.addSpacing(4)
        row.addWidget(self.address, 1)
        row.addSpacing(4)
        row.addWidget(self.search)
        outer.addWidget(self.nav_row)

        self.cmd_row = QWidget()
        self.cmd_row.setFixedHeight(self.CMD_H)
        row = QHBoxLayout(self.cmd_row)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(3)
        B = FlatButton
        self.c_new = B("new", "New", "Create a new item in the current location.", True, height=34)
        self.c_new.attach_menu(self._new_menu)
        self.c_cut = B("cut", "", "Cut (Ctrl + X)", height=34, pad=10)
        self.c_copy = B("copy", "", "Copy (Ctrl + C)", height=34, pad=10)
        self.c_paste = B("paste", "", "Paste (Ctrl + V)", height=34, pad=10)
        self.c_rename = B("rename", "", "Rename (F2)", height=34, pad=10)
        self.c_share = B("share", "", "Share", height=34, pad=10)
        self.c_delete = B("delete", "", "Delete (Delete)", height=34, pad=10)
        for b, fn in ((self.c_cut, self.cut), (self.c_copy, self.copy), (self.c_paste, self.paste), (self.c_rename, self.rename), (self.c_share, self.share), (self.c_delete, self.delete)):
            b.clicked.connect(lambda _=False, fn=fn: fn())
        self.c_sort = B("sort", "Sort", "Sort and group options", True, height=34)
        self.c_sort.attach_menu(self._sort_menu)
        self.c_view = B("view", "View", "Layout and view options", True, height=34)
        self.c_view.attach_menu(self._view_menu)
        self.c_extract = B("extract", "Extract all", "Extract all items in this archive", height=34)
        self.c_extract.clicked.connect(self.extract)
        self.c_wall = B("wallpaper", "Set as background", "Set this picture as your desktop background", height=34)
        self.c_wall.clicked.connect(self.set_background)
        self.c_eject = B("eject", "Eject", "Disconnect this drive", height=34)
        self.c_eject.clicked.connect(lambda: self.eject(self.selected()[0]))
        self.c_empty = B("empty_bin", "Empty Recycle Bin", "Permanently delete everything in the Recycle Bin", height=34)
        self.c_empty.clicked.connect(self.empty_bin)
        self.c_restore = B("restore", "Restore all items", "Move items back to where they were", height=34)
        self.c_restore.clicked.connect(self.restore)
        self.c_more = B("more", "", "See more", height=34, mono=True, pad=10)
        self.c_more.attach_menu(self._more_menu)
        self.c_details = B("pane_details", "Details", "Show or hide the details pane (Alt + Shift + P)", height=34)
        self.c_details.setCheckable(True)
        self.c_details.clicked.connect(lambda: self.toggle_pane("details"))
        self.bars = [Bar() for _ in range(4)]
        for w in (self.c_new, self.bars[0], self.c_cut, self.c_copy, self.c_paste, self.c_rename, self.c_share, self.c_delete, self.bars[1], self.c_sort, self.c_view, self.bars[2],
                  self.c_extract, self.c_wall, self.c_eject, self.c_empty, self.c_restore, self.bars[3], self.c_more):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.c_details)
        outer.addWidget(self.cmd_row)

        mid = QHBoxLayout()
        mid.setContentsMargins(0, 1, 0, 0)
        mid.setSpacing(0)
        self.nav = NavPane()
        self.nav.setFixedWidth(S["nav_width"])
        self.nav.go.connect(self._nav_go)
        self.nav.go_tab.connect(lambda loc: self.add_tab(loc, focus=False))
        self.nav.menu_for.connect(self._nav_menu)
        self.nav.dropped.connect(self._dropped)
        self.grip = Grip(self.nav)
        self.stack = QStackedWidget()
        self.side = SidePane()
        self.side.details.properties.connect(self.properties)
        self.side.details.share.connect(self.share)
        for w in (self.nav, self.grip):
            mid.addWidget(w)
        mid.addWidget(self.stack, 1)
        mid.addWidget(self.side)
        outer.addLayout(mid, 1)
        self.status = StatusBar(self)
        outer.addWidget(self.status)
        self._apply_panes()

    def _apply_panes(self):
        self.nav.setVisible(S["nav_pane"])
        self.grip.setVisible(S["nav_pane"])
        self.status.setVisible(S["status_bar"])
        self.side.sync()
        self.c_details.setChecked(S["side_pane"] == "details")

    def paint_body(self, p, inner):
        x, w, y = inner.x(), inner.width(), inner.y()
        strip = QRectF(x, y, w, TabStrip.H)
        p.fillPath(self.body_path(strip, True, False), self.mica_brush(strip.toRect()))
        y += TabStrip.H
        p.fillRect(QRectF(x, y, w, self.NAV_H), T.navrow)
        y += self.NAV_H
        p.fillRect(QRectF(x, y, w, self.CMD_H), T.command)
        y += self.CMD_H
        p.fillPath(self.body_path(QRectF(x, y, w, inner.y() + inner.height() - y), False, True), T.content)
        p.fillRect(QRectF(x, y, w, 1), T.divider)

    def moveEvent(self, e):
        super().moveEvent(e)
        self.strip.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = self.inner().width()
        self.search.setFixedWidth(max(150, min(280, w // 4)))
        tight = w < 900
        for b in (self.c_sort, self.c_view, self.c_details, self.c_new):
            if b.compact != tight:
                b.compact = tight
                b.updateGeometry()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange:
            big = bool(self.windowState() & Qt.WindowMaximized)
            self.strip.max_b.set_glyph("win_restore" if big else "win_max")
            self.strip.max_b.setToolTip("Restore Down" if big else "Maximize")

    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def closeEvent(self, e):
        if len(windows) == 1 and Jobs.active:
            stop = message(self, "File Explorer", "File operations are still in progress.", "warning", (("Keep working", False, True), ("Stop and close", True, False)),
                           "If you close now, the remaining items won't be processed.")
            if not stop:
                e.ignore()
                return
            for j in list(Jobs.active):
                j.cancel()
                j.wait(8000)
        if not self.isMaximized() and not self.isFullScreen():
            S.put_quiet("geometry", [self.inner().width(), self.inner().height()])
        S.put_quiet("maximized", self.isMaximized())
        S.save()
        if self in windows:
            windows.remove(self)
            for sig, slot in self.links:
                sig.disconnect(slot)
            Jobs.rehome(self, windows[-1] if windows else None)
            for t in self.tabs:
                t.close()
        super().closeEvent(e)

    # ------------------------------------------------------------------ tabs
    @property
    def tab(self):
        return self.tabs[self.at]

    @property
    def view(self):
        return self.tab.view

    def add_tab(self, loc, focus=True, select=()):
        t = Tab(loc, self)
        if select:
            t.select_next = list(select)
        t.located.connect(self._located)
        t.counted.connect(self._counted)
        t.failed.connect(self._load_failed)
        v = t.view
        v.activated.connect(self.activate)
        v.middle_clicked.connect(lambda e: self.add_tab(e.path, focus=False) if e.is_dir and fs.is_path(e.path) else None)
        v.context_menu.connect(self._context)
        v.rename_requested.connect(self._renamed)
        v.dropped.connect(self._dropped)
        v.zoomed.connect(self._zoom)
        v.navigate_back.connect(lambda: self.tab.go_history(-1))
        i = self.at + 1 if self.tabs else 0
        self.tabs.insert(i, t)
        self.stack.addWidget(v)
        if focus or len(self.tabs) == 1:
            self.pick_tab(i)
        else:
            self._sync_strip()
        self._clip()
        return t

    def pick_tab(self, i):
        self.at = i % len(self.tabs)
        self.stack.setCurrentWidget(self.view)
        self.view.setFocus()
        self._located(self.tab)
        self._counted(self.tab)

    def close_tab(self, i=None):
        i = self.at if i is None else i
        if len(self.tabs) == 1:
            self.close()
            return
        t = self.tabs.pop(i)
        self.closed_tabs.append(t.loc)
        self.stack.removeWidget(t.view)
        t.close()
        if i < self.at or self.at >= len(self.tabs):
            self.at -= 1
        self.pick_tab(self.at)

    def _move_tab(self, i, j):
        self.tabs.insert(j, self.tabs.pop(i))
        self.at = j
        self._sync_strip()

    def _tab_command(self, what, i):
        if what == "others" or what == "right":
            keep = self.tabs[i]
            doomed = [t for k, t in enumerate(self.tabs) if (k > i if what == "right" else k != i)]
            for t in doomed:
                self.close_tab(self.tabs.index(t))
            self.pick_tab(self.tabs.index(keep))
        elif what == "duplicate":
            self.at = i
            self.add_tab(self.tabs[i].loc)
        elif what == "detach":
            loc = self.tabs[i].loc
            self.close_tab(i)
            open_window([loc])
        elif what == "reopen":
            self.reopen_tab()

    def reopen_tab(self):
        if self.closed_tabs:
            self.add_tab(self.closed_tabs.pop())

    def _sync_strip(self):
        self.strip.set_tabs([(fs.loc_title(t.loc), fs.loc_icon(t.loc)) for t in self.tabs], self.at)

    # ------------------------------------------------------------- navigation
    def go(self, loc, select=()):
        if loc.startswith("vol:"):
            entry = next((d for d in fs.Drives.entries() if d.path == loc), None)
            if entry:
                self.mount(entry)
            return
        self.tab.navigate(loc, select=select)
        self.view.setFocus()

    def _nav_go(self, loc):
        self.go(loc)

    def go_up(self):
        up = self.tab.parent_loc()
        if up:
            self.go(up)

    def refresh(self):
        fs.Drives._entries = None
        self.nav.rebuild()
        self.tab.refresh()

    def go_typed(self, text):
        names = {t.casefold(): loc for loc, (t, _) in fs.VIRTUAL.items()}
        names.update({label.casefold(): p for p, (label, _) in fs.KNOWN.items()})
        low = text.casefold()
        if low in names:
            return self.go(names[low])
        if low in ("cmd", "terminal", "powershell", "wt", "bash"):
            return self.open_terminal()
        url = urlparse(text)
        if url.scheme == "file":
            text = unquote(url.path)
        elif url.scheme in ("smb", "sftp", "ssh", "ftp", "ftps", "dav", "davs", "nfs", "afp"):
            return self._connect(text)
        elif url.scheme in ("http", "https"):
            Gio.AppInfo.launch_default_for_uri(text, None)
            return
        path = os.path.expandvars(os.path.expanduser(text))
        if not path.startswith("/"):
            path = os.path.join(self.tab.loc if fs.is_path(self.tab.loc) else fs.HOME, path)
        path = os.path.normpath(path)
        if os.path.isdir(path):
            self.go(path)
        elif os.path.exists(path):
            self.open_file(path)
        else:
            message(self, "File Explorer", f"File Explorer can't find “{text}”. Check the spelling and try again.", "error")

    def _history_menu(self, button, step):
        items = self.tab.back if step < 0 else self.tab.fwd
        if not items:
            return
        m = FluentMenu(self)
        for n, (loc, *_) in enumerate(reversed(items[-12:]), 1):
            m.item(fs.loc_title(loc), lambda n=n: self.tab.go_history(step * n), pixmap=art(fs.loc_icon(loc), 16))
        m.open_at(button.mapToGlobal(QPoint(0, button.height() + 2)))

    def _search(self, text, final):
        base = fs.split_search(self.tab.loc)[1] if self.tab.loc.startswith("search:") else self.tab.loc
        self.tab.navigate(fs.make_search(text, base))
        if final:
            self.view.setFocus()

    def _search_cleared(self):
        if self.tab.loc.startswith("search:"):
            keep = self.search.hasFocus()
            self.tab.navigate(fs.split_search(self.tab.loc)[1])
            if keep:
                self.search.setFocus()

    def _located(self, tab):
        self._sync_strip()
        if tab is not self.tabs[self.at]:
            return
        loc = tab.loc
        self.setWindowTitle(f"{fs.loc_title(loc)} - File Explorer")
        self.address.set_location(loc)
        self.nav.set_current(loc)
        q, base = fs.split_search(loc) if loc.startswith("search:") else ("", loc)
        if not (self.search.hasFocus() and q):
            self.search.set_quiet(q)
        self.search.setPlaceholderText(f"Search {fs.loc_title(base)}")
        self.b_back.setEnabled(bool(tab.back))
        self.b_fwd.setEnabled(bool(tab.fwd))
        self.b_up.setEnabled(tab.parent_loc() is not None)
        self._sync_commands()

    def _counted(self, tab):
        if not self.tabs or tab is not self.tabs[self.at]:
            return
        items, n = self.selected(), len(tab.view.flat)
        parts = [f"{n:,} item{'s' * (n != 1)}"]
        if items:
            size = sum(e.size for e in items)
            text = f"{len(items):,} item{'s' * (len(items) != 1)} selected"
            parts.append(text + (f"  {fs.fmt_size(size)}" if not any(e.is_dir for e in items) else ""))
        self.status.show_state(parts, tab.cfg["mode"], tab.configurable())
        self.side.show_items(items, tab.loc, n)
        self._sync_commands()

    def _load_failed(self, tab, loc, error):
        if isinstance(error, PermissionError):
            message(self, fs.loc_title(loc), "You don't currently have permission to access this folder.", "error", detail=loc)
        else:
            message(self, "Location is not available", f"{loc} is unavailable.", "error", detail="If the location is on this PC, make sure the device or drive is connected, and then try again.")

    # ------------------------------------------------------------------- state
    def _setting(self, key):
        if key in ("nav_pane", "status_bar", "side_pane"):
            self._apply_panes()
            self._counted(self.tab)
        elif key in ("show_hidden", "show_ext", "checkboxes", "compact"):
            for t in self.tabs:
                t.refresh() if key == "show_hidden" else t.view.relayout()
        elif key in ("pins", "favorites", "recent", "show_recent"):
            for t in self.tabs:
                if t.loc == "home:":
                    t.refresh()
        elif key == "theme":
            T.set_mode(S["theme"])

    def _drives_changed(self):
        for t in self.tabs:
            if t.loc in ("thispc:", "network:"):
                t.refresh()
            elif fs.is_path(t.loc) and not os.path.isdir(t.loc):
                t.navigate("thispc:")

    def _clip(self):
        paths, cut = Clip.get()
        self.clip_ready = bool(paths)
        for t in self.tabs:
            t.view.cut_paths = set(paths) if cut else set()
            t.view.viewport().update()
        self._sync_commands()

    def _job_finished(self, job):
        for t in self.tabs:
            t.refresh_soon(60)
        if job.kind in ("trash", "restore", "delete"):
            self.nav.rebuild()

    def _sync_commands(self):
        if not self.tabs:
            return
        loc, items = self.tab.loc, self.selected()
        here, bin_ = fs.is_path(loc) or loc.startswith("search:"), loc == "trash:"
        files = bool(items) and all(e.kind == "file" for e in items)
        real = bool(items) and all(e.kind in ("file", "recent", "place") for e in items)
        writable = fs.is_path(loc) and os.access(loc, os.W_OK)
        self.c_new.setEnabled(writable)
        self.c_cut.setEnabled(files)
        self.c_copy.setEnabled(real)
        self.c_paste.setEnabled(writable and getattr(self, "clip_ready", False))
        self.c_rename.setEnabled(files)
        self.c_share.setEnabled(real and all(e.kind != "place" for e in items))
        self.c_delete.setEnabled(files or (bin_ and bool(items)))
        self.c_sort.setEnabled(self.tab.configurable())
        one = items[0] if len(items) == 1 else None
        self.c_extract.setVisible(bool(one and one.kind == "file" and one.name.lower().endswith(fs.EXTRACTABLE)))
        self.c_wall.setVisible(bool(one and here and one.ext in ("jpg", "jpeg", "png", "webp", "bmp")))
        self.c_eject.setVisible(bool(one and one.kind == "drive" and one.extra.get("can_eject")))
        self.c_empty.setVisible(bin_)
        self.c_empty.setEnabled(bin_ and bool(self.view.flat))
        self.c_restore.setVisible(bin_)
        self.c_restore.setEnabled(bin_ and bool(self.view.flat))
        self.c_restore.setText("Restore the selected items" if items else "Restore all items")
        self.c_restore.updateGeometry()
        self.bars[2].setVisible(any(not b.isHidden() for b in (self.c_extract, self.c_wall, self.c_eject, self.c_empty)))
        self.bars[3].setVisible(True)

    def selected(self):
        return self.view.selected() if self.tabs else []

    def selected_paths(self):
        return [e.path for e in self.selected() if fs.is_path(e.path)]

    # ---------------------------------------------------------------- opening
    def activate(self, items):
        folders = [e for e in items if e.is_dir and e.kind != "trash"]
        new_tab = bool(QApplication.keyboardModifiers() & Qt.ControlModifier)
        if any(e.kind == "trash" for e in items):
            return self.properties()
        if len(folders) == 1 and len(items) == 1:
            e = folders[0]
            if e.kind == "drive" and not fs.is_path(e.path):
                self.mount(e)
            elif new_tab:
                self.add_tab(e.path)
            else:
                self.go(e.path)
            return
        if len(items) > 15 and not message(self, "File Explorer", f"Are you sure you want to open {len(items)} items?", "warning", (("Open", True, True), ("Cancel", False, False))):
            return
        for e in folders:
            if fs.is_path(e.path):
                self.add_tab(e.path, focus=False)
        for e in items:
            if not e.is_dir:
                self.open_file(e.path)

    def open_file(self, path):
        if os.path.islink(path) and not os.path.exists(path):
            return message(self, "Missing Shortcut", f"The item “{os.path.basename(path)}” refers to has been moved or deleted, so this shortcut will no longer work.", "error", detail=os.readlink(path))
        try:
            if launch.is_program(path):
                if message(self, "Open File", "Do you want to run this file?", "warning", (("Run", True, True), ("Cancel", False, False)), f"Name: {os.path.basename(path)}\nLocation: {os.path.dirname(path)}\n\nOnly run programs you trust."):
                    launch.run_program(path)
                return
            app = launch.default_app(path)
            if app is None:
                dialogs.open_with(self, path)
            else:
                launch.open_with(app, [path])
            S.add_recent(path)
        except (OSError, GLib.Error) as exc:
            message(self, os.path.basename(path), ops.explain(exc), "error")

    def mount(self, entry):
        vol = entry.extra.get("volume")
        if not vol:
            return
        tab = self.tab
        QApplication.setOverrideCursor(Qt.BusyCursor)

        def done(v, result):
            QApplication.restoreOverrideCursor()
            try:
                v.mount_finish(result)
            except GLib.Error as exc:
                if not exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED) and not exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    message(self, "Location is not available", f"{entry.name} is not accessible.", "error", detail=exc.message)
                return
            fs.Drives._entries = None
            self.nav.rebuild()
            m = v.get_mount()
            path = m.get_root().get_path() if m else None
            if path and tab in self.tabs:
                tab.navigate(path)
        self.mount_op = MountOp(self)
        vol.mount(Gio.MountMountFlags.NONE, self.mount_op, None, done)

    def _connect(self, uri):
        """Connect to a network address and open it."""
        tab, f = self.tab, Gio.File.new_for_uri(uri)

        def done(g, result):
            QApplication.restoreOverrideCursor()
            try:
                g.mount_enclosing_volume_finish(result)
            except GLib.Error as exc:
                if not exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                    if not exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
                        message(self, "Network Error", f"File Explorer can't access {uri}", "error", detail=exc.message)
                    return
            path = f.get_path()
            if path and tab in self.tabs:
                tab.navigate(path)
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.mount_op = MountOp(self)
        f.mount_enclosing_volume(Gio.MountMountFlags.NONE, self.mount_op, None, done)

    def eject(self, entry):
        m = entry.extra.get("mount")
        if not m:
            return
        root = m.get_root().get_path() or "\0"
        for w in windows:
            for t in w.tabs:
                if t.loc == root or t.loc.startswith(root + "/"):
                    t.navigate("thispc:")
        ejecting = m.can_eject()

        def done(mount, result):
            try:
                mount.eject_with_operation_finish(result) if ejecting else mount.unmount_with_operation_finish(result)
                QToolTip.showText(self.mapToGlobal(QPoint(self.width() // 2 - 80, 80)), f"{entry.name} can now be safely removed.", self)
            except GLib.Error as exc:
                message(self, "Problem Ejecting Device", f"{entry.name} is currently in use.", "warning", detail=exc.message)
        self.mount_op = MountOp(self)
        (m.eject_with_operation if ejecting else m.unmount_with_operation)(Gio.MountUnmountFlags.NONE, self.mount_op, None, done)

    def open_terminal(self, path=None):
        folder = path or (self.tab.loc if fs.is_path(self.tab.loc) else fs.HOME)
        if not launch.terminal(folder):
            message(self, "Terminal", "No terminal app was found on this PC.", "error")

    # ------------------------------------------------------------ file commands
    def cut(self):
        items = self.selected()
        if items and all(e.kind == "file" for e in items):
            Clip.put([e.path for e in items], True)

    def copy(self):
        paths = [e.path for e in self.selected() if e.kind in ("file", "recent", "place")]
        if paths:
            Clip.put(paths, False)

    def copy_path(self):
        paths = self.selected_paths() or ([self.tab.loc] if fs.is_path(self.tab.loc) else [])
        if paths:
            QApplication.clipboard().setText("\n".join(f'"{p}"' for p in paths))

    def paste(self, into=None):
        dest = into or self.tab.loc
        paths, cut = Clip.get()
        if not paths or not fs.is_path(dest):
            return

        def done(job):
            if cut and job.moved and Clip.get()[0] == paths:
                QApplication.clipboard().clear()
        self.transfer(paths, dest, cut, done)

    def paste_links(self):
        paths, _ = Clip.get()
        if paths and fs.is_path(self.tab.loc):
            self.make_links(paths, self.tab.loc)

    def transfer(self, paths, dest, move, done=None):
        tab = self.tab

        def finish(job):
            if done:
                done(job)
            if tab in self.tabs and tab.loc == dest:
                tab.select_next = [d for _, d, _ in job.moved if os.path.dirname(d) == dest] + [c for c in job.created if os.path.dirname(c) == dest]
                tab.refresh_soon(10)
        Jobs.start(ops.Job("move" if move else "copy", paths, dest), self, done=finish)

    def make_links(self, paths, dest):
        made = []
        try:
            for p in paths:
                link = os.path.join(dest, ops.unique_name(dest, os.path.basename(p.rstrip("/")) + " - Shortcut", False, "number"))
                os.symlink(p, link)
                made.append(link)
        except OSError as exc:
            message(self, "Create Shortcut", ops.explain(exc), "error")
        self._created(made, "Create Shortcut")

    def _created(self, paths, label, rename=False):
        if paths:
            ops.Undo.push(dict(kind="trash", sources=paths, label=label))
            self.tab.select_next, self.tab.rename_next = paths, rename
            self.tab.refresh()

    def _dropped(self, paths, target, action):
        if target == "trash:":
            self.recycle(paths)
        elif action == Qt.LinkAction:
            self.make_links(paths, target)
        else:
            self.transfer(paths, target, action == Qt.MoveAction)

    def new_item(self, name, directory=False, template=None):
        if not fs.is_path(self.tab.loc):
            return
        try:
            self._created([ops.create(self.tab.loc, name, template, directory)], "New", rename=True)
        except ops.OpError as exc:
            message(self, "Destination Folder Access Denied" if "permission" in str(exc) else "File Explorer", str(exc), "error")

    def new_shortcut(self):
        here = self.tab.loc
        d = FluentDialog("Create Shortcut", self, art("exe", 16), width=460)
        d.text("What item would you like to create a shortcut for?", 16)
        d.text("Type the location of the item:")
        field = TextField()
        field.setPlaceholderText("/home/...")
        d.body.addWidget(field)
        ok = d.button("Finish", accent=True, fn=lambda: d.finish(field.text().strip()))
        ok.setEnabled(False)
        d.button("Cancel")
        field.textChanged.connect(lambda t: ok.setEnabled(os.path.lexists(os.path.expanduser(t.strip())) and t.strip().startswith(("/", "~"))))
        field.returnPressed.connect(ok.click)
        QTimer.singleShot(0, field.setFocus)
        target = d.run()
        if target and self.tab.loc == here:
            self.make_links([os.path.expanduser(target)], here)

    def rename(self):
        self.view.begin_rename()

    def _renamed(self, entry, text, step):
        items = self.selected()
        batch = len(items) > 1 and entry.id in {e.id for e in items} and not step
        pairs, tab = [], self.tab
        try:
            if batch and text.strip() and text.strip() != entry.name:
                stem, _ = ops.split_name(text.strip())
                for n, e in enumerate([entry] + [x for x in items if x is not entry], 1):
                    ext = "" if e.is_dir else ops.split_name(e.name)[1]
                    folder = os.path.dirname(e.path)
                    want = f"{stem} ({n}){ext}"
                    pairs.append((ops.rename(e.path, want if want == e.name else ops.unique_name(folder, want, e.is_dir, "number")), e.path))
            elif not batch:
                old_ext, new_ext = ops.split_name(entry.name)[1].lower(), ops.split_name(text.strip())[1].lower()
                if not entry.is_dir and old_ext and new_ext != old_ext and text.strip():
                    if not message(self, "Rename", "If you change a file name extension, the file might become unusable.", "warning", (("Yes", True, False), ("No", False, True)), "Are you sure you want to change it?"):
                        return
                new = ops.rename(entry.path, text)
                if new != entry.path:
                    pairs.append((new, entry.path))
        except ops.OpError as exc:
            message(self, "Rename File" if not entry.is_dir else "Rename Folder", str(exc), "error")
        real = [(new, old) for new, old in pairs if new != old]
        if real:
            ops.Undo.push(dict(kind="move", pairs=real, label="Rename"))
            self._follow_renames({old: new for new, old in real})
            tab.select_next = [new for new, _ in pairs]
            tab.refresh()
        if step and self.view.flat:
            i = self.view.index.get(entry.id, -1) + step
            if 0 <= i < len(self.view.flat):
                nxt = self.view.flat[i].path
                if real:
                    tab.select_next, tab.rename_next = [nxt], True
                else:
                    self.view.select_only(i)
                    self.view.begin_rename()

    @staticmethod
    def _follow_renames(names):
        """Keep pins, favourites and open tabs pointing at renamed folders."""
        def moved(p):
            for old, new in names.items():
                if p == old or p.startswith(old + "/"):
                    return new + p[len(old):]
            return p
        for key in ("pins", "favorites"):
            fresh = [moved(p) for p in S[key] or []]
            if fresh != S[key]:
                S[key] = fresh
        for w in windows:
            for t in w.tabs:
                if fs.is_path(t.loc) and moved(t.loc) != t.loc:
                    t.navigate(moved(t.loc), history=False)

    def delete(self, forever=False):
        items = self.selected()
        if not items:
            return
        if self.tab.loc == "trash:":
            return self._delete_forever(items, True)
        items = [e for e in items if e.kind == "file"]
        if not items:
            return
        if forever:
            return self._delete_forever(items, False)
        if S["confirm_trash"]:
            what = f"this {'folder' if items[0].is_dir else 'file'}" if len(items) == 1 else f"these {len(items)} items"
            if not message(self, "Delete File" if len(items) == 1 else "Delete Multiple Items", f"Are you sure you want to move {what} to the Recycle Bin?", "delete", (("Yes", True, True), ("No", False, False)),
                           items[0].name if len(items) == 1 else ""):
                return
        self.recycle([e.path for e in items])

    def recycle(self, paths):
        Jobs.start(ops.Job("trash", paths), self)

    def _delete_forever(self, items, from_trash):
        one = len(items) == 1
        text = f"Are you sure you want to permanently delete this {'folder' if items[0].is_dir else 'file'}?" if one else f"Are you sure you want to permanently delete these {len(items)} items?"
        if message(self, "Delete File" if one else "Delete Multiple Items", text, "warning", (("Yes", True, False), ("No", False, True)), items[0].name if one else "They can't be recovered."):
            Jobs.start(ops.Job("delete", [e.path for e in items], options={"from_trash": from_trash}), self)

    def empty_bin(self):
        items = fs.list_trash()
        if items and message(self, "Empty Recycle Bin", f"Are you sure you want to permanently delete {'this item' if len(items) == 1 else f'all {len(items)} items'}?", "warning", (("Yes", True, False), ("No", False, True)), "They can't be recovered."):
            Jobs.start(ops.Job("delete", [e.path for e in items], options={"from_trash": True}), self)

    def restore(self):
        items = self.selected() or list(self.view.flat)
        pairs = [(e.path, e.extra["origin"]) for e in items if e.extra.get("origin")]
        if pairs:
            Jobs.start(ops.Job("restore", pairs=pairs), self, record=False)

    def share(self):
        paths = self.selected_paths()
        if paths:
            dialogs.share(self, paths)

    def compress(self, fmt="zip"):
        items = [e for e in self.selected() if e.kind == "file"]
        if not items:
            return
        folder = os.path.dirname(items[0].path)
        base = items[0].name if items[0].is_dir else ops.split_name(items[0].name)[0]
        dest = os.path.join(folder, ops.unique_name(folder, f"{base}.{fmt}", False, "number"))
        tab = self.tab

        def done(job):
            if job.created and tab in self.tabs and tab.loc == folder:
                tab.select_next, tab.rename_next = [dest], True
                tab.refresh()
        Jobs.start(ops.Job("compress", [e.path for e in items], dest, options={"format": fmt}), self, done=done)

    def extract(self):
        items = self.selected()
        if not items:
            return
        path = items[0].path
        answer = dialogs.ask_extract(self, path)
        if answer:
            dest, show = answer
            Jobs.start(ops.Job("extract", [path], dest), self, done=lambda job: self.add_tab(dest) if show and job.created and not job.failed else None)

    def set_background(self):
        try:
            launch.set_wallpaper(self.selected_paths()[0])
        except (GLib.Error, IndexError) as exc:
            message(self, "Set as background", str(exc), "error")

    def properties(self, entries=None):
        items = entries or self.selected()
        if not items:
            loc = self.tab.loc
            e = fs.Drives.for_mount(loc) or (fs.make_entry(loc) if fs.is_path(loc) else None)
            if not e:
                return
            items = [e]
        try:
            d = dialogs.PropertiesDialog(items, self)
        except OSError as exc:
            message(self, "Properties", ops.explain(exc), "error")
            return
        d.renamed.connect(lambda old, new: (ops.Undo.push(dict(kind="move", pairs=[(new, old)], label="Rename")), self._follow_renames({old: new}), self.tab.refresh()))
        d.finished.connect(lambda _: self.tab.refresh_soon(50))
        d.open()

    def options(self):
        dialogs.OptionsDialog(self).open()

    # ------------------------------------------------------------- pins and panes
    def pin(self, path):
        S["pins"] = [p for p in S["pins"] if p != path] if path in S["pins"] else S["pins"] + [path]

    def favorite(self, path):
        S["favorites"] = [p for p in S["favorites"] if p != path] if path in S["favorites"] else [path] + S["favorites"]

    def toggle_pane(self, kind):
        S["side_pane"] = "" if S["side_pane"] == kind else kind

    def _zoom(self, step):
        if self.tab.configurable() and self.tab.cfg["mode"] in MODE_ORDER:
            i = MODE_ORDER.index(self.tab.cfg["mode"]) - step
            if 0 <= i < len(MODE_ORDER):
                self.tab.configure(mode=MODE_ORDER[i])

    # ---------------------------------------------------------------------- menus
    def _new_menu(self, m=None):
        m = m or FluentMenu(self)
        m.item("Folder", lambda: self.new_item("New folder", True), pixmap=art("folder", 16), shortcut="Ctrl+Shift+N")
        m.item("Shortcut", self.new_shortcut, "shortcut")
        m.addSeparator()
        m.item("Text Document", lambda: self.new_item("New Text Document.txt"), pixmap=art("text", 16))
        folder = fs.GLib.get_user_special_dir(fs.GLib.UserDirectory.DIRECTORY_TEMPLATES)
        if folder and os.path.realpath(folder) != os.path.realpath(fs.HOME) and os.path.isdir(folder):
            for e in fs.sort_entries([x for x in fs.list_dir(folder) if not x.is_dir and not x.hidden], "name", False)[:20]:
                m.item(ops.split_name(e.name)[0], lambda e=e: self.new_item(e.name, template=e.path), pixmap=art(e.icon, 16))
        return m

    def _sort_menu(self, m=None):
        m, cfg = m or FluentMenu(self), self.tab.cfg
        special = [("origin", "Original location"), ("deleted", "Date deleted")] if self.tab.loc == "trash:" else []
        for key, text in special + SORTS:
            m.item(text, lambda k=key: self.tab.configure(sort=k), mark="bullet", checked=cfg["sort"] == key)
        m.addSeparator()
        m.item("Ascending", lambda: self.tab.configure(desc=False), mark="bullet", checked=not cfg["desc"])
        m.item("Descending", lambda: self.tab.configure(desc=True), mark="bullet", checked=cfg["desc"])
        m.addSeparator()
        self._group_menu(m.sub("Group by", "group"))
        return m

    def _group_menu(self, g):
        cfg = self.tab.cfg
        g.item("(None)", lambda: self.tab.configure(group=""), mark="bullet", checked=not cfg["group"])
        g.addSeparator()
        for key, text in ([("deleted", "Date deleted")] if self.tab.loc == "trash:" else []) + [("month", "Month")] * (self.tab.loc == "gallery:") + SORTS:
            g.item(text, lambda k=key: self.tab.configure(group=k), mark="bullet", checked=cfg["group"] == key)
        return g

    def _view_menu(self, m=None, full=True):
        m, cfg, on = m or FluentMenu(self), self.tab.cfg, self.tab.configurable()
        for n, (mode, text, icon) in enumerate(MODES, 1):
            m.item(text, lambda k=mode: self.tab.configure(mode=k), icon, f"Ctrl+Shift+{n}" if full else "", on, "bullet", on and cfg["mode"] == mode)
        if full:
            m.addSeparator()
            m.item("Details pane", lambda: self.toggle_pane("details"), "pane_details", "Alt+Shift+P", mark="check", checked=S["side_pane"] == "details")
            m.item("Preview pane", lambda: self.toggle_pane("preview"), "pane_preview", "Alt+P", mark="check", checked=S["side_pane"] == "preview")
            m.addSeparator()
            s = m.sub("Show", "eye")
            for key, text, icon in (("nav_pane", "Navigation pane", "pane_nav"), ("compact", "Compact view", "v_list"), ("checkboxes", "Item check boxes", "select_all"),
                                    ("show_ext", "File name extensions", "document"), ("show_hidden", "Hidden items", "eye")):
                s.item(text, lambda k=key: S.__setitem__(k, not S[k]), icon, "Ctrl+H" if key == "show_hidden" else "", mark="check", checked=S[key])
        return m

    def _undo_items(self, m):
        U = ops.Undo
        m.item(f"Undo {U.undo[-1]['label']}" if U.undo else "Undo", lambda: Jobs.undo(self), "undo", "Ctrl+Z", bool(U.undo))
        m.item(f"Redo {U.redo[-1]['label']}" if U.redo else "Redo", lambda: Jobs.undo(self, True), "redo", "Ctrl+Y", bool(U.redo))

    def _more_menu(self):
        m, items, v = FluentMenu(self), self.selected(), self.view
        self._undo_items(m)
        m.addSeparator()
        path = items[0].path if len(items) == 1 and items[0].is_dir else self.tab.loc
        if fs.is_path(path):
            m.item("Unpin from Quick access" if path in S["pins"] else "Pin to Quick access", lambda: self.pin(path), "unpin" if path in S["pins"] else "pin")
        if any(e.kind == "file" for e in items):
            m.item("Compress to ZIP file", self.compress, "zip")
        m.item("Copy path", self.copy_path, "copy_path", "Ctrl+Shift+C", bool(items) or fs.is_path(self.tab.loc))
        m.addSeparator()
        m.item("Select all", v.select_all, "select_all", "Ctrl+A")
        m.item("Select none", v.select_none, "select_none")
        m.item("Invert selection", v.select_invert, "select_invert")
        m.addSeparator()
        m.item("Properties", self.properties, "wrench", "Alt+Enter", bool(items) or fs.is_path(self.tab.loc))
        m.item("Options", self.options, "gear")
        return m

    def _context(self, pos, on_item):
        items = self.selected()
        m = self._item_menu(items) if on_item and items else self._blank_menu()
        m.open_at(pos)

    def _open_with_menu(self, m, path):
        sub = m.sub("Open with", "open_with")
        for app in launch.apps_for(path)[:8]:
            icon = launch.app_icon_name(app)
            from .icons import theme_icon
            sub.item(app.get_display_name(), lambda a=app: self._open_in(a, path), pixmap=(theme_icon(icon, 16, 2.0) if icon else None) or art("app", 16))
        sub.addSeparator()
        sub.item("Choose another app", lambda: dialogs.open_with(self, path))

    def _open_in(self, app, path):
        try:
            launch.open_with(app, [path])
            S.add_recent(path)
        except GLib.Error as exc:
            message(self, "Open with", exc.message, "error")

    def _item_menu(self, items):
        m, one = FluentMenu(self), items[0] if len(items) == 1 else None
        kind, paths = items[0].kind, [e.path for e in items]
        if kind == "trash":
            m.item("Restore", self.restore, "restore")
            m.addSeparator()
            m.item("Delete", self.delete, "delete", "Del")
            m.addSeparator()
            m.item("Properties", self.properties, "wrench", "Alt+Enter")
            return m
        if kind == "drive":
            e, live = one or items[0], fs.is_path(items[0].path)
            m.item("Open", lambda: self.activate([e]), "open", "Enter")
            m.item("Open in new tab", lambda: self.add_tab(e.path), "tab_new", enabled=live)
            m.item("Open in new window", lambda: open_window([e.path]), "window_new", enabled=live)
            m.addSeparator()
            if e.extra.get("can_eject"):
                m.item("Eject", lambda: self.eject(e), "eject")
            m.item("Open in Terminal", lambda: self.open_terminal(e.path), "terminal", enabled=live)
            m.addSeparator()
            m.item("Properties", self.properties, "wrench", "Alt+Enter")
            return m
        files = all(e.kind == "file" for e in items)
        m.icon_row([("cut", "Cut (Ctrl+X)", self.cut, files), ("copy", "Copy (Ctrl+C)", self.copy, True), ("paste", "Paste (Ctrl+V)", lambda: self.paste(paths[0]), bool(one and one.is_dir and self.clip_ready)),
                    ("rename", "Rename (F2)", self.rename, files), ("share", "Share", self.share, True), ("delete", "Delete (Del)", self.delete, files)])
        m.item("Open", lambda: self.activate(items), "open", "Enter")
        if one and one.is_dir:
            m.item("Open in new tab", lambda: self.add_tab(one.path), "tab_new")
            m.item("Open in new window", lambda: open_window([one.path]), "window_new")
            m.item("Unpin from Quick access" if one.path in S["pins"] else "Pin to Quick access", lambda: self.pin(one.path), "unpin" if one.path in S["pins"] else "pin")
        elif one:
            self._open_with_menu(m, one.path)
            fav = one.path in S["favorites"]
            m.item("Remove from Favorites" if fav else "Add to Favorites", lambda: self.favorite(one.path), "star_fill" if fav else "star")
            if one.ext in ("jpg", "jpeg", "png", "webp", "bmp"):
                m.item("Set as desktop background", self.set_background, "wallpaper")
            if one.name.lower().endswith(fs.EXTRACTABLE) and one.kind == "file":
                m.item("Extract All...", self.extract, "extract")
        if one and (one.kind == "recent" or self.tab.loc.startswith("search:") or self.tab.loc == "gallery:"):
            m.item("Open file location", lambda: self.go(os.path.dirname(one.path), [one.path]), "folder")
        if files:
            z = m.sub("Compress to...", "zip")
            z.item("ZIP File", lambda: self.compress("zip"))
            z.item("TAR File", lambda: self.compress("tar"))
            z.item("TAR.GZ File", lambda: self.compress("tar.gz"))
        m.item("Copy as path", self.copy_path, "copy_path", "Ctrl+Shift+C")
        if files and fs.is_path(self.tab.loc):
            m.item("Create shortcut", lambda: self.make_links(paths, self.tab.loc), "shortcut")
        if one and one.kind == "recent" and any(r[0] == one.path for r in S["recent"]):
            m.item("Remove from Recent", lambda: S.__setitem__("recent", [r for r in S["recent"] if r[0] != one.path]), "close")
        m.item("Properties", self.properties, "wrench", "Alt+Enter")
        if one and one.is_dir:
            m.addSeparator()
            m.item("Open in Terminal", lambda: self.open_terminal(one.path), "terminal")
        return m

    def _blank_menu(self):
        m, loc = FluentMenu(self), self.tab.loc
        on, folder = self.tab.configurable(), fs.is_path(loc)
        self._view_menu(m.sub("View", "view"), False)
        if on:
            self._sort_menu(m.sub("Sort by", "sort"))
            self._group_menu(m.sub("Group by", "group"))
        m.item("Refresh", self.refresh, "refresh", "F5")
        m.addSeparator()
        if folder:
            m.item("Paste", self.paste, "paste", "Ctrl+V", self.clip_ready)
            m.item("Paste shortcut", self.paste_links, "shortcut", enabled=self.clip_ready)
        self._undo_items(m)
        m.addSeparator()
        if folder:
            self._new_menu(m.sub("New", "new", os.access(loc, os.W_OK)))
            m.addSeparator()
            m.item("Properties", self.properties, "wrench", "Alt+Enter")
            m.addSeparator()
            m.item("Open in Terminal", self.open_terminal, "terminal")
        elif loc == "trash:":
            m.item("Empty Recycle Bin", self.empty_bin, "empty_bin", enabled=bool(self.view.flat))
        else:
            m.item("Options", self.options, "gear")
        return m

    def _nav_menu(self, row, pos):
        m, path = FluentMenu(self), row.loc
        if row.drive is not None:
            e = row.drive
            m.item("Open", lambda: self.go(path), "open")
            if fs.is_path(path):
                m.item("Open in new tab", lambda: self.add_tab(path), "tab_new")
            if e.extra.get("can_eject"):
                m.item("Eject", lambda: self.eject(e), "eject")
            m.addSeparator()
            m.item("Properties", lambda: self.properties([e]), "wrench")
            return m.open_at(pos)
        m.item("Open in new tab", lambda: self.add_tab(path), "tab_new")
        m.item("Open in new window", lambda: open_window([path]), "window_new")
        if fs.is_path(path):
            m.item("Unpin from Quick access" if path in S["pins"] else "Pin to Quick access", lambda: self.pin(path), "unpin" if path in S["pins"] else "pin")
            m.item("Open in Terminal", lambda: self.open_terminal(path), "terminal")
            m.addSeparator()
            m.item("Properties", lambda: self.properties([fs.make_entry(path)]), "wrench")
        elif path == "trash:":
            m.addSeparator()
            m.item("Empty Recycle Bin", self.empty_bin, "empty_bin", enabled=fs.trash_has_items())
        m.open_at(pos)

    # ------------------------------------------------------------------ shortcuts
    def _shortcuts(self):
        def key(seq, fn):
            QShortcut(QKeySequence(seq), self, activated=fn)

        def files(fn):
            """File commands must not fire while the user is typing in a box."""
            return lambda: None if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit)) else fn()
        for seq, fn in {
            "Ctrl+C": files(self.copy), "Ctrl+X": files(self.cut), "Ctrl+V": files(self.paste), "Ctrl+Z": files(lambda: Jobs.undo(self)), "Ctrl+Y": files(lambda: Jobs.undo(self, True)),
            "Ctrl+A": files(lambda: self.view.select_all()), "F2": files(self.rename), "Delete": files(self.delete), "Ctrl+D": files(self.delete), "Shift+Delete": files(lambda: self.delete(True)),
            "Ctrl+Shift+N": lambda: self.new_item("New folder", True), "Ctrl+Shift+C": self.copy_path, "Alt+Return": self.properties, "Alt+Enter": self.properties,
            "Ctrl+T": lambda: self.add_tab(S["start"]), "Ctrl+W": self.close_tab, "Ctrl+Shift+T": self.reopen_tab, "Ctrl+N": lambda: open_window([self.tab.loc]),
            "Ctrl+Tab": lambda: self.pick_tab(self.at + 1), "Ctrl+Shift+Tab": lambda: self.pick_tab(self.at - 1),
            "Alt+Left": lambda: self.tab.go_history(-1), "Alt+Right": lambda: self.tab.go_history(1), "Alt+Up": self.go_up, "F5": self.refresh, "Ctrl+R": self.refresh,
            "Alt+D": self.address.start_edit, "Ctrl+L": self.address.start_edit, "F4": self.address.start_edit,
            "Ctrl+F": self.search.setFocus, "Ctrl+E": self.search.setFocus, "F3": self.search.setFocus,
            "Alt+P": lambda: self.toggle_pane("preview"), "Alt+Shift+P": lambda: self.toggle_pane("details"), "Ctrl+H": lambda: S.__setitem__("show_hidden", not S["show_hidden"]),
            "F11": lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(),
        }.items():
            key(seq, fn)
        for n, (mode, *_) in enumerate(MODES, 1):
            key(f"Ctrl+Shift+{n}", lambda m=mode: self.tab.configure(mode=m))
        for n in range(1, 10):
            key(f"Ctrl+{n}", lambda n=n: self.pick_tab(min(n - 1, len(self.tabs) - 1) if n < 9 else len(self.tabs) - 1))

    def mousePressEvent(self, e):
        if e.button() in (Qt.BackButton, Qt.ForwardButton):
            self.tab.go_history(-1 if e.button() == Qt.BackButton else 1)
        else:
            super().mousePressEvent(e)

    def sizeHint(self):
        return QSize(1130, 660)


def open_window(locations=(), select=()):
    w = ExplorerWindow(locations, select)
    w.show()
    w.raise_()
    w.activateWindow()
    return w


