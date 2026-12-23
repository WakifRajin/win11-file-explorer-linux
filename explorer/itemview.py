"""The file area: every Windows view mode, groups, selection, rename and drag and drop."""
import os
from functools import lru_cache

from PyQt5.QtCore import QEvent, QMimeData, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDrag, QFont, QFontMetrics, QPainter, QPixmap
from PyQt5.QtWidgets import QAbstractScrollArea, QApplication, QLineEdit, QToolTip, QWidget

from . import fs
from .icons import glyph
from .settings import S
from .theme import T
from .thumbs import Thumbs, draw_entry, thumbable
from .widgets import FluentMenu, SmoothScroller, elide, rounded

COLUMNS = {
    "name": ("Name", 330), "mtime": ("Date modified", 160), "type": ("Type", 170), "size": ("Size", 100),
    "ctime": ("Date created", 160), "atime": ("Date accessed", 160), "folder": ("Folder path", 300),
    "origin": ("Original Location", 280), "deleted": ("Date Deleted", 160),
}
ICON_MODES = {"xl": 256, "large": 96, "medium": 48}
MODE_ORDER = ["xl", "large", "medium", "small", "list", "details", "tiles", "content"]
LEFT = 10


class Section:
    def __init__(self, title, entries, mode, collapsed=False, empty="", key=None):
        self.title, self.entries, self.mode, self.collapsed, self.empty = title, entries, mode, collapsed, empty
        self.key = key or title
        self.start = self.count = self.y = self.top = self.head = 0
        self.cw = self.ch = self.cols = self.rows = 1
        self.x0, self.vertical = LEFT, False


@lru_cache(maxsize=20000)
def wrap_name(name, width, lines, px):
    """Break a name over a few lines the way icon views do, eliding the last."""
    fm, out, rest = QFontMetrics(T.font(px)), [], name
    while rest and len(out) < lines:
        if len(out) == lines - 1 or fm.horizontalAdvance(rest) <= width:
            out.append(fm.elidedText(rest, Qt.ElideRight, width))
            break
        n = len(rest)
        while n > 1 and fm.horizontalAdvance(rest[:n]) > width:
            n = max(1, min(n - 1, int(n * width / fm.horizontalAdvance(rest[:n])) + 1))
        cut = max(rest.rfind(c, 0, n) for c in " -_")
        n = cut + 1 if cut > n // 3 else n
        out.append(rest[:n].rstrip())
        rest = rest[n:].lstrip()
    return out


class Header(QWidget):
    """Column titles above the details view."""
    H = 30

    def __init__(self, view):
        super().__init__(view)
        self.v = view
        self.setMouseTracking(True)
        self.hover = self.drag = self.press = None

    def _spans(self):
        x = self.v.row_left() - self.v.horizontalScrollBar().value()
        for key in self.v.columns:
            w = self.v.width_of(key)
            yield key, x, w
            x += w

    def _edge(self, x):
        for key, cx, w in self._spans():
            if abs(x - (cx + w)) <= 4:
                return key
        return None

    def _column(self, x):
        return next((k for k, cx, w in self._spans() if cx <= x < cx + w), None)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setFont(T.font())
        dpr = self.devicePixelRatioF()
        for i, (key, x, w) in enumerate(self._spans()):
            r = QRect(x, 0, w, self.H)
            if self.hover == key and self.drag is None:
                rounded(p, r.adjusted(1, 2, -2, -2), 4, T.subtle_press if self.press == key else T.subtle_hover)
            p.setPen(T.text2)
            align = Qt.AlignRight if key == "size" else Qt.AlignLeft
            p.drawText(r.adjusted(10, 2, -12, 0), Qt.AlignVCenter | align, elide(T.font(), COLUMNS[key][0], w - 20))
            if self.v.sort_key == key:
                p.drawPixmap(r.center().x() - 4, 1, glyph("chev_down" if self.v.sort_desc else "chev_up", 8, T.text2, dpr))
            p.fillRect(QRect(x + w - 1, 6, 1, self.H - 12), T.stroke)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        edge = self._edge(e.x())
        if edge:
            self.drag = (edge, e.x(), self.v.width_of(edge))
        else:
            self.press = self._column(e.x())
        self.update()

    def mouseMoveEvent(self, e):
        if self.drag:
            key, x0, w0 = self.drag
            S["columns"][key] = max(50, w0 + e.x() - x0)
            S.save_later()
            self.v.relayout()
        else:
            self.setCursor(Qt.SplitHCursor if self._edge(e.x()) else Qt.ArrowCursor)
            self.hover = self._column(e.x())
        self.update()

    def mouseReleaseEvent(self, e):
        if self.press and self._column(e.x()) == self.press:
            self.v.sort_clicked.emit(self.press)
        self.drag = self.press = None
        self.update()

    def mouseDoubleClickEvent(self, e):
        key = self._edge(e.x())
        if key:
            fm = QFontMetrics(T.font())
            widest = max((fm.horizontalAdvance(self.v.cell_text(x, key)) for x in self.v.flat[:2000]), default=60)
            S["columns"][key] = max(70, min(700, widest + (62 if key == "name" else 30)))
            S.save_later()
            self.v.relayout()
        else:
            self.mousePressEvent(e)

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def contextMenuEvent(self, e):
        m = FluentMenu(self)
        for key in ("mtime", "type", "size", "ctime", "atime", "folder", "origin", "deleted"):
            if key in ("origin", "deleted") and self.v.loc != "trash:":
                continue
            m.item(COLUMNS[key][0], lambda k=key: self.v.column_toggled.emit(k), mark="check", checked=key in self.v.columns)
        m.open_at(e.globalPos())


class DropTip(QWidget):
    """The '→ Move to Documents' label that follows the pointer while dragging."""

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.parts = ("", "")

    def tell(self, action, name, pos):
        verb, icon = {Qt.CopyAction: ("Copy to ", "add"), Qt.LinkAction: ("Create link in ", "shortcut")}.get(action, ("Move to ", "forward"))
        self.parts = (icon, verb + name)
        self.resize(QFontMetrics(T.font()).horizontalAdvance(self.parts[1]) + 38, 26)
        self.move(pos + QPoint(18, 22))
        self.show()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        rounded(p, self.rect(), 4, T.flyout, T.flyout_border)
        p.drawPixmap(8, 6, glyph(self.parts[0], 14, T.accent, self.devicePixelRatioF()))
        p.setFont(T.font())
        p.setPen(T.text)
        p.drawText(self.rect().adjusted(28, 0, 0, 0), Qt.AlignVCenter, self.parts[1])


class RenameEdit(QLineEdit):
    done = pyqtSignal(str, int)       # text, step to the next (+1/-1) item, or 0
    cancelled = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.closed = False
        self.setFont(T.font())
        self.setStyleSheet(f"QLineEdit {{ background: {T.css('content')}; border: 1px solid {T.css('accent')}; border-radius: 2px; padding: 0 3px; }}")

    def _end(self, step=0, ok=True):
        if not self.closed:
            self.closed = True
            self.done.emit(self.text(), step) if ok else self.cancelled.emit()

    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self._end(1 if e.key() == Qt.Key_Tab else -1)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._end()
        elif e.key() == Qt.Key_Escape:
            self._end(ok=False)
        elif e.text() == "/":
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), "A file name can't contain a slash ( / ).", self)
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() != Qt.PopupFocusReason:
            self._end()


class ItemView(QAbstractScrollArea, SmoothScroller):
    selection_changed = pyqtSignal()
    activated = pyqtSignal(list)
    middle_clicked = pyqtSignal(object)
    context_menu = pyqtSignal(QPoint, bool)
    sort_clicked = pyqtSignal(str)
    column_toggled = pyqtSignal(str)
    section_toggled = pyqtSignal(str, bool)
    rename_requested = pyqtSignal(object, str, int)
    dropped = pyqtSignal(list, str, object)
    zoomed = pyqtSignal(int)
    navigate_back = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_scrolling()
        self.setStyleSheet("ItemView { background: transparent; }")
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Items view")
        self.loc = ""
        self.sections, self.flat, self.index = [], [], {}
        self.columns, self.sort_key, self.sort_desc = ["name", "mtime", "type", "size"], "name", False
        self.header_on = False
        self.message = ""
        self.sel, self.focus_i, self.anchor, self.hover = set(), -1, -1, -1
        self.hover_section = None
        self.cut_paths = set()
        self.press_pos = self.press_index = None
        self.pending_single = False
        self.band = self.band_base = self.band_from = self.band_to = None
        self.was_selected = False
        self.drop_index = -1
        self.typed, self.typed_timer = "", QTimer(self, singleShot=True, interval=900)
        self.typed_timer.timeout.connect(lambda: setattr(self, "typed", ""))
        self.rename_timer = QTimer(self, singleShot=True, interval=QApplication.doubleClickInterval() + 80)
        self.rename_timer.timeout.connect(self.begin_rename)
        self.auto_scroll = QTimer(self, interval=16, timeout=self._auto_scroll)
        self.editor = None
        self.content = QSize(0, 0)
        self.header = Header(self)
        self.drop_tip = None
        self.last_click_ctrl = False
        Thumbs.ready.connect(self.viewport().update)
        T.changed.connect(self._restyle)
        self.horizontalScrollBar().valueChanged.connect(self.header.update)

    def _restyle(self):
        wrap_name.cache_clear()
        self.viewport().update()
        self.header.update()

    # ------------------------------------------------------------- contents
    def set_sections(self, sections, header, message="", keep=True):
        """Replace what is shown; the selection and scroll position survive a refresh."""
        old_sel = set(self.sel) if keep else set()
        focus = self.flat[self.focus_i].id if keep and 0 <= self.focus_i < len(self.flat) else None
        if self.editor and not keep:
            self.editor._end(ok=False)
        self.sections, self.header_on, self.message = sections, header, message
        self.hover = -1
        self.sel = old_sel
        self._reflow()
        self.sel &= set(self.index)
        self.focus_i = self.anchor = self.index.get(focus, -1)
        if not keep:
            self.verticalScrollBar().setValue(0)
            self.horizontalScrollBar().setValue(0)
        if self.sel != old_sel or not keep:
            self.selection_changed.emit()

    def _reflow(self):
        self.flat = [e for s in self.sections if not s.collapsed for e in s.entries]
        self.index = {e.id: i for i, e in enumerate(self.flat)}
        self.relayout()

    def width_of(self, key):
        return S["columns"].get(key, COLUMNS[key][1])

    def row_left(self):
        return LEFT + (22 if S["checkboxes"] else 0)

    def row_h(self):
        return 24 if S["compact"] else 32

    def relayout(self):
        h = Header.H if self.header_on else 0
        self.setViewportMargins(0, h, 0, 0)
        self.header.setVisible(self.header_on)
        self.header.setGeometry(0, 0, self.width(), Header.H)
        self._layout()
        self.header.update()
        self.viewport().update()

    def _layout(self):
        W, H = self.viewport().width(), self.viewport().height()
        y, start, widest = 4, 0, 0
        fm = QFontMetrics(T.font())
        for s in self.sections:
            s.start, s.y = start, y
            s.head = 38 if s.title else 0
            y += s.head
            s.top, s.x0, s.vertical = y, LEFT, False
            n = s.count = 0 if s.collapsed else len(s.entries)
            start += n
            room, m = max(80, W - 2 * LEFT), s.mode
            if m in ICON_MODES:
                size = ICON_MODES[m]
                lines = 2
                s.cw = {"xl": 276, "large": 122, "medium": 98}[m]
                s.ch = size + 14 + lines * 16 + (4 if m == "xl" else 2)
            elif m == "gallery":
                cols = max(2, room // 168)
                s.cw = s.ch = room // cols
            elif m in ("tiles", "quick"):
                s.cw, s.ch = 252, 68
            elif m == "drives":
                s.cw, s.ch = 268, 76
            elif m == "content":
                s.cw, s.ch = max(420, room), 60
            elif m == "small":
                s.cw, s.ch = 232, self.row_h() - 4
            elif m == "list":
                longest = sorted((e.label(S["show_ext"]) for e in s.entries), key=len)[-40:]
                s.cw = min(420, max((fm.horizontalAdvance(t) for t in longest), default=80) + 48 + (22 if S["checkboxes"] else 0))
                s.ch = self.row_h() - 4
                s.vertical = len(self.sections) == 1 and not s.title
            else:
                s.cw, s.ch = self.row_left() - LEFT + (sum(self.width_of(k) for k in self.columns) if m == "details" else max(420, room)), self.row_h()
            if s.vertical:
                s.rows = max(1, (H - 8) // s.ch)
                s.cols = -(-n // s.rows)
                widest = max(widest, LEFT + s.cols * s.cw)
                y += s.rows * s.ch if n else 0
                y = min(y, H)
            else:
                one = m in ("details", "content", "recent")
                s.cols = 1 if one else max(1, room // s.cw)
                s.rows = -(-n // s.cols)
                widest = max(widest, LEFT + s.cw if one else 0)
                y += s.rows * s.ch
            if s.empty and not s.entries and not s.collapsed:
                y += 40
            if s.title:
                y += 6
        self.content = QSize(widest, y + (0 if any(s.vertical for s in self.sections) else 12))
        v, hb = self.verticalScrollBar(), self.horizontalScrollBar()
        v.setPageStep(H)
        v.setSingleStep(self.row_h())
        v.setRange(0, max(0, self.content.height() - H))
        hb.setPageStep(W)
        hb.setSingleStep(40)
        hb.setRange(0, max(0, self.content.width() - W))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.header.setGeometry(0, 0, self.width(), Header.H)
        self._layout()

    # ------------------------------------------------------------- geometry
    def offset(self):
        return QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def section_of(self, i):
        return next(s for s in self.sections if s.start <= i < s.start + s.count)

    def cell(self, i, s=None):
        s = s or self.section_of(i)
        k = i - s.start
        if s.vertical:
            col, row = divmod(k, s.rows)
        else:
            row, col = divmod(k, s.cols)
        return QRect(s.x0 + col * s.cw, s.top + row * s.ch, s.cw, s.ch)

    @staticmethod
    def plate(cell, mode):
        """The part of a cell that is highlighted and clickable."""
        return cell.adjusted(1, 1, -1, -1) if mode in ("details", "recent", "content", "small", "list") else cell.adjusted(2, 2, -2, -2)

    def index_at(self, pos):
        pt = pos + self.offset()
        for s in self.sections:
            if not s.count or not s.top <= pt.y() < s.top + s.rows * s.ch or pt.x() < s.x0:
                continue
            col, row = (pt.x() - s.x0) // s.cw, (pt.y() - s.top) // s.ch
            if col >= s.cols or row >= s.rows:
                return -1
            k = col * s.rows + row if s.vertical else row * s.cols + col
            if k < s.count and self.plate(self.cell(s.start + k, s), s.mode).contains(pt):
                return s.start + k
            return -1
        return -1

    def section_at(self, pos):
        y = pos.y() + self.verticalScrollBar().value()
        return next((s for s in self.sections if s.title and s.y <= y < s.y + s.head), None)

    def visible_cells(self, area):
        """(section, index) for every item touching a content-coordinate rectangle."""
        for s in self.sections:
            if not s.count:
                continue
            r0, r1 = max(0, (area.top() - s.top) // s.ch), min(s.rows - 1, (area.bottom() - s.top) // s.ch)
            c0, c1 = max(0, (area.left() - s.x0) // s.cw), min(s.cols - 1, (area.right() - s.x0) // s.cw)
            for row in range(r0, r1 + 1):
                for col in range(c0, c1 + 1):
                    k = col * s.rows + row if s.vertical else row * s.cols + col
                    if k < s.count:
                        yield s, s.start + k

    def name_rect(self, i):
        """Where the name is written, for hit-testing and the rename box."""
        s, e = self.section_of(i), self.flat[i]
        r = self.plate(self.cell(i, s), s.mode)
        fm, chk = QFontMetrics(T.font()), 22 if S["checkboxes"] else 0
        w = fm.horizontalAdvance(e.label(S["show_ext"])) + 8
        if s.mode in ICON_MODES:
            size = ICON_MODES[s.mode]
            n = len(wrap_name(e.label(S["show_ext"]), s.cw - 12, 2, 12))
            return QRect(r.x() + 2, r.y() + size + 9, r.width() - 4, n * 16 + 2)
        if s.mode in ("details", "recent"):
            room = (self.width_of("name") if s.mode == "details" else r.width() // 2) - 40
            return QRect(r.x() + 32 + chk, r.y() + (r.height() - 22) // 2, min(w, room), 22)
        if s.mode in ("list", "small"):
            return QRect(r.x() + 28 + chk, r.y() + (r.height() - 22) // 2, min(w, r.width() - 30 - chk), 22)
        x = {"content": 50, "drives": 60}.get(s.mode, 62)
        return QRect(r.x() + x, r.y() + 8, min(w, r.width() - x - 6), 20)

    def ensure_visible(self, i):
        if not 0 <= i < len(self.flat):
            return
        r, o, vp = self.cell(i), self.offset(), self.viewport()
        if r.top() < o.y() + 2:
            self.verticalScrollBar().setValue(r.top() - 4 if self.section_of(i).start != i else self.section_of(i).y)
        elif r.bottom() > o.y() + vp.height():
            self.verticalScrollBar().setValue(r.bottom() - vp.height() + 4)
        if self.section_of(i).vertical:
            if r.left() < o.x():
                self.horizontalScrollBar().setValue(r.left() - LEFT)
            elif r.right() > o.x() + vp.width():
                self.horizontalScrollBar().setValue(r.right() - vp.width() + LEFT)

    # ------------------------------------------------------------- painting
    def paintEvent(self, ev):
        p = QPainter(self.viewport())
        o, dpr = self.offset(), self.devicePixelRatioF()
        area = ev.rect().translated(o)
        p.translate(-o)
        p.setFont(T.font())
        for s in self.sections:
            if s.title and s.y < area.bottom() and s.y + s.head > area.top():
                self._paint_head(p, s, dpr)
            if s.empty and not s.entries and not s.collapsed:
                p.setPen(T.text2)
                p.drawText(QRect(LEFT + 26, s.top, self.viewport().width() - 60, 34), Qt.AlignVCenter | Qt.AlignLeft, s.empty)
        kbd = QApplication.instance().property("kbd")
        active = self.hasFocus() or self.editor is not None
        for s, i in self.visible_cells(area):
            e = self.flat[i]
            r = self.plate(self.cell(i, s), s.mode)
            chosen, hot = e.id in self.sel, i == self.hover or i == self.drop_index
            if chosen:
                rounded(p, r, 4, T.item_sel_hover if hot else T.item_sel if active else T.item_sel_inactive)
            elif hot:
                rounded(p, r, 4, T.item_hover)
            if i == self.focus_i and self.hasFocus() and kbd:
                rounded(p, r, 4, None, T.item_border)
            faded = e.path in self.cut_paths or e.hidden
            if faded:
                p.setOpacity(.5)
            getattr(self, "_paint_" + ("icons" if s.mode in ICON_MODES else s.mode))(p, e, r, s, dpr)
            if S["checkboxes"] and (chosen or hot) and s.mode not in ("quick", "drives"):
                self._paint_check(p, r, s, chosen, dpr)
            if faded:
                p.setOpacity(1)
        if self.band:
            rounded(p, self.band, 0, T.band_fill, T.band_border)
        if self.message and not self.flat:
            p.resetTransform()
            p.setPen(T.text2)
            p.drawText(QRect(0, 26, self.viewport().width(), 30), Qt.AlignCenter, self.message)

    def _paint_head(self, p, s, dpr):
        r = QRect(LEFT, s.y + 3, self.viewport().width() - 2 * LEFT, s.head - 6)
        if self.hover_section is s:
            rounded(p, r, 4, T.item_hover)
        p.drawPixmap(r.x() + 8, r.center().y() - 4, glyph("chev_right" if s.collapsed else "chev_down", 10, T.text2, dpr))
        big = self.loc in ("home:", "thispc:", "network:")
        f = T.font(13 if big else 12, QFont.DemiBold if big else QFont.Normal)
        p.setFont(f)
        p.setPen(T.text)
        text = s.title + (f" ({len(s.entries)})" if s.collapsed and s.entries else "")
        p.drawText(r.adjusted(26, 0, 0, 0), Qt.AlignVCenter, text)
        if not big:
            x = r.x() + 36 + QFontMetrics(f).horizontalAdvance(text)
            p.fillRect(QRect(x, r.center().y() + 1, max(0, r.right() - x), 1), T.divider)
        p.setFont(T.font())

    def _paint_check(self, p, r, s, on, dpr):
        row = s.mode in ("details", "recent", "small", "list")
        box = QRect(r.x() + 6, r.center().y() - 7, 15, 15) if row else QRect(r.x() + 5, r.y() + 5, 16, 16)
        rounded(p, box, 3, T.accent if on else T.content, None if on else T.text3)
        if on:
            p.drawPixmap(box.x() + 2, box.y() + 2, glyph("check", 11, T.on_accent, dpr))

    def cell_text(self, e, key):
        if key == "name":
            return e.label(S["show_ext"])
        if key == "size":
            return "" if e.is_dir else fs.fmt_kb(e.size)
        if key == "type":
            return "Shortcut" if e.is_link and e.extra.get("broken") else e.type
        if key == "folder":
            return os.path.dirname(e.path)
        if key == "origin":
            return os.path.dirname(e.extra.get("origin", ""))
        return fs.fmt_date({"mtime": e.mtime, "ctime": e.ctime, "deleted": e.extra.get("deleted", 0), "atime": e.extra.get("accessed", e.atime)}[key])

    def _paint_details(self, p, e, r, s, dpr):
        x = r.x() + self.row_left() - LEFT
        f, cy = T.font(), r.center().y() + 1
        for key in self.columns:
            w = self.width_of(key)
            text = self.cell_text(e, key)
            if key == "name":
                if self.columns[0] == "name":
                    draw_entry(p, e, QRect(x + 9, cy - 8, 16, 16), dpr, False)
                p.setPen(T.text)
                p.drawText(QRect(x + 33, r.y(), w - 40, r.height()), Qt.AlignVCenter, elide(f, text, w - 42))
            else:
                p.setPen(T.text2)
                align = Qt.AlignRight if key == "size" else Qt.AlignLeft
                p.drawText(QRect(x + 9, r.y(), w - 21, r.height()), Qt.AlignVCenter | align, elide(f, text, w - 21))
            x += w

    def _paint_recent(self, p, e, r, s, dpr):
        f, cy, w = T.font(), r.center().y() + 1, r.width()
        draw_entry(p, e, QRect(r.x() + 26, cy - 8, 16, 16), dpr, False)
        a, b = int(w * .46), int(w * .66)
        p.setPen(T.text)
        p.drawText(QRect(r.x() + 52, r.y(), a - 60, r.height()), Qt.AlignVCenter, elide(f, e.label(S["show_ext"]), a - 62))
        p.setPen(T.text2)
        p.drawText(QRect(r.x() + a, r.y(), b - a - 8, r.height()), Qt.AlignVCenter, elide(f, self.cell_text(e, "atime"), b - a - 8))
        folder = os.path.dirname(e.path)
        where = folder.replace(fs.HOME, os.path.basename(fs.HOME), 1) if folder.startswith(fs.HOME) else folder
        p.drawText(QRect(r.x() + b, r.y(), w - b - 12, r.height()), Qt.AlignVCenter, elide(f, where, w - b - 12, Qt.ElideMiddle))

    def _paint_icons(self, p, e, r, s, dpr):
        size = ICON_MODES[s.mode]
        draw_entry(p, e, QRect(r.x() + (r.width() - size) // 2, r.y() + 5, size, size), dpr)
        p.setPen(T.text)
        y = r.y() + size + 9
        for line in wrap_name(e.label(S["show_ext"]), s.cw - 12, 2, 12):
            p.drawText(QRect(r.x(), y, r.width(), 16), Qt.AlignCenter, line)
            y += 16

    def _paint_small(self, p, e, r, s, dpr):
        x = r.x() + (22 if S["checkboxes"] else 0)
        draw_entry(p, e, QRect(x + 7, r.center().y() - 7, 16, 16), dpr, False)
        p.setPen(T.text)
        w = r.right() - x - 34
        p.drawText(QRect(x + 29, r.y(), w, r.height()), Qt.AlignVCenter, elide(T.font(), e.label(S["show_ext"]), w))

    _paint_list = _paint_small

    def _paint_tiles(self, p, e, r, s, dpr):
        draw_entry(p, e, QRect(r.x() + 7, r.y() + 8, 48, 48), dpr)
        lines = [e.type, "" if e.is_dir else fs.fmt_size(e.size)]
        self._lines(p, e, r, 62, lines)

    def _lines(self, p, e, r, x, extra):
        extra = [t for t in extra if t]
        y = r.y() + (r.height() - 16 * (1 + len(extra))) // 2
        w = r.width() - x - 6
        p.setPen(T.text)
        p.drawText(QRect(r.x() + x, y, w, 16), Qt.AlignVCenter, elide(T.font(), e.label(S["show_ext"]), w))
        p.setPen(T.text2)
        for t in extra:
            y += 16
            p.drawText(QRect(r.x() + x, y, w, 16), Qt.AlignVCenter, elide(T.font(), t, w))

    def _paint_quick(self, p, e, r, s, dpr):
        draw_entry(p, e, QRect(r.x() + 7, r.y() + 8, 48, 48), dpr)
        self._lines(p, e, r, 62, ["Stored locally"])
        p.drawPixmap(r.right() - 22, r.y() + 10, glyph("pin", 12, T.text3, dpr, True))

    def _paint_content(self, p, e, r, s, dpr):
        draw_entry(p, e, QRect(r.x() + 8, r.y() + 12, 32, 32), dpr)
        half = int(r.width() * .58)
        w = half - 60
        p.setPen(T.text)
        p.drawText(QRect(r.x() + 50, r.y() + 10, w, 18), Qt.AlignVCenter, elide(T.font(13), e.label(S["show_ext"]), w))
        p.setPen(T.text2)
        sub = os.path.dirname(e.path) if self.loc.startswith("search:") else f"Type: {e.type}"
        p.drawText(QRect(r.x() + 50, r.y() + 29, w, 18), Qt.AlignVCenter, elide(T.font(), sub, w, Qt.ElideMiddle))
        p.drawText(QRect(r.x() + half, r.y() + 10, r.width() - half - 10, 18), Qt.AlignVCenter, f"Date modified: {fs.fmt_date(e.mtime)}")
        if not e.is_dir:
            p.drawText(QRect(r.x() + half, r.y() + 29, r.width() - half - 10, 18), Qt.AlignVCenter, f"Size: {fs.fmt_size(e.size)}")
        p.fillRect(QRect(r.x() + 4, r.bottom() + 1, r.width() - 8, 1), T.divider)

    def _paint_drives(self, p, e, r, s, dpr):
        draw_entry(p, e, QRect(r.x() + 7, r.y() + 12, 48, 48), dpr)
        x = e.extra
        if x.get("total"):
            used = 1 - x["free"] / x["total"]
            w = r.width() - 74
            p.setPen(T.text)
            p.drawText(QRect(r.x() + 62, r.y() + 8, w, 17), Qt.AlignVCenter, elide(T.font(), e.name, w))
            bar = QRectF(r.x() + 62, r.y() + 29, w, 13)
            rounded(p, bar, 2, T.bar_track)
            fill = QRectF(bar.x(), bar.y(), max(3, bar.width() * used), bar.height())
            rounded(p, fill, 2, T.bar_full if used > .9 else T.bar_fill)
            p.setPen(T.text2)
            p.drawText(QRect(r.x() + 62, r.y() + 46, w, 17), Qt.AlignVCenter, f"{fs.fmt_size(x['free'])} free of {fs.fmt_size(x['total'])}")
        elif x.get("mounted"):
            self._lines(p, e, r, 62, [e.type])
        else:
            size = fs.fmt_size(x["raw"]) if x.get("raw") else e.type
            self._lines(p, e, r, 62, [size, "Not connected. Open to connect."])

    def _paint_gallery(self, p, e, r, s, dpr):
        r = r.adjusted(-1, -1, 1, 1)
        pm = Thumbs.get(e, round(r.width() * dpr * 1.4)) if thumbable(e) else None
        if pm:
            k = max(r.width() / pm.width(), r.height() / pm.height())
            w, h = r.width() / k, r.height() / k
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(r), pm, QRectF((pm.width() - w) / 2, (pm.height() - h) / 2, w, h))
        else:
            p.fillRect(r, T.item_hover)
            draw_entry(p, e, QRect(r.center().x() - 24, r.center().y() - 24, 48, 48), dpr, False)
        if e.ext in fs.VIDEO:
            rounded(p, QRect(r.x() + 6, r.bottom() - 25, 20, 20), 10, QColor(0, 0, 0, 150))
            p.drawPixmap(r.x() + 11, r.bottom() - 20, glyph("play", 10, QColor("#FFFFFF"), dpr, True))
        if e.id in self.sel:
            rounded(p, r.adjusted(1, 1, -1, -1), 4, None, T.accent)
            rounded(p, r.adjusted(2, 2, -2, -2), 3, None, T.accent)
            box = QRect(r.right() - 24, r.y() + 6, 18, 18)
            rounded(p, box, 4, T.accent)
            p.drawPixmap(box.x() + 3, box.y() + 3, glyph("check", 12, T.on_accent, dpr))

    # ------------------------------------------------------------- selection
    def selected(self):
        return [e for e in self.flat if e.id in self.sel]

    def _set_sel(self, ids):
        if ids != self.sel:
            self.sel = ids
            self.viewport().update()
            self.selection_changed.emit()

    def select_only(self, i, scroll=True):
        self.focus_i = self.anchor = i
        self._set_sel({self.flat[i].id} if 0 <= i < len(self.flat) else set())
        if scroll:
            self.ensure_visible(i)
        self.viewport().update()

    def select_paths(self, paths):
        hits = [self.index[p] for p in paths if p in self.index]
        if hits:
            self.focus_i = self.anchor = hits[0]
            self._set_sel({self.flat[i].id for i in hits})
            self.ensure_visible(hits[0])
        return bool(hits)

    def select_all(self):
        self._set_sel({e.id for e in self.flat})

    def select_none(self):
        self._set_sel(set())

    def select_invert(self):
        self._set_sel({e.id for e in self.flat} - self.sel)

    def _range(self, i):
        a = self.anchor if 0 <= self.anchor < len(self.flat) else i
        return {e.id for e in self.flat[min(a, i):max(a, i) + 1]}

    # ----------------------------------------------------------------- mouse
    def on_check(self, i, pos):
        if not S["checkboxes"] or i < 0:
            return False
        s = self.section_of(i)
        if s.mode in ("quick", "drives", "gallery"):
            return False
        r, pt = self.plate(self.cell(i, s), s.mode), pos + self.offset()
        if s.mode in ("details", "recent", "small", "list"):
            return pt.x() < r.x() + 24
        return QRect(r.x(), r.y(), 26, 26).contains(pt)

    def mousePressEvent(self, e):
        self.rename_timer.stop()
        i, mods = self.index_at(e.pos()), e.modifiers()
        if e.button() == Qt.MiddleButton:
            if i >= 0:
                self.middle_clicked.emit(self.flat[i])
            return
        if e.button() == Qt.RightButton:
            if i >= 0 and self.flat[i].id not in self.sel:
                self.select_only(i, False)
            elif i < 0:
                self.select_none()
            return
        if e.button() != Qt.LeftButton:
            e.ignore()
            return
        s = self.section_at(e.pos()) if i < 0 else None
        if s:
            self.toggle_section(s)
            return
        self.press_pos, self.press_index, self.pending_single = e.pos(), i, False
        self.last_click_ctrl = bool(mods & (Qt.ControlModifier | Qt.ShiftModifier))
        if i < 0:
            if not mods & (Qt.ControlModifier | Qt.ShiftModifier):
                self.select_none()
            self.band_base = set(self.sel)
            return
        ident = self.flat[i].id
        self.was_selected = ident in self.sel
        if self.on_check(i, e.pos()):
            self.focus_i = self.anchor = i
            self._set_sel(self.sel ^ {ident})
            self.press_index = None
        elif mods & Qt.ShiftModifier:
            extra = self.sel if mods & Qt.ControlModifier else set()
            self.focus_i = i
            self._set_sel(extra | self._range(i))
        elif mods & Qt.ControlModifier:
            self.focus_i = self.anchor = i
            self._set_sel(self.sel ^ {ident})
        elif ident in self.sel:
            self.pending_single = True          # may be the start of dragging the whole selection
            self.focus_i = i
        else:
            self.select_only(i, False)
            self.band_base = set()
        self.viewport().update()

    def mouseMoveEvent(self, e):
        if not e.buttons() & Qt.LeftButton:
            i = self.index_at(e.pos())
            s = self.section_at(e.pos()) if i < 0 else None
            if i != self.hover or s is not self.hover_section:
                self.hover, self.hover_section = i, s
                self.viewport().update()
            single = S["single_click"] and i >= 0
            self.viewport().setCursor(Qt.PointingHandCursor if single else Qt.ArrowCursor)
            return
        if self.press_pos is None:
            return
        if self.band is None and (e.pos() - self.press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        i = self.press_index
        if self.band is None and i is not None and i >= 0:
            pt = self.press_pos + self.offset()
            s = self.section_of(i)
            row = s.mode == "details"
            grab = not row or self.was_selected or self.name_rect(i).adjusted(-26, -6, 0, 6).contains(pt)
            if grab:
                self.pending_single = False
                self.start_drag()
                self.press_pos = None
                return
            self.band_base = set()
        if self.band is None and i is None:
            return
        self.band_from = self.band_from or self.press_pos + self.offset()
        self.band_to = e.pos()
        self._update_band()
        self.auto_scroll.start()

    def _update_band(self):
        rect = QRect(self.band_from, self.band_to + self.offset()).normalized()
        self.band = rect
        hit = {self.flat[i].id for s, i in self.visible_cells(rect) if self.plate(self.cell(i, s), s.mode).intersects(rect)}
        base = self.band_base or set()
        self._set_sel(base ^ hit if QApplication.keyboardModifiers() & Qt.ControlModifier else base | hit)
        self.viewport().update()

    def _auto_scroll(self):
        if self.band is None:
            self.auto_scroll.stop()
            return
        y, h, v = self.band_to.y(), self.viewport().height(), self.verticalScrollBar()
        step = (y - 0) // 3 if y < 0 else (y - h) // 3 if y > h else 0
        if step:
            v.setValue(v.value() + max(-40, min(40, step)))
            self._update_band()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton:
            self.context_menu.emit(self.viewport().mapToGlobal(e.pos()), self.index_at(e.pos()) >= 0)
            return
        if e.button() != Qt.LeftButton:
            return
        banded = self.band is not None
        self.band = self.band_from = None
        self.auto_scroll.stop()
        i = self.press_index
        if not banded and i is not None and i >= 0 and self.index_at(e.pos()) == i:
            if S["single_click"] and not self.last_click_ctrl:
                self.activated.emit([self.flat[i]])
            elif self.pending_single:
                only = self.sel == {self.flat[i].id}
                self.select_only(i, False)
                if only and self.name_rect(i).contains(e.pos() + self.offset()) and self.flat[i].kind == "file":
                    self.rename_timer.start()
        self.press_pos = None
        self.pending_single = False
        self.viewport().update()

    def mouseDoubleClickEvent(self, e):
        self.rename_timer.stop()
        if e.button() != Qt.LeftButton:
            return
        i = self.index_at(e.pos())
        self.press_index = None
        if i >= 0 and not S["single_click"] and not self.on_check(i, e.pos()):
            self.activated.emit([self.flat[i]])

    def leaveEvent(self, _):
        self.hover, self.hover_section = -1, None
        self.viewport().update()

    def viewportEvent(self, e):
        if e.type() == QEvent.Leave:
            self.leaveEvent(e)
        if e.type() == QEvent.ToolTip:
            i = self.index_at(e.pos())
            if i >= 0:
                QToolTip.showText(e.globalPos(), self._tip(self.flat[i]), self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(e)

    def _tip(self, e):
        if e.kind == "drive":
            x = e.extra
            return e.name + (f"\nSpace free: {fs.fmt_size(x['free'])}\nTotal size: {fs.fmt_size(x['total'])}" if x.get("total") else "")
        rows = [e.label(S["show_ext"])]
        if not e.is_dir:
            rows.append(f"Type: {e.type}")
            rows.append(f"Size: {fs.fmt_size(e.size)}")
        rows.append(f"Date modified: {fs.fmt_date(e.mtime)}")
        return "\n".join(rows)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            if e.angleDelta().y():
                self.zoomed.emit(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
            return
        self.rename_timer.stop()
        self.scroll_by_wheel(e)

    def toggle_section(self, s):
        s.collapsed = not s.collapsed
        self._reflow()
        self.sel &= set(self.index)
        self.selection_changed.emit()
        self.section_toggled.emit(s.key, s.collapsed)

    # -------------------------------------------------------------- keyboard
    def _neighbour(self, key):
        n, i = len(self.flat), self.focus_i
        if not 0 <= i < n:
            return 0
        s = self.section_of(i)
        if key == Qt.Key_Home:
            return 0
        if key == Qt.Key_End:
            return n - 1
        if key in (Qt.Key_PageUp, Qt.Key_PageDown):
            step = max(1, self.viewport().height() // s.ch - 1) * s.cols if not s.vertical else s.rows
            return max(0, min(n - 1, i + (step if key == Qt.Key_PageDown else -step)))
        if s.vertical:
            step = {Qt.Key_Up: -1, Qt.Key_Down: 1, Qt.Key_Left: -s.rows, Qt.Key_Right: s.rows}[key]
            return i + step if 0 <= i + step < n else i
        if key in (Qt.Key_Left, Qt.Key_Right):
            if s.cols == 1:
                return i
            return max(0, min(n - 1, i + (1 if key == Qt.Key_Right else -1)))
        k, col = i - s.start, (i - s.start) % s.cols
        if key == Qt.Key_Down:
            if k // s.cols < s.rows - 1:
                return min(i + s.cols, s.start + s.count - 1)
            nxt = next((t for t in self.sections if t.start >= s.start + s.count and t.count), None)
            return min(nxt.start + min(col, nxt.cols - 1), nxt.start + nxt.count - 1) if nxt else i
        if k >= s.cols:
            return i - s.cols
        prev = next((t for t in reversed(self.sections) if t.start < s.start and t.count), None)
        return min(prev.start + (prev.rows - 1) * prev.cols + min(col, prev.cols - 1), prev.start + prev.count - 1) if prev else i

    def keyPressEvent(self, e):
        key, mods = e.key(), e.modifiers()
        ctrl, shift = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier)
        moves = (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown)
        if key in moves and not mods & Qt.AltModifier and self.flat:
            i = self._neighbour(key)
            if shift:
                if not 0 <= self.anchor < len(self.flat):
                    self.anchor = i
                self.focus_i = i
                self._set_sel(self._range(i))
            elif ctrl:
                self.focus_i = i
            else:
                self.select_only(i)
            self.ensure_visible(i)
            self.viewport().update()
        elif key == Qt.Key_Space and ctrl and 0 <= self.focus_i < len(self.flat):
            self.anchor = self.focus_i
            self._set_sel(self.sel ^ {self.flat[self.focus_i].id})
        elif key == Qt.Key_Space and not self.typed and 0 <= self.focus_i < len(self.flat):
            self._set_sel(self.sel | {self.flat[self.focus_i].id})
        elif key in (Qt.Key_Return, Qt.Key_Enter) and not mods & ~Qt.KeypadModifier:
            if self.sel:
                self.activated.emit(self.selected())
        elif key == Qt.Key_Escape:
            self.select_none()
            e.ignore()
        elif key == Qt.Key_Backspace:
            self.navigate_back.emit()
        elif key == Qt.Key_Menu or (key == Qt.Key_F10 and shift):
            on = bool(self.sel)
            pt = self.name_rect(self.focus_i).bottomLeft() - self.offset() if on and 0 <= self.focus_i < len(self.flat) else QPoint(40, 40)
            self.context_menu.emit(self.viewport().mapToGlobal(pt), on)
        elif e.text() and e.text().isprintable() and not mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            self._type_ahead(e.text())
        else:
            e.ignore()

    def _type_ahead(self, ch):
        self.typed_timer.start()
        again = self.typed == ch
        self.typed = ch if again else self.typed + ch
        n, base = len(self.flat), max(0, self.focus_i) + (1 if len(self.typed) == 1 else 0)
        want = self.typed.casefold()
        for k in range(n):
            i = (base + k) % n
            if self.flat[i].name.casefold().startswith(want):
                self.select_only(i)
                return

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.viewport().update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.viewport().update()

    # ---------------------------------------------------------------- rename
    def begin_rename(self):
        items = self.selected()
        if not items or self.editor or items[0].kind != "file":
            return
        e = items[0] if self.focus_i < 0 or self.focus_i >= len(self.flat) or self.flat[self.focus_i].id not in self.sel else self.flat[self.focus_i]
        i = self.index[e.id]
        self.ensure_visible(i)
        r, s = self.name_rect(i).translated(-self.offset()), self.section_of(i)
        ed = RenameEdit(self.viewport())
        ed.setText(e.name)
        if s.mode in ICON_MODES:
            ed.setAlignment(Qt.AlignCenter)
            ed.setGeometry(r.adjusted(0, -2, 0, 0).x(), r.y() - 2, r.width(), 22)
        else:
            limit = self.width_of("name") - 36 if s.mode == "details" else self.cell(i).right() - self.offset().x() - r.x() - 4
            ed.setGeometry(r.x() - 4, r.center().y() - 11, max(60, min(limit, r.width() + 30)), 23)
            ed.textChanged.connect(lambda t: ed.resize(max(60, min(limit, QFontMetrics(T.font()).horizontalAdvance(t) + 36)), 23))
        self.editor = ed
        ed.done.connect(lambda text, step: self._end_rename(e, text, step))
        ed.cancelled.connect(lambda: self._end_rename(None, "", 0))
        ed.show()
        ed.setFocus()
        stem = e.name if e.is_dir or not e.ext else e.name[:-(len(e.ext) + 1)]
        ed.setSelection(0, len(stem))

    def _end_rename(self, e, text, step):
        ed, self.editor = self.editor, None
        if ed:
            ed.hide()
            ed.deleteLater()
        self.setFocus()
        self.viewport().update()
        if e is not None:
            self.rename_requested.emit(e, text, step)

    # --------------------------------------------------------- drag and drop
    def start_drag(self):
        items = [e for e in self.selected() if fs.is_path(e.path) and e.kind != "trash"]
        if not items:
            return
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(e.path) for e in items])
        drag, dpr = QDrag(self), self.devicePixelRatioF()
        pm = QPixmap(round(110 * dpr), round(110 * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setOpacity(.82)
        draw_entry(p, items[0], QRect(7, 7, 96, 96), dpr)
        p.setOpacity(1)
        if len(items) > 1:
            text = str(len(items))
            p.setFont(T.font(13, QFont.DemiBold))
            w = max(26, QFontMetrics(p.font()).horizontalAdvance(text) + 16)
            badge = QRectF(55 - w / 2, 48, w, 26)
            rounded(p, badge, 4, QColor("#0078D4"), QColor("#FFFFFF"))
            p.setPen(Qt.white)
            p.drawText(badge, Qt.AlignCenter, text)
        p.end()
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(55, 90))
        drag.setMimeData(data)
        drag.exec_(Qt.CopyAction | Qt.MoveAction | Qt.LinkAction, Qt.MoveAction)
        self._drag_done()

    def _drag_done(self):
        self.drop_index = -1
        if self.drop_tip:
            self.drop_tip.hide()
        self.viewport().update()

    def _drop_target(self, e):
        """(folder, name) the pointer is over, or (None, None)."""
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        i = self.index_at(e.pos())
        self.drop_index = -1
        if i >= 0 and self.flat[i].is_dir and fs.is_path(self.flat[i].path) and self.flat[i].kind != "trash":
            t = self.flat[i]
            if t.path in urls:
                return None, None, urls
            self.drop_index = i
            return t.path, t.name, urls
        if fs.is_path(self.loc) or self.loc == "trash:":
            return self.loc, fs.loc_title(self.loc), urls
        return None, None, urls

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.accept()

    def dragMoveEvent(self, e):
        target, name, urls = self._drop_target(e)
        action = drop_action(urls, target, e.keyboardModifiers()) if target else None
        same = target and e.source() is self and target == self.loc and action != Qt.CopyAction
        if not target or not urls or same:
            e.ignore()
            if self.drop_tip:
                self.drop_tip.hide()
        else:
            e.setDropAction(action)
            e.accept()
            self.drop_tip = self.drop_tip or DropTip()
            self.drop_tip.tell(action, name, self.viewport().mapToGlobal(e.pos()))
        self.viewport().update()

    def dragLeaveEvent(self, _):
        self._drag_done()

    def dropEvent(self, e):
        target, _, urls = self._drop_target(e)
        if target and urls:
            action = drop_action(urls, target, e.keyboardModifiers())
            e.setDropAction(Qt.CopyAction)      # we do the work; the source must not delete anything itself
            e.accept()
            QTimer.singleShot(0, lambda: self.dropped.emit(urls, target, action))
        self._drag_done()


def drop_action(paths, target, mods):
    """Windows rules: move within a disk, copy between disks; Ctrl copies, Shift moves, Alt links."""
    if target == "trash:":
        return Qt.MoveAction
    if mods & Qt.AltModifier or (mods & Qt.ControlModifier and mods & Qt.ShiftModifier):
        return Qt.LinkAction
    if mods & Qt.ControlModifier:
        return Qt.CopyAction
    if mods & Qt.ShiftModifier:
        return Qt.MoveAction
    try:
        dev = os.stat(target).st_dev
        return Qt.MoveAction if all(os.lstat(p).st_dev == dev for p in paths) else Qt.CopyAction
    except OSError:
        return Qt.CopyAction
