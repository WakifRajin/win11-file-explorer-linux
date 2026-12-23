"""Runs file jobs for the windows: progress dialogs, questions, results, undo, and the clipboard."""
from PyQt5.QtCore import QMimeData, QObject, QTimer, QUrl, pyqtSignal
from PyQt5.QtWidgets import QApplication

from . import dialogs, ops
from .widgets import message


class _Jobs(QObject):
    finished = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.active = {}

    def start(self, job, window, label=None, done=None, record=True):
        """done(job) runs in the UI thread afterwards. record=False keeps it off the undo list."""
        info = self.active[job] = dict(window=window, dialog=None, label=label, done=done, record=record)
        info["timer"] = t = QTimer(self, singleShot=True, interval=600)
        t.timeout.connect(lambda: self._show(job))
        job.asked.connect(self._asked)
        job.ended.connect(self._ended)
        t.start()
        job.start()
        return job

    def _show(self, job):
        info = self.active.get(job)
        if info and not info["dialog"] and job.isRunning():
            d = info["dialog"] = dialogs.ProgressDialog(job, info["window"])
            d.finished.connect(lambda _: info.update(dialog=None))
            d.open()

    def rehome(self, old, new):
        """A window is closing: its jobs carry on under another one."""
        for job, info in self.active.items():
            if info["window"] is old:
                info["window"], info["done"] = new, None
                if info["dialog"]:
                    info["dialog"].finish(True)
                    if new:
                        QTimer.singleShot(0, lambda job=job: self._show(job))

    def _asked(self, q):
        info = self.active.get(q["job"])
        if not info:
            q["answer"] = "cancel"
            q["event"].set()
            return
        info["timer"].stop()
        parent = info["dialog"] or info["window"]
        try:
            q["answer"] = {"conflict": dialogs.ask_conflict, "error": dialogs.ask_error, "no_trash": dialogs.ask_no_trash}[q["type"]](parent, q)
        finally:
            q["event"].set()
        if not info["dialog"]:
            info["timer"].start()

    def _ended(self, job):
        job.wait()
        info = self.active.pop(job, None)
        if not info:
            return
        info["timer"].stop()
        if info["dialog"]:
            info["dialog"].finish(True)
        if info["record"]:
            entry = ops.undo_entry_for(job, info["label"])
            if entry:
                ops.Undo.push(entry)
        if job.failed:
            message(info["window"], {"extract": "Extract", "compress": "Compress"}.get(job.kind, "File Explorer"), job.failed, "error")
        elif job.errors and job.kind in ("extract", "compress"):
            first = "\n".join(f"{p}: {why}" for p, why in job.errors[:5])
            message(info["window"], "Some items were skipped", f"{dialogs.plural(len(job.errors))} could not be processed.", "warning", detail=first)
        if info["done"]:
            info["done"](job)
        self.finished.emit(job)

    def undo(self, window, redo=False):
        source, target = (ops.Undo.redo, ops.Undo.undo) if redo else (ops.Undo.undo, ops.Undo.redo)
        if not source:
            return
        entry = source.pop()
        ops.Undo.changed.emit()
        job = ops.Job(entry["kind"], entry.get("sources", ()), pairs=entry.get("pairs"))

        def done(j):
            back = ops.undo_entry_for(j, entry["label"])
            if back:
                target.append(back)
                ops.Undo.changed.emit()
        self.start(job, window, record=False, done=done)


Jobs = _Jobs()


class _Clip(QObject):
    """File clipboard shared with other file managers."""
    changed = pyqtSignal()

    def start(self):
        QApplication.clipboard().dataChanged.connect(self.changed)

    def put(self, paths, cut):
        data = QMimeData()
        urls = [QUrl.fromLocalFile(p) for p in paths]
        data.setUrls(urls)
        data.setText("\n".join(paths))
        lines = ["cut" if cut else "copy"] + [bytes(u.toEncoded()).decode() for u in urls]
        data.setData("x-special/gnome-copied-files", "\n".join(lines).encode())
        data.setData("application/x-kde-cutselection", b"1" if cut else b"0")
        QApplication.clipboard().setMimeData(data)

    def get(self):
        """(paths, is_cut)"""
        m = QApplication.clipboard().mimeData()
        if m is None:
            return [], False
        if m.hasFormat("x-special/gnome-copied-files"):
            verb, *urls = bytes(m.data("x-special/gnome-copied-files")).decode("utf-8", "replace").strip("\0\n ").split("\n")
            paths = [QUrl(u.strip()).toLocalFile() for u in urls]
            return [p for p in paths if p], verb.strip() == "cut"
        paths = [u.toLocalFile() for u in m.urls() if u.isLocalFile()] if m.hasUrls() else []
        return paths, bytes(m.data("application/x-kde-cutselection")) == b"1"


Clip = _Clip()
