"""Breadcrumb address bar that turns into a path box, and the search box."""
import os

from PyQt5.QtCore import QPoint, QRect, QStringListModel, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFontMetrics, QPainter
from PyQt5.QtWidgets import QCompleter, QLineEdit, QSizePolicy, QWidget

from . import fs
from .icons import art, glyph
from .settings import S
from .theme import T
from .widgets import FlatButton, FluentMenu, TextField, edit_menu, elide, rounded


def crumbs(loc):
    """[(label, location)] from the root down to loc."""
    if loc.startswith("search:"):
        return [(f"Search Results in {fs.loc_title(fs.split_search(loc)[1])}", loc)]
    if loc in fs.VIRTUAL:
        return [(fs.VIRTUAL[loc][0], loc)]
    roots = [k for k in fs.KNOWN if loc == k or loc.startswith(k + "/")]
    if roots:
        root = max(roots, key=len)
        out = [(fs.KNOWN[root][0], root)]
    else:
        drive = fs.Drives.containing(loc)
        root = drive.path if drive else "/"
        out = [("This PC", "thispc:"), (drive.name if drive else "/", root)]
    here = root
    for part in [x for x in loc[len(root):].split("/") if x]:
        here = os.path.join(here, part)
        out.append((part, here))
    return out


class AddressBar(QWidget):
    go = pyqtSignal(str)
    typed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(32)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("Address bar")
        self.loc, self.parts, self.hover, self.menu_at = "home:", [], None, None
        self.spans = []
        self.edit = QLineEdit(self)
        self.edit.setFont(T.font())
        self.edit.hide()
        self.edit.returnPressed.connect(self._commit)
        self.edit.textEdited.connect(self._suggest)
        self.edit.installEventFilter(self)
        self.edit.setContextMenuPolicy(Qt.CustomContextMenu)
        self.edit.customContextMenuRequested.connect(lambda p: edit_menu(self.edit).open_at(self.edit.mapToGlobal(p)))
        self.model = QStringListModel(self)
        self.completer = QCompleter(self.model, self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.activated.connect(lambda _: QTimer.singleShot(0, self._commit))
        self.edit.setCompleter(self.completer)
        T.changed.connect(self._restyle)
        self._restyle()

    def _restyle(self):
        self.edit.setStyleSheet("QLineEdit { background: transparent; border: 0; padding: 0 6px; }")
        self.completer.popup().setStyleSheet(
            f"QListView {{ background: {T.css('flyout')}; color: {T.css('text')}; border: 1px solid {T.css('flyout_border')}; padding: 4px; outline: 0; }}"
            f"QListView::item {{ min-height: 26px; padding-left: 6px; }} QListView::item:selected {{ background: {T.css('item_sel')}; color: {T.css('text')}; }}")
        self.completer.popup().setFont(T.font())
        self.update()

    def set_location(self, loc):
        self.loc, self.parts = loc, crumbs(loc)
        self.stop_edit()
        self._layout()

    def _layout(self):
        """spans: (kind, index, x, width) with kind 'text', 'chev' or 'more'."""
        fm = QFontMetrics(T.font())
        widths = [min(260, fm.horizontalAdvance(t) + 14) for t, _ in self.parts]
        room, first = self.width() - 34 - 22 - 50, 0
        while first < len(widths) - 1 and sum(widths[first:]) + 20 * (len(widths) - first) > room:
            first += 1
        self.spans, x = [("chev", -1, 34, 20)], 54
        if first:
            self.spans.append(("more", first, x, 26))
            x += 26
        for i in range(first, len(widths)):
            w = min(widths[i], max(40, self.width() - x - 30))
            self.spans.append(("text", i, x, w))
            x += w
            self.spans.append(("chev", i, x, 20))
            x += 20
        self.update()

    def resizeEvent(self, _):
        self.edit.setGeometry(30, 1, self.width() - 34, 30)
        self._layout()

    def paintEvent(self, _):
        p = QPainter(self)
        editing, dpr = self.edit.isVisible(), self.devicePixelRatioF()
        rounded(p, self.rect(), 4, T.field_focus if editing else T.field, T.field_border)
        icon = "search" if self.loc.startswith("search:") else fs.loc_icon(self.loc)
        p.drawPixmap(11, 8, art(icon, 16, dpr))
        if editing:
            rounded(p, QRect(1, 30, self.width() - 2, 2), 1, T.accent)
            return
        p.setFont(T.font())
        for span in self.spans:
            kind, i, x, w = span
            r = QRect(x, 3, w, 26)
            if span == self.hover or (kind == "chev" and self.menu_at == i):
                rounded(p, r, 4, T.subtle_hover)
            if kind == "text":
                p.setPen(T.text)
                p.drawText(r, Qt.AlignCenter, elide(T.font(), self.parts[i][0], w - 10, Qt.ElideMiddle))
            elif kind == "more":
                p.drawPixmap(x + 5, 8, glyph("more", 16, T.text, dpr))
            else:
                p.drawPixmap(x + 5, 11, glyph("chev_down" if self.menu_at == i else "chev_right", 10, T.text2, dpr))

    def _span_at(self, pos):
        return next((s for s in self.spans if s[2] <= pos.x() < s[2] + s[3]), None)

    def mouseMoveEvent(self, e):
        s = self._span_at(e.pos())
        self.setCursor(Qt.ArrowCursor if s or e.x() < 34 else Qt.IBeamCursor)
        if s != self.hover:
            self.hover = s
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        s = self._span_at(e.pos())
        if e.button() == Qt.RightButton:
            m = FluentMenu(self)
            m.item("Copy address", self.copy_address, "copy_path")
            m.item("Edit address", self.start_edit, "rename")
            m.open_at(e.globalPos())
        elif e.button() == Qt.LeftButton:
            if s is None:
                self.start_edit()
            elif s[0] == "text":
                self.go.emit(self.parts[s[1]][1])
            elif s[0] == "more":
                m = FluentMenu(self)
                for label, loc in reversed(self.parts[:s[1]]):
                    m.item(label, lambda loc=loc: self.go.emit(loc), pixmap=art(fs.loc_icon(loc), 16))
                m.open_at(self.mapToGlobal(QPoint(s[2], 34)))
            else:
                self._folder_menu(s)

    def _folder_menu(self, span):
        i = span[1]
        m = FluentMenu(self)
        base = self.parts[i][1] if i >= 0 else None
        nxt = self.parts[i + 1][1] if i + 1 < len(self.parts) else None
        if base is None:
            choices = [(fs.VIRTUAL[v][0], v) for v in ("home:", "gallery:", "thispc:", "network:", "trash:")] + [(fs.loc_title(p), p) for p in S["pins"] or [] if os.path.isdir(p)]
        elif base == "thispc:":
            choices = [(d.name, d.path) for d in fs.Drives.entries() if fs.is_path(d.path)]
        elif base == "home:":
            choices = [(fs.loc_title(p), p) for p in S["pins"] or [] if os.path.isdir(p)]
        elif fs.is_path(base):
            choices = [(os.path.basename(p), p) for p in subfolders(base)[:60]]
        else:
            choices = []
        for label, loc in choices:
            a = m.item(label, lambda loc=loc: self.go.emit(loc), pixmap=art(fs.loc_icon(loc), 16))
            if loc == nxt:
                f = a.font()
                f.setBold(True)
                a.setFont(f)
        if not choices:
            m.item("(Empty)", enabled=False)
        self.menu_at = i
        m.aboutToHide.connect(lambda: (setattr(self, "menu_at", None), self.update()))
        self.update()
        m.open_at(self.mapToGlobal(QPoint(span[2], 34)))

    # -- typing a path ---------------------------------------------------------
    def address_text(self):
        if fs.is_path(self.loc):
            return self.loc
        if self.loc.startswith("search:"):
            return fs.split_search(self.loc)[0]
        return fs.loc_title(self.loc)

    def copy_address(self):
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(self.address_text())

    def start_edit(self):
        self.edit.setText(self.address_text())
        self.edit.show()
        self.edit.setFocus()
        self.edit.selectAll()
        self.update()

    def stop_edit(self):
        if self.edit.isVisible():
            self.completer.popup().hide()
            self.edit.hide()
            self.update()

    def _suggest(self, text):
        base = os.path.expanduser(text)
        folder = os.path.dirname(base) if base.startswith("/") else ""
        self.model.setStringList(subfolders(folder)[:200] if folder and os.path.isdir(folder) else [])

    def _commit(self):
        text = self.edit.text().strip()
        if self.edit.isVisible():
            self.stop_edit()
            if text:
                self.typed.emit(text)

    def eventFilter(self, w, e):
        if w is self.edit:
            if e.type() == e.KeyPress and e.key() == Qt.Key_Escape:
                self.stop_edit()
                self.parent().setFocus()
                return True
            if e.type() == e.FocusOut and e.reason() != Qt.PopupFocusReason and not self.completer.popup().isVisible():
                QTimer.singleShot(0, self.stop_edit)
        return False


def subfolders(path):
    try:
        with os.scandir(path) as it:
            names = [d.name for d in it if d.is_dir() and (S["show_hidden"] or not d.name.startswith("."))]
    except OSError:
        return []
    return [os.path.join(path, n) for n in sorted(names, key=fs.natural_key)]


class SearchBox(TextField):
    search = pyqtSignal(str, bool)       # text, final (Enter was pressed)
    cleared = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__("", parent)
        self.setFixedHeight(32)
        self.setTextMargins(0, 0, 26, 0)
        self.setAccessibleName("Search box")
        self.button = FlatButton("search", "", "Search", parent=self, size=14, height=24, mono=True, pad=5)
        self.button.setFocusPolicy(Qt.NoFocus)
        self.button.setCursor(Qt.ArrowCursor)
        self.button.clicked.connect(self._press)
        self.wait = QTimer(self, singleShot=True, interval=350)
        self.wait.timeout.connect(lambda: self.search.emit(self.text().strip(), False) if len(self.text().strip()) > 1 else None)
        self.textEdited.connect(self._edited)
        self.returnPressed.connect(self._enter)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.button.setGeometry(self.width() - 28, 4, 24, 24)

    def _sync(self):
        self.button.set_glyph("close" if self.text() else "search")
        self.button.setToolTip("Clear" if self.text() else "Search")

    def set_quiet(self, text):
        self.wait.stop()
        if text != self.text():
            self.setText(text)
        self._sync()

    def _edited(self, text):
        self._sync()
        self.wait.start() if text.strip() else (self.wait.stop(), self.cleared.emit())

    def _enter(self):
        self.wait.stop()
        if self.text().strip():
            self.search.emit(self.text().strip(), True)

    def _press(self):
        if self.text():
            self.set_quiet("")
            self.cleared.emit()
        self.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            had = bool(self.text())
            self.set_quiet("")
            if had:
                self.cleared.emit()
            self.window().setFocus()
        else:
            super().keyPressEvent(e)
