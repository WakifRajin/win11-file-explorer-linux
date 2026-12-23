"""Background thumbnails for pictures, videos, PDFs and folder previews."""
import hashlib
import os
import shutil
import subprocess
import threading
from collections import OrderedDict

from PyQt5.QtCore import QObject, QRectF, QRunnable, QSize, Qt, QThreadPool, pyqtSignal
from PyQt5.QtGui import QImage, QImageReader, QPainter, QPixmap

from . import fs, icons

CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "win11-file-explorer", "thumbs")
VIDEO_TOOL, PDF_TOOL = shutil.which("ffmpegthumbnailer"), shutil.which("pdftoppm")
MAX_BYTES = 220 << 20


def thumbable(e):
    if e.is_dir or e.extra.get("broken") or e.path.startswith("/run/user/"):
        return False
    return e.ext in fs.IMAGE and e.size < 120 << 20 or bool(VIDEO_TOOL and e.ext in fs.VIDEO) or bool(PDF_TOOL and e.ext == "pdf")


def load_image(path, px):
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > px:
        reader.setScaledSize(size.scaled(QSize(px, px), Qt.KeepAspectRatio))
    elif not size.isValid():
        reader.setDecideFormatFromContent(True)
    img = reader.read()
    if not img.isNull() and max(img.width(), img.height()) > px:
        img = img.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


def make_thumb(path, ext, mtime, px):
    if ext in fs.IMAGE:
        return load_image(path, px)
    key = hashlib.md5(f"{path}|{mtime}|{px}".encode("utf-8", "surrogateescape")).hexdigest()
    out = os.path.join(CACHE, key + ".png")
    if not os.path.exists(out):
        os.makedirs(CACHE, mode=0o700, exist_ok=True)
        tmp = os.path.join(CACHE, f"{key}.{threading.get_ident()}")
        cmd = ([PDF_TOOL, "-png", "-singlefile", "-f", "1", "-l", "1", "-scale-to", str(px), path, tmp] if ext == "pdf"
               else [VIDEO_TOOL, "-i", path, "-o", tmp + ".png", "-s", str(px), "-c", "png"])
        try:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
            os.replace(tmp + ".png", out)
        except (OSError, subprocess.SubprocessError):
            return QImage()
    return QImage(out)


class _Work(QRunnable):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def run(self):
        job = self.owner.take()
        if job:
            key, fn = job
            try:
                img = fn()
            except Exception:       # a damaged file only costs its own thumbnail
                img = QImage()
            self.owner.finished.emit(key, img)


class _Thumbs(QObject):
    ready = pyqtSignal()
    finished = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(4)
        self.lock = threading.Lock()
        self.queue, self.waiting = [], set()
        self.cache, self.bytes = OrderedDict(), 0
        self.finished.connect(self._store)

    def take(self):
        with self.lock:
            return self.queue.pop() if self.queue else None     # newest request first: it is what's on screen

    def _request(self, key, fn):
        if key in self.waiting:
            return
        self.waiting.add(key)
        with self.lock:
            self.queue.append((key, fn))
            if len(self.queue) > 300:
                old, _ = self.queue.pop(0)
                self.waiting.discard(old)
        self.pool.start(_Work(self))

    def _store(self, key, img):
        self.waiting.discard(key)
        pm = QPixmap.fromImage(img) if isinstance(img, QImage) else img
        if isinstance(pm, QPixmap) and pm.isNull():
            pm = None
        self.cache[key] = pm
        self.bytes += pm.width() * pm.height() * 4 if isinstance(pm, QPixmap) else 64
        while self.bytes > MAX_BYTES and len(self.cache) > 1:
            _, old = self.cache.popitem(last=False)
            self.bytes -= old.width() * old.height() * 4 if isinstance(old, QPixmap) else 64
        self.ready.emit()

    def get(self, e, px):
        """The thumbnail, or None while it is being made or when there is none."""
        bucket = next((b for b in (96, 192, 512, 1024) if px <= b), 1024)
        key = (e.path, e.mtime, bucket)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        path, ext, mtime = e.path, e.ext, e.mtime
        self._request(key, lambda: make_thumb(path, ext, mtime, bucket))
        return None

    def folder(self, e, size, dpr):
        """Folder artwork, with a sheet or the first picture peeking out when it isn't empty."""
        key = ("folder", e.path, e.mtime)
        if key not in self.cache:
            path = e.path
            self._request(key, lambda: self._peek(path))
            return icons.art("folder", size, dpr)
        peek = self.cache[key]
        if peek is None:
            return icons.art("folder", size, dpr)
        if peek.width() < 4:
            return icons.art("folder_full", size, dpr)
        done = ("drawn", e.path, e.mtime, size, dpr)
        if done not in self.cache:
            pm = QPixmap(round(size * dpr), round(size * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            p, k = QPainter(pm), size / 48
            p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
            p.drawPixmap(0, 0, icons.art("folder_back", size, dpr))
            frame = QRectF(8.5 * k, 5 * k, 31 * k, 24 * k)
            p.fillRect(frame, Qt.white)
            inner = frame.adjusted(.9 * k, .9 * k, -.9 * k, 0)
            s = max(inner.width() / peek.width(), inner.height() / peek.height())
            w, h = inner.width() / s, inner.height() / s
            p.drawPixmap(inner, peek, QRectF((peek.width() - w) / 2, (peek.height() - h) / 3, w, h))
            p.drawPixmap(0, 0, icons.art("folder_front", size, dpr))
            p.end()
            self.cache[done] = pm
            self.bytes += pm.width() * pm.height() * 4
        return self.cache[done]

    @staticmethod
    def _peek(path):
        found, first = False, None
        with os.scandir(path) as it:
            for i, d in enumerate(it):
                found = True
                if fs.split_ext(d.name) in fs.IMAGE and not d.name.startswith("."):
                    first = d.path
                    break
                if i > 200:
                    break
        img = load_image(first, 256) if first else QImage()
        if img.isNull() and found:
            img = QImage(1, 1, QImage.Format_RGB32)
        return img


Thumbs = _Thumbs()


def entry_pixmap(e, size, dpr, thumbs=True):
    """(pixmap, is_thumbnail)"""
    name = e.extra.get("theme_icon")
    if name:
        pm = icons.theme_icon(name, size, dpr)
        if pm:
            return pm, False
    if thumbs and size >= 32:
        if thumbable(e):
            pm = Thumbs.get(e, round(size * dpr))
            if pm:
                return pm, True
        elif e.is_dir and e.icon == "folder" and size >= 48 and not e.path.startswith("/run/user/"):
            return Thumbs.folder(e, size, dpr), False
    return icons.art(e.icon, size, dpr), False


def draw_entry(p, e, rect, dpr, thumbs=True):
    """Draw an entry's icon or thumbnail inside a square QRect."""
    pm, is_thumb = entry_pixmap(e, rect.width(), dpr, thumbs)
    if is_thumb:
        s = min(rect.width() * dpr / pm.width(), rect.height() * dpr / pm.height(), dpr)
        w, h = pm.width() * s / dpr, pm.height() * s / dpr
        target = QRectF(rect.x() + (rect.width() - w) / 2, rect.y() + rect.height() - h if rect.width() < 200 else rect.y() + (rect.height() - h) / 2, w, h)
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(target, pm, QRectF(0, 0, pm.width(), pm.height()))
        p.restore()
    else:
        p.drawPixmap(rect.topLeft(), pm)
    if e.is_link:
        s = max(10, min(32, rect.width() // 3))
        box = QRectF(rect.x(), rect.bottom() + 1 - s, s, s)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawRoundedRect(box, 2, 2)
        p.restore()
        from PyQt5.QtGui import QColor
        p.drawPixmap(int(box.x()) + 1, int(box.y()) + 1, icons.glyph("shortcut", int(s) - 2, QColor("#0067C0"), dpr, True))
