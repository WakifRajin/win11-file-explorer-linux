"""Everything read-only about the file system: entries, types, sorting, places, drives, trash."""
import fnmatch
import os
import re
import stat
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import quote, unquote, urlparse

import gi
from PyQt5.QtCore import QLocale, QObject, pyqtSignal

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .icons import CODE  # noqa: E402

HOME = os.path.expanduser("~")

IMAGE = set("png jpg jpeg jpe jfif gif bmp webp svg svgz ico tif tiff ppm pgm pbm xbm xpm avif heic heif".split())
AUDIO = set("mp3 wav flac ogg oga m4a aac wma opus aiff mid midi amr".split())
VIDEO = set("mp4 mkv webm avi mov wmv flv m4v mpg mpeg 3gp ogv mts m2ts".split())
ARCHIVE = set("zip 7z rar tar gz tgz bz2 tbz2 xz txz zst cab jar lz lzma".split())
EXTRACTABLE = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")

TYPES = {
    "txt": "Text Document", "log": "Text Document", "md": "Markdown Source File", "rtf": "Rich Text Document", "pdf": "PDF Document",
    "doc": "Microsoft Word 97 - 2003 Document", "docx": "Microsoft Word Document", "odt": "OpenDocument Text",
    "xls": "Microsoft Excel 97-2003 Worksheet", "xlsx": "Microsoft Excel Worksheet", "ods": "OpenDocument Spreadsheet",
    "csv": "Microsoft Excel Comma Separated Values File", "ppt": "Microsoft PowerPoint 97-2003 Presentation",
    "pptx": "Microsoft PowerPoint Presentation", "odp": "OpenDocument Presentation",
    "zip": "Compressed (zipped) Folder", "7z": "7z Archive", "rar": "RAR Archive", "tar": "TAR Archive", "gz": "GZ Archive", "tgz": "TGZ Archive",
    "bz2": "BZ2 Archive", "xz": "XZ Archive", "exe": "Application", "msi": "Windows Installer Package", "bat": "Windows Batch File",
    "appimage": "Application", "desktop": "Shortcut", "lnk": "Shortcut", "url": "Internet Shortcut",
    "py": "Python Source File", "js": "JavaScript File", "ts": "TypeScript Source File", "html": "HTML Document", "htm": "HTML Document",
    "css": "Cascading Style Sheet Document", "json": "JSON Source File", "xml": "XML Document", "yaml": "YAML Source File", "yml": "YAML Source File",
    "c": "C Source File", "h": "C/C++ Header File", "cpp": "C++ Source File", "hpp": "C/C++ Header File", "cs": "C# Source File", "java": "Java Source File",
    "sh": "Shell Script", "ini": "Configuration settings", "conf": "Configuration settings", "cfg": "Configuration settings",
    "iso": "Disc Image File", "img": "Disc Image File", "ttf": "TrueType font file", "otf": "OpenType font file", "deb": "Debian Package",
    "svg": "SVG Document", "ico": "Icon", "tex": "TeX Source File", "ipynb": "Jupyter Source File", "so": "Application extension", "dll": "Application extension",
}


# ------------------------------------------------------------------ entries
class Entry:
    __slots__ = ("name", "path", "kind", "is_dir", "is_link", "size", "mtime", "ctime", "atime", "mode",
                 "hidden", "ext", "icon", "type", "extra", "nkey")

    def __init__(self, name, path, kind="file"):
        self.name = name
        self.path = path
        self.kind = kind            # file | drive | place | recent | trash
        self.is_dir = self.is_link = self.hidden = False
        self.size = self.mode = 0
        self.mtime = self.ctime = self.atime = 0.0
        self.ext = ""
        self.icon = "file"
        self.type = "File"
        self.extra = {}
        self.nkey = natural_key(name)

    @property
    def id(self):
        """Unique within a view; Home can list one file under both Favorites and Recent."""
        return self.path + self.extra.get("tag", "")

    def label(self, show_ext=True):
        if show_ext or self.is_dir or not self.ext or self.kind == "drive":
            return self.name
        stem = self.name[:-(len(self.ext) + 1)]
        return stem or self.name

    def __repr__(self):
        return f"<Entry {self.path}>"


_NUM = re.compile(r"(\d+)")


def natural_key(name):
    parts = _NUM.split(name.casefold())
    return [(1, int(p), "") if p.isdigit() and p.isascii() else (2, 0, p) for p in parts if p]


def icon_and_type(name, path, st_mode, is_dir):
    if is_dir:
        special = KNOWN.get(path)
        return (special[1] if special else "folder"), "File folder"
    ext = split_ext(name)
    if ext in IMAGE:
        icon = "image"
    elif ext in AUDIO:
        icon = "audio"
    elif ext in VIDEO:
        icon = "video"
    elif ext in ARCHIVE:
        icon = "archive"
    elif ext == "pdf":
        icon = "pdf"
    elif ext in ("doc", "docx", "odt"):
        icon = "word"
    elif ext in ("xls", "xlsx", "ods"):
        icon = "excel"
    elif ext in ("ppt", "pptx", "odp"):
        icon = "powerpoint"
    elif ext == "rtf":
        icon = "richtext"
    elif ext in ("txt", "text", "nfo"):
        icon = "text"
    elif ext in ("exe", "msi", "bat", "appimage", "desktop"):
        icon = "exe"
    elif ext in ("ttf", "otf", "woff", "woff2"):
        icon = "font"
    elif ext in ("iso", "img", "dmg", "vhd", "vdi", "qcow2"):
        icon = "disk"
    elif ext in CODE:
        icon = "code:" + ext
    elif not ext and st_mode & 0o111:
        return "exe", "Application"
    else:
        icon = "file"
    if ext in TYPES:
        return icon, TYPES[ext]
    return icon, f"{ext.upper()} File" if ext else "File"


def split_ext(name):
    stem, dot, ext = name.rpartition(".")
    return ext.lower() if dot and stem.strip(".") and 0 < len(ext) <= 12 and " " not in ext else ""


def make_entry(path, name=None, dirent=None):
    """Entry for a path, or None when it has disappeared."""
    name = name if name is not None else (os.path.basename(path) or path)
    e = Entry(name, path)
    try:
        lst = dirent.stat(follow_symlinks=False) if dirent else os.lstat(path)
    except OSError:
        return None
    st = lst
    if stat.S_ISLNK(lst.st_mode):
        e.is_link = True
        try:
            st = os.stat(path)
        except OSError:
            e.extra["broken"] = True
    e.is_dir = stat.S_ISDIR(st.st_mode)
    e.size = 0 if e.is_dir else st.st_size
    e.mtime, e.ctime, e.atime, e.mode = st.st_mtime, st.st_ctime, st.st_atime, st.st_mode
    e.hidden = name.startswith(".")
    e.ext = "" if e.is_dir else split_ext(name)
    e.icon, e.type = icon_and_type(name, path, st.st_mode, e.is_dir)
    if not (stat.S_ISREG(st.st_mode) or e.is_dir or e.is_link):
        e.type = "System file"
    if e.ext == "desktop":
        _read_desktop(e)
    return e


def _read_desktop(e):
    try:
        info = Gio.DesktopAppInfo.new_from_filename(e.path)
        icon = info.get_string("Icon") if info else None
        if icon:
            e.extra["theme_icon"] = icon
    except (TypeError, AttributeError, GLib.Error):
        pass


def list_dir(path):
    """All entries in a directory. Raises OSError when it can't be opened."""
    hidden = set()
    try:
        with open(os.path.join(path, ".hidden"), encoding="utf-8", errors="replace") as f:
            hidden = {line.strip() for line in f}
    except OSError:
        pass
    out = []
    with os.scandir(path) as it:
        for d in it:
            e = make_entry(d.path, d.name, d)
            if e:
                e.hidden = e.hidden or e.name in hidden
                out.append(e)
    return out


# ----------------------------------------------------------------- formatting
_loc = QLocale.system()


def _date_pattern():
    f = _loc.dateFormat(QLocale.ShortFormat)
    return f if "yyyy" in f else f.replace("yy", "yyyy")


def fmt_date(ts):
    if not ts:
        return ""
    from PyQt5.QtCore import QDateTime
    dt = QDateTime.fromSecsSinceEpoch(int(ts))
    return f"{_loc.toString(dt.date(), _date_pattern())} {_loc.toString(dt.time(), _loc.timeFormat(QLocale.ShortFormat))}"


def fmt_long_date(ts):
    from PyQt5.QtCore import QDateTime
    dt = QDateTime.fromSecsSinceEpoch(int(ts))
    return f"{_loc.toString(dt.date(), QLocale.LongFormat)}, {_loc.toString(dt.time(), 'h:mm:ss AP')}"


def fmt_kb(size):
    return f"{(size + 1023) // 1024:,} KB"


def fmt_size(size):
    if size < 1024:
        return f"{size} bytes" if size != 1 else "1 byte"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= 1024
        if value < 1000 or unit == "PB":
            break
    text = f"{value:.2f}" if value < 10 else f"{value:.1f}" if value < 100 else f"{value:.0f}"
    return f"{text} {unit}"


# ------------------------------------------------------------ sort and group
SORT_KEYS = {
    "name": lambda e: e.nkey, "mtime": lambda e: e.mtime, "type": lambda e: e.type.casefold(), "size": lambda e: e.size,
    "ctime": lambda e: e.ctime, "atime": lambda e: e.extra.get("accessed", e.atime), "folder": lambda e: os.path.dirname(e.path).casefold(),
    "deleted": lambda e: e.extra.get("deleted", 0), "origin": lambda e: e.extra.get("origin", "").casefold(),
}


def sort_entries(entries, key, desc):
    entries = sorted(entries, key=lambda e: e.nkey)
    if key != "name" or desc:
        entries.sort(key=SORT_KEYS[key], reverse=desc)
    dirs = [e for e in entries if e.is_dir]
    files = [e for e in entries if not e.is_dir]
    if desc and key in ("mtime", "ctime", "atime", "deleted"):
        return dirs + files
    return files + dirs if desc and key in ("name", "type") else dirs + files


def date_group(ts, now=None):
    now = now or datetime.now()
    try:
        d = datetime.fromtimestamp(ts)
    except (OverflowError, ValueError, OSError):
        return 99, "Unspecified"
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = today - timedelta(days=(today.weekday() + 1) % 7)
    month = today.replace(day=1)
    last_month = (month - timedelta(days=1)).replace(day=1)
    if d >= today + timedelta(days=1):
        return 0, "Later"
    for rank, (limit, title) in enumerate((
            (today, "Today"), (today - timedelta(days=1), "Yesterday"), (week, "Earlier this week"),
            (week - timedelta(days=7), "Last week"), (month, "Earlier this month"), (last_month, "Last month"),
            (today.replace(month=1, day=1), "Earlier this year")), 1):
        if d >= limit:
            return rank, title
    return 90, "A long time ago"


def _size_group(e):
    if e.is_dir:
        return 0, "Unspecified"
    for rank, (limit, title) in enumerate((
            (0, "Empty (0 KB)"), (16 << 10, "Tiny (0 - 16 KB)"), (1 << 20, "Small (16 KB - 1 MB)"), (128 << 20, "Medium (1 - 128 MB)"),
            (1 << 30, "Large (128 MB - 1 GB)"), (4 << 30, "Huge (1 - 4 GB)")), 1):
        if e.size <= limit:
            return rank, title
    return 9, "Gigantic (> 4 GB)"


def _name_group(e):
    c = e.name[:1].upper()
    if c.isdigit():
        return 0, "0 - 9"
    for rank, (lo, hi) in enumerate((("A", "H"), ("I", "P"), ("Q", "Z")), 1):
        if lo <= c <= hi:
            return rank, f"{lo} - {hi}"
    return 9, "Other"


def group_entries(entries, by, desc=False):
    """[(title, entries)] keeping the incoming order inside each group."""
    now = datetime.now()
    fn = {
        "name": _name_group, "size": _size_group, "type": lambda e: (e.type.casefold(), e.type),
        "mtime": lambda e: date_group(e.mtime, now), "ctime": lambda e: date_group(e.ctime, now),
        "deleted": lambda e: date_group(e.extra.get("deleted", 0), now),
        "month": lambda e: (lambda d: (-(d.year * 12 + d.month), d.strftime("%B %Y")))(datetime.fromtimestamp(e.mtime)),
    }[by]
    groups = {}
    for e in entries:
        groups.setdefault(fn(e), []).append(e)
    dated = by in ("mtime", "ctime", "deleted", "month")
    # Date ranks already run newest first, which is what "descending" means for dates.
    return [(k[1], groups[k]) for k in sorted(groups, reverse=(desc != dated))]


# ------------------------------------------------------------- known folders
KNOWN = {}          # path -> (label, icon)
KNOWN_ORDER = []


def init_known():
    KNOWN.clear()
    KNOWN_ORDER.clear()
    for d, label, icon in (
            (GLib.UserDirectory.DIRECTORY_DESKTOP, "Desktop", "f_desktop"), (GLib.UserDirectory.DIRECTORY_DOWNLOAD, "Downloads", "f_downloads"),
            (GLib.UserDirectory.DIRECTORY_DOCUMENTS, "Documents", "f_documents"), (GLib.UserDirectory.DIRECTORY_PICTURES, "Pictures", "f_pictures"),
            (GLib.UserDirectory.DIRECTORY_MUSIC, "Music", "f_music"), (GLib.UserDirectory.DIRECTORY_VIDEOS, "Videos", "f_videos")):
        p = GLib.get_user_special_dir(d)
        if p and os.path.isdir(p) and os.path.realpath(p) != os.path.realpath(HOME):
            KNOWN[p] = (label, icon)
            KNOWN_ORDER.append(p)
    KNOWN[HOME] = (os.path.basename(HOME) or "Home", "f_home")


def known_path(label):
    return next((p for p, (l, _) in KNOWN.items() if l == label), None)


VIRTUAL = {"home:": ("Home", "home"), "gallery:": ("Gallery", "gallery"), "thispc:": ("This PC", "thispc"),
           "network:": ("Network", "network"), "trash:": ("Recycle Bin", "bin_empty")}


def is_path(loc):
    return loc.startswith("/")


def split_search(loc):
    """search:<query>|<base location>"""
    q, _, base = loc[7:].partition("|")
    return unquote(q), base


def make_search(query, base):
    return f"search:{quote(query)}|{base}"


def loc_title(loc):
    if loc.startswith("search:"):
        q, base = split_search(loc)
        return f"{q} - Search Results in {loc_title(base)}"
    if loc in VIRTUAL:
        return VIRTUAL[loc][0]
    if loc in KNOWN:
        return KNOWN[loc][0]
    d = Drives.for_mount(loc)
    return d.name if d else os.path.basename(loc.rstrip("/")) or loc


def loc_icon(loc):
    if loc.startswith("search:"):
        return "search"
    if loc == "trash:":
        return "bin_full" if trash_has_items() else "bin_empty"
    if loc in VIRTUAL:
        return VIRTUAL[loc][1]
    if loc in KNOWN:
        return KNOWN[loc][1]
    d = Drives.for_mount(loc)
    return d.icon if d else "folder"


# --------------------------------------------------------------------- drives
class _Drives(QObject):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._monitor = None
        self._entries = None

    def start(self):
        self._monitor = Gio.VolumeMonitor.get()
        for sig in ("mount-added", "mount-removed", "mount-changed", "volume-added", "volume-removed", "volume-changed"):
            self._monitor.connect(sig, self._on_change)

    def _on_change(self, *_):
        self._entries = None
        self.changed.emit()

    def entries(self):
        if self._entries is None:
            self._entries = self._scan()
        for e in self._entries:
            self._capacity(e)
        return self._entries

    def _scan(self):
        root = Entry("Local Disk (/)", "/", "drive")
        root.is_dir, root.icon, root.type = True, "drive_os", "Local Disk"
        out = [root]
        if self._monitor is None:
            return out
        seen = set()
        for v in self._monitor.get_volumes():
            m = v.get_mount()
            out.append(self._volume(v, m))
            if m:
                seen.add(m.get_root().get_uri())
        for m in self._monitor.get_mounts():
            if m.get_volume() is None and not m.is_shadowed() and m.get_root().get_uri() not in seen:
                out.append(self._volume(None, m))
        return out

    @staticmethod
    def _volume(v, m):
        name = (v or m).get_name()
        dev = v.get_identifier("unix-device") if v else None
        path = m.get_root().get_path() if m else None
        e = Entry(f"{name} ({os.path.basename(dev)})" if dev else name, path or f"vol:{dev or name}", "drive")
        drive = v.get_drive() if v else None
        removable = bool(drive and (drive.is_removable() or drive.is_media_removable()))
        remote = dev is None
        optical = bool(dev and "/sr" in dev)
        e.icon = "network" if remote else "optical" if optical else "usb" if removable else "drive" if path else "drive_off"
        e.type = "Network location" if remote else "CD Drive" if optical else "USB Drive" if removable else "Local Disk"
        e.is_dir = True
        e.extra.update(volume=v, mount=m, dev=dev, remote=remote, mounted=bool(path),
                       can_eject=bool(m and (m.can_eject() or m.can_unmount())))
        return e

    @staticmethod
    def _capacity(e):
        x = e.extra
        if is_path(e.path):
            if x.get("remote"):
                return
            try:
                s = os.statvfs(e.path)
                used = (s.f_blocks - s.f_bfree) * s.f_frsize
                free = s.f_bavail * s.f_frsize
                x["total"], x["free"] = used + free, free
            except OSError:
                x.pop("total", None)
        elif x.get("dev") and "raw" not in x:
            try:
                with open(f"/sys/class/block/{os.path.basename(x['dev'])}/size") as f:
                    x["raw"] = int(f.read()) * 512
            except (OSError, ValueError):
                x["raw"] = 0

    def for_mount(self, path):
        if self._entries is None:
            self._entries = self._scan()
        return next((e for e in self._entries if e.path == path), None)

    def containing(self, path):
        """The deepest mounted drive holding path."""
        best = None
        for e in self._entries or self.entries():
            if is_path(e.path) and (path == e.path or path.startswith(e.path.rstrip("/") + "/")):
                if best is None or len(e.path) > len(best.path):
                    best = e
        return best


Drives = _Drives()


# ---------------------------------------------------------------------- trash
def trash_dirs():
    """[(trash dir, top dir)] for the home trash and every mounted volume."""
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
    out = [(os.path.join(data, "Trash"), "/")]
    uid = os.getuid()
    for e in Drives.entries():
        if is_path(e.path) and not e.extra.get("remote"):
            for t in (os.path.join(e.path, ".Trash", str(uid)), os.path.join(e.path, f".Trash-{uid}")):
                if os.path.isdir(t) and not os.path.islink(t):
                    out.append((t, e.path))
    return out


def trash_has_items():
    for t, _ in trash_dirs():
        try:
            with os.scandir(os.path.join(t, "files")) as it:
                if next(it, None) is not None:
                    return True
        except OSError:
            pass
    return False


def read_trash_info(info_path, top):
    try:
        with open(info_path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    except OSError:
        return None
    origin = deleted = None
    for line in text.splitlines():
        if line.startswith("Path=") and origin is None:
            origin = unquote(line[5:], errors="surrogateescape")
        elif line.startswith("DeletionDate=") and deleted is None:
            try:
                deleted = datetime.fromisoformat(line[13:].strip()).timestamp()
            except ValueError:
                deleted = 0
    if not origin:
        return None
    return (origin if origin.startswith("/") else os.path.join(top, origin)), deleted or 0


def list_trash():
    out = []
    for t, top in trash_dirs():
        files, info = os.path.join(t, "files"), os.path.join(t, "info")
        try:
            names = os.listdir(files)
        except OSError:
            continue
        for n in names:
            e = make_entry(os.path.join(files, n), n)
            if e is None:
                continue
            meta = read_trash_info(os.path.join(info, n + ".trashinfo"), top)
            e.kind = "trash"
            e.hidden = False
            if meta:
                e.extra["origin"], e.extra["deleted"] = meta
                e.name = os.path.basename(meta[0].rstrip("/")) or n
                e.nkey = natural_key(e.name)
                e.ext = "" if e.is_dir else split_ext(e.name)
                e.icon, e.type = icon_and_type(e.name, "", e.mode, e.is_dir)
            e.extra["info"] = os.path.join(info, n + ".trashinfo")
            out.append(e)
    return out


def trashed_since(since):
    """{original path: path inside the trash} for items recycled since a moment, newest winning."""
    best = {}
    for t, top in trash_dirs():
        try:
            with os.scandir(os.path.join(t, "info")) as it:
                new = [(d.stat().st_mtime_ns, d.path) for d in it
                       if d.name.endswith(".trashinfo") and d.stat().st_mtime >= since - 2]
        except OSError:
            continue
        for _, c in sorted(new):
            meta = read_trash_info(c, top)
            if meta:
                best[meta[0]] = os.path.join(t, "files", os.path.basename(c)[:-len(".trashinfo")])
    return best


# --------------------------------------------------------------------- recent
def recent_files(own, limit=30):
    """Merge our own history with the desktop-wide recently-used list."""
    seen = {p: ts for p, ts in own}
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
    try:
        for b in ET.parse(os.path.join(data, "recently-used.xbel")).getroot().iter("bookmark"):
            u = urlparse(b.get("href", ""))
            if u.scheme != "file":
                continue
            stamp = max(b.get("visited", ""), b.get("modified", ""))
            try:
                ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            p = unquote(u.path)
            seen[p] = max(ts, seen.get(p, 0))
    except (OSError, ET.ParseError):
        pass
    out = []
    for p, ts in sorted(seen.items(), key=lambda kv: -kv[1]):
        if p.startswith(("/tmp/", "/run/", "/proc/")):
            continue
        e = make_entry(p)
        if e and not e.is_dir and not e.hidden:
            e.extra["accessed"] = ts
            out.append(e)
            if len(out) >= limit:
                break
    return out


# --------------------------------------------------------------------- search
KINDS = {"folder": None, "picture": IMAGE, "pictures": IMAGE, "image": IMAGE, "music": AUDIO, "audio": AUDIO, "video": VIDEO, "videos": VIDEO,
         "document": set("pdf doc docx odt xls xlsx ods ppt pptx odp txt rtf md csv".split())}
KINDS["documents"] = KINDS["document"]
SKIP_ROOTS = ("/proc", "/sys", "/dev", "/run", "/snap")


def compile_query(query):
    tests = []
    for word in re.findall(r'"[^"]+"|\S+', query):
        w = word.strip('"').casefold()
        key, _, val = w.partition(":")
        if key == "ext" and val:
            tests.append(lambda n, d, v=val.lstrip("."): not d and split_ext(n) == v)
        elif key == "kind" and val in KINDS:
            tests.append((lambda n, d: d) if KINDS[val] is None else (lambda n, d, s=KINDS[val]: not d and split_ext(n) in s))
        elif "*" in w or "?" in w:
            tests.append(lambda n, d, rx=re.compile(fnmatch.translate(w)): bool(rx.match(n.casefold())))
        elif w:
            tests.append(lambda n, d, v=w: v in n.casefold())
    return lambda name, is_dir: bool(tests) and all(t(name, is_dir) for t in tests)


def search_roots(base):
    if is_path(base):
        return [base]
    if base == "thispc:":
        return [e.path for e in Drives.entries() if is_path(e.path) and not e.extra.get("remote")]
    if base == "gallery:":
        return [known_path("Pictures") or HOME]
    return [HOME]


def search(query, base, show_hidden, cancelled, emit, cap=10000):
    match, found, batch, last = compile_query(query), 0, [], time.monotonic()
    for root in search_roots(base):
        todo = [root]
        while todo:
            if cancelled():
                return
            here = todo.pop(0)
            try:
                with os.scandir(here) as it:
                    dirents = list(it)
            except OSError:
                continue
            for d in dirents:
                if d.name.startswith(".") and not show_hidden:
                    continue
                try:
                    is_dir = d.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir and d.path not in SKIP_ROOTS:
                    todo.append(d.path)
                if match(d.name, is_dir):
                    e = make_entry(d.path, d.name, d)
                    if e:
                        batch.append(e)
                        found += 1
            if batch and time.monotonic() - last > .2:
                emit(batch)
                batch, last = [], time.monotonic()
            if found >= cap:
                emit(batch)
                return
    if batch:
        emit(batch)


def gallery(cancelled, cap=4000):
    out, todo = [], [p for p in (known_path("Pictures"),) if p]
    while todo and len(out) < cap and not cancelled():
        try:
            with os.scandir(todo.pop(0)) as it:
                for d in it:
                    if d.name.startswith("."):
                        continue
                    if d.is_dir(follow_symlinks=False):
                        todo.append(d.path)
                    elif split_ext(d.name) in IMAGE or split_ext(d.name) in VIDEO:
                        e = make_entry(d.path, d.name, d)
                        if e:
                            out.append(e)
        except OSError:
            continue
    out.sort(key=lambda e: -e.mtime)
    return out
