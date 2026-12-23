"""All artwork: monochrome command glyphs and coloured shell icons, drawn as SVG."""
import math
from functools import lru_cache

from PyQt5.QtCore import QByteArray, QRectF, Qt
from PyQt5.QtGui import QIcon, QImage, QPainter, QPixmap
from PyQt5.QtSvg import QSvgRenderer

from .theme import T


def _gear():
    pts, teeth = [], 8
    for i in range(teeth):
        a = 2 * math.pi * i / teeth
        for da, r in ((-.26, 4.7), (-.17, 6.2), (.17, 6.2), (.26, 4.7)):
            pts.append(f"{8 + r * math.sin(a + da):.2f} {8 - r * math.cos(a + da):.2f}")
    return f'<path d="M{" L".join(pts)}Z"/><circle cx="8" cy="8" r="2.1"/>'


# 16x16 outlines. {a} is the accent colour used for the second tone, {c} the text colour.
G = {
    "back": '<path d="M13.5 8H2.8M7.2 3.4L2.6 8L7.2 12.6"/>',
    "forward": '<path d="M2.5 8H13.2M8.8 3.4L13.4 8L8.8 12.6"/>',
    "up": '<path d="M8 13.5V2.8M3.4 7.2L8 2.6L12.6 7.2"/>',
    "refresh": '<path d="M13.2 8A5.2 5.2 0 1 1 11.5 4.1M11.9 1.6V4.5H9"/>',
    "chev_right": '<path stroke-width="1.5" d="M5.8 3L10.8 8L5.8 13"/>',
    "chev_left": '<path stroke-width="1.5" d="M10.2 3L5.2 8L10.2 13"/>',
    "chev_down": '<path stroke-width="1.5" d="M3 5.8L8 10.8L13 5.8"/>',
    "chev_up": '<path stroke-width="1.5" d="M3 10.2L8 5.2L13 10.2"/>',
    "search": '<circle cx="6.8" cy="6.8" r="4.4"/><path d="M10.1 10.1L13.8 13.8"/>',
    "close": '<path d="M3.6 3.6L12.4 12.4M12.4 3.6L3.6 12.4"/>',
    "add": '<path d="M8 2.6V13.4M2.6 8H13.4"/>',
    "win_min": '<path d="M3 8H13"/>',
    "win_max": '<rect x="3.2" y="3.2" width="9.6" height="9.6" rx="1.4"/>',
    "win_restore": '<rect x="3" y="5" width="8" height="8" rx="1.3"/><path d="M5.3 3.6A1.7 1.7 0 0 1 6.7 3H11A2 2 0 0 1 13 5V9.3A1.7 1.7 0 0 1 12.4 10.7"/>',
    "new": '<circle cx="8" cy="8" r="6"/><path stroke="{a}" d="M8 5.2V10.8M5.2 8H10.8"/>',
    "cut": '<path d="M5.6 10.5L11.2 2M10.4 10.5L4.8 2"/><circle stroke="{a}" cx="4.6" cy="12" r="1.9"/><circle stroke="{a}" cx="11.4" cy="12" r="1.9"/>',
    "copy": '<rect x="5.5" y="1.8" width="7.8" height="9.8" rx="1.4"/><path stroke="{a}" d="M3.4 4.2A1.4 1.4 0 0 0 2.7 5.4V11.9A2.3 2.3 0 0 0 5 14.2H9.6A1.4 1.4 0 0 0 10.8 13.5"/>',
    "paste": '<path d="M5.3 3H4.1A1.3 1.3 0 0 0 2.8 4.3V12.9A1.3 1.3 0 0 0 4.1 14.2H6.2M10.3 3H11.3A1.3 1.3 0 0 1 12.6 4.3V5"/><rect x="5.3" y="1.8" width="5" height="2.4" rx="1"/><rect stroke="{a}" x="7.7" y="6.4" width="5.9" height="7.8" rx="1.2"/>',
    "rename": '<path d="M9 3.8H3.4A1.5 1.5 0 0 0 1.9 5.3V10.7A1.5 1.5 0 0 0 3.4 12.2H9M13.2 3.9A1.5 1.5 0 0 1 14.2 5.3V10.7A1.5 1.5 0 0 1 13.2 12.1M4.1 10L5.9 5.9L7.7 10M4.7 8.7H7.1"/><path stroke="{a}" d="M11.1 2V14M9.7 2H12.5M9.7 14H12.5"/>',
    "share": '<path d="M6.8 3.4H4A1.6 1.6 0 0 0 2.4 5V12A1.6 1.6 0 0 0 4 13.6H11A1.6 1.6 0 0 0 12.6 12V10.8"/><path stroke="{a}" d="M10 1.9L14.2 5.6L10 9.3V7.3C7.7 7.2 6.2 8 5.2 9.7C5.3 6.4 7 4.2 10 4Z"/>',
    "delete": '<path d="M2.4 4H13.6M6.2 4V3.2A1.3 1.3 0 0 1 7.5 1.9H8.5A1.3 1.3 0 0 1 9.8 3.2V4M3.7 4L4.5 12.7A1.5 1.5 0 0 0 6 14.1H10A1.5 1.5 0 0 0 11.5 12.7L12.3 4M6.7 6.7V11.3M9.3 6.7V11.3"/>',
    "sort": '<path d="M5 13V3M2.3 5.7L5 3L7.7 5.7"/><path stroke="{a}" d="M11 3V13M8.3 10.3L11 13L13.7 10.3"/>',
    "view": '<path d="M2.2 4H3M2.2 8H3M2.2 12H3"/><path d="M5.2 4H13.8M5.2 8H13.8M5.2 12H13.8"/>',
    "more": '<g fill="{c}" stroke="none"><circle cx="3.2" cy="8" r="1.1"/><circle cx="8" cy="8" r="1.1"/><circle cx="12.8" cy="8" r="1.1"/></g>',
    "pane_details": '<rect x="1.8" y="3" width="12.4" height="10" rx="1.7"/><path d="M9 3V13"/><path stroke="{a}" d="M10.9 5.8H12.4M10.9 8H12.4"/>',
    "pane_preview": '<rect x="1.8" y="3" width="12.4" height="10" rx="1.7"/><path d="M8.4 3V13"/><path stroke="{a}" d="M10 10.6L11.3 8.6L12.6 10.6Z"/>',
    "pane_nav": '<rect x="1.8" y="3" width="12.4" height="10" rx="1.7"/><path d="M6 3V13"/>',
    "home": '<path d="M2.4 7.2L8 2.2L13.6 7.2V12.4A1.2 1.2 0 0 1 12.4 13.6H9.8V9.6H6.2V13.6H3.6A1.2 1.2 0 0 1 2.4 12.4Z"/>',
    "pin": '<path d="M9.7 1.9L14.1 6.3L11.3 7.4L9.2 9.5L8.7 12.3L3.7 7.3L6.5 6.8L8.6 4.7ZM6.1 9.9L2.2 13.8"/>',
    "unpin": '<path d="M9.7 1.9L14.1 6.3L11.3 7.4L9.2 9.5L8.7 12.3L3.7 7.3L6.5 6.8L8.6 4.7ZM6.1 9.9L2.2 13.8M2.2 2.2L13.8 13.8"/>',
    "star": '<path d="M8 1.9L9.9 5.8L14.2 6.4L11.1 9.4L11.8 13.7L8 11.7L4.2 13.7L4.9 9.4L1.8 6.4L6.1 5.8Z"/>',
    "star_fill": '<path fill="{c}" d="M8 1.9L9.9 5.8L14.2 6.4L11.1 9.4L11.8 13.7L8 11.7L4.2 13.7L4.9 9.4L1.8 6.4L6.1 5.8Z"/>',
    "undo": '<path d="M2.8 5.6H9.6A3.8 3.8 0 0 1 9.6 13.2H5.5M5.8 2.4L2.6 5.6L5.8 8.8"/>',
    "redo": '<path d="M13.2 5.6H6.4A3.8 3.8 0 0 0 6.4 13.2H10.5M10.2 2.4L13.4 5.6L10.2 8.8"/>',
    "select_all": '<rect x="2.2" y="2.2" width="11.6" height="11.6" rx="1.6"/><path stroke="{a}" d="M5 8.2L7.2 10.4L11.2 5.8"/>',
    "select_none": '<rect stroke-dasharray="2 1.7" x="2.2" y="2.2" width="11.6" height="11.6" rx="1.6"/>',
    "select_invert": '<rect stroke-dasharray="2 1.7" x="2" y="2" width="8" height="8" rx="1.2"/><rect stroke="{a}" x="6" y="6" width="8" height="8" rx="1.2"/>',
    "wrench": '<path d="M10.9 2.1A3.7 3.7 0 0 0 6.4 6.8L2.5 10.7A1.9 1.9 0 0 0 5.2 13.4L9.1 9.5A3.7 3.7 0 0 0 13.8 5L11.5 7.2L9.3 6.6L8.7 4.4Z"/>',
    "gear": _gear(),
    "open": '<path d="M2.2 11.8V4.4A1.4 1.4 0 0 1 3.6 3H6.2L7.8 4.6H12A1.4 1.4 0 0 1 13.4 6V6.6M2.4 12.6L4.3 7.6A1.4 1.4 0 0 1 5.6 6.7H13.6A.9 .9 0 0 1 14.4 7.9L12.9 12A1.6 1.6 0 0 1 11.4 13H2.9A.6 .6 0 0 1 2.4 12.6Z"/>',
    "open_with": '<rect x="2" y="2.6" width="12" height="10.8" rx="1.6"/><path d="M2 5.6H14"/><path stroke="{a}" d="M6 11L10 7.6M7.4 7.4H10.2V10.2"/>',
    "tab_new": '<path d="M1.8 12.8V5.6A1.8 1.8 0 0 1 3.6 3.8H8.4A1.8 1.8 0 0 1 10.2 5.6V7M1.8 12.8H7"/><path stroke="{a}" d="M11.4 8.8V14M8.8 11.4H14"/>',
    "window_new": '<path d="M7 13.4H3.6A1.6 1.6 0 0 1 2 11.8V4.2A1.6 1.6 0 0 1 3.6 2.6H12.4A1.6 1.6 0 0 1 14 4.2V7M2 5.6H14"/><path stroke="{a}" d="M9.4 14L14 9.4M10.6 9.2H14.2V12.8"/>',
    "folder": '<path d="M1.9 11.6V4.6A1.5 1.5 0 0 1 3.4 3.1H5.9L7.6 4.8H12.6A1.5 1.5 0 0 1 14.1 6.3V11.6A1.5 1.5 0 0 1 12.6 13.1H3.4A1.5 1.5 0 0 1 1.9 11.6ZM1.9 6.9H5.9L7.6 4.8"/>',
    "folder_new": '<path d="M7.4 13.1H3.4A1.5 1.5 0 0 1 1.9 11.6V4.6A1.5 1.5 0 0 1 3.4 3.1H5.9L7.6 4.8H12.6A1.5 1.5 0 0 1 14.1 6.3V7.4"/><path stroke="{a}" d="M11.6 9.2V14.2M9.1 11.7H14.1"/>',
    "document": '<path d="M9.2 1.8H4.6A1.4 1.4 0 0 0 3.2 3.2V12.8A1.4 1.4 0 0 0 4.6 14.2H11.4A1.4 1.4 0 0 0 12.8 12.8V5.4ZM9.2 1.8V4.4A1 1 0 0 0 10.2 5.4H12.8"/><path stroke="{a}" d="M5.6 8.4H10.4M5.6 10.9H9"/>',
    "zip": '<path d="M1.9 11.6V4.6A1.5 1.5 0 0 1 3.4 3.1H5.9L7.6 4.8H12.6A1.5 1.5 0 0 1 14.1 6.3V11.6A1.5 1.5 0 0 1 12.6 13.1H3.4A1.5 1.5 0 0 1 1.9 11.6Z"/><path stroke="{a}" d="M10.2 4.8V6.2M11.4 7.2H10.2M10.2 8.4H11.4M11.4 9.6H10.2M10.2 10.6H11.4V13"/>',
    "extract": '<path d="M7.4 13.1H3.4A1.5 1.5 0 0 1 1.9 11.6V4.6A1.5 1.5 0 0 1 3.4 3.1H5.9L7.6 4.8H12.6A1.5 1.5 0 0 1 14.1 6.3V7.2"/><path stroke="{a}" d="M8.6 11.2H14M11.8 8.8L14.2 11.2L11.8 13.6"/>',
    "copy_path": '<path d="M5.8 2.8H4A1.4 1.4 0 0 0 2.6 4.2V12.6A1.4 1.4 0 0 0 4 14H11.6A1.4 1.4 0 0 0 13 12.6V4.2A1.4 1.4 0 0 0 11.6 2.8H9.8"/><rect x="5.8" y="1.7" width="4" height="2.2" rx=".9"/><path stroke="{a}" d="M5.4 11L6.6 6.6M8 11H10.4"/>',
    "terminal": '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.7"/><path d="M4.4 6L6.6 8L4.4 10"/><path stroke="{a}" d="M8 10.3H11.2"/>',
    "check": '<path stroke-width="1.4" d="M3 8.4L6.4 11.8L13 4.8"/>',
    "bullet": '<circle cx="8" cy="8" r="2.4" fill="{c}" stroke="none"/>',
    "v_xl": '<rect x="2" y="2.6" width="12" height="10.8" rx="1.6"/><path stroke="{a}" d="M2.6 11.6L6.2 8L9 10.8L10.6 9.2L13.4 12"/>',
    "v_large": '<rect x="2.2" y="3" width="11.6" height="7.6" rx="1.4"/><path d="M4.4 13.2H11.6"/>',
    "v_medium": '<rect x="2.2" y="2.2" width="4.6" height="4.6" rx="1"/><rect x="9.2" y="2.2" width="4.6" height="4.6" rx="1"/><rect x="2.2" y="9.2" width="4.6" height="4.6" rx="1"/><rect x="9.2" y="9.2" width="4.6" height="4.6" rx="1"/>',
    "v_small": '<path d="M2.2 3.4H4.2V5.4H2.2ZM2.2 10.6H4.2V12.6H2.2ZM9 3.4H11V5.4H9ZM9 10.6H11V12.6H9ZM5.8 4.4H7M5.8 11.6H7M12.6 4.4H13.8M12.6 11.6H13.8"/>',
    "v_list": '<path d="M2.4 3.6H3M2.4 6.6H3M2.4 9.6H3M2.4 12.6H3M5 3.6H7M5 6.6H7M5 9.6H7M5 12.6H7M9.4 3.6H10M9.4 6.6H10M9.4 9.6H10M12 3.6H13.8M12 6.6H13.8M12 9.6H13.8"/>',
    "v_details": '<path d="M2.2 3.6H13.8M2.2 6.6H13.8M2.2 9.6H13.8M2.2 12.6H13.8"/>',
    "v_tiles": '<rect x="2.2" y="2.6" width="4" height="4" rx=".8"/><rect x="2.2" y="9.4" width="4" height="4" rx=".8"/><path d="M8.4 3.6H13.8M8.4 5.8H12M8.4 10.4H13.8M8.4 12.6H12"/>',
    "v_content": '<path d="M2.2 8H13.8"/><rect x="2.2" y="2.4" width="3.4" height="3.4" rx=".7"/><rect x="2.2" y="10.2" width="3.4" height="3.4" rx=".7"/><path d="M7.6 4H13.8M7.6 11.8H13.8"/>',
    "group": '<path d="M5.4 4H13.8M5.4 12H13.8"/><path stroke="{a}" d="M2.2 2.4V5.6M2.2 10.4V13.6"/><path d="M5.4 8H13.8"/>',
    "filter": '<path d="M2.4 4.4H13.6M4.6 8H11.4M6.8 11.6H9.2"/>',
    "eye": '<path d="M1.8 8.4C4 3.6 12 3.6 14.2 8.4"/><circle cx="8" cy="9" r="2.2"/>',
    "shortcut": '<path d="M7 3.4H4A1.6 1.6 0 0 0 2.4 5V12A1.6 1.6 0 0 0 4 13.6H11A1.6 1.6 0 0 0 12.6 12V9"/><path stroke="{a}" d="M6.8 9.2L13.4 2.6M9.4 2.4H13.6V6.6"/>',
    "restore": '<path d="M2.4 4H8M3.7 4L4.5 12.7A1.5 1.5 0 0 0 6 14.1H10A1.5 1.5 0 0 0 11.5 12.7L11.8 9.6"/><path stroke="{a}" d="M10.2 7H13.6V3.6M13.4 6.8L9.6 3"/>',
    "empty_bin": '<path d="M2.4 4H13.6M6.2 4V3.2A1.3 1.3 0 0 1 7.5 1.9H8.5A1.3 1.3 0 0 1 9.8 3.2V4M3.7 4L4.5 12.7A1.5 1.5 0 0 0 6 14.1H10A1.5 1.5 0 0 0 11.5 12.7L12.3 4"/><path stroke="{a}" d="M6.3 7.2L9.7 10.8M9.7 7.2L6.3 10.8"/>',
    "eject": '<path d="M8 3L13.2 9.4H2.8ZM2.8 12.6H13.2"/>',
    "info": '<circle cx="8" cy="8" r="6"/><path d="M8 7.4V11"/><circle cx="8" cy="5.2" r=".4" fill="{c}"/>',
    "warning": '<path d="M8 2.4L14.4 13.4H1.6ZM8 6.4V9.8"/><circle cx="8" cy="11.6" r=".35" fill="{c}"/>',
    "pause": '<path d="M5.4 3.4V12.6M10.6 3.4V12.6"/>',
    "play": '<path d="M4.6 2.9L12.8 8L4.6 13.1Z"/>',
    "clock": '<circle cx="8" cy="8" r="6"/><path d="M8 4.4V8.2L10.6 9.8"/>',
    "wallpaper": '<rect x="1.8" y="2.6" width="12.4" height="8.6" rx="1.5"/><path d="M5.4 13.8H10.6M8 11.2V13.8"/><path stroke="{a}" d="M2.4 9.8L6 6.6L8.6 9L10.2 7.6L13.6 10.4"/>',
    "mail": '<rect x="1.8" y="3.2" width="12.4" height="9.6" rx="1.6"/><path d="M2 4.8L8 8.8L14 4.8"/>',
    "bluetooth": '<path d="M4.4 5L11.4 11L8 14V2L11.4 5L4.4 11"/>',
    "theme": '<circle cx="8" cy="8" r="6"/><path fill="{c}" stroke="none" d="M8 2A6 6 0 0 1 8 14Z"/>',
    "skip": '<path d="M2.6 9.6A5.4 5.4 0 0 1 12.6 7.8M13.2 4.4V8.2H9.4"/><circle cx="7.8" cy="12" r="1"/>',
    "compare": '<rect x="1.9" y="4.2" width="5" height="8" rx="1"/><rect stroke="{a}" x="9.1" y="4.2" width="5" height="8" rx="1"/>',
}


def _svg(body, box=16, extra=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box} {box}" {extra}>{body}</svg>'


def _render(svg, size, dpr):
    px = max(1, round(size * dpr))
    img = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, px, px))
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


@lru_cache(maxsize=2048)
def _glyph(name, size, dpr, colour, accent):
    body = G[name].replace("{a}", accent).replace("{c}", colour)
    return _render(_svg(body, 16, f'fill="none" stroke="{colour}" stroke-width="1.05" '
                                  'stroke-linecap="round" stroke-linejoin="round"'), size, dpr)


def glyph(name, size=16, colour=None, dpr=2.0, mono=False):
    colour = colour or T.text
    main = colour.name()
    accent = main if mono or colour == T.disabled else T.accent.name()
    return _glyph(name, size, dpr, main, accent)


# ---------------------------------------------------------------- coloured art
def _grad(gid, *stops, x2=0, y2=1):
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return f'<linearGradient id="{gid}" x1="0" y1="0" x2="{x2}" y2="{y2}">{s}</linearGradient>'


_BACK = "M4 13A4 4 0 0 1 8 9H16.6A4 4 0 0 1 19.4 10.2L21.5 12.3A4 4 0 0 0 24.3 13.5H40A4 4 0 0 1 44 17.5V34H4Z"
_FRONT = "M4 20.6A3.4 3.4 0 0 1 7.4 17.2H18.2A4 4 0 0 0 20.8 16.2L22.3 14.9A4 4 0 0 1 24.9 13.9H40.4A3.6 3.6 0 0 1 44 17.5V36.6A3.6 3.6 0 0 1 40.4 40.2H7.6A3.6 3.6 0 0 1 4 36.6Z"


def _folder(back1, back2, front1, front2, mark="", peek=""):
    return _svg(
        f'<defs>{_grad("b", (0, back1), (1, back2))}{_grad("f", (0, front1), (1, front2))}</defs>'
        f'<path d="{_BACK}" fill="url(#b)"/>{peek}<path d="{_FRONT}" fill="url(#f)"/>'
        f'<path d="M4 20.8A3.4 3.4 0 0 1 7.4 17.5H18.2A4 4 0 0 0 20.8 16.5L22.3 15.2A4 4 0 0 1 24.9 14.2H40.4A3.6 3.6 0 0 1 44 17.8" '
        f'fill="none" stroke="#FFFFFF" stroke-opacity=".45" stroke-width=".7"/>{mark}', 48)


_W = 'fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
_YELLOW = ("#F2AE2E", "#DE9217", "#FFE08C", "#FFC03A")
_PEEK = '<rect x="8" y="11.6" width="32" height="14" rx="1.6" fill="#FFFFFF"/><rect x="8" y="11.6" width="32" height="14" rx="1.6" fill="none" stroke="#D0D0D0" stroke-width=".5"/>'

_PAGE = ('<defs>' + _grad("p", (0, "#FFFFFF"), (1, "#EDEFF2")) + '</defs>'
         '<path d="M12 3.5H29.5L39 13V42A2.6 2.6 0 0 1 36.4 44.6H11.6A2.6 2.6 0 0 1 9 42V6.1A2.6 2.6 0 0 1 11.6 3.5Z" fill="url(#p)" stroke="#B4B9C0" stroke-width=".9"/>'
         '<path d="M29.5 3.5V10.4A2.6 2.6 0 0 0 32.1 13H39Z" fill="#CFD4DA" stroke="#B4B9C0" stroke-width=".9" stroke-linejoin="round"/>')


def _page(body=""):
    return _svg(_PAGE + body, 48)


def _badge(label, colour, art=""):
    size = {1: 13, 2: 10.5, 3: 9, 4: 7.4}.get(len(label), 6.2)
    return _page(f'{art}<rect x="4" y="24" width="30" height="15.4" rx="3" fill="{colour}"/>'
                 f'<text x="19" y="{31.7 + size * .36:.1f}" font-family="Open Sans, DejaVu Sans, sans-serif" font-weight="700" '
                 f'font-size="{size}" text-anchor="middle" fill="#FFFFFF">{label}</text>')


_LINES = '<g stroke="#8A9099" stroke-width="1.5" stroke-linecap="round"><path d="M14.5 19H33.5M14.5 24H33.5M14.5 29H33.5M14.5 34H27"/></g>'
_TOPLINES = '<g stroke="#A7ADB6" stroke-width="1.5" stroke-linecap="round"><path d="M14 11H24M14 16H33M14 20.6H33"/></g>'


def _drive(extra="", light="#5BD15B"):
    return _svg('<defs>' + _grad("t", (0, "#E9EBEE"), (1, "#C9CDD3")) + _grad("s", (0, "#9DA3AC"), (1, "#7D848E")) + '</defs>'
                '<path d="M9.4 15H38.6L44.5 27H3.5Z" fill="url(#t)"/>'
                '<path d="M3.5 27H44.5V33.5A2.5 2.5 0 0 1 42 36H6A2.5 2.5 0 0 1 3.5 33.5Z" fill="url(#s)"/>'
                f'<rect x="35" y="30.4" width="5" height="2.2" rx="1.1" fill="{light}"/>{extra}', 48)


_PC = ('<defs>' + _grad("m", (0, "#6CD0F7"), (1, "#1F86D6"), x2=1) + '</defs>'
       '<rect x="4" y="7.5" width="40" height="27" rx="3" fill="#5D6671"/><rect x="6.4" y="9.9" width="35.2" height="22.2" rx="1.2" fill="url(#m)"/>'
       '<path d="M20 34.5H28V39H20Z" fill="#8C949E"/><path d="M14 40.4A1.8 1.8 0 0 1 15.8 38.6H32.2A1.8 1.8 0 0 1 34 40.4V41H14Z" fill="#5D6671"/>')

ART = {
    "folder": _folder(*_YELLOW),
    "folder_full": _folder(*_YELLOW, peek=_PEEK),
    "folder_back": _svg(f'<defs>{_grad("b", (0, "#F2AE2E"), (1, "#DE9217"))}</defs><path d="{_BACK}" fill="url(#b)"/>', 48),
    "folder_front": _svg(f'<defs>{_grad("f", (0, "#FFE08C"), (1, "#FFC03A"))}</defs><path d="{_FRONT}" fill="url(#f)"/>', 48),
    "f_desktop": _folder("#2AA0C8", "#167A9E", "#6FD6F0", "#2BA3CB", f'<g {_W}><rect x="16.5" y="22" width="15" height="10" rx="1.4"/><path d="M21 35.2H27"/></g>'),
    "f_documents": _folder("#6B8CAB", "#4E6D8C", "#B3CBE0", "#7296B8", f'<g {_W}><path d="M19 20.8H26L30 24.8V35.2H19Z"/><path d="M22 28H27M22 31.4H27"/></g>'),
    "f_downloads": _folder("#1FA07A", "#127A5B", "#66DBB0", "#23A67E", f'<g {_W}><path d="M24 20.8V31M19.6 27L24 31.4L28.4 27M18 35H30"/></g>'),
    "f_pictures": _folder("#2C85D8", "#1B63AE", "#7CC0F7", "#2F89DC", f'<g {_W}><rect x="16" y="21" width="16" height="13.4" rx="1.6"/><path d="M16.6 32.4L21.8 27L25.6 31L27.8 28.8L31.6 32.4"/></g>'),
    "f_music": _folder("#E0714A", "#C04A3A", "#FFB07A", "#E5694F", f'<g {_W}><path d="M21 32.6V22.4L30 20.8V31"/><circle cx="18.9" cy="32.6" r="2.1"/><circle cx="27.9" cy="31" r="2.1"/></g>'),
    "f_videos": _folder("#8552C9", "#6538A6", "#C39BF3", "#8957CF", f'<g {_W}><rect x="15.6" y="21.4" width="16.8" height="12.6" rx="1.8"/><path d="M22.2 24.8L27.2 27.7L22.2 30.6Z" fill="#FFFFFF"/></g>'),
    "f_home": _folder(*_YELLOW, mark='<circle cx="24" cy="24.6" r="3.6" fill="#8A5A00"/><path d="M16.8 35.4A7.2 6 0 0 1 31.2 35.4Z" fill="#8A5A00"/>'),
    "file": _page(),
    "text": _page(_LINES),
    "richtext": _page(_LINES + '<rect x="14.5" y="8" width="9" height="6.4" rx="1" fill="#2B7CD3"/>'),
    "image": _page('<defs>' + _grad("k", (0, "#8FD3FF"), (1, "#2E8DE0")) + '</defs><rect x="13" y="17" width="22" height="19" rx="1.8" fill="url(#k)"/><circle cx="29.6" cy="22.4" r="2.2" fill="#FFF3B0"/><path d="M13 32.6L20 25.4L26 31.4L29.4 28.2L35 33.4V34.2A1.8 1.8 0 0 1 33.2 36H14.8A1.8 1.8 0 0 1 13 34.2Z" fill="#1560AB"/>'),
    "audio": _page('<circle cx="24" cy="27" r="10.6" fill="#E5694F"/><path d="M21.6 31.6V22.4L28.8 21V30" fill="none" stroke="#FFF" stroke-width="1.8" stroke-linejoin="round"/><circle cx="19.9" cy="31.6" r="1.8" fill="#FFF"/><circle cx="27.1" cy="30" r="1.8" fill="#FFF"/>'),
    "video": _page('<rect x="12.6" y="18" width="22.8" height="17.6" rx="2.6" fill="#8957CF"/><path d="M21.2 22.6L28.6 26.8L21.2 31Z" fill="#FFF"/>'),
    "archive": _folder(*_YELLOW, mark='<g fill="#6B6F76"><rect x="31.2" y="14" width="4.6" height="26.2" fill="#E9ECEF"/><path d="M31.6 15.4H33.6V17.4H31.6ZM33.4 17.4H35.4V19.4H33.4ZM31.6 19.4H33.6V21.4H31.6ZM33.4 21.4H35.4V23.4H33.4Z"/><rect x="31.4" y="25" width="4.2" height="6.6" rx="1.2"/></g>'),
    "pdf": _badge("PDF", "#D93831", _TOPLINES),
    "word": _badge("W", "#2368C4", _TOPLINES),
    "excel": _badge("X", "#1E7F47", _TOPLINES),
    "powerpoint": _badge("P", "#CB4A2B", _TOPLINES),
    "exe": _svg('<defs>' + _grad("w", (0, "#FFFFFF"), (1, "#E6EAEF")) + '</defs><rect x="4.5" y="8" width="39" height="32" rx="3" fill="url(#w)" stroke="#A8AFB8"/><path d="M4.5 11A3 3 0 0 1 7.5 8H40.5A3 3 0 0 1 43.5 11V15.4H4.5Z" fill="#2B88D9"/><g fill="#FFF"><circle cx="33" cy="11.7" r="1.1"/><circle cx="36.6" cy="11.7" r="1.1"/><circle cx="40.2" cy="11.7" r="1.1"/></g><rect x="9" y="20" width="12" height="14" rx="1.5" fill="#9CCBF1"/><path d="M25 22H39M25 27H39M25 32H34" stroke="#A8AFB8" stroke-width="1.8" stroke-linecap="round"/>', 48),
    "font": _page('<text x="24" y="33" font-family="Open Sans, serif" font-weight="600" font-size="19" text-anchor="middle" fill="#3B4654">Aa</text>'),
    "disk": _page('<circle cx="24" cy="27.4" r="10.4" fill="#B9C3CE" stroke="#8D97A3"/><circle cx="24" cy="27.4" r="3.2" fill="#F5F6F8" stroke="#8D97A3"/>'),
    "drive": _drive(),
    "drive_os": _drive('<g fill="#1F86D6"><rect x="6" y="5" width="7.4" height="7.4" rx=".7"/><rect x="14.4" y="5" width="7.4" height="7.4" rx=".7"/><rect x="6" y="13.4" width="7.4" height="7.4" rx=".7"/><rect x="14.4" y="13.4" width="7.4" height="7.4" rx=".7"/></g>'),
    "drive_off": _drive(light="#B8BEC6"),
    "usb": _svg('<rect x="15" y="4" width="18" height="12" rx="1.4" fill="#C9CDD3"/><rect x="19" y="8" width="3.4" height="4" fill="#6A717B"/><rect x="25.6" y="8" width="3.4" height="4" fill="#6A717B"/><path d="M11 18A3 3 0 0 1 14 15H34A3 3 0 0 1 37 18V41A3 3 0 0 1 34 44H14A3 3 0 0 1 11 41Z" fill="#5D6671"/><rect x="21" y="36.4" width="6" height="2.4" rx="1.2" fill="#5BD15B"/>', 48),
    "optical": _svg('<circle cx="24" cy="24" r="19" fill="#C9D3DE" stroke="#97A2AE"/><path d="M24 5A19 19 0 0 1 43 24L30 24A6 6 0 0 0 24 18Z" fill="#E7EEF5"/><circle cx="24" cy="24" r="6" fill="#F7F9FB" stroke="#97A2AE"/><circle cx="24" cy="24" r="2.4" fill="#97A2AE"/>', 48),
    "thispc": _svg(_PC, 48),
    "network": _svg('<g transform="translate(0,-2) scale(.86)">' + _PC + '</g><circle cx="35" cy="34" r="11" fill="#2FA36B"/><g fill="none" stroke="#FFF" stroke-width="1.6"><circle cx="35" cy="34" r="7.6"/><path d="M27.4 34H42.6M35 26.4C30.6 30.6 30.6 37.4 35 41.6C39.4 37.4 39.4 30.6 35 26.4"/></g>', 48),
    "home": _svg('<defs>' + _grad("h", (0, "#FFD27A"), (1, "#F39C2C")) + '</defs><path d="M8 22V39.4A3 3 0 0 0 11 42.4H37A3 3 0 0 0 40 39.4V22L24 8Z" fill="url(#h)"/><path d="M19 42.4V31A2 2 0 0 1 21 29H27A2 2 0 0 1 29 31V42.4Z" fill="#8F5310"/><path d="M4.6 24.4L24 7L43.4 24.4" fill="none" stroke="#C2502C" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round"/>', 48),
    "gallery": _svg('<defs>' + _grad("g", (0, "#7CC0F7"), (1, "#2577CC")) + '</defs><rect x="12" y="5" width="31" height="27" rx="4" fill="#A9C9EA"/><rect x="5" y="12" width="33" height="30" rx="4" fill="url(#g)"/><circle cx="28.8" cy="20.4" r="3" fill="#FFF"/><path d="M5 36L15.4 25.4L24.4 34.6L29 30.4L38 38.6A4 4 0 0 1 34 42H9A4 4 0 0 1 5 38Z" fill="#FFF" fill-opacity=".9"/>', 48),
    "bin_empty": _svg('<defs>' + _grad("r", (0, "#EAF1F8"), (1, "#B9C9D9")) + '</defs><path d="M9 11H39L35.6 40.6A3.6 3.6 0 0 1 32 43.8H16A3.6 3.6 0 0 1 12.4 40.6Z" fill="url(#r)" fill-opacity=".92" stroke="#93A6B9"/><rect x="7" y="7.4" width="34" height="5" rx="2.4" fill="#D7E2EC" stroke="#93A6B9"/><g fill="none" stroke="#2B7CD3" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 26L24 19.6L28 26M29.6 28.6L31 32.4H25.4M22.6 32.4H17L18.6 28.4"/></g>', 48),
    "bin_full": _svg('<defs>' + _grad("r", (0, "#EAF1F8"), (1, "#B9C9D9")) + '</defs><path d="M12 10L17 2.6L24 6L30.4 1.8L36.6 10Z" fill="#FFF" stroke="#A9B4C0"/><path d="M9 11H39L35.6 40.6A3.6 3.6 0 0 1 32 43.8H16A3.6 3.6 0 0 1 12.4 40.6Z" fill="url(#r)" fill-opacity=".92" stroke="#93A6B9"/><rect x="7" y="8.4" width="34" height="5" rx="2.4" fill="#D7E2EC" stroke="#93A6B9"/><g fill="none" stroke="#2B7CD3" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 26L24 19.6L28 26M29.6 28.6L31 32.4H25.4M22.6 32.4H17L18.6 28.4"/></g>', 48),
    "app": _svg('<defs>' + _grad("w", (0, "#6CB8F5"), (1, "#2577CC")) + '</defs><rect x="6" y="6" width="36" height="36" rx="8" fill="url(#w)"/><path d="M16 24H32M24 16V32" stroke="#FFF" stroke-width="3.4" stroke-linecap="round"/>', 48),
    "search": _svg('<circle cx="21" cy="21" r="13" fill="#CDE6FA" fill-opacity=".5" stroke="#3A96DD" stroke-width="4"/><path d="M31 31L42 42" stroke="#6A717B" stroke-width="5.4" stroke-linecap="round"/>', 48),
}

# Simplified 16px versions, as used in the navigation pane.
SMALL = {
    "f_desktop": '<rect x="1" y="2.4" width="14" height="10.4" rx="1.6" fill="#1C9CC9"/><rect x="2.2" y="3.6" width="11.6" height="6.4" rx=".6" fill="#8FE3FA"/><rect x="5" y="13.4" width="6" height="1" rx=".5" fill="#7D8892"/>',
    "f_documents": '<path d="M4 1H9.6L13 4.4V13.6A1.4 1.4 0 0 1 11.6 15H4.4A1.4 1.4 0 0 1 3 13.6V2.4A1.4 1.4 0 0 1 4.4 1Z" fill="#7FA6CB"/><path d="M9.6 1V3.2A1.2 1.2 0 0 0 10.8 4.4H13Z" fill="#CFE0F0"/><path d="M5.2 7.4H10.8M5.2 9.6H10.8M5.2 11.8H8.8" stroke="#FFF" stroke-width="1" stroke-linecap="round"/>',
    "f_downloads": '<path d="M8 1.6V9.6M4.4 6.4L8 10L11.6 6.4" fill="none" stroke="#1FA97F" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><rect x="2" y="12.4" width="12" height="2.2" rx="1.1" fill="#1FA97F"/>',
    "f_pictures": '<rect x="1" y="2" width="14" height="12" rx="1.8" fill="#2F8FE6"/><circle cx="11" cy="5.6" r="1.4" fill="#FFF"/><path d="M1 12L5.6 7.2L9.4 11L11 9.6L15 12.8A1.8 1.8 0 0 1 13.2 14H2.8A1.8 1.8 0 0 1 1 12.2Z" fill="#BFE0FF"/>',
    "f_music": '<circle cx="8" cy="8" r="7" fill="#E8694C"/><path d="M6.6 10.8V5L11 4.2V9.8" fill="none" stroke="#FFF" stroke-width="1.2" stroke-linejoin="round"/><circle cx="5.5" cy="10.8" r="1.2" fill="#FFF"/><circle cx="9.9" cy="9.8" r="1.2" fill="#FFF"/>',
    "f_videos": '<rect x="1" y="2.6" width="14" height="10.8" rx="2" fill="#8957CF"/><path d="M6.4 5.4L10.8 8L6.4 10.6Z" fill="#FFF"/>',
    "f_home": '<circle cx="8" cy="4.8" r="3.2" fill="#3A96DD"/><path d="M2 14.4A6 5.4 0 0 1 14 14.4Z" fill="#3A96DD"/>',
}

CODE = {
    "py": "#3572A5", "js": "#C9A400", "ts": "#2F74C0", "jsx": "#C9A400", "tsx": "#2F74C0", "html": "#E34C26", "htm": "#E34C26",
    "css": "#663399", "scss": "#C6538C", "json": "#6B7280", "xml": "#0E7C86", "yaml": "#B45309", "yml": "#B45309", "toml": "#9C4221",
    "c": "#5C6BC0", "h": "#5C6BC0", "cpp": "#00599C", "hpp": "#00599C", "cc": "#00599C", "cs": "#178600", "java": "#B07219",
    "go": "#00A0C6", "rs": "#B7410E", "rb": "#AA1E1E", "php": "#6C71B0", "sh": "#3C873A", "bash": "#3C873A", "ps1": "#2B5797",
    "sql": "#B45309", "md": "#4B5563", "ipynb": "#E46E2E", "qml": "#2FA84F", "ui": "#2FA84F", "tex": "#3D6117", "lua": "#2B2B80",
    "kt": "#8F4BD8", "swift": "#E0562C", "dart": "#0E86C1", "m": "#C0562C", "r": "#1F6FBF", "cmake": "#1F6FBF", "ino": "#00878F",
    "csv": "#1E7F47", "svg": "#D97706", "deb": "#A80030", "rpm": "#A80030", "log": "#6B7280", "ini": "#6B7280", "conf": "#6B7280",
    "cfg": "#6B7280", "srt": "#6B7280", "stl": "#0E7C86", "step": "#0E7C86", "stp": "#0E7C86", "obj": "#0E7C86",
}


@lru_cache(maxsize=4096)
def _art(name, size, dpr):
    if name.startswith("code:"):
        ext = name[5:]
        svg = _badge(ext.upper()[:4], CODE.get(ext, "#5B6675"), _TOPLINES)
    elif size <= 24 and name in SMALL:
        svg = _svg(SMALL[name], 16)
    else:
        svg = ART.get(name, ART["file"])
    return _render(svg, size, dpr)


def art(name, size=16, dpr=2.0):
    return _art(name, size, dpr)


@lru_cache(maxsize=512)
def theme_icon(name, size, dpr):
    """An icon from the desktop's icon theme or an absolute path; None when missing."""
    icon = QIcon(name) if name.startswith("/") else QIcon.fromTheme(name)
    if icon.isNull():
        return None
    pm = icon.pixmap(round(size * dpr), round(size * dpr))
    if pm.isNull():
        return None
    pm = pm.scaled(round(size * dpr), round(size * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


def qicon(name, colour=None, mono=False):
    icon = QIcon()
    icon.addPixmap(glyph(name, 16, colour, 2.0, mono))
    return icon


def app_icon():
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(art("folder_full", s, 1.0))
    return icon
