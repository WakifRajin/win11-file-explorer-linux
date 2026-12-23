"""Title bar with tabs and caption buttons."""
from PyQt5.QtCore import QRect, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QPainter, QPainterPath
from PyQt5.QtWidgets import QWidget

from .icons import art, glyph
from .theme import T
from .widgets import CaptionButton, FluentMenu, elide, rounded


class TabStrip(QWidget):
    H = 40
    picked = pyqtSignal(int)
    closed = pyqtSignal(int)
    added = pyqtSignal()
    moved = pyqtSignal(int, int)
    command = pyqtSignal(str, int)

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.setFixedHeight(self.H)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.tabs, self.current = [], 0         # tabs: [(title, icon)]
        self.hover, self.hot_close, self.press, self.dragging = -1, False, None, False
        self.min_b, self.max_b, self.close_b = CaptionButton("win_min", "Minimize", parent=self), CaptionButton("win_max", "Maximize", parent=self), CaptionButton("close", "Close", True, self)
        self.min_b.clicked.connect(window.showMinimized)
        self.max_b.clicked.connect(window.toggle_max)
        self.close_b.clicked.connect(window.close)
        T.changed.connect(self.update)

    def set_tabs(self, tabs, current):
        self.tabs, self.current = tabs, current
        self.update()

    def resizeEvent(self, _):
        for i, b in enumerate((self.close_b, self.max_b, self.min_b)):
            b.move(self.width() - 46 * (i + 1), 0)

    def tab_width(self):
        room = self.width() - 46 * 3 - 60 - 40
        return max(64, min(240, room // max(1, len(self.tabs))))

    def tab_rect(self, i):
        w = self.tab_width()
        return QRect(8 + i * w, 8, w, self.H - 8)

    def plus_rect(self):
        return QRect(self.tab_rect(len(self.tabs)).x() + 4, 10, 32, 26)

    def close_rect(self, i):
        r = self.tab_rect(i)
        return QRect(r.right() - 31, r.y() + 5, 24, 22)

    def tab_at(self, pos):
        return next((i for i in range(len(self.tabs)) if self.tab_rect(i).contains(pos)), -1)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dpr, f, live = self.devicePixelRatioF(), T.font(), self.window().isActiveWindow()
        for i, (title, icon) in enumerate(self.tabs):
            r = QRectF(self.tab_rect(i))
            if i == self.current:
                a, b, path = 8, 6, QPainterPath()
                path.moveTo(r.left() - b, r.bottom())
                path.quadTo(r.left(), r.bottom(), r.left(), r.bottom() - b)
                path.lineTo(r.left(), r.top() + a)
                path.quadTo(r.left(), r.top(), r.left() + a, r.top())
                path.lineTo(r.right() - a, r.top())
                path.quadTo(r.right(), r.top(), r.right(), r.top() + a)
                path.lineTo(r.right(), r.bottom() - b)
                path.quadTo(r.right(), r.bottom(), r.right() + b, r.bottom())
                path.closeSubpath()
                p.fillPath(path, T.navrow)
            elif i == self.hover:
                rounded(p, r.adjusted(3, 1, -3, -4), 6, T.subtle_hover)
            elif i + 1 != self.current and i + 1 != self.hover:
                p.fillRect(QRectF(r.right(), r.top() + 8, 1, 14), T.stroke)
            tight = r.width() < 90
            p.drawPixmap(int(r.x()) + 12, int(r.y()) + 8, art(icon, 16, dpr))
            shown = i == self.current or i == self.hover or not tight
            room = r.width() - 38 - (34 if shown else 6)
            p.setFont(f)
            p.setPen(T.text if live else T.text3)
            if room > 14:
                p.drawText(QRectF(r.x() + 38, r.y(), room, r.height()), Qt.AlignVCenter, elide(f, title, room))
            if shown:
                c = self.close_rect(i)
                if self.hot_close and i == self.hover:
                    rounded(p, c, 4, T.subtle_hover)
                p.drawPixmap(c.x() + 7, c.y() + 6, glyph("close", 10, T.text2, dpr, True))
        c = self.plus_rect()
        if self.hover == -2:
            rounded(p, c, 4, T.subtle_hover)
        p.drawPixmap(c.x() + 9, c.y() + 6, glyph("add", 14, T.text if live else T.text3, dpr, True))

    def _track(self, pos):
        i = -2 if self.plus_rect().contains(pos) else self.tab_at(pos)
        hot = i >= 0 and self.close_rect(i).contains(pos)
        if (i, hot) != (self.hover, self.hot_close):
            self.hover, self.hot_close = i, hot
            self.setToolTip("Close tab (Ctrl+W)" if hot else "Add new tab (Ctrl+T)" if i == -2 else self.tabs[i][0] if i >= 0 else "")
            self.update()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton and self.press is not None:
            kind, i, at = self.press
            if (e.pos() - at).manhattanLength() < 6 and not self.dragging:
                return
            if kind == "bar" or (kind == "tab" and len(self.tabs) == 1):
                self.press = None
                self.window().windowHandle().startSystemMove()
            elif kind == "tab":
                self.dragging = True
                j = max(0, min(len(self.tabs) - 1, (e.x() - 8) // self.tab_width()))
                if j != i:
                    self.moved.emit(i, j)
                    self.press = ("tab", j, at)
            return
        self._track(e.pos())

    def leaveEvent(self, _):
        self.hover, self.hot_close = -1, False
        self.update()

    def mousePressEvent(self, e):
        i = self.tab_at(e.pos())
        if e.button() == Qt.LeftButton:
            if e.y() < 4 and self.win.shadow:
                self.window().windowHandle().startSystemResize(Qt.TopEdge)
            elif self.plus_rect().contains(e.pos()):
                self.added.emit()
            elif i >= 0 and self.close_rect(i).contains(e.pos()) and self.hover == i:
                self.press = ("close", i, e.pos())
            elif i >= 0:
                self.press = ("tab", i, e.pos())
                self.picked.emit(i)
            else:
                self.press = ("bar", -1, e.pos())
        elif e.button() == Qt.MiddleButton and i >= 0:
            self.closed.emit(i)
        elif e.button() == Qt.RightButton:
            self._menu(i, e.globalPos())

    def mouseReleaseEvent(self, e):
        if self.press and self.press[0] == "close" and self.close_rect(self.press[1]).contains(e.pos()):
            self.closed.emit(self.press[1])
        self.press, self.dragging = None, False
        self._track(e.pos())

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.tab_at(e.pos()) < 0 and not self.plus_rect().contains(e.pos()):
            self.win.toggle_max()
        else:
            self.mousePressEvent(e)

    def _menu(self, i, pos):
        m = FluentMenu(self)
        if i >= 0:
            m.item("Close tab", lambda: self.closed.emit(i), "close", "Ctrl+W")
            m.item("Close other tabs", lambda: self.command.emit("others", i), enabled=len(self.tabs) > 1)
            m.item("Close tabs to the right", lambda: self.command.emit("right", i), enabled=i < len(self.tabs) - 1)
            m.addSeparator()
            m.item("Duplicate tab", lambda: self.command.emit("duplicate", i), "copy")
            m.item("Move tab to new window", lambda: self.command.emit("detach", i), "window_new", enabled=len(self.tabs) > 1)
            m.addSeparator()
        m.item("New tab", self.added.emit, "tab_new", "Ctrl+T")
        m.item("Reopen closed tab", lambda: self.command.emit("reopen", i), "undo", "Ctrl+Shift+T", enabled=bool(self.win.closed_tabs))
        m.open_at(pos)

    # hovering a dragged file over a tab brings that tab forward
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.accept()

    def dragMoveEvent(self, e):
        i = self.tab_at(e.pos())
        if i >= 0 and i != self.current:
            self.picked.emit(i)
        e.ignore()


