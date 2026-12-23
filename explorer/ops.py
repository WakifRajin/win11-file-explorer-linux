"""File operations on worker threads, with conflicts, progress, cancel and undo.

Safety rules kept throughout:
 * a file is copied to a temporary sibling and only renamed into place when complete;
 * a source is removed only after its own copy succeeded;
 * nothing existing is overwritten unless the user chose Replace for that exact file;
 * symbolic links are copied and deleted as links, never followed.
"""
import errno
import os
import shutil
import stat
import tarfile
import threading
import time
import zipfile

from PyQt5.QtCore import QObject, QThread, pyqtSignal
from gi.repository import Gio, GLib

from . import fs

CHUNK = 4 << 20


class Cancelled(Exception):
    pass


class OpError(Exception):
    """A failure worth showing to the user as is."""


def unique_name(folder, name, is_dir=False, style="copy"):
    """'a.txt' -> 'a - Copy.txt', 'a - Copy (2).txt'...  or 'a (2).txt' for style='number'."""
    if not os.path.lexists(os.path.join(folder, name)):
        return name
    stem, ext = (name, "") if is_dir else split_name(name)
    base = f"{stem} - Copy" if style == "copy" else stem
    if style == "copy" and not os.path.lexists(os.path.join(folder, base + ext)):
        return base + ext
    n = 2
    while os.path.lexists(os.path.join(folder, f"{base} ({n}){ext}")):
        n += 1
    return f"{base} ({n}){ext}"


def split_name(name):
    for double in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst"):
        if name.lower().endswith(double) and len(name) > len(double):
            return name[:-len(double)], name[-len(double):]
    ext = fs.split_ext(name)
    return (name[:-len(ext) - 1], name[-len(ext) - 1:]) if ext else (name, "")


def is_real_dir(path):
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def explain(exc):
    if isinstance(exc, OpError):
        return str(exc)
    if isinstance(exc, OSError):
        return {
            errno.EACCES: "You need permission to perform this action.", errno.EPERM: "You need permission to perform this action.",
            errno.ENOSPC: "There is not enough space on the disk.", errno.EDQUOT: "Your disk quota is used up.",
            errno.EROFS: "The disk is write-protected.", errno.ENOENT: "This item is no longer there. Check its location and try again.",
            errno.EBUSY: "The item is in use by another program.", errno.ENAMETOOLONG: "The file name is too long.",
            errno.EINVAL: "That name isn't allowed on this disk.", errno.EFBIG: "The file is too large for the destination file system.",
        }.get(exc.errno, exc.strerror or str(exc))
    return getattr(exc, "message", None) or str(exc)


class Job(QThread):
    """One operation shown in one progress dialog."""
    progress = pyqtSignal()
    asked = pyqtSignal(object)          # dict with "event"; the UI sets "answer" then event.set()
    ended = pyqtSignal(object)          # self

    TITLES = {"copy": "Copying", "move": "Moving", "trash": "Recycling", "delete": "Deleting", "restore": "Restoring",
              "compress": "Compressing", "extract": "Extracting"}

    def __init__(self, kind, sources=(), dest="", pairs=None, options=None, parent=None):
        super().__init__(parent)
        self.kind, self.sources, self.dest = kind, list(sources), dest
        self.pairs = pairs                      # explicit [(src, dst)], used by undo and restore
        self.options = options or {}
        self.total_bytes = self.done_bytes = 0
        self.total_items = self.done_items = 0
        self.current = ""
        self.started_at = time.monotonic()
        self.errors, self.created, self.moved, self.trashed = [], [], [], []
        self.failed = None
        self._cancel = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._decisions, self._last_emit = {}, 0
        self._skip_all_errors = False

    # -- control, called from the UI thread ---------------------------------
    def cancel(self):
        self._cancel.set()
        self._resume.set()

    def toggle_pause(self):
        self._resume.clear() if self._resume.is_set() else self._resume.set()

    @property
    def paused(self):
        return not self._resume.is_set()

    @property
    def cancelled(self):
        return self._cancel.is_set()

    # -- worker helpers --------------------------------------------------------
    def _check(self):
        self._resume.wait()
        if self._cancel.is_set():
            raise Cancelled

    def _tick(self, force=False):
        now = time.monotonic()
        if force or now - self._last_emit > .05:
            self._last_emit = now
            self.progress.emit()

    def _ask(self, **q):
        q["event"], q["answer"], q["job"] = threading.Event(), None, self
        self.asked.emit(q)
        while not q["event"].wait(.1):
            if self._cancel.is_set():
                raise Cancelled
        if q["answer"] in (None, "cancel"):
            self._cancel.set()
            raise Cancelled
        return q["answer"]

    def _guard(self, path, fn):
        """Run fn, offering Try Again / Skip on failure. True when it worked."""
        while True:
            self._check()
            try:
                fn()
                return True
            except Cancelled:
                raise
            except (OSError, OpError, shutil.Error, GLib.Error) as exc:
                self.errors.append((path, explain(exc)))
                if self._skip_all_errors:
                    return False
                a = self._ask(type="error", path=path, message=explain(exc))
                if a == "retry":
                    self.errors.pop()
                    continue
                if a == "skip_all":
                    self._skip_all_errors = True
                return False

    def run(self):
        try:
            getattr(self, "_do_" + self.kind)()
        except Cancelled:
            pass
        except Exception as exc:  # shown to the user; a worker must never die silently
            self.failed = explain(exc)
        self._tick(True)
        self.ended.emit(self)

    # -- measuring ---------------------------------------------------------------
    def _measure(self, path):
        self._check()
        try:
            st = os.lstat(path)
        except OSError:
            return
        self.total_items += 1
        if stat.S_ISREG(st.st_mode):
            self.total_bytes += st.st_size
        elif stat.S_ISDIR(st.st_mode):
            try:
                with os.scandir(path) as it:
                    children = [d.path for d in it]
            except OSError:
                return
            for c in children:
                self._measure(c)
        self._tick()

    # -- copy and move -------------------------------------------------------------
    def _plan(self):
        if self.pairs is not None:
            return list(self.pairs)
        if not os.path.isdir(self.dest):
            raise OpError("The destination folder is no longer there.")
        plan, claimed = [], set()
        for src in self.sources:
            name = os.path.basename(src.rstrip("/"))
            dst = os.path.join(self.dest, name)
            if os.path.dirname(src.rstrip("/")) == self.dest.rstrip("/") or os.path.realpath(os.path.dirname(src)) == os.path.realpath(self.dest):
                if self.kind == "move":
                    continue
                dst = os.path.join(self.dest, unique_name(self.dest, name, is_real_dir(src)))
            elif dst in claimed:
                dst = os.path.join(self.dest, unique_name(self.dest, name, is_real_dir(src), "number"))
            claimed.add(dst)
            plan.append((src, dst))
        return plan

    def _conflicts(self, src, dst, out):
        self._check()
        if not os.path.lexists(dst):
            return
        if is_real_dir(src) and is_real_dir(dst):
            try:
                names = os.listdir(src)
            except OSError:
                return
            for n in names:
                self._conflicts(os.path.join(src, n), os.path.join(dst, n), out)
        else:
            out.append((src, dst))

    def _do_copy(self):
        self._transfer_all(move=False)

    def _do_move(self):
        self._transfer_all(move=True)

    def _transfer_all(self, move):
        plan = self._plan()
        for src, dst in plan:
            if self.pairs is not None:          # undoing: the original folder may be gone
                os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.lexists(src):
                continue
            real_src, real_dst = os.path.realpath(src), os.path.realpath(os.path.dirname(dst))
            if is_real_dir(src) and (real_dst + "/").startswith(real_src + "/"):
                raise OpError("The destination folder is a subfolder of the source folder.")
        conflicts = []
        for src, dst in plan:
            self._conflicts(src, dst, conflicts)
        if conflicts:
            answer = self._ask(type="conflict", conflicts=conflicts, move=move)
            self._decisions = answer        # {dst: "replace" | "skip" | "both"}
        for src, _ in plan:
            self._measure(src)
        self._tick(True)
        for src, dst in plan:
            self._transfer(src, dst, move)

    def _transfer(self, src, dst, move):
        """True when src was completely transferred."""
        self._check()
        self.current = src
        self._tick()
        replace = False
        if os.path.lexists(dst):
            if is_real_dir(src) and is_real_dir(dst):
                return self._merge(src, dst, move)
            choice = self._decisions.get(dst)
            if choice is None:                  # it appeared after we asked; never guess
                self.errors.append((src, "An item with this name appeared in the destination while copying."))
            if choice == "both":
                folder, name = os.path.split(dst)
                dst = os.path.join(folder, unique_name(folder, name, is_real_dir(src), "number"))
            elif choice == "replace" and not is_real_dir(dst) and not is_real_dir(src):
                try:
                    if os.path.samefile(src, dst):
                        return self._skip(src)
                except OSError:
                    pass
                replace = True
            else:
                if choice == "replace":
                    self.errors.append((src, "A folder and a file with the same name can't replace each other."))
                return self._skip(src)
        ok = False

        def rename():
            nonlocal ok
            try:
                if not replace and os.path.lexists(dst):
                    raise FileExistsError(errno.EEXIST, "An item with this name already exists.")
                os.rename(src, dst)
                ok = True
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise

        before = (self.total_items, self.total_bytes)
        if move:
            if not self._guard(src, rename):
                return self._skip(src)
            if ok:
                self._advance_tree(dst)
                self.moved.append((src, dst, replace))
                return True
        ok = self._copy_item(src, dst, replace, move)
        if os.path.lexists(dst):
            if move and ok:
                self.moved.append((src, dst, replace))
            elif not replace:
                self.created.append(dst)
        self.total_items, self.total_bytes = max(before[0], self.done_items), max(before[1], self.done_bytes)
        return ok

    def _skip(self, src):
        self._advance_tree(src)
        return False

    def _advance_tree(self, path):
        """Count a renamed or skipped tree as done."""
        def walk(p):
            try:
                st = os.lstat(p)
            except OSError:
                return
            self.done_items += 1
            if stat.S_ISREG(st.st_mode):
                self.done_bytes += st.st_size
            elif stat.S_ISDIR(st.st_mode):
                try:
                    children = os.listdir(p)
                except OSError:
                    return
                for c in children:
                    walk(os.path.join(p, c))
        walk(path)
        self._tick()

    def _merge(self, src, dst, move):
        try:
            names = os.listdir(src)
        except OSError as exc:
            self.errors.append((src, explain(exc)))
            return False
        ok = True
        for n in names:
            ok = self._transfer(os.path.join(src, n), os.path.join(dst, n), move) and ok
        self.done_items += 1
        if move and ok:
            try:
                os.rmdir(src)
            except OSError:
                ok = False
        return ok

    def _copy_item(self, src, dst, replace, remove_source):
        """Copy one item (recursively). Removes the source only after its copy is complete."""
        self._check()
        self.current = src
        try:
            mode = os.lstat(src).st_mode
        except OSError as exc:
            self.errors.append((src, explain(exc)))
            return False
        if stat.S_ISDIR(mode):
            if not self._guard(src, lambda: os.mkdir(dst)):
                return self._skip(src)
            ok = True
            names = []

            def read():
                names[:] = os.listdir(src)
            if not self._guard(src, read):
                ok = False
            for n in names:
                ok = self._copy_item(os.path.join(src, n), os.path.join(dst, n), False, remove_source) and ok
            try:
                shutil.copystat(src, dst, follow_symlinks=False)
            except OSError:
                pass
            self.done_items += 1
            if remove_source and ok:
                ok = self._guard(src, lambda: os.rmdir(src))
            return ok
        start = self.done_bytes

        def one():
            self.done_bytes = start
            if stat.S_ISLNK(mode):
                if replace:
                    os.unlink(dst)
                os.symlink(os.readlink(src), dst)
            elif stat.S_ISREG(mode):
                self._copy_file(src, dst, replace)
            else:
                raise OpError("This is a system file (a pipe, socket or device) and can't be copied.")
        if not self._guard(src, one):
            self.done_items += 1
            return False
        self.done_items += 1
        self._tick()
        if remove_source:
            return self._guard(src, lambda: os.unlink(src))
        return True

    def _copy_file(self, src, dst, replace):
        tmp = os.path.join(os.path.dirname(dst), f".~copy-{os.getpid()}-{time.monotonic_ns():x}")
        try:
            with open(src, "rb", buffering=0) as fi, open(tmp, "xb", buffering=0) as fo:
                fast = True
                while True:
                    self._check()
                    if fast:
                        try:
                            n = os.copy_file_range(fi.fileno(), fo.fileno(), CHUNK)
                        except OSError as exc:
                            if exc.errno not in (errno.EXDEV, errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, errno.EPERM, errno.EBADF, errno.EIO):
                                raise
                            fast = False
                            continue
                        if n == 0:                      # confirm the end with a normal read
                            fast = False
                            continue
                    else:
                        buf = fi.read(CHUNK)
                        n = len(buf)
                        view = memoryview(buf)
                        while view:
                            view = view[fo.write(view):]
                    if n == 0:
                        break
                    self.done_bytes += n
                    self._tick()
            try:
                shutil.copystat(src, tmp)
            except OSError:
                pass                                    # e.g. FAT and NTFS can't hold every attribute
            if not replace and os.path.lexists(dst):
                raise FileExistsError(errno.EEXIST, "An item with this name already exists.")
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- recycle bin -----------------------------------------------------------------
    def _do_trash(self):
        self.total_items = len(self.sources)
        since, done = time.time(), []
        try:
            self._trash_each(done)
        finally:
            where = fs.trashed_since(since) if done else {}
            self.trashed = [(p, where.get(p)) for p in done]

    def _trash_each(self, done):
        for path in self.sources:
            self._check()
            self.current = path
            unsupported = []

            def go():
                try:
                    Gio.File.new_for_path(path).trash(None)
                except GLib.Error as exc:
                    if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED):
                        unsupported.append(path)
                        return
                    raise OpError(exc.message)
            if self._guard(path, go):
                if unsupported:
                    if self._ask(type="no_trash", path=path) == "delete":
                        self._delete_tree(path)
                else:
                    done.append(path)
            self.done_items += 1
            self._tick(True)

    def _do_restore(self):
        """pairs = [(path in trash, original path)]"""
        self._transfer_all(move=True)
        for src, _, _ in self.moved:
            self._drop_info(src)

    @staticmethod
    def _drop_info(trashed):
        files, name = os.path.split(trashed)
        if os.path.basename(files) == "files":
            try:
                os.unlink(os.path.join(os.path.dirname(files), "info", name + ".trashinfo"))
            except OSError:
                pass

    def _do_delete(self):
        for p in self.sources:
            self._measure(p)
        for p in self.sources:
            if self._delete_tree(p) and self.options.get("from_trash"):
                self._drop_info(p)

    def _delete_tree(self, path):
        self._check()
        self.current = path
        if is_real_dir(path):
            names, ok = [], True

            def read():
                names[:] = os.listdir(path)
            if not self._guard(path, read):
                return False
            for n in names:
                ok = self._delete_tree(os.path.join(path, n)) and ok
            ok = ok and self._guard(path, lambda: os.rmdir(path))
        else:
            try:
                size = os.lstat(path).st_size
            except OSError:
                size = 0
            ok = self._guard(path, lambda: os.unlink(path))
            self.done_bytes += size
        self.done_items += 1
        self._tick()
        return ok

    # -- archives -----------------------------------------------------------------------
    def _do_compress(self):
        """dest = archive path that doesn't exist yet; options.format = zip | tar | tar.gz"""
        for p in self.sources:
            self._measure(p)
        fmt = self.options.get("format", "zip")
        tmp = f"{self.dest}.~part"
        try:
            if fmt == "zip":
                with zipfile.ZipFile(tmp, "x", zipfile.ZIP_DEFLATED, allowZip64=True, strict_timestamps=False) as z:
                    for p in self.sources:
                        self._zip(z, p, os.path.basename(p))
            else:
                with tarfile.open(tmp, "x:gz" if fmt == "tar.gz" else "x:") as t:
                    for p in self.sources:
                        self._tar(t, p, os.path.basename(p))
            if os.path.lexists(self.dest):
                raise OpError("An item with this name already exists.")
            os.rename(tmp, self.dest)
            self.created.append(self.dest)
        finally:
            if os.path.lexists(tmp):
                os.unlink(tmp)

    def _children(self, path):
        try:
            return sorted(os.listdir(path))
        except OSError as exc:
            self.errors.append((path, explain(exc)))
            return []

    def _zip(self, z, path, arc):
        self._check()
        self.current = path
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode):
            z.write(path, arc + "/")
            for n in self._children(path):
                self._zip(z, os.path.join(path, n), f"{arc}/{n}")
        elif stat.S_ISLNK(st.st_mode):
            info = zipfile.ZipInfo(arc, time.localtime(max(st.st_mtime, 315619200))[:6])
            info.create_system, info.external_attr = 3, st.st_mode << 16
            z.writestr(info, os.fsencode(os.readlink(path)))
        elif stat.S_ISREG(st.st_mode):
            def go():
                info = zipfile.ZipInfo.from_file(path, arc, strict_timestamps=False)
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(path, "rb") as fi, z.open(info, "w", force_zip64=st.st_size > 1 << 31) as fo:
                    while chunk := fi.read(1 << 20):
                        self._check()
                        fo.write(chunk)
                        self.done_bytes += len(chunk)
                        self._tick()
            if not os.access(path, os.R_OK):
                self.errors.append((path, "You need permission to perform this action."))
            else:
                go()
        self.done_items += 1
        self._tick()

    def _tar(self, t, path, arc):
        self._check()
        self.current = path
        if os.access(path, os.R_OK) or os.path.islink(path):
            t.add(path, arc, recursive=False)
        else:
            self.errors.append((path, "You need permission to perform this action."))
        if is_real_dir(path):
            for n in self._children(path):
                self._tar(t, os.path.join(path, n), f"{arc}/{n}")
        else:
            self.done_bytes += os.lstat(path).st_size
        self.done_items += 1
        self._tick()

    def _do_extract(self):
        """Extract sources[0] into dest. Existing files are never overwritten."""
        src = self.sources[0]
        fresh = not os.path.exists(self.dest)
        os.makedirs(self.dest, exist_ok=True)
        if fresh:
            self.created.append(self.dest)
        root = os.path.realpath(self.dest)

        def target(name):
            clean = os.path.normpath(name.replace("\\", "/")).lstrip("/")
            path = os.path.join(root, clean)
            parent = os.path.realpath(os.path.dirname(path))
            if clean.startswith("..") or not (parent + "/").startswith(root + "/"):
                raise OpError(f"“{name}” points outside the destination folder, so it was not extracted.")
            if os.path.lexists(path) and not os.path.isdir(path):
                folder, base = os.path.split(path)
                path = os.path.join(folder, unique_name(folder, base, False, "number"))
            return path

        def write(reader, path, mode=0, mtime=None):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "xb") as fo:
                while chunk := reader.read(1 << 20):
                    self._check()
                    fo.write(chunk)
                    self.done_bytes += len(chunk)
                    self._tick()
            if mode & 0o777:
                os.chmod(path, mode & 0o777 | 0o600)
            if mtime:
                os.utime(path, (mtime, mtime))

        def link(to, path):
            """Only links that stay inside the destination are recreated."""
            if os.path.isabs(to) or not (os.path.realpath(os.path.join(os.path.dirname(path), to)) + "/").startswith(root + "/"):
                self.errors.append((path, "This link points outside the destination folder, so it was not extracted."))
                return
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.symlink(to, path)

        if zipfile.is_zipfile(src):
            with zipfile.ZipFile(src) as z:
                infos = z.infolist()
                self.total_items, self.total_bytes = len(infos), sum(i.file_size for i in infos)
                if any(i.flag_bits & 1 for i in infos):
                    raise OpError("This archive is password protected, which isn't supported here. Open it with an archive app instead.")
                for i in infos:
                    self._check()
                    self.current = i.filename
                    path = target(i.filename)
                    if i.is_dir():
                        os.makedirs(path, exist_ok=True)
                    elif stat.S_ISLNK(i.external_attr >> 16):
                        link(os.fsdecode(z.read(i)) if i.file_size < 4096 else "/", path)
                    else:
                        try:
                            when = time.mktime(i.date_time + (0, 0, -1))
                        except (ValueError, OverflowError):
                            when = None
                        with z.open(i) as r:
                            write(r, path, i.external_attr >> 16, when)
                    self.done_items += 1
        elif tarfile.is_tarfile(src):
            with tarfile.open(src) as t:
                members = t.getmembers()
                self.total_items, self.total_bytes = len(members), sum(m.size for m in members if m.isreg())
                for m in members:
                    self._check()
                    self.current = m.name
                    path = target(m.name)
                    if m.isdir():
                        os.makedirs(path, exist_ok=True)
                    elif m.isreg() or m.islnk():
                        write(t.extractfile(m), path, m.mode, m.mtime)
                    elif m.issym():
                        link(m.linkname, path)
                    self.done_items += 1
        else:
            raise OpError("Windows-style extraction supports ZIP and TAR archives. Open this one with an archive app instead.")


# ------------------------------------------------------------------------- undo
class UndoStack(QObject):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.undo, self.redo = [], []

    def push(self, entry):
        self.undo.append(entry)
        del self.undo[:-60]
        self.redo.clear()
        self.changed.emit()


Undo = UndoStack()


def undo_entry_for(job, label=None):
    """What must be done to reverse a finished job, or None."""
    if job.kind in ("move", "restore"):
        pairs = [(d, s) for s, d, replaced in job.moved]
        return dict(kind="move", pairs=pairs, label=label or ("Move" if job.kind == "move" else "Restore")) if pairs else None
    if job.kind in ("copy", "compress", "extract"):
        return dict(kind="trash", sources=list(job.created), label=label or job.kind.capitalize()) if job.created else None
    if job.kind == "trash":
        pairs = [(t, o) for o, t in job.trashed if t]
        return dict(kind="restore", pairs=pairs, label=label or "Delete") if pairs else None
    return None


def rename(path, new_name):
    """Rename within a folder. Returns the new path; raises OpError with a readable reason."""
    new_name = new_name.strip()
    if not new_name or new_name in (".", ".."):
        raise OpError("You must type a file name.")
    if "/" in new_name or "\0" in new_name:
        raise OpError("A file name can't contain a slash ( / ).")
    folder, old = os.path.split(path.rstrip("/"))
    if new_name == old:
        return path
    new = os.path.join(folder, new_name)
    if os.path.lexists(new):
        try:
            same = os.path.samestat(os.lstat(path), os.lstat(new))    # only the case differs, on a case-insensitive disk
        except OSError:
            same = False
        if not same:
            raise OpError(f"There is already an item named “{new_name}” in this location.")
    try:
        os.rename(path, new)
    except OSError as exc:
        raise OpError(explain(exc))
    return new


def create(folder, name, template=None, directory=False):
    path = os.path.join(folder, unique_name(folder, name, directory, "number"))
    try:
        if directory:
            os.mkdir(path)
        elif template:
            with open(template, "rb") as fi, open(path, "xb") as fo:
                shutil.copyfileobj(fi, fo)
        else:
            open(path, "xb").close()
    except OSError as exc:
        raise OpError(explain(exc))
    return path
