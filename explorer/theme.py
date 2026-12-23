"""Windows 11 colour tokens, fonts and the wallpaper-tinted "Mica" backdrop."""
import os
from urllib.parse import unquote, urlparse

from PyQt5.QtCore import QObject, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QImage, QImageReader

DARK = dict(
    mica="#202020", strip_fallback="#202020", navrow="#2C2C2C", command="#242424",
    content="#191919", window_border="#4A4A4A",
    text="#FFFFFF", text2="#C8C8C8", text3="#9A9A9A", disabled="#6E6E6E",
    divider="#333333", stroke="#3A3A3A",
    field="#383838", field_hover="#3F3F3F", field_focus="#1F1F1F", field_border="#454545",
    control="#373737", control_hover="#3E3E3E", control_press="#323232", control_border="#484848",
    subtle_hover="#14FFFFFF", subtle_press="#0CFFFFFF", subtle_checked="#1AFFFFFF",
    accent="#4CC2FF", accent_hover="#47B1E8", accent_press="#42A1D2", on_accent="#000000",
    flyout="#2C2C2C", flyout_border="#454545", flyout_hover="#14FFFFFF",
    item_hover="#2B2B2B", item_sel="#3A3A3A", item_sel_hover="#454545", item_sel_inactive="#303030",
    item_border="#5C5C5C", nav_hover="#2A2A2A", nav_sel="#363636",
    band_fill="#404CC2FF", band_border="#4CC2FF",
    bar_track="#454545", bar_fill="#26A0DA", bar_full="#E0483E",
    scroll="#9A9A9A", scroll_track="#262626",
    dialog="#2B2B2B", dialog_footer="#202020", danger="#FF99A4", success="#6CCB5F",
    tooltip="#2C2C2C", close="#C42B1C", graph_fill="#06B025",
)
LIGHT = dict(
    mica="#EEF1F6", strip_fallback="#E8ECF3", navrow="#F8FAFD", command="#FCFDFE",
    content="#FFFFFF", window_border="#C4C7CC",
    text="#1A1A1A", text2="#5C5C5C", text3="#6E6E6E", disabled="#A0A0A0",
    divider="#E5E5E5", stroke="#E0E0E0",
    field="#FFFFFF", field_hover="#FAFBFC", field_focus="#FFFFFF", field_border="#DFE2E7",
    control="#FDFDFD", control_hover="#F6F6F6", control_press="#F0F0F0", control_border="#D3D3D3",
    subtle_hover="#0D000000", subtle_press="#08000000", subtle_checked="#12000000",
    accent="#0067C0", accent_hover="#1975C5", accent_press="#3183CA", on_accent="#FFFFFF",
    flyout="#F9F9F9", flyout_border="#D0D0D0", flyout_hover="#0D000000",
    item_hover="#E5F3FF", item_sel="#CCE8FF", item_sel_hover="#BFE2FF", item_sel_inactive="#E3E3E3",
    item_border="#99D1FF", nav_hover="#F0F0F0", nav_sel="#E3EDF8",
    band_fill="#400078D7", band_border="#0078D7",
    bar_track="#E6E6E6", bar_fill="#26A0DA", bar_full="#DA2626",
    scroll="#868686", scroll_track="#F3F3F3",
    dialog="#FFFFFF", dialog_footer="#F3F3F3", danger="#C42B1C", success="#0F7B0F",
    tooltip="#F9F9F9", close="#C42B1C", graph_fill="#06B025",
)

FONT_CHOICES = ("Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", "Selawik",
                "Open Sans", "Noto Sans", "Ubuntu Sans", "DejaVu Sans")


class Theme(QObject):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.dark = True
        self.mode = "system"
        self._c = {}
        self._family = None
        self._mica = None
        self._mica_key = None
        self._gsettings = None
        self._apply(True)

    # -- colours -----------------------------------------------------------
    def _apply(self, dark):
        self.dark = dark
        self._c = {k: QColor(v) for k, v in (DARK if dark else LIGHT).items()}
        self._mica = None
        self._mica_key = None

    def __getattr__(self, name):
        colours = self.__dict__.get("_c") or {}
        if name in colours:
            return colours[name]
        raise AttributeError(name)

    def css(self, name):
        q = self._c[name]
        return f"rgba({q.red()},{q.green()},{q.blue()},{q.alphaF():.3f})"

    # -- system preference ---------------------------------------------------
    def start(self, mode):
        try:
            from gi.repository import Gio
            source = Gio.SettingsSchemaSource.get_default()
            if source and source.lookup("org.gnome.desktop.interface", True):
                self._gsettings = Gio.Settings.new("org.gnome.desktop.interface")
                self._gsettings.connect("changed::color-scheme", lambda *_: self.set_mode(self.mode))
        except Exception:
            self._gsettings = None
        self.set_mode(mode, force=True)

    def icon_theme(self):
        try:
            return self._gsettings.get_string("icon-theme")
        except Exception:
            return ""

    def system_dark(self):
        try:
            return "dark" in self._gsettings.get_string("color-scheme")
        except Exception:
            return False

    def set_mode(self, mode, force=False):
        self.mode = mode
        dark = self.system_dark() if mode == "system" else mode == "dark"
        if force or dark != self.dark:
            self._apply(dark)
            self.changed.emit()

    # -- fonts ---------------------------------------------------------------
    @property
    def family(self):
        if self._family is None:
            have = set(QFontDatabase().families())
            self._family = next((f for f in FONT_CHOICES if f in have), QFont().family())
        return self._family

    def font(self, px=12, weight=QFont.Normal):
        f = QFont(self.family)
        f.setPixelSize(px)
        f.setWeight(weight)
        return f

    # -- Mica ------------------------------------------------------------------
    def _wallpaper_path(self):
        try:
            from gi.repository import Gio
            s = Gio.Settings.new("org.gnome.desktop.background")
            uri = s.get_string("picture-uri-dark" if self.dark else "picture-uri")
            return unquote(urlparse(uri).path)
        except Exception:
            return ""

    def mica_image(self):
        """The wallpaper, blurred beyond recognition, or None."""
        if self._mica_key is None:
            self._mica_key = self._wallpaper_path() or "-"
            self._mica = None
            if os.path.isfile(self._mica_key):
                reader = QImageReader(self._mica_key)
                reader.setAutoTransform(True)
                size = reader.size()
                if size.isValid():
                    reader.setScaledSize(size.scaled(QSize(96, 96), Qt.KeepAspectRatioByExpanding))
                img = reader.read()
                if not img.isNull():
                    img = img.convertToFormat(QImage.Format_RGB32)
                    img = img.scaled(9, 5, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                    self._mica = img.scaled(384, 216, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return self._mica

    def paint_mica(self, painter, rect, global_rect, screen_rect, active=True):
        """Fill rect with Mica as seen at global_rect on screen_rect."""
        painter.fillRect(rect, self._c["strip_fallback"])
        img = self.mica_image() if active else None
        if img is None or screen_rect.width() <= 0 or screen_rect.height() <= 0:
            return
        sx, sy = img.width() / screen_rect.width(), img.height() / screen_rect.height()
        src = QRectF((global_rect.x() - screen_rect.x()) * sx, (global_rect.y() - screen_rect.y()) * sy,
                     global_rect.width() * sx, global_rect.height() * sy)
        painter.save()
        painter.setOpacity(0.16 if self.dark else 0.14)
        painter.drawImage(QRectF(rect), img, src)
        painter.restore()


T = Theme()
