"""Left navigation pane: Home, Gallery, pinned folders, This PC tree, Network, Recycle Bin."""
import os

from PyQt5.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QPainter
from PyQt5.QtWidgets import QAbstractScrollArea, QApplication, QToolTip

from . import fs
from .icons import art, glyph
from .itemview import DropTip, drop_action
from .settings import S
from .theme import T
from .widgets import SmoothScroller, elide, rounded


class Row:
    __slots__ = ("loc", "label", "icon", "level", "pinned", "expand", "y", "h", "drive")

    def __init__(self, loc, label="", icon="", level=0, pinned=False, expand=False, drive=None):
        self.loc, self.label, self.icon, self.level, self.pinned, self.expand, self.drive = loc, label, icon, level, pinned, expand, drive
        self.y = self.h = 0


class NavPane(QAbstractScrollArea, SmoothScroller):
    go = pyqtSignal(str)
    go_tab = pyqtSignal(str)
    menu_for = pyqtSignal(object, QPoint)
    dropped = pyqtSignal(list, str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_scrolling()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("NavPane { background: transparent; }")
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName("Navigation pane")
        self.rows, self.current, self.hover, self.drop_row, self.cursor = [], "home:", None, None, 0
        self.pressed = self.dragging = None
        self.tip = None
        self.spring = QTimer(self, singleShot=True, interval=900, timeout=self._spring_open)
        T.changed.connect(self.viewport().update)
        S.changed.connect(self._setting)
        fs.Drives.changed.connect(self.rebuild)
        self.rebuild()

    def _setting(self, key):
        if key in ("pins", "nav_open", "show_hidden", "compact"):
            self.rebuild()

    # -- rows --------------------------------------------------------------
    def rebuild(self):
        opened, rows = set(S["nav_open"]), []
        rows += [Row("home:", "Home", "home"), Row("gallery:", "Gallery", "gallery"), None]
        for p in S["pins"] or []:
            if os.path.isdir(p):
                rows.append(Row(p, fs.loc_title(p), fs.loc_icon(p), pinned=True))
        rows += [None, Row("thispc:", "This PC", "thispc", expand=True)]
        if "thispc:" in opened:
            for d in fs.Drives.entries():
                if d.extra.get("remote"):
                    continue
                mounted = fs.is_path(d.path)
                rows.append(Row(d.path, d.name, d.icon, 1, expand=mounted, drive=d))
                if mounted and d.path in opened:
                    self._children(d.path, 2, opened, rows)
        rows += [Row("network:", "Network", "network"), Row("trash:", "Recycle Bin", fs.loc_icon("trash:"))]
        self.rows = rows
        self._layout()

    def _children(self, path, level, opened, rows):
        try:
            with os.scandir(path) as it:
                names = sorted((d.name for d in it if d.is_dir() and (S["show_hidden"] or not d.name.startswith("."))), key=fs.natural_key)
        except OSError:
            return
        for n in names[:500]:
            p = os.path.join(path, n)
            rows.append(Row(p, fs.loc_title(p) if p in fs.KNOWN else n, fs.loc_icon(p) if p in fs.KNOWN else "folder", level, expand=self._has_dirs(p)))
            if p in opened and level < 24:
                self._children(p, level + 1, opened, rows)

    @staticmethod
    def _has_dirs(path):
        try:
            with os.scandir(path) as it:
                return any(d.is_dir() for d in it if S["show_hidden"] or not d.name.startswith("."))
        except OSError:
            return False

    def _layout(self):
        y, h = 6, 24 if S["compact"] else 32
        self.gaps = []
        out = []
        for r in self.rows:
            if r is None:
                self.gaps.append(y + 6)
                y += 13
                continue
            r.y, r.h = y, h
            y += h
            out.append(r)
        self.rows = out
        bar = self.verticalScrollBar()
        bar.setPageStep(self.viewport().height())
        bar.setSingleStep(h)
        bar.setRange(0, max(0, y + 6 - self.viewport().height()))
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        bar = self.verticalScrollBar()
        total = self.rows[-1].y + self.rows[-1].h + 6 if self.rows else 0
        bar.setPageStep(self.viewport().height())
        bar.setRange(0, max(0, total - self.viewport().height()))

    def set_current(self, loc):
        self.current = loc
        self.cursor = next((i for i, r in enumerate(self.rows) if r.loc == loc), self.cursor)
        self.viewport().update()

    def row_at(self, pos):
        y = pos.y() + self.verticalScrollBar().value()
        return next((r for r in self.rows if r.y <= y < r.y + r.h), None)

    # -- painting ------------------------------------------------------------
    def _rect(self, r):
        return QRect(6, r.y + 1, self.viewport().width() - 12, r.h - 2)

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        dpr, f = self.devicePixelRatioF(), T.font()
        p.translate(0, -self.verticalScrollBar().value())
        p.setFont(f)
        for y in self.gaps:
            p.fillRect(QRect(12, y, self.viewport().width() - 24, 1), T.divider)
        chosen = next((r for r in self.rows if r.loc == self.current), None)
        for i, r in enumerate(self.rows):
            box = self._rect(r)
            if r is chosen:
                rounded(p, box, 4, T.nav_sel)
            elif r is self.hover or r is self.drop_row:
                rounded(p, box, 4, T.nav_hover)
            if self.hasFocus() and i == self.cursor and QApplication.instance().property("kbd"):
                rounded(p, box, 4, None, T.item_border)
            x, cy = 24 + r.level * 16, box.center().y() + 1
            if r.expand:
                p.drawPixmap(x - 15, cy - 4, glyph("chev_down" if r.loc in S["nav_open"] else "chev_right", 9, T.text2, dpr))
            p.drawPixmap(x + 2, cy - 8, art(r.icon, 16, dpr))
            p.setPen(T.text)
            w = box.right() - x - 28 - (18 if r.pinned else 0)
            p.drawText(QRect(x + 26, box.y(), w, box.height()), Qt.AlignVCenter, elide(f, r.label, w))
            if r.pinned:
                p.drawPixmap(box.right() - 20, cy - 6, glyph("pin", 12, T.text3, dpr, True))

    # -- mouse and keyboard ----------------------------------------------------
    def mousePressEvent(self, e):
        r = self.row_at(e.pos())
        if not r:
            return
        if e.button() == Qt.MiddleButton:
            if not r.drive or fs.is_path(r.loc):
                self.go_tab.emit(r.loc)
        elif e.button() == Qt.LeftButton:
            x = 24 + r.level * 16
            if r.expand and x - 20 <= e.x() <= x - 1:
                self.toggle(r)
            else:
                self.pressed = (r, e.pos())

    def toggle(self, r):
        opened = list(S["nav_open"])
        opened.remove(r.loc) if r.loc in opened else opened.append(r.loc)
        S["nav_open"] = opened

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton and self.pressed:
            r, at = self.pressed
            if r.pinned and (self.dragging or (e.pos() - at).manhattanLength() > 8):
                self.dragging = r.loc
                over = self.row_at(e.pos())
                pins = list(S["pins"])
                if over and over.pinned and over.loc != r.loc and over.loc in pins and r.loc in pins:
                    i = pins.index(over.loc)
                    pins.remove(r.loc)
                    pins.insert(i, r.loc)
                    S["pins"] = pins
            return
        r = self.row_at(e.pos())
        if r is not self.hover:
            self.hover = r
            self.viewport().update()
            QToolTip.showText(e.globalPos(), "" if not r or not fs.is_path(r.loc) else r.loc, self.viewport()) if r and r.pinned else QToolTip.hideText()

    def mouseReleaseEvent(self, e):
        r = self.row_at(e.pos())
        if e.button() == Qt.RightButton and r:
            self.menu_for.emit(r, self.viewport().mapToGlobal(e.pos()))
        elif e.button() == Qt.LeftButton and self.pressed:
            if not self.dragging and r and r.loc == self.pressed[0].loc:
                self.go.emit(r.loc)
            self.pressed = self.dragging = None

    def mouseDoubleClickEvent(self, e):
        r = self.row_at(e.pos())
        if r and r.expand:
            self.toggle(r)

    def viewportEvent(self, e):
        if e.type() == e.Leave:
            self.hover = None
            self.viewport().update()
        return super().viewportEvent(e)

    def wheelEvent(self, e):
        self.scroll_by_wheel(e)

    def keyPressEvent(self, e):
        r = self.rows[self.cursor] if self.cursor < len(self.rows) else None
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.cursor = max(0, min(len(self.rows) - 1, self.cursor + (1 if e.key() == Qt.Key_Down else -1)))
            r = self.rows[self.cursor]
            v = self.verticalScrollBar()
            v.setValue(min(max(v.value(), r.y + r.h - self.viewport().height()), r.y - 4) if r.y < v.value() or r.y + r.h > v.value() + self.viewport().height() else v.value())
            self.viewport().update()
        elif e.key() in (Qt.Key_Right, Qt.Key_Left) and r and r.expand and (r.loc in S["nav_open"]) == (e.key() == Qt.Key_Left):
            self.toggle(r)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and r:
            self.go.emit(r.loc)
        else:
            e.ignore()

    # -- drops --------------------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.accept()

    def _spring_open(self):
        r = self.drop_row
        if r and r.expand and r.loc not in S["nav_open"]:
            self.toggle(r)

    def dragMoveEvent(self, e):
        r = self.row_at(e.pos())
        if r is not self.drop_row:
            self.drop_row = r
            self.spring.start()
            self.viewport().update()
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        ok = r and urls and (fs.is_path(r.loc) or r.loc == "trash:") and r.loc not in urls
        if not ok:
            e.ignore()
            if self.tip:
                self.tip.hide()
            return
        action = drop_action(urls, r.loc, e.keyboardModifiers())
        e.setDropAction(action)
        e.accept()
        self.tip = self.tip or DropTip()
        self.tip.tell(action, r.label, self.viewport().mapToGlobal(e.pos()))

    def dragLeaveEvent(self, _):
        self.drop_row = None
        self.spring.stop()
        if self.tip:
            self.tip.hide()
        self.viewport().update()

    def dropEvent(self, e):
        r = self.row_at(e.pos())
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.dragLeaveEvent(e)
        if r and urls and (fs.is_path(r.loc) or r.loc == "trash:"):
            action = drop_action(urls, r.loc, e.keyboardModifiers())
            e.setDropAction(Qt.CopyAction)
            e.accept()
            QTimer.singleShot(0, lambda: self.dropped.emit(urls, r.loc, action))
