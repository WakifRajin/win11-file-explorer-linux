"""Reusable Windows 11 style building blocks."""
from PyQt5.QtCore import (QEasingCurve, QEvent, QEventLoop, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import (QAbstractButton, QAbstractScrollArea, QAction, QApplication, QCheckBox, QHBoxLayout, QLabel,
                             QLineEdit, QMenu, QRadioButton, QScrollBar, QSizePolicy, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget,
                             QWidgetAction)

from . import x11
from .icons import app_icon, art, glyph
from .theme import T


def app_stylesheet():
    return f"""
    QToolTip {{ background: {T.css('tooltip')}; color: {T.css('text')}; border: 1px solid {T.css('flyout_border')}; padding: 5px 8px; }}
    QAbstractScrollArea::corner {{ background: transparent; border: 0; }}
    QLabel {{ color: {T.css('text')}; background: transparent; }}
    QLineEdit, QPlainTextEdit {{ background: {T.css('field')}; color: {T.css('text')}; border: 1px solid {T.css('field_border')};
        border-radius: 4px; padding: 0 9px; selection-background-color: #0078D4; selection-color: white; }}
    QLineEdit:focus {{ background: {T.css('field_focus')}; }}
    QLineEdit:disabled {{ color: {T.css('disabled')}; }}
    """


def rounded(p, rect, radius, fill=None, border=None):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(rect)
    if border is not None:
        r.adjust(.5, .5, -.5, -.5)
    p.setPen(QPen(border, 1) if border is not None else Qt.NoPen)
    p.setBrush(fill if fill is not None else Qt.NoBrush)
    p.drawRoundedRect(r, radius, radius)
    p.restore()


def elide(font, text, width, mode=Qt.ElideRight):
    return QFontMetrics(font).elidedText(text, mode, max(0, int(width)))


def focus_ring(p, rect, radius=4):
    rounded(p, QRectF(rect).adjusted(.5, .5, -.5, -.5), radius, None, T.text)


def paint_shadow(p, inner, margin, radius, strength):
    """Soft shadow made of one-pixel rings, darkest next to the window."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(Qt.NoBrush)
    for i in range(margin):
        a = strength * (1 - i / margin) ** 2.4
        p.setPen(QPen(QColor(0, 0, 0, int(a)), 1.2))
        r = QRectF(inner).adjusted(-i - .5, -i - .5, i + .5, i + .5)
        p.drawRoundedRect(r, radius + i, radius + i)
    p.restore()


# ------------------------------------------------------------------- window frame
class FluentWindow(QWidget):
    """Frameless window with Windows 11 corners, border, shadow and resize edges."""
    SHADOW, RADIUS, GRIP = 22, 8, 7
    resizable = True

    def __init__(self, parent=None, flags=Qt.Window):
        super().__init__(parent, flags | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setWindowIcon(app_icon())
        self._apply_margins()
        T.changed.connect(self._theme_changed)

    def _theme_changed(self):
        self.update()

    @property
    def shadow(self):
        return 0 if self.windowState() & (Qt.WindowMaximized | Qt.WindowFullScreen) else self.SHADOW

    def inner(self):
        m = self.shadow
        return self.rect().adjusted(m, m, -m, -m)

    def _apply_margins(self):
        m = self.shadow
        self.setContentsMargins(m, m, m, m)

    def _sync_shadow(self):
        x11.set_shadow(self, self.shadow, self.GRIP if self.resizable else 0)

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_shadow()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self._sync_shadow()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange:
            self._apply_margins()
            self._sync_shadow()
        if e.type() in (QEvent.WindowStateChange, QEvent.ActivationChange):
            self.update()

    # -- painting -----------------------------------------------------------
    def body_path(self, rect, top=False, bottom=False):
        """rect as a path, rounded where it touches the window's corners."""
        r = self.RADIUS if self.shadow else 0
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        path = QPainterPath()
        rt, rb = (r if top else 0), (r if bottom else 0)
        path.moveTo(x + rt, y)
        path.lineTo(x + w - rt, y)
        path.arcTo(x + w - 2 * rt, y, 2 * rt, 2 * rt, 90, -90) if rt else None
        path.lineTo(x + w, y + h - rb)
        path.arcTo(x + w - 2 * rb, y + h - 2 * rb, 2 * rb, 2 * rb, 0, -90) if rb else None
        path.lineTo(x + rb, y + h)
        path.arcTo(x, y + h - 2 * rb, 2 * rb, 2 * rb, 270, -90) if rb else None
        path.lineTo(x, y + rt)
        path.arcTo(x, y, 2 * rt, 2 * rt, 180, -90) if rt else None
        path.closeSubpath()
        return path

    def paint_body(self, p, inner):
        p.fillPath(self.body_path(QRectF(inner), True, True), T.dialog)

    def mica_brush(self, rect):
        """Horizontal slice of the blurred wallpaper behind rect, as a gradient."""
        base = T.strip_fallback
        img = T.mica_image() if self.isActiveWindow() else None
        screen = self.screen().geometry() if hasattr(self, "screen") else QGuiApplication.primaryScreen().geometry()
        if img is None:
            return base
        g = QLinearGradient(rect.left(), 0, rect.right(), 0)
        origin, k = self.mapToGlobal(rect.center()), .17 if T.dark else .15
        left = self.mapToGlobal(rect.topLeft()).x()
        for i in range(9):
            gx = left + rect.width() * i / 8 - screen.x()
            c = img.pixelColor(max(0, min(img.width() - 1, int(gx * img.width() / screen.width()))),
                               max(0, min(img.height() - 1, int((origin.y() - screen.y()) * img.height() / screen.height()))))
            g.setColorAt(i / 8, QColor(*(round(b + (w - b) * k) for b, w in ((base.red(), c.red()), (base.green(), c.green()), (base.blue(), c.blue())))))
        return g

    def paintEvent(self, e):
        p = QPainter(self)
        inner, m = self.inner(), self.shadow
        if m and not inner.adjusted(8, 8, -8, -8).contains(e.rect()):
            paint_shadow(p, inner, m, self.RADIUS, 70 if self.isActiveWindow() else 34)
        p.setRenderHint(QPainter.Antialiasing)
        self.paint_body(p, inner)
        if m:
            p.setPen(QPen(T.window_border, 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(inner).adjusted(.25, .25, -.25, -.25), self.RADIUS, self.RADIUS)

    # -- moving and resizing ---------------------------------------------------
    def _edges(self, pos):
        if not self.resizable or not self.shadow:
            return Qt.Edges()
        r, k = self.inner(), 12
        edges = Qt.Edges()
        if pos.x() < r.left() + 1 or (pos.x() < r.left() + k and not r.contains(pos)):
            edges |= Qt.LeftEdge
        if pos.x() > r.right() - 1 or (pos.x() > r.right() - k and not r.contains(pos)):
            edges |= Qt.RightEdge
        if pos.y() < r.top() + 1 or (pos.y() < r.top() + k and not r.contains(pos)):
            edges |= Qt.TopEdge
        if pos.y() > r.bottom() - 1 or (pos.y() > r.bottom() - k and not r.contains(pos)):
            edges |= Qt.BottomEdge
        return edges

    def mouseMoveEvent(self, e):
        edges = self._edges(e.pos())
        shapes = {int(Qt.LeftEdge): Qt.SizeHorCursor, int(Qt.RightEdge): Qt.SizeHorCursor, int(Qt.TopEdge): Qt.SizeVerCursor, int(Qt.BottomEdge): Qt.SizeVerCursor,
                  int(Qt.LeftEdge | Qt.TopEdge): Qt.SizeFDiagCursor, int(Qt.RightEdge | Qt.BottomEdge): Qt.SizeFDiagCursor,
                  int(Qt.RightEdge | Qt.TopEdge): Qt.SizeBDiagCursor, int(Qt.LeftEdge | Qt.BottomEdge): Qt.SizeBDiagCursor}
        self.setCursor(shapes.get(int(edges), Qt.ArrowCursor))

    def leaveEvent(self, e):
        self.unsetCursor()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            edges = self._edges(e.pos())
            if int(edges):
                self.windowHandle().startSystemResize(edges)


# ------------------------------------------------------------------------ buttons
class FlatButton(QAbstractButton):
    """Icon and/or text button with subtle hover, used in the toolbar and address row."""

    def __init__(self, icon="", text="", tip="", chevron=False, parent=None, size=16, height=32, mono=False, pad=8):
        super().__init__(parent)
        self.glyph_name, self.chevron, self.icon_px, self.h, self.mono, self.pad = icon, chevron, size, height, mono, pad
        self.compact = False
        self.danger = False
        self.menu_open = False
        self.setText(text)
        self.setToolTip(tip)
        self.setAccessibleName(tip or text)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        T.changed.connect(self.update)

    def set_glyph(self, name):
        if name != self.glyph_name:
            self.glyph_name = name
            self.update()

    def label(self):
        return "" if self.compact and self.glyph_name else self.text()

    def sizeHint(self):
        w = self.pad * 2
        if self.glyph_name:
            w += self.icon_px
        if self.label():
            w += QFontMetrics(T.font()).horizontalAdvance(self.label()) + (8 if self.glyph_name else 0)
        if self.chevron:
            w += 14
        return QSize(max(w, self.h if not self.label() else 0), self.h)

    def paintEvent(self, _):
        p = QPainter(self)
        on = self.isEnabled()
        down, hover = on and (self.isDown() or self.menu_open), on and self.underMouse()
        if down:
            rounded(p, self.rect(), 4, T.subtle_press)
        elif hover:
            rounded(p, self.rect(), 4, T.subtle_hover)
        elif self.isChecked():
            rounded(p, self.rect(), 4, T.subtle_checked)
        colour = T.text if on else T.disabled
        x, h, dpr = self.pad, self.height(), self.devicePixelRatioF()
        if self.glyph_name:
            if not self.label() and not self.chevron:
                x = (self.width() - self.icon_px) // 2
            p.drawPixmap(x, (h - self.icon_px) // 2, glyph(self.glyph_name, self.icon_px, colour, dpr, self.mono))
            x += self.icon_px + 8
        if self.label():
            p.setFont(T.font())
            p.setPen(colour)
            w = QFontMetrics(T.font()).horizontalAdvance(self.label())
            p.drawText(QRect(x, 0, w + 4, h), Qt.AlignVCenter, self.label())
            x += w + 6
        if self.chevron:
            p.drawPixmap(self.width() - self.pad - 9, (h - 9) // 2 + 1, glyph("chev_down", 9, T.text2 if on else T.disabled, dpr))
        if self.hasFocus() and QApplication.instance().property("kbd"):
            focus_ring(p, self.rect())

    def attach_menu(self, factory):
        """Open the menu built by factory() below the button."""
        def show():
            m = factory()
            self.menu_open = True
            m.aboutToHide.connect(self._menu_closed)
            m.open_at(self.mapToGlobal(QPoint(0, self.height() + 3)))
        self.pressed.connect(show)

    def _menu_closed(self):
        self.menu_open = False
        self.setDown(False)
        self.update()


class CaptionButton(FlatButton):
    def __init__(self, icon, tip, close=False, parent=None):
        super().__init__(icon, "", tip, parent=parent, size=12, mono=True)
        self.is_close = close
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(46, 32)

    def paintEvent(self, _):
        p = QPainter(self)
        hover, colour = self.underMouse(), T.text if self.window().isActiveWindow() else T.text3
        if hover or self.isDown():
            fill = QColor(T.close) if self.is_close else QColor(T.subtle_press if self.isDown() else T.subtle_hover)
            if self.is_close:
                fill.setAlpha(230 if self.isDown() else 255)
                colour = QColor("#FFFFFF")
                win = self.window()
                corner = getattr(win, "shadow", 0) and self.mapTo(win, self.rect().topRight()).x() >= win.inner().right() - 1
                if corner:
                    path = QPainterPath()
                    path.addRoundedRect(QRectF(self.rect()).adjusted(-20, 0, -1, 20), 7, 7)
                    p.setRenderHint(QPainter.Antialiasing)
                    p.setClipRect(self.rect())
                    p.fillPath(path, fill)
                    fill = None
            if fill is not None:
                p.fillRect(self.rect(), fill)
        p.drawPixmap((self.width() - 12) // 2, (self.height() - 12) // 2, glyph(self.glyph_name, 12, colour, self.devicePixelRatioF(), True))


class PushButton(QAbstractButton):
    """Standard dialog button; accent=True for the primary action."""

    def __init__(self, text, accent=False, parent=None, chevron=False, glyph_name=""):
        super().__init__(parent)
        self.accent, self.chevron, self.glyph_name = accent, chevron, glyph_name
        self.setText(text)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        T.changed.connect(self.update)

    def sizeHint(self):
        w = QFontMetrics(T.font()).horizontalAdvance(self.text()) + 28 + (16 if self.chevron else 0) + (22 if self.glyph_name else 0)
        return QSize(max(w, 88), 30)

    def paintEvent(self, _):
        p = QPainter(self)
        on, down, hover = self.isEnabled(), self.isDown(), self.underMouse()
        if self.accent and on:
            fill, text, border = (T.accent_press if down else T.accent_hover if hover else T.accent), T.on_accent, None
        else:
            fill, border = (T.control_press if down or not on else T.control_hover if hover else T.control), T.control_border
            text = T.text if on else T.disabled
        rounded(p, self.rect(), 4, fill, border)
        p.setFont(T.font())
        p.setPen(text)
        r = self.rect().adjusted(12, 0, -12, 0)
        if self.glyph_name:
            w = QFontMetrics(T.font()).horizontalAdvance(self.text()) + 22
            x = (self.width() - w) // 2
            p.drawPixmap(x, (self.height() - 16) // 2, glyph(self.glyph_name, 16, text, self.devicePixelRatioF(), self.accent))
            p.drawText(QRect(x + 22, 0, w, self.height()), Qt.AlignVCenter, self.text())
        elif self.chevron:
            p.drawText(r, Qt.AlignVCenter | Qt.AlignLeft, elide(T.font(), self.text(), r.width() - 14))
            p.drawPixmap(self.width() - 21, (self.height() - 9) // 2, glyph("chev_down", 9, T.text2, self.devicePixelRatioF()))
        else:
            p.drawText(self.rect(), Qt.AlignCenter, self.text())
        if self.hasFocus() and QApplication.instance().property("kbd"):
            focus_ring(p, self.rect())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)


class LinkButton(QAbstractButton):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(QFontMetrics(T.font()).horizontalAdvance(self.text()) + 4, 20)

    def paintEvent(self, _):
        p = QPainter(self)
        f = T.font()
        f.setUnderline(self.underMouse() or self.hasFocus())
        p.setFont(f)
        p.setPen(T.accent)
        p.drawText(self.rect(), Qt.AlignVCenter, self.text())


class DropButton(PushButton):
    """A small combo box."""
    chosen = pyqtSignal(object)

    def __init__(self, choices, value, parent=None):
        super().__init__("", chevron=True, parent=parent)
        self.choices, self.value = choices, value
        self._sync()
        self.clicked.connect(self._open)

    def _sync(self):
        self.setText(next((t for v, t in self.choices if v == self.value), ""))
        self.update()

    def sizeHint(self):
        m = QFontMetrics(T.font())
        return QSize(max(m.horizontalAdvance(t) for _, t in self.choices) + 48, 30)

    def _open(self):
        m = FluentMenu(self)
        for v, t in self.choices:
            m.item(t, lambda v=v: self._pick(v), mark="bullet", checked=v == self.value)
        m.open_at(self.mapToGlobal(QPoint(0, self.height() + 2)))

    def _pick(self, v):
        self.value = v
        self._sync()
        self.chosen.emit(v)


def _paint_toggle(w, radio):
    p = QPainter(w)
    on, hover = w.isEnabled(), w.underMouse()
    y = (w.height() - 18) // 2
    r = QRect(0, y, 18, 18)
    radius = 9 if radio else 4
    if w.isChecked() or w.checkState() == Qt.PartiallyChecked if not radio else w.isChecked():
        rounded(p, r, radius, (T.accent_hover if hover else T.accent) if on else T.disabled)
        if radio:
            rounded(p, r.adjusted(5, 5, -5, -5), 4, T.on_accent)
        elif w.checkState() == Qt.PartiallyChecked:
            rounded(p, QRect(5, y + 8, 8, 2), 1, T.on_accent)
        else:
            p.drawPixmap(3, y + 3, glyph("check", 12, T.on_accent, w.devicePixelRatioF()))
    else:
        rounded(p, r, radius, T.control_hover if hover else T.control, T.text3 if on else T.disabled)
    p.setFont(T.font())
    p.setPen(T.text if on else T.disabled)
    p.drawText(QRect(26, 0, w.width() - 26, w.height()), Qt.AlignVCenter, w.text())
    if w.hasFocus() and QApplication.instance().property("kbd"):
        focus_ring(p, w.rect())


class Check(QCheckBox):
    def sizeHint(self):
        return QSize(QFontMetrics(T.font()).horizontalAdvance(self.text()) + 32, 26)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        _paint_toggle(self, False)


class Radio(QRadioButton):
    def sizeHint(self):
        return QSize(QFontMetrics(T.font()).horizontalAdvance(self.text()) + 32, 26)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        _paint_toggle(self, True)


class TextField(QLineEdit):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setFont(T.font())
        self.setMinimumHeight(32)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        colour = T.accent if self.hasFocus() else T.text3
        w = 2 if self.hasFocus() else 1
        p.setPen(QPen(colour, w, cap=Qt.RoundCap))
        y = self.height() - w / 2 - .2
        p.drawLine(QPointF(4, y), QPointF(self.width() - 4, y))

    def contextMenuEvent(self, e):
        edit_menu(self).open_at(e.globalPos())


def edit_menu(w):
    m = FluentMenu(w)
    sel = w.hasSelectedText()
    m.item("Undo", w.undo, "undo", "Ctrl+Z", enabled=w.isUndoAvailable())
    m.addSeparator()
    m.item("Cut", w.cut, "cut", "Ctrl+X", enabled=sel and not w.isReadOnly())
    m.item("Copy", w.copy, "copy", "Ctrl+C", enabled=sel)
    m.item("Paste", w.paste, "paste", "Ctrl+V", enabled=not w.isReadOnly())
    m.item("Select all", w.selectAll, "select_all", "Ctrl+A")
    return m


# --------------------------------------------------------------------------- menus
class FluentMenu(QMenu):
    MARGIN, ROW = 14, 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setFont(T.font())
        m = self.MARGIN
        self.setContentsMargins(m, m, m, m)
        self.marks = False
        self._parent_menu = None
        self._style()

    def _left(self):
        return 40 + (20 if self.marks else 0)

    def _style(self):
        self.setStyleSheet(f"""
            QMenu {{ background: transparent; border: 0; padding: 0; }}
            QMenu::item {{ min-height: {self.ROW}px; padding: 0 30px 0 {self._left()}px; margin: 0; }}
            QMenu::separator {{ height: 1px; margin: 4px 0; }}""")

    def item(self, text, fn=None, icon="", shortcut="", enabled=True, mark="", checked=False, pixmap=None):
        a = QAction(text.replace("&", "&&") + (f"\t{shortcut}" if shortcut else ""), self)
        a.setProperty("glyph", icon)
        a.pixmap = pixmap
        a.setEnabled(enabled)
        if mark:
            a.setCheckable(True)
            a.setChecked(checked)
            a.setProperty("mark", mark)
            if not self.marks:
                self.marks = True
                self._style()
        if fn:
            a.triggered.connect(lambda *_: fn())
        self.addAction(a)
        return a

    def sub(self, text, icon="", enabled=True):
        m = FluentMenu(self)
        m._parent_menu = self
        a = self.addMenu(m)
        a.setText(text)
        a.setProperty("glyph", icon)
        a.setEnabled(enabled)
        return m

    def icon_row(self, buttons):
        """The row of cut / copy / rename / share / delete buttons on top of a context menu."""
        host = QWidget(self)
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        for icon, tip, fn, enabled in buttons:
            b = RowButton(icon, tip, host)
            b.setEnabled(enabled)
            b.clicked.connect(lambda _=False, fn=fn: (self.close(), fn()))
            lay.addWidget(b)
        lay.addStretch(1)
        a = QWidgetAction(self)
        a.setDefaultWidget(host)
        self.addAction(a)
        self.addSeparator()

    def open_at(self, pos, above=False):
        m = self.MARGIN
        self.ensurePolished()
        y = pos.y() - self.sizeHint().height() + m if above else pos.y() - m
        self.popup(QPoint(pos.x() - m, y))

    def showEvent(self, e):
        super().showEvent(e)
        if self._parent_menu and self._parent_menu.isVisible():
            shift = 2 * self.MARGIN - 2
            right = self.x() > self._parent_menu.x()
            self.move(self.x() - shift if right else self.x() + shift, self.y())

    def paintEvent(self, _):
        p = QPainter(self)
        m, dpr = self.MARGIN, self.devicePixelRatioF()
        box = self.rect().adjusted(m, m, -m, -m)
        paint_shadow(p, box, m, 8, 62 if T.dark else 30)
        rounded(p, box.adjusted(-1, -3, 1, 3), 8, T.flyout, T.flyout_border)
        p.setFont(T.font())
        for a in self.actions():
            r = self.actionGeometry(a)
            if not a.isVisible() or isinstance(a, QWidgetAction):
                continue
            if a.isSeparator():
                y = r.center().y()
                p.fillRect(QRect(box.left(), y, box.width(), 1), T.divider if T.dark else T.stroke)
                continue
            r = QRect(box.left() + 4, r.y(), box.width() - 8, r.height())
            on = a.isEnabled()
            if a == self.activeAction() and on:
                rounded(p, r.adjusted(0, 1, 0, -1), 4, T.flyout_hover)
            colour, x, cy = T.text if on else T.disabled, r.x() + 10, r.center().y() + 1
            if self.marks:
                if a.isCheckable() and a.isChecked():
                    p.drawPixmap(x - 3, cy - 8, glyph(a.property("mark"), 16, colour, dpr))
                x += 20
            if getattr(a, "pixmap", None) is not None:
                p.drawPixmap(x - 1, cy - 8, a.pixmap)
            elif a.property("glyph"):
                p.drawPixmap(x - 1, cy - 8, glyph(a.property("glyph"), 16, colour, dpr))
            text, _, keys = a.text().replace("&&", "&").partition("\t")
            p.setPen(colour)
            tx = m + self._left() - 4
            p.drawText(QRect(tx, r.y(), r.right() - tx - 8, r.height()), Qt.AlignVCenter, text)
            if keys:
                p.setPen(T.text3 if on else T.disabled)
                p.drawText(r.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, keys)
            if a.menu():
                p.drawPixmap(r.right() - 18, cy - 5, glyph("chev_right", 10, T.text2 if on else T.disabled, dpr))


class RowButton(FlatButton):
    def __init__(self, icon, tip, parent=None):
        super().__init__(icon, "", tip, parent=parent)
        self.setFixedSize(40, 34)
        self.setFocusPolicy(Qt.NoFocus)


# ----------------------------------------------------------------------- scrolling
class FluentScrollBar(QScrollBar):
    """Thin line at rest; widens with arrows under the pointer."""

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WA_Hover)
        self.setMouseTracking(True)
        self.near = 0.0
        self.anim = QTimer(self, interval=16, timeout=self._step)

    def sizeHint(self):
        return QSize(14, 60) if self.orientation() == Qt.Vertical else QSize(60, 14)

    def event(self, e):
        if e.type() in (QEvent.HoverEnter, QEvent.HoverLeave, QEvent.MouseButtonRelease):
            self.anim.start()
        return super().event(e)

    def _step(self):
        goal = 1.0 if self.underMouse() or self.isSliderDown() else 0.0
        self.near += max(-.2, min(.2, goal - self.near))
        if abs(self.near - goal) < .01:
            self.near = goal
            self.anim.stop()
        self.update()

    def paintEvent(self, _):
        if self.maximum() <= self.minimum():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        s = self.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, self)
        vertical = self.orientation() == Qt.Vertical
        if self.near:
            track = QColor(T.scroll_track)
            track.setAlphaF(self.near)
            rounded(p, self.rect().adjusted(1, 1, -1, -1), 6, track)
        thick = 2 + 4 * self.near
        if vertical:
            r = QRectF((self.width() - thick) / 2, s.y() + 1, thick, max(18, s.height() - 2))
        else:
            r = QRectF(s.x() + 1, (self.height() - thick) / 2, max(18, s.width() - 2), thick)
        p.setPen(Qt.NoPen)
        p.setBrush(T.scroll)
        p.drawRoundedRect(r, thick / 2, thick / 2)
        if self.near == 1.0:
            w, h = self.width(), self.height()
            if vertical:
                shapes = ([(w / 2 - 3.5, 10), (w / 2 + 3.5, 10), (w / 2, 5.5)], [(w / 2 - 3.5, h - 10), (w / 2 + 3.5, h - 10), (w / 2, h - 5.5)])
            else:
                shapes = ([(10, h / 2 - 3.5), (10, h / 2 + 3.5), (5.5, h / 2)], [(w - 10, h / 2 - 3.5), (w - 10, h / 2 + 3.5), (w - 5.5, h / 2)])
            for s in shapes:
                p.drawPolygon(QPolygonF([QPointF(*c) for c in s]))


class SmoothScroller:
    """Mixin for QAbstractScrollArea: fluent bars plus eased wheel scrolling."""

    def init_scrolling(self):
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.setVerticalScrollBar(FluentScrollBar(Qt.Vertical, self))
        self.setHorizontalScrollBar(FluentScrollBar(Qt.Horizontal, self))
        self._ease = QPropertyAnimation(self)
        self._ease.setPropertyName(b"value")
        self._ease.setDuration(170)
        self._ease.setEasingCurve(QEasingCurve.OutCubic)
        self._goal = None

    def scroll_by_wheel(self, e):
        pixels = e.pixelDelta()
        horizontal = bool(e.modifiers() & Qt.ShiftModifier) or (self.verticalScrollBar().maximum() == 0 and self.horizontalScrollBar().maximum() > 0)
        bar = self.horizontalScrollBar() if horizontal else self.verticalScrollBar()
        if not pixels.isNull():
            bar.setValue(bar.value() - (pixels.y() or pixels.x()))
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - (pixels.x() if not horizontal else 0))
        else:
            step = (e.angleDelta().y() or e.angleDelta().x()) / 120 * 100
            running = self._ease.state() == QPropertyAnimation.Running and self._ease.targetObject() is bar
            goal = (self._goal if running else bar.value()) - step
            self._goal = max(bar.minimum(), min(bar.maximum(), int(goal)))
            self._ease.stop()
            self._ease.setTargetObject(bar)
            self._ease.setStartValue(bar.value())
            self._ease.setEndValue(self._goal)
            self._ease.start()
        e.accept()


# ------------------------------------------------------------------------- dialogs
class DialogTitle(QWidget):
    def __init__(self, dialog, title, icon=None):
        super().__init__(dialog)
        self.setFixedHeight(32)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 0, 0)
        lay.setSpacing(8)
        self.icon = QLabel()
        self.icon.setVisible(icon is not None)
        if icon is not None:
            self.icon.setPixmap(icon)
        self.label = QLabel(title)
        self.label.setFont(T.font())
        self.close_button = CaptionButton("close", "Close", True, self)
        self.close_button.clicked.connect(dialog.reject)
        lay.addWidget(self.icon)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.close_button)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()


class FluentDialog(FluentWindow):
    SHADOW = 20
    resizable = False
    finished = pyqtSignal(object)

    def __init__(self, title, parent=None, icon=None, width=420, footer=True, modal=True):
        super().__init__(parent.window() if parent else None, Qt.Dialog)
        self.setAttribute(Qt.WA_DeleteOnClose)
        if modal and parent:
            self.setWindowModality(Qt.WindowModal)
        self.setWindowTitle(title)
        self.result_value = None
        self.done_flag = False
        outer = QVBoxLayout(self)
        m = self.SHADOW
        outer.setContentsMargins(0, 0, 0, 0)
        self.setContentsMargins(m, m, m, m)
        outer.setSpacing(0)
        self.title_bar = DialogTitle(self, title, icon)
        outer.addWidget(self.title_bar)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(24, 12, 24, 20)
        self.body.setSpacing(10)
        outer.addLayout(self.body, 1)
        self.footer = None
        if footer:
            self.footer = QWidget(self)
            self.footer.setFixedHeight(66)
            self.buttons = QHBoxLayout(self.footer)
            self.buttons.setContentsMargins(24, 0, 24, 0)
            self.buttons.setSpacing(8)
            self.buttons.addStretch(1)
            outer.addWidget(self.footer)
        self.setFixedWidth(width + 2 * m)

    def paint_body(self, p, inner):
        p.fillPath(self.body_path(QRectF(inner), True, True), T.dialog)
        if self.footer:
            r = QRectF(inner.left(), self.footer.mapTo(self, QPoint(0, 0)).y(), inner.width(), self.footer.height())
            p.fillPath(self.body_path(r, False, True), T.dialog_footer)
            p.fillRect(QRectF(r.x(), r.y(), r.width(), 1), T.divider)

    def text(self, text, px=12, weight=QFont.Normal, colour="text", wrap=True):
        lab = QLabel(text)
        lab.setTextFormat(Qt.PlainText)
        lab.setFont(T.font(px, weight))
        lab.setStyleSheet(f"color: {T.css(colour)}")
        lab.setWordWrap(wrap)
        self.body.addWidget(lab)
        return lab

    def button(self, text, value=None, accent=False, fn=None):
        b = PushButton(text, accent)
        b.clicked.connect(fn or (lambda: self.finish(value)))
        self.buttons.addWidget(b)
        if accent:
            b.setFocus()
        return b

    def finish(self, value):
        if self.done_flag:
            return
        self.done_flag = True
        self.result_value = value
        self.finished.emit(value)
        self.close()

    def reject(self):
        self.finish(None)

    def closeEvent(self, e):
        if not self.done_flag:
            self.done_flag = True
            self.finished.emit(None)
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(e)

    def open(self):
        self.adjustSize()
        parent = self.parentWidget()
        area = (parent.window().frameGeometry() if parent else QGuiApplication.primaryScreen().availableGeometry())
        self.move(area.center() - self.rect().center())
        self.show()
        return self

    def run(self):
        """Show and wait; returns the chosen value or None."""
        loop, box = QEventLoop(), []
        self.finished.connect(lambda v: (box.append(v), loop.quit()))
        self.open()
        loop.exec_()
        return box[0] if box else None


def message(parent, title, text, icon="info", buttons=(("OK", True, True),), detail=""):
    """buttons: (label, value, is_primary). Returns the value, or None when dismissed."""
    d = FluentDialog(title, parent, art("folder_full", 16, 2.0), width=430)
    row = QHBoxLayout()
    row.setSpacing(16)
    pic = QLabel()
    colour = {"warning": QColor("#F7B500"), "error": T.danger}.get(icon, T.accent)
    pic.setPixmap(glyph("warning" if icon in ("warning", "error") else icon, 32, colour, 2.0, True))
    pic.setAlignment(Qt.AlignTop)
    row.addWidget(pic)
    col = QVBoxLayout()
    col.setSpacing(6)
    lab = QLabel(text)
    lab.setTextFormat(Qt.PlainText)
    lab.setFont(T.font(13))
    lab.setWordWrap(True)
    lab.setMinimumWidth(320)
    col.addWidget(lab)
    if detail:
        sub = QLabel(detail)
        sub.setTextFormat(Qt.PlainText)
        sub.setFont(T.font())
        sub.setStyleSheet(f"color: {T.css('text2')}")
        sub.setWordWrap(True)
        col.addWidget(sub)
    row.addLayout(col, 1)
    d.body.addLayout(row)
    for label, value, primary in buttons:
        d.button(label, value, primary)
    return d.run()
