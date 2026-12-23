"""Tells the window manager which part of a window is only shadow (X11 only; no-op elsewhere)."""
import ctypes
import ctypes.util

from PyQt5.QtWidgets import QApplication

_x = None


class _Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short), ("w", ctypes.c_ushort), ("h", ctypes.c_ushort)]


def _open():
    global _x
    if _x is None:
        _x = False
        if QApplication.platformName() != "xcb":
            return _x
        try:
            lib, ext = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXext.so.6")
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XInternAtom.restype = ctypes.c_ulong
            lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            lib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
            lib.XFlush.argtypes = [ctypes.c_void_p]
            ext.XShapeCombineRectangles.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
            handler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda d, e: 0)
            lib.XSetErrorHandler(handler)       # a window closing mid-call must not end the program
            display = lib.XOpenDisplay(None)
            if display:
                _x = (lib, ext, display, lib.XInternAtom(display, b"_GTK_FRAME_EXTENTS", 0), handler)
        except (OSError, AttributeError):
            pass
    return _x


def set_shadow(widget, margin, grip=0):
    """margin: shadow width in logical pixels. grip: how much of it still reacts to the mouse."""
    x = _open()
    if not x or not widget.windowHandle():
        return
    lib, ext, display, atom, _ = x
    QApplication.sync()
    k = widget.devicePixelRatioF()
    m, wid = round(margin * k), int(widget.winId())
    lib.XChangeProperty(display, wid, atom, 6, 32, 0, (ctypes.c_long * 4)(m, m, m, m), 4)
    inset = round(max(0, margin - grip) * k)
    r = _Rect(inset, inset, max(1, round(widget.width() * k) - 2 * inset), max(1, round(widget.height() * k) - 2 * inset))
    ext.XShapeCombineRectangles(display, wid, 2, 0, 0, ctypes.byref(r), 1, 0, 3)
    lib.XFlush(display)
