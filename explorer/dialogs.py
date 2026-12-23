"""Progress, conflict, error, properties, options, open-with, share and extract dialogs."""
import grp
import os
import pwd
import shutil
import stat
import time

from PyQt5.QtCore import QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QImageReader, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (QAbstractButton, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                             QStackedWidget, QVBoxLayout, QWidget)

from . import fs, launch, ops
from .icons import art, glyph, theme_icon
from .settings import S
from .theme import T
from .thumbs import Thumbs, draw_entry
from .widgets import (Check, DropButton, FlatButton, FluentDialog, FluentScrollBar, PushButton, Radio, TextField, elide,
                      message, rounded)


def plural(n, word="item"):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def divider():
    w = QWidget()
    w.setFixedHeight(1)
    w.paintEvent = lambda _: QPainter(w).fillRect(w.rect(), T.divider)
    return w


def scroller(host):
    a = QScrollArea()
    a.setWidgetResizable(True)
    a.setFrameShape(a.NoFrame)
    a.setVerticalScrollBar(FluentScrollBar(Qt.Vertical))
    a.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    a.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
    a.setWidget(host)
    return a


# --------------------------------------------------------------------- progress
class Graph(QWidget):
    """Progress bar; expands into the Windows transfer-speed graph."""

    def __init__(self):
        super().__init__()
        self.fraction, self.points, self.speed, self.open = 0.0, [], 0, False
        self.setFixedHeight(18)

    def expand(self, on):
        self.open = on
        self.setFixedHeight(92 if on else 18)

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        if not self.open:
            rounded(p, QRectF(0, 7, w, 4), 2, T.bar_track)
            if self.fraction > 0:
                rounded(p, QRectF(0, 7, max(4, w * self.fraction), 4), 2, T.accent)
            return
        rounded(p, self.rect(), 2, T.field, T.stroke)
        p.setRenderHint(QPainter.Antialiasing)
        x_now = w * self.fraction
        p.fillRect(QRectF(1, 1, max(0, x_now - 1), h - 2), QColor(6, 176, 37, 60))
        p.setPen(QPen(T.divider, 1))
        for i in range(1, 8):
            p.drawLine(QPointF(w * i / 8, 1), QPointF(w * i / 8, h - 1))
        for i in range(1, 4):
            p.drawLine(QPointF(1, h * i / 4), QPointF(w - 1, h * i / 4))
        if len(self.points) > 1:
            top = max(s for _, s in self.points) * 1.35 or 1
            pts = [QPointF(f * w, h - 1 - (h - 4) * s / top) for f, s in self.points]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(6, 176, 37, 150))
            p.drawPolygon(QPolygonF([QPointF(pts[0].x(), h - 1)] + pts + [QPointF(pts[-1].x(), h - 1)]))
            y = h - 1 - (h - 4) * self.speed / top
            p.setPen(QPen(T.text, 1))
            p.drawLine(QPointF(1, y), QPointF(w - 1, y))
            p.setFont(T.font(11))
            p.drawText(QRectF(0, y - 18 if y > 22 else y + 2, w - 6, 16), Qt.AlignRight, f"Speed: {fs.fmt_size(int(self.speed))}/s")


class ProgressDialog(FluentDialog):
    def __init__(self, job, parent):
        super().__init__("0% complete", parent, art("folder_full", 16), width=450, footer=False, modal=False)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.job, self.samples = job, []
        self.asking = False
        self.line = self.text("", colour="text2")
        self.line.setWordWrap(False)
        row = QHBoxLayout()
        self.big = QLabel("Calculating...")
        self.big.setFont(T.font(17))
        row.addWidget(self.big, 1)
        self.pause = FlatButton("pause", "", "Pause", mono=True)
        self.stop = FlatButton("close", "", "Cancel", mono=True)
        self.pause.clicked.connect(self._pause)
        self.stop.clicked.connect(self.reject)
        row.addWidget(self.pause)
        row.addWidget(self.stop)
        self.body.addLayout(row)
        self.graph = Graph()
        self.body.addWidget(self.graph)
        self.info = self.text("", colour="text2")
        self.info.hide()
        self.more = FlatButton("chev_down", "More details", size=10, height=28, mono=True)
        self.more.clicked.connect(self._toggle)
        self.body.addWidget(self.more)
        self.timer = QTimer(self, interval=120, timeout=self.refresh)
        self.timer.start()

    def _toggle(self):
        on = not self.graph.open
        self.graph.expand(on)
        self.info.setVisible(on)
        self.more.setText("Fewer details" if on else "More details")
        self.more.set_glyph("chev_up" if on else "chev_down")
        self.more.updateGeometry()
        self.setMinimumHeight(0)
        QTimer.singleShot(0, self.adjustSize)

    def _pause(self):
        self.job.toggle_pause()
        self.pause.set_glyph("play" if self.job.paused else "pause")
        self.pause.setToolTip("Resume" if self.job.paused else "Pause")
        self.refresh()

    def reject(self):
        self.job.cancel()
        self.big.setText("Canceling...")

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)

    def refresh(self):
        j, now = self.job, time.monotonic()
        by_size = j.total_bytes > 0 and j.kind in ("copy", "move", "compress", "extract", "restore")
        f = j.done_bytes / j.total_bytes if by_size else j.done_items / max(1, j.total_items)
        f = max(0.0, min(1.0, f))
        self.samples.append((now, j.done_bytes if by_size else j.done_items))
        self.samples = [s for s in self.samples if now - s[0] < 3]
        t0, b0 = self.samples[0]
        speed = (self.samples[-1][1] - b0) / (now - t0) if now - t0 > .3 else 0
        g = self.graph
        g.fraction, g.speed = f, speed
        if by_size and not j.paused and (not g.points or f - g.points[-1][0] > .002):
            g.points.append((f, speed))
        g.update()
        pct = int(f * 100)
        state = "Paused" if j.paused else f"{pct}% complete"
        if not j.cancelled:
            self.big.setText(state)
        self.setWindowTitle(state)
        self.title_bar.label.setText(state)
        names = [os.path.dirname(p.rstrip("/")) for p in (j.sources or [a for a, _ in j.pairs or []])]
        origin = fs.loc_title(names[0]) if names and names[0] else ""
        dest = j.dest if j.kind != "compress" else os.path.dirname(j.dest)
        where = f" from {origin}" + (f" to {fs.loc_title(dest)}" if dest else "")
        self.line.setText(elide(T.font(), f"{ops.Job.TITLES[j.kind]} {plural(max(j.total_items, 1))}{where}", 400))
        left = ""
        if by_size and speed > 0:
            secs = int((j.total_bytes - j.done_bytes) / speed)
            left = "Calculating..." if now - j.started_at < 2 else f"About {plural(secs // 60 + 1, 'minute')}" if secs > 60 else f"About {plural(max(5, -(-secs // 5) * 5), 'second')}"
        rest = f" ({fs.fmt_size(max(0, j.total_bytes - j.done_bytes))})" if by_size else ""
        self.info.setText(f"Name: {elide(T.font(), os.path.basename(j.current), 360, Qt.ElideMiddle)}\nTime remaining: {left or 'Calculating...'}\n"
                          f"Items remaining: {max(0, j.total_items - j.done_items):,}{rest}")


# -------------------------------------------------------------------- questions
class ChoiceRow(QAbstractButton):
    def __init__(self, icon, text, sub="", pixmap=None):
        super().__init__()
        self.icon, self.sub, self.pixmap, self.picked = icon, sub, pixmap, False
        self.setText(text)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedHeight(52 if sub else 44)

    def sizeHint(self):
        return QSize(300, self.height())

    def paintEvent(self, _):
        p, dpr = QPainter(self), self.devicePixelRatioF()
        if self.isDown() or self.picked:
            rounded(p, self.rect(), 4, T.item_sel, T.accent if self.picked else None)
        elif self.underMouse() or self.hasFocus():
            rounded(p, self.rect(), 4, T.subtle_hover)
        if self.pixmap:
            p.drawPixmap(12, (self.height() - 24) // 2, self.pixmap)
        elif self.icon:
            p.drawPixmap(14, (self.height() - 20) // 2, glyph(self.icon, 20, T.accent, dpr, True))
        x, w = 48, self.width() - 60
        p.setFont(T.font(13))
        p.setPen(T.text)
        if self.sub:
            p.drawText(QRect(x, 8, w, 18), Qt.AlignVCenter, elide(T.font(13), self.text(), w))
            p.setFont(T.font())
            p.setPen(T.text2)
            p.drawText(QRect(x, 26, w, 18), Qt.AlignVCenter, elide(T.font(), self.sub, w))
        else:
            p.drawText(QRect(x, 0, w, self.height()), Qt.AlignVCenter, elide(T.font(13), self.text(), w))

    def keyPressEvent(self, e):
        self.click() if e.key() in (Qt.Key_Return, Qt.Key_Enter) else super().keyPressEvent(e)


def ask_conflict(parent, q):
    """Returns {destination path: 'replace' | 'skip' | 'both'} or 'cancel'."""
    conflicts, job = q["conflicts"], q["job"]
    n = len(conflicts)
    d = FluentDialog("Replace or Skip Files", parent, art("folder_full", 16), width=440, footer=False)
    src, dst = conflicts[0]
    d.text(f"{'Moving' if q['move'] else 'Copying'} {plural(max(len(job.sources) or len(job.pairs or []), 1))} from {fs.loc_title(os.path.dirname(src))} to {fs.loc_title(os.path.dirname(dst))}", colour="text2")
    d.text(f"The destination already has a file named “{os.path.basename(dst)}”" if n == 1 else f"The destination has {n:,} files with the same names", 16)
    d.body.addSpacing(4)
    for icon, text, value in (("check", "Replace the file in the destination" if n == 1 else "Replace the files in the destination", "replace"),
                              ("skip", "Skip this file" if n == 1 else "Skip these files", "skip"),
                              ("compare", "Compare info for both files" if n == 1 else "Let me decide for each file", "decide")):
        b = ChoiceRow(icon, text)
        b.clicked.connect(lambda _=False, v=value: d.finish(v))
        d.body.addWidget(b)
    answer = d.run()
    if answer is None:
        return "cancel"
    if answer != "decide":
        return {dst: answer for _, dst in conflicts}
    return compare_files(parent, conflicts)


def compare_files(parent, conflicts):
    d = FluentDialog(f"{plural(len(conflicts), 'Total File Conflict')}", parent, art("folder_full", 16), width=600)
    d.text("Which files do you want to keep?", 16)
    d.text("If you select both versions, the copied file will have a number added to its name.", colour="text2")
    host, rows = QWidget(), []
    grid = QGridLayout(host)
    grid.setContentsMargins(0, 4, 8, 4)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(6)
    heads = []
    for col, path in enumerate((conflicts[0][0], conflicts[0][1])):
        c = Check(f"Files {'from' if col == 0 else 'already in'} {fs.loc_title(os.path.dirname(path))}")
        c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        heads.append(c)
        grid.addWidget(c, 0, col)
    r = 1
    for src, dst in conflicts[:400]:
        lab = QLabel(os.path.basename(dst))
        lab.setTextFormat(Qt.PlainText)
        lab.setFont(T.font(12, QFont.DemiBold))
        grid.addWidget(lab, r, 0, 1, 2)
        a, b = fs.make_entry(src), fs.make_entry(dst)
        pair = []
        for col, (e, other) in enumerate(((a, b), (b, a))):
            box = FileCard(e, other)
            pair.append(box)
            grid.addWidget(box, r + 1, col)
        rows.append((dst, pair))
        r += 2
    for col, h in enumerate(heads):
        h.toggled.connect(lambda on, col=col: [pair[col].check.setChecked(on) for _, pair in rows])
    d.body.addWidget(scroller(host), 1)
    host.setMinimumWidth(560)
    d.body.itemAt(d.body.count() - 1).widget().setMinimumHeight(min(420, 100 + 104 * len(conflicts)))

    def finish():
        out = {dst: "skip" for _, dst in conflicts}
        for dst, (a, b) in rows:
            out[dst] = "both" if a.check.isChecked() and b.check.isChecked() else "replace" if a.check.isChecked() else "skip"
        d.finish(out)
    d.button("Continue", accent=True, fn=finish)
    d.button("Cancel", "cancel")
    return d.run() or "cancel"


class FileCard(QWidget):
    def __init__(self, e, other):
        super().__init__()
        self.e, self.other = e, other
        self.setFixedHeight(66)
        self.check = Check("", self)
        self.check.setGeometry(4, 20, 26, 26)
        self.check.toggled.connect(self.update)
        Thumbs.ready.connect(self.update)

    def mousePressEvent(self, _):
        self.check.toggle()

    def paintEvent(self, _):
        p, e, o = QPainter(self), self.e, self.other
        rounded(p, self.rect(), 4, T.item_sel if self.check.isChecked() else T.control, T.stroke)
        if not e:
            return
        draw_entry(p, e, QRect(36, 9, 48, 48), self.devicePixelRatioF())
        for y, text, bold in ((14, fs.fmt_date(e.mtime), o and e.mtime > o.mtime), (34, "File folder" if e.is_dir else fs.fmt_size(e.size), o and e.size > o.size)):
            p.setFont(T.font(12, QFont.Bold if bold else QFont.Normal))
            p.setPen(T.text)
            p.drawText(QRect(94, y, self.width() - 98, 18), Qt.AlignVCenter, text)


def ask_error(parent, q):
    verb = {"copy": "copy", "move": "move", "delete": "delete", "trash": "delete", "extract": "extract", "compress": "compress", "restore": "restore"}[q["job"].kind]
    folder = os.path.isdir(q["path"]) and not os.path.islink(q["path"])
    d = FluentDialog("Folder Access Denied" if "permission" in q["message"] and folder else "File Access Denied" if "permission" in q["message"] else "Action can't be completed",
                     parent, art("folder_full", 16), width=440)
    d.text(f"Can't {verb} this {'folder' if folder else 'file'}. {q['message']}", 14)
    row = QHBoxLayout()
    row.setSpacing(12)
    e = fs.make_entry(q["path"])
    pic = QLabel()
    pic.setPixmap(art(e.icon if e else "file", 40))
    row.addWidget(pic)
    lab = QLabel(elide(T.font(), os.path.basename(q["path"]), 330, Qt.ElideMiddle) + (f"\n{e.type}" + (f"\nSize: {fs.fmt_size(e.size)}" if not e.is_dir else "") if e else ""))
    lab.setTextFormat(Qt.PlainText)
    lab.setFont(T.font())
    row.addWidget(lab, 1)
    d.body.addLayout(row)
    every = Check("Do this for all current items")
    d.body.addWidget(every)
    d.button("Try Again", "retry", True)
    d.button("Skip", fn=lambda: d.finish("skip_all" if every.isChecked() else "skip"))
    d.button("Cancel", "cancel")
    return d.run() or "cancel"


def ask_no_trash(parent, q):
    ok = message(parent, "Delete File", f"Are you sure you want to permanently delete “{os.path.basename(q['path'])}”?", "warning",
                 (("Yes", True, False), ("No", False, True)), "This location doesn't have a Recycle Bin, so the item can't be recovered.")
    return "delete" if ok else "skip"


# ------------------------------------------------------------------- properties
class Measure(QThread):
    result = pyqtSignal(object)

    def __init__(self, paths, parent):
        super().__init__(parent)
        self.paths, self.stop = paths, False

    def run(self):
        size = disk = files = dirs = 0
        last, todo, seen = time.monotonic(), list(self.paths), set()
        top = set(self.paths)
        while todo and not self.stop:
            path = todo.pop()
            try:
                st = os.lstat(path)
                if stat.S_ISDIR(st.st_mode):
                    dirs += path not in top
                    todo.extend(d.path for d in os.scandir(path))
                else:
                    files += 1
                    size += st.st_size
            except OSError:
                continue
            if (st.st_dev, st.st_ino) not in seen:
                seen.add((st.st_dev, st.st_ino)) if st.st_nlink > 1 else None
                disk += st.st_blocks * 512
            if time.monotonic() - last > .15:
                last = time.monotonic()
                self.result.emit((size, disk, files, dirs, False))
        if not self.stop:
            self.result.emit((size, disk, files, dirs, True))


class TabRow(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, names):
        super().__init__()
        self.names, self.at, self.hover = names, 0, -1
        self.setFixedHeight(36)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)

    def _spans(self):
        x = 0
        for n in self.names:
            w = T_width(n) + 26
            yield x, w
            x += w

    def paintEvent(self, _):
        p = QPainter(self)
        for i, (x, w) in enumerate(self._spans()):
            if i == self.hover and i != self.at:
                rounded(p, QRect(x, 2, w - 2, 30), 4, T.subtle_hover)
            p.setFont(T.font(12, QFont.DemiBold if i == self.at else QFont.Normal))
            p.setPen(T.text if i == self.at else T.text2)
            p.drawText(QRect(x, 2, w - 2, 30), Qt.AlignCenter, self.names[i])
            if i == self.at:
                rounded(p, QRectF(x + w / 2 - 9, 31, 18, 3), 1.5, T.accent)

    def _at(self, pos):
        return next((i for i, (x, w) in enumerate(self._spans()) if x <= pos.x() < x + w), -1)

    def mouseMoveEvent(self, e):
        self.hover = self._at(e.pos())
        self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def _go(self, i):
        if 0 <= i < len(self.names):
            self.at = i
            self.changed.emit(i)
            self.update()

    def mousePressEvent(self, e):
        self._go(self._at(e.pos()))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            self._go(self.at + (1 if e.key() == Qt.Key_Right else -1))
        else:
            super().keyPressEvent(e)


def T_width(text):
    return QFontMetrics(T.font(12, QFont.DemiBold)).horizontalAdvance(text)


class Donut(QWidget):
    def __init__(self, used):
        super().__init__()
        self.used = used
        self.setFixedSize(130, 130)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(12, 12, 106, 106)
        p.setPen(QPen(T.bar_track, 20, cap=Qt.FlatCap))
        p.drawEllipse(r)
        p.setPen(QPen(T.bar_fill, 20, cap=Qt.FlatCap))
        p.drawArc(r, 90 * 16, -int(self.used * 360 * 16))


class PropertiesDialog(FluentDialog):
    """General / Security / Details, for one item, several, or a drive."""
    renamed = pyqtSignal(str, str)

    def __init__(self, entries, parent):
        self.entries, self.e, self.multi = entries, entries[0], len(entries) > 1
        title = f"{self.e.name}, ... Properties" if self.multi else f"{self.e.name} Properties"
        super().__init__(elide(T.font(), title, 340), parent, art(self.e.icon, 16), width=408, modal=False)
        self.body.setSpacing(8)
        self.thread, self.checks = None, {}
        drive, trash = self.e.kind == "drive", self.e.kind == "trash"
        names = ["General"] if self.multi or drive or trash else ["General", "Security", "Details"]
        self.pages = QStackedWidget()
        tabs = TabRow(names)
        tabs.changed.connect(self.pages.setCurrentIndex)
        self.body.addWidget(tabs)
        self.body.addWidget(self.pages, 1)
        self.pages.addWidget(self._drive() if drive else self._general())
        if "Security" in names:
            self.pages.addWidget(self._security())
            self.pages.addWidget(self._details())
        self.button("OK", accent=True, fn=lambda: self.apply() and self.finish(True))
        self.button("Cancel")
        self.apply_button = self.button("Apply", fn=self.apply)
        self.apply_button.setEnabled(False)
        self.pages.setMinimumHeight(400)

    def _page(self):
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 8, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(9)
        g.setColumnMinimumWidth(0, 92)
        g.setColumnStretch(1, 1)
        return w, g

    def _row(self, g, key, value):
        r = g.rowCount()
        a = QLabel(key)
        a.setFont(T.font())
        a.setStyleSheet(f"color: {T.css('text2')}")
        a.setAlignment(Qt.AlignTop)
        b = QLabel(value)
        b.setTextFormat(Qt.PlainText)
        b.setFont(T.font())
        b.setWordWrap(True)
        b.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(a, r, 0)
        g.addWidget(b, r, 1)
        return b

    def _line(self, g):
        g.addWidget(divider(), g.rowCount(), 0, 1, 2)

    def _dirty(self, *_):
        self.apply_button.setEnabled(True)

    def _general(self):
        w, g = self._page()
        e = self.e
        pic = QLabel()
        pic.setPixmap(art("folder_full" if self.multi else e.icon, 40))
        g.addWidget(pic, 0, 0)
        paths = [x.path for x in self.entries]
        if self.multi:
            self.name = None
            self.count = QLabel(plural(len(self.entries)))
            self.count.setFont(T.font())
            g.addWidget(self.count, 0, 1)
            self._line(g)
            types = {x.type for x in self.entries}
            self._row(g, "Type:", f"All of type {e.type}" if len(types) == 1 else "Multiple types")
            self._row(g, "Location:", f"All in {os.path.dirname(e.path)}" if len({os.path.dirname(p) for p in paths}) == 1 else "Various folders")
        else:
            self.name = TextField(e.name)
            self.name.setReadOnly(e.kind == "trash")
            self.name.textEdited.connect(self._dirty)
            g.addWidget(self.name, 0, 1)
            self._line(g)
            self._row(g, "Type:" if e.is_dir else "Type of file:", e.type + (f" (.{e.ext})" if e.ext else ""))
            if not e.is_dir and e.kind == "file":
                app = launch.default_app(e.path)
                self.opens = self._row(g, "Opens with:", app.get_display_name() if app else "Unknown application")
                change = PushButton("Change...")
                change.clicked.connect(self._change_app)
                g.addWidget(change, g.rowCount(), 1, Qt.AlignLeft)
                self._line(g)
            self._row(g, "Location:", os.path.dirname(e.extra.get("origin", e.path)))
        self.size = self._row(g, "Size:", "Calculating...")
        self.disk = self._row(g, "Size on disk:", "Calculating...")
        self.contains = self._row(g, "Contains:", "") if e.is_dir or self.multi else None
        self.thread = Measure(paths, self)
        self.thread.result.connect(self._measured)
        self.thread.start()
        if not self.multi:
            self._line(g)
            for key, ts in (("Created:", birth_time(e.path) or e.ctime), ("Modified:", e.mtime), ("Accessed:", e.atime)):
                self._row(g, key, fs.fmt_long_date(ts))
        if e.kind == "file":
            self._line(g)
            box = QHBoxLayout()
            ro = Check("Read-only")
            hid = Check("Hidden")
            ro.setChecked(all(not x.mode & 0o222 for x in self.entries))
            hid.setChecked(all(x.name.startswith(".") for x in self.entries))
            hid.setToolTip("On Linux an item is hidden when its name starts with a dot.")
            hid.setEnabled(not self.multi)
            for c in (ro, hid):
                c.toggled.connect(self._dirty)
                box.addWidget(c)
            box.addStretch(1)
            self.checks = {"ro": (ro, ro.isChecked()), "hidden": (hid, hid.isChecked())}
            a = QLabel("Attributes:")
            a.setFont(T.font())
            a.setStyleSheet(f"color: {T.css('text2')}")
            r = g.rowCount()
            g.addWidget(a, r, 0)
            g.addLayout(box, r, 1)
        g.setRowStretch(g.rowCount(), 1)
        return w

    def _measured(self, res):
        size, disk, files, dirs, _ = res
        self.size.setText(f"{fs.fmt_size(size)} ({size:,} bytes)")
        self.disk.setText(f"{fs.fmt_size(disk)} ({disk:,} bytes)")
        if self.contains:
            self.contains.setText(f"{plural(files, 'File')}, {plural(dirs, 'Folder')}")

    def _change_app(self):
        if open_with(self, self.e.path, set_only=True):
            app = launch.default_app(self.e.path)
            self.opens.setText(app.get_display_name() if app else "Unknown application")

    def _drive(self):
        w, g = self._page()
        e, x = self.e, self.e.extra
        pic = QLabel()
        pic.setPixmap(art(e.icon, 40))
        g.addWidget(pic, 0, 0)
        name = QLabel(e.name)
        name.setFont(T.font(13))
        g.addWidget(name, 0, 1)
        self._line(g)
        self._row(g, "Type:", e.type)
        self._row(g, "File system:", mount_type(e.path) if fs.is_path(e.path) else "Not connected")
        if fs.is_path(e.path):
            self._row(g, "Mounted at:", e.path)
        if x.get("total"):
            used = x["total"] - x["free"]
            self._line(g)
            self._row(g, "Used space:", f"{used:,} bytes    {fs.fmt_size(used)}")
            self._row(g, "Free space:", f"{x['free']:,} bytes    {fs.fmt_size(x['free'])}")
            self._line(g)
            self._row(g, "Capacity:", f"{x['total']:,} bytes    {fs.fmt_size(x['total'])}")
            g.addWidget(Donut(used / x["total"]), g.rowCount(), 0, 1, 2, Qt.AlignCenter)
        g.setRowStretch(g.rowCount(), 1)
        return w

    def _security(self):
        w, g = self._page()
        st = os.lstat(self.e.path)

        def who(fn, n):
            try:
                return fn(n)[0]
            except KeyError:
                return str(n)
        self._row(g, "Object name:", self.e.path)
        self._row(g, "Owner:", who(pwd.getpwuid, st.st_uid))
        self._row(g, "Group:", who(grp.getgrgid, st.st_gid))
        self._line(g)
        table = QGridLayout()
        self.perm, mine = {}, st.st_uid == os.getuid() and not self.e.is_link
        for c, name in enumerate(("Read", "Write", "List / open" if self.e.is_dir else "Execute")):
            lab = QLabel(name)
            lab.setFont(T.font())
            lab.setStyleSheet(f"color: {T.css('text2')}")
            table.addWidget(lab, 0, c + 1)
        for r, name in enumerate(("Owner", "Group", "Everyone")):
            lab = QLabel(name)
            lab.setFont(T.font())
            table.addWidget(lab, r + 1, 0)
            for c in range(3):
                bit = 0o400 >> (r * 3 + c)
                ch = Check("")
                ch.setChecked(bool(st.st_mode & bit))
                ch.setEnabled(mine)
                ch.toggled.connect(self._dirty)
                self.perm[bit] = ch
                table.addWidget(ch, r + 1, c + 1)
        g.addLayout(table, g.rowCount(), 0, 1, 2)
        if not mine:
            self._row(g, "", "Only the owner can change these permissions.")
        g.setRowStretch(g.rowCount(), 1)
        self.mode = stat.S_IMODE(st.st_mode)
        return w

    def _details(self):
        w, g = self._page()
        e = self.e
        self._row(g, "Name", e.name)
        self._row(g, "Item type", e.type)
        self._row(g, "Folder path", os.path.dirname(e.path))
        if not e.is_dir:
            self._row(g, "Size", fs.fmt_size(e.size))
            self._row(g, "MIME type", launch.content_type(e.path))
        if e.is_link:
            self._row(g, "Link target", os.readlink(e.path))
        if e.ext in fs.IMAGE:
            size = QImageReader(e.path).size()
            if size.isValid():
                self._row(g, "Dimensions", f"{size.width()} x {size.height()}")
        self._row(g, "Date modified", fs.fmt_date(e.mtime))
        self._row(g, "Permissions", stat.filemode(e.mode))
        g.setRowStretch(g.rowCount(), 1)
        return w

    def apply(self):
        """Write changes; False (and stays open) when something failed."""
        if not self.apply_button.isEnabled():
            return True
        try:
            if hasattr(self, "perm"):
                mode = self.mode & ~0o777 | sum(bit for bit, c in self.perm.items() if c.isChecked())
                if mode != self.mode:
                    os.chmod(self.e.path, mode)
                    self.mode = mode
            if "ro" in self.checks and self.checks["ro"][0].isChecked() != self.checks["ro"][1]:
                for x in self.entries:
                    m = stat.S_IMODE(os.stat(x.path).st_mode)
                    os.chmod(x.path, m & ~0o222 if self.checks["ro"][0].isChecked() else m | 0o200)
                self.checks["ro"] = (self.checks["ro"][0], self.checks["ro"][0].isChecked())
            if self.name is not None and self.e.kind == "file":
                new = self.name.text()
                hid, was = self.checks["hidden"]
                if hid.isChecked() != was and new == self.e.name:
                    new = "." + new if hid.isChecked() else new.lstrip(".")
                if new != self.e.name:
                    old = self.e.path
                    self.e.path = ops.rename(old, new)
                    self.e.name = os.path.basename(self.e.path)
                    self.name.setText(self.e.name)
                    self.checks["hidden"] = (hid, self.e.name.startswith("."))
                    hid.setChecked(self.checks["hidden"][1])
                    self.renamed.emit(old, self.e.path)
        except (OSError, ops.OpError) as exc:
            message(self, "Error Applying Attributes", ops.explain(exc), "error")
            return False
        self.apply_button.setEnabled(False)
        return True

    def closeEvent(self, e):
        if self.thread:
            self.thread.stop = True
            self.thread.wait(3000)
        super().closeEvent(e)


def birth_time(path):
    try:
        from gi.repository import Gio
        info = Gio.File.new_for_path(path).query_info("time::created", Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
        return info.get_attribute_uint64("time::created")
    except Exception:
        return 0


def mount_type(path):
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                part = line.split()
                if part[1].replace("\\040", " ") == path:
                    return {"ext4": "ext4", "fuseblk": "NTFS", "ntfs3": "NTFS", "vfat": "FAT32", "exfat": "exFAT"}.get(part[2], part[2])
    except OSError:
        pass
    return "Unknown"


# --------------------------------------------------------------------- open with
def open_with(parent, path, set_only=False):
    """Pick an app; returns True when the file was opened or the default changed."""
    ext = fs.split_ext(os.path.basename(path))
    d = FluentDialog("Open with", parent, None, width=420)
    d.text(f"Select an app to open this {'.' + ext + ' ' if ext else ''}file", 18, QFont.DemiBold)
    host = QWidget()
    col = QVBoxLayout(host)
    col.setContentsMargins(0, 0, 8, 0)
    col.setSpacing(2)
    picked, group = [None], []
    known = launch.apps_for(path)
    default = launch.default_app(path)

    def add(app, sub=""):
        icon = launch.app_icon_name(app)
        row = ChoiceRow("", app.get_display_name(), sub, (theme_icon(icon, 24, 2.0) if icon else None) or art("app", 24))

        def choose():
            picked[0] = app
            for g in group:
                g.picked = g is row
                g.update()
            for b in buttons:
                b.setEnabled(True)
        row.clicked.connect(choose)
        group.append(row)
        col.addWidget(row)

    def head(text):
        lab = QLabel(text)
        lab.setFont(T.font(12, QFont.DemiBold))
        lab.setContentsMargins(4, 8, 0, 4)
        col.addWidget(lab)
    if known:
        head("Suggested apps")
        for a in known:
            add(a, "Default app" if default and a.get_id() == default.get_id() else "")
    head("More options")
    ids = {a.get_id() for a in known}
    for a in launch.all_apps():
        if a.get_id() not in ids:
            add(a)
    col.addStretch(1)
    area = scroller(host)
    area.setFixedHeight(380)
    d.body.addWidget(area)
    buttons = [d.button("Always" if not set_only else "Set default", "always", True)]
    if not set_only:
        buttons.append(d.button("Just once", "once"))
    for b in buttons:
        b.setEnabled(False)
    answer = d.run()
    if not answer or not picked[0]:
        return False
    try:
        if answer == "always":
            picked[0].set_as_default_for_type(launch.content_type(path))
        if not set_only:
            launch.open_with(picked[0], [path])
    except Exception as exc:
        message(parent, "Open with", ops.explain(exc), "error")
        return False
    return True


# ------------------------------------------------------------------------ share
def share(parent, paths):
    from PyQt5.QtCore import QMimeData, QUrl
    from PyQt5.QtWidgets import QApplication
    d = FluentDialog("Share", parent, None, width=380, footer=False)
    d.text(os.path.basename(paths[0]) if len(paths) == 1 else plural(len(paths)), 16, QFont.DemiBold)

    def copy_files():
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(p) for p in paths])
        QApplication.clipboard().setMimeData(data)
    rows = [("copy", "Copy to clipboard", "Paste it into a chat or an email", copy_files)]
    files_only = all(os.path.isfile(p) for p in paths)
    if shutil.which("xdg-email") and files_only:
        rows.append(("mail", "Email", "Attach to a new message in your mail app", lambda: launch.spawn(["xdg-email"] + [a for p in paths for a in ("--attach", p)])))
    if shutil.which("bluetooth-sendto") and files_only:
        rows.append(("bluetooth", "Bluetooth", "Send to a nearby device", lambda: launch.spawn(["bluetooth-sendto", *paths])))
    for icon, text, sub, fn in rows:
        b = ChoiceRow(icon, text, sub)
        b.clicked.connect(lambda _=False, fn=fn: d.finish(fn))
        d.body.addWidget(b)
    fn = d.run()
    if fn:
        fn()


# ---------------------------------------------------------------------- extract
def ask_extract(parent, archive):
    """(destination, open afterwards) or None."""
    d = FluentDialog("Extract Compressed (Zipped) Folders", parent, art("archive", 16), width=480)
    d.text("Select a Destination and Extract Files", 16)
    d.text("Files will be extracted to this folder:")
    row = QHBoxLayout()
    field = TextField(ops.split_name(archive)[0])
    browse = PushButton("Browse...")

    def pick():
        p = QFileDialog.getExistingDirectory(d, "Select a destination", os.path.dirname(field.text()) or fs.HOME)
        if p:
            field.setText(p)
    browse.clicked.connect(pick)
    row.addWidget(field, 1)
    row.addWidget(browse)
    d.body.addLayout(row)
    show = Check("Show extracted files when complete")
    show.setChecked(True)
    d.body.addWidget(show)
    ok = d.button("Extract", accent=True, fn=lambda: d.finish((os.path.abspath(os.path.expanduser(field.text().strip())), show.isChecked())))
    d.button("Cancel")
    field.textChanged.connect(lambda t: ok.setEnabled(bool(t.strip())))
    field.returnPressed.connect(ok.click)
    return d.run()


# ---------------------------------------------------------------------- options
class OptionsDialog(FluentDialog):
    def __init__(self, parent):
        super().__init__("Folder Options", parent, art("folder_full", 16), width=440)
        self.body.setSpacing(6)
        self.pick = {}
        self._drop("Open File Explorer to:", "start", [("home:", "Home"), ("thispc:", "This PC"), (fs.HOME, "Home folder")])
        self._drop("Theme:", "theme", [("system", "Use system setting"), ("light", "Light"), ("dark", "Dark")])
        self._head("Click items as follows")
        group = QButtonGroup(self)
        self.single, double = Radio("Single-click to open an item (point to select)"), Radio("Double-click to open an item (single-click to select)")
        for r in (self.single, double):
            group.addButton(r)
            self.body.addWidget(r)
        (self.single if S["single_click"] else double).setChecked(True)
        self._head("View")
        self.checks = {}
        for key, text in (("show_hidden", "Show hidden files, folders, and drives"), ("show_ext", "Show file name extensions"), ("checkboxes", "Use check boxes to select items"),
                          ("compact", "Decrease space between items (compact view)"), ("status_bar", "Show status bar")):
            self._check(key, text)
        self._head("Recycle Bin and privacy")
        self._check("confirm_trash", "Display delete confirmation dialog")
        self._check("show_recent", "Show recently used files in Home")
        clear = PushButton("Clear File Explorer history")
        clear.clicked.connect(lambda: (S.__setitem__("recent", []), clear.setEnabled(False)))
        self.body.addWidget(clear, 0, Qt.AlignLeft)
        self.button("OK", accent=True, fn=self._save)
        self.button("Cancel")

    def _head(self, text):
        self.body.addSpacing(6)
        self.text(text, 12, QFont.DemiBold)

    def _check(self, key, text):
        c = self.checks[key] = Check(text)
        c.setChecked(bool(S[key]))
        self.body.addWidget(c)

    def _drop(self, text, key, choices):
        row = QHBoxLayout()
        lab = QLabel(text)
        lab.setFont(T.font())
        row.addWidget(lab, 1)
        self.pick[key] = DropButton(choices, S[key])
        row.addWidget(self.pick[key])
        self.body.addLayout(row)

    def _save(self):
        values = {k: c.isChecked() for k, c in self.checks.items()}
        values["single_click"] = self.single.isChecked()
        values.update({k: b.value for k, b in self.pick.items()})
        for k, v in values.items():
            if S[k] != v:
                S[k] = v
        self.finish(True)
