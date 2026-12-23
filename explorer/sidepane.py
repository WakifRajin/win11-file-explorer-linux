"""Right-hand details and preview panes."""
import os
import subprocess

from PyQt5.QtCore import QObject, QRect, QRectF, QRunnable, Qt, QThreadPool, pyqtSignal
from PyQt5.QtGui import QFont, QImage, QImageReader, QPainter, QPixmap
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from . import fs
from .icons import art
from .settings import S
from .theme import T
from .thumbs import PDF_TOOL, Thumbs, draw_entry, load_image, thumbable
from .widgets import FluentScrollBar, PushButton


class Picture(QWidget):
    """The large icon or thumbnail on top of the details pane."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entry, self.icon = None, "folder"
        self.setFixedHeight(168)
        Thumbs.ready.connect(self.update)

    def paintEvent(self, _):
        p, dpr = QPainter(self), self.devicePixelRatioF()
        e = self.entry
        pm = Thumbs.get(e, round(256 * dpr)) if e and thumbable(e) else None
        if pm:
            p.setRenderHints(QPainter.SmoothPixmapTransform)
            k = min(self.width() / pm.width(), self.height() / pm.height(), 1)
            w, h = pm.width() * k, pm.height() * k
            p.drawPixmap(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
            return
        box = QRect((self.width() - 96) // 2, (self.height() - 96) // 2, 96, 96)
        if e:
            draw_entry(p, e, box, dpr)
        else:
            p.drawPixmap(box.topLeft(), art(self.icon, 96, dpr))


class DetailsPane(QScrollArea):
    properties = pyqtSignal()
    share = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(self.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBar(FluentScrollBar(Qt.Vertical, self))
        self.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.last = None
        T.changed.connect(self._restyle)

    def _restyle(self):
        if self.last:
            self.show_items(*self.last)

    def show_items(self, items, loc, count):
        self.last = (items, loc, count)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(18, 12, 18, 18)
        lay.setSpacing(6)
        pic = Picture()
        lay.addWidget(pic)
        one = items[0] if len(items) == 1 else None
        if one:
            pic.entry = one
            title = one.label(S["show_ext"])
        elif items:
            pic.icon, title = "folder_full", f"{len(items)} items selected"
        else:
            pic.icon, title = fs.loc_icon(loc), f"{fs.loc_title(loc)} ({count} item{'s' * (count != 1)})"
        self._label(lay, title, 16, QFont.DemiBold)
        if not items:
            tip = QLabel("Select a single file to get more information and share your content.")
            tip.setWordWrap(True)
            tip.setFont(T.font())
            tip.setStyleSheet(f"color: {T.css('text2')}")
            lay.addWidget(tip)
            lay.addStretch(1)
            self.setWidget(host)
            return
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 8)
        if all(fs.is_path(e.path) and e.kind == "file" for e in items):
            b = PushButton("Share", True, glyph_name="share")
            b.clicked.connect(self.share)
            row.addWidget(b)
        b = PushButton("Properties")
        b.clicked.connect(self.properties)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self._label(lay, "Details", 13, QFont.DemiBold)
        for k, v in self._facts(items):
            self._fact(lay, k, v)
        lay.addStretch(1)
        self.setWidget(host)

    @staticmethod
    def _facts(items):
        if len(items) > 1:
            files = [e for e in items if not e.is_dir]
            rows = [("Type", "Multiple types" if len({e.type for e in items}) > 1 else items[0].type)]
            return rows + ([("Size", fs.fmt_size(sum(e.size for e in files)))] if files else []) + \
                [("Date modified", f"{fs.fmt_date(min(e.mtime for e in items))} - {fs.fmt_date(max(e.mtime for e in items))}")]
        e = items[0]
        if e.kind == "drive":
            x = e.extra
            return [("Type", e.type)] + ([("Space free", fs.fmt_size(x["free"])), ("Total size", fs.fmt_size(x["total"]))] if x.get("total") else [])
        rows = [("Type", e.type)]
        if not e.is_dir:
            rows.append(("Size", fs.fmt_size(e.size)))
        if e.ext in fs.IMAGE:
            size = QImageReader(e.path).size()
            if size.isValid():
                rows.append(("Dimensions", f"{size.width()} x {size.height()}"))
        rows.append(("File location", os.path.dirname(e.extra.get("origin", e.path))))
        if e.is_link:
            try:
                rows.append(("Link target", os.readlink(e.path)))
            except OSError:
                pass
        if e.extra.get("deleted"):
            rows.append(("Date deleted", fs.fmt_date(e.extra["deleted"])))
        return rows + [("Date modified", fs.fmt_date(e.mtime))]

    @staticmethod
    def _label(lay, text, px, weight):
        lab = QLabel(text)
        lab.setTextFormat(Qt.PlainText)
        lab.setFont(T.font(px, weight))
        lab.setWordWrap(True)
        lay.addWidget(lab)

    @staticmethod
    def _fact(lay, key, value):
        row = QHBoxLayout()
        row.setSpacing(10)
        a, b = QLabel(key), QLabel(value)
        a.setFixedWidth(92)
        a.setFont(T.font())
        a.setStyleSheet(f"color: {T.css('text2')}")
        a.setAlignment(Qt.AlignTop)
        b.setTextFormat(Qt.PlainText)
        b.setFont(T.font())
        b.setWordWrap(True)
        b.setMinimumWidth(40)
        b.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(a)
        row.addWidget(b, 1)
        lay.addLayout(row)


class _Loader(QRunnable):
    class Signals(QObject):
        done = pyqtSignal(int, object)

    def __init__(self, token, entry):
        super().__init__()
        self.token, self.path, self.ext, self.s = token, entry.path, entry.ext, self.Signals()

    def run(self):
        out = None
        try:
            if self.ext in fs.IMAGE:
                out = load_image(self.path, 1600)
            elif self.ext == "pdf" and PDF_TOOL:
                r = subprocess.run([PDF_TOOL, "-png", "-singlefile", "-f", "1", "-l", "1", "-scale-to", "1400", self.path], capture_output=True, timeout=20)
                out = QImage.fromData(r.stdout)
            else:
                with open(self.path, "rb") as f:
                    raw = f.read(200_000)
                if b"\0" not in raw[:4096]:
                    out = raw.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            pass
        self.s.done.emit(self.token, out)


class PreviewPane(QStackedWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.note = QLabel()
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        self.picture = QWidget()
        self.picture.paintEvent = self._paint_picture
        self.pixmap, self.entry, self.token = None, None, 0
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.code.setVerticalScrollBar(FluentScrollBar(Qt.Vertical))
        self.code.setHorizontalScrollBar(FluentScrollBar(Qt.Horizontal))
        for w in (self.note, self.picture, self.code):
            self.addWidget(w)
        Thumbs.ready.connect(self.picture.update)
        T.changed.connect(self._style)
        self._style()

    def _style(self):
        mono = QFont("Cascadia Mono, Consolas, Ubuntu Mono, monospace".split(", ")[2])
        mono.setPixelSize(13)
        self.code.setFont(mono)
        self.code.setStyleSheet("QPlainTextEdit { background: transparent; border: 0; padding: 8px; }")
        self.note.setFont(T.font())
        self.note.setStyleSheet(f"color: {T.css('text2')}")

    def show_items(self, items, *_):
        e = items[0] if len(items) == 1 else None
        if e and self.entry and (e.path, e.mtime) == (self.entry.path, self.entry.mtime):
            return
        self.entry, self.pixmap = e, None
        self.token += 1
        if not e or e.is_dir:
            self._say("Select a file to preview." if not e else "No preview available.")
        elif e.ext in fs.VIDEO:
            self.setCurrentWidget(self.picture)
        elif e.size > 60 << 20 and e.ext not in fs.IMAGE:
            self._say("No preview available.")
        else:
            self.job = _Loader(self.token, e)       # kept, or its queued signal would be lost
            self.job.s.done.connect(self._loaded)
            QThreadPool.globalInstance().start(self.job)

    def _say(self, text):
        self.note.setText(text)
        self.setCurrentWidget(self.note)

    def _loaded(self, token, out):
        if token != self.token:
            return
        if isinstance(out, str):
            self.code.setPlainText(out)
            self.setCurrentWidget(self.code)
        elif isinstance(out, QImage) and not out.isNull():
            self.pixmap = QPixmap.fromImage(out)
            self.setCurrentWidget(self.picture)
            self.picture.update()
        else:
            self._say("No preview available.")

    def _paint_picture(self, _):
        w, e = self.picture, self.entry
        pm = self.pixmap or (Thumbs.get(e, 512) if e and thumbable(e) else None)
        if not pm:
            return
        p = QPainter(w)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        room = w.rect().adjusted(14, 14, -14, -14)
        k = min(room.width() / pm.width(), room.height() / pm.height(), 1)
        pw, ph = pm.width() * k, pm.height() * k
        p.drawPixmap(QRectF(room.x() + (room.width() - pw) / 2, room.y(), pw, ph), pm, QRectF(0, 0, pm.width(), pm.height()))


class SidePane(QWidget):
    """Hosts whichever of the two panes is switched on, with a grip on its left edge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.details, self.preview = DetailsPane(), PreviewPane()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 0, 0)
        lay.addWidget(self.details)
        lay.addWidget(self.preview)
        self.setMouseTracking(True)
        self.grab = None
        self.sync()

    def sync(self):
        kind = S["side_pane"]
        self.setVisible(bool(kind))
        self.details.setVisible(kind == "details")
        self.preview.setVisible(kind == "preview")
        self.setFixedWidth(max(220, min(900, S["side_width"])))

    def show_items(self, *args):
        kind = S["side_pane"]
        if kind:
            getattr(self, kind).show_items(*args)

    def paintEvent(self, _):
        QPainter(self).fillRect(QRect(0, 0, 1, self.height()), T.divider)

    def mouseMoveEvent(self, e):
        self.setCursor(Qt.SplitHCursor if e.x() < 6 or self.grab else Qt.ArrowCursor)
        if self.grab:
            x0, w0 = self.grab
            S.put_quiet("side_width", max(220, min(900, w0 + x0 - e.globalX())))
            self.setFixedWidth(S["side_width"])

    def mousePressEvent(self, e):
        if e.x() < 6:
            self.grab = (e.globalX(), self.width())

    def mouseReleaseEvent(self, _):
        self.grab = None
