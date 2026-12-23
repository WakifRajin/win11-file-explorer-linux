"""File-operation tests. They run entirely inside a temporary folder, with its own recycle bin."""
import io
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = tempfile.mkdtemp(prefix="explorer-test-", dir=os.environ.get("EXPLORER_TEST_DIR"))
os.environ["XDG_DATA_HOME"] = os.path.join(ROOT, "data")        # must be set before GLib loads
os.environ["XDG_CONFIG_HOME"] = os.path.join(ROOT, "config")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.makedirs(os.environ["XDG_DATA_HOME"])
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import QCoreApplication, Qt  # noqa: E402

from explorer import fs, ops  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication([])


def read(path):
    with open(path, "rb") as f:
        return f.read().decode()


def tree(path):
    out = {}
    for base, dirs, files in os.walk(path):
        for d in dirs:
            p = os.path.join(base, d)
            out[os.path.relpath(p, path)] = ("->" + os.readlink(p)) if os.path.islink(p) else None
        for f in files:
            p = os.path.join(base, f)
            out[os.path.relpath(p, path)] = ("->" + os.readlink(p)) if os.path.islink(p) else read(p)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=ROOT)
        self.a, self.b = os.path.join(self.d, "a"), os.path.join(self.d, "b")
        os.mkdir(self.a)
        os.mkdir(self.b)
        self.questions = []

    def put(self, path, text="x"):
        path = os.path.join(self.d, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def run_job(self, *args, answer=None, **kw):
        job = ops.Job(*args, **kw)

        def on_ask(q):
            self.questions.append(q["type"])
            q["answer"] = answer(q) if callable(answer) else answer
            q["event"].set()
        job.asked.connect(on_ask, Qt.DirectConnection)
        job.run()
        return job

    def undo(self, job):
        e = ops.undo_entry_for(job)
        return self.run_job(e["kind"], e.get("sources", ()), pairs=e.get("pairs"))


def decide(choice):
    return lambda q: {d: choice for _, d in q["conflicts"]} if q["type"] == "conflict" else "skip"


class Copy(Base):
    def test_tree_with_links_and_undo(self):
        self.put("a/x/one.txt", "1")
        self.put("a/x/sub/two.txt", "2")
        os.symlink("one.txt", os.path.join(self.a, "x/link"))
        os.symlink("/", os.path.join(self.a, "x/rootlink"))
        job = self.run_job("copy", [self.a + "/x"], self.b)
        self.assertEqual(tree(self.a), tree(self.b))
        self.assertEqual((job.errors, job.failed), ([], None))
        self.assertEqual((job.done_items, job.done_bytes), (job.total_items, job.total_bytes))
        back = self.undo(job)
        self.assertEqual(tree(self.b), {})
        self.undo(back)                                     # redo brings it back from the bin
        self.assertEqual(tree(self.a), tree(self.b))

    def test_same_folder_makes_copies(self):
        f = self.put("a/n.tar.gz", "1")
        for _ in range(3):
            self.run_job("copy", [f], self.a)
        self.assertEqual(sorted(os.listdir(self.a)), ["n - Copy (2).tar.gz", "n - Copy (3).tar.gz", "n - Copy.tar.gz", "n.tar.gz"])

    def test_conflict_choices(self):
        for choice, expect in (("skip", {"f": "old"}), ("replace", {"f": "new"}), ("both", {"f": "old", "f (2)": "new"})):
            with self.subTest(choice):
                self.setUp()
                self.put("b/f", "old")
                self.run_job("copy", [self.put("a/f", "new")], self.b, answer=decide(choice))
                self.assertEqual(tree(self.b), expect)

    def test_into_itself_is_refused(self):
        self.put("a/x/f")
        os.mkdir(self.a + "/x/in")
        for kind in ("copy", "move"):
            job = self.run_job(kind, [self.a + "/x"], self.a + "/x/in")
            self.assertIn("subfolder", job.failed)
        self.assertEqual(tree(self.a), {"x": None, "x/f": "x", "x/in": None})

    def test_cancel_leaves_no_partial_file(self):
        f = os.path.join(self.a, "big")
        with open(f, "wb") as h:
            h.truncate(64 << 20)
        job = ops.Job("copy", [f], self.b)
        job._tick = lambda force=False: job.cancel() if job.done_bytes else None     # cancel after the first chunk
        job.run()
        self.assertEqual(os.listdir(self.b), [])
        self.assertTrue(os.path.exists(f))

    def test_unreadable_file_is_reported_and_rest_copied(self):
        self.put("a/x/ok", "1")
        bad = self.put("a/x/bad", "2")
        os.chmod(bad, 0)
        job = self.run_job("copy", [self.a + "/x"], self.b, answer="skip")
        self.assertEqual(tree(self.b), {"x": None, "x/ok": "1"})
        self.assertEqual(len(job.errors), 1)

    def test_odd_names(self):
        for n in ("sp ace", "new\nline", "a#b%20?", "বাংলা.txt", "-rf", "x" * 255):
            self.put("a/" + n, n)
        self.run_job("copy", [os.path.join(self.a, n) for n in os.listdir(self.a)], self.b)
        self.assertEqual(tree(self.a), tree(self.b))


class Move(Base):
    def test_move_and_undo(self):
        self.put("a/x/f", "1")
        job = self.run_job("move", [self.a + "/x"], self.b)
        self.assertEqual((tree(self.a), tree(self.b)), ({}, {"x": None, "x/f": "1"}))
        self.undo(job)
        self.assertEqual((tree(self.a), tree(self.b)), ({"x": None, "x/f": "1"}, {}))

    def test_merge_with_skip_keeps_the_source(self):
        self.put("a/x/same", "new")
        self.put("a/x/only", "1")
        self.put("b/x/same", "old")
        self.run_job("move", [self.a + "/x"], self.b, answer=decide("skip"))
        self.assertEqual(tree(self.a), {"x": None, "x/same": "new"})
        self.assertEqual(tree(self.b), {"x": None, "x/same": "old", "x/only": "1"})

    def test_undo_merge_recreates_source_folder(self):
        self.put("a/x/f", "1")
        self.put("b/x/g", "2")
        job = self.run_job("move", [self.a + "/x"], self.b)
        self.assertFalse(os.path.exists(self.a + "/x"))
        self.undo(job)
        self.assertEqual((tree(self.a), tree(self.b)), ({"x": None, "x/f": "1"}, {"x": None, "x/g": "2"}))

    def test_across_devices(self):
        real = os.rename

        def fake(src, dst):
            if os.path.dirname(src) != os.path.dirname(dst):
                raise OSError(18, "cross-device")
            real(src, dst)
        self.put("a/x/sub/f", "1")
        bad = self.put("a/y/bad", "2")
        self.put("a/y/good", "3")
        os.symlink("f", self.a + "/x/sub/l")
        os.chmod(bad, 0)
        os.rename = fake
        try:
            self.run_job("move", [self.a + "/x", self.a + "/y"], self.b, answer="skip")
        finally:
            os.rename = real
        os.chmod(bad, 0o600)
        self.assertEqual(tree(self.a), {"y": None, "y/bad": "2"})       # what couldn't be copied is never removed
        self.assertEqual(tree(self.b), {"x": None, "x/sub": None, "x/sub/f": "1", "x/sub/l": "->f", "y": None, "y/good": "3"})

    def test_move_to_same_folder_does_nothing(self):
        f = self.put("a/f", "1")
        self.run_job("move", [f], self.a)
        self.assertEqual(tree(self.a), {"f": "1"})


class Trash(Base):
    def test_trash_restore_and_empty(self):
        f, g = self.put("a/f.txt", "1"), self.put("a/dir/g", "2")
        job = self.run_job("trash", [f, os.path.dirname(g)])
        self.assertEqual((job.errors, tree(self.a)), ([], {}))
        mine = {e.name: e for e in fs.list_trash() if e.extra.get("origin", "").startswith(self.d)}
        self.assertEqual(set(mine), {"f.txt", "dir"})
        self.assertEqual(mine["f.txt"].extra["origin"], f)
        self.undo(job)
        self.assertEqual(tree(self.a), {"f.txt": "1", "dir": None, "dir/g": "2"})
        self.run_job("trash", [f])
        items = [e.path for e in fs.list_trash()]
        self.run_job("delete", items, options={"from_trash": True})
        self.assertEqual(fs.list_trash(), [])
        self.assertEqual(os.listdir(os.path.join(os.environ["XDG_DATA_HOME"], "Trash/info")), [])

    def test_delete_never_follows_links(self):
        keep = self.put("b/keep", "1")
        os.mkdir(self.a + "/x")
        os.symlink(self.b, self.a + "/x/link")
        self.run_job("delete", [self.a + "/x"])
        self.assertEqual(tree(self.a), {})
        self.assertTrue(os.path.exists(keep))


class Archives(Base):
    def test_round_trip(self):
        self.put("a/x/f", "hello")
        self.put("a/x/sub/g", "2")
        os.mkdir(self.a + "/x/empty")
        os.symlink("f", self.a + "/x/l")
        for fmt in ("zip", "tar", "tar.gz"):
            with self.subTest(fmt):
                arc = f"{self.d}/out.{fmt}"
                job = self.run_job("compress", [self.a + "/x"], arc, options={"format": fmt})
                self.assertEqual((job.errors, job.failed), ([], None))
                job = self.run_job("extract", [arc], f"{self.d}/ex-{fmt}")
                self.assertEqual((job.errors, job.failed), ([], None))
                self.assertEqual(tree(f"{self.d}/ex-{fmt}"), tree(self.a))

    def test_hostile_archives_stay_inside(self):
        z = os.path.join(self.d, "evil.zip")
        with zipfile.ZipFile(z, "w") as h:
            h.writestr("../../escaped", "bad")
        job = self.run_job("extract", [z], self.b)
        self.assertIn("outside", job.failed)
        t = os.path.join(self.d, "evil.tar")
        with tarfile.open(t, "w") as h:
            link = tarfile.TarInfo("out")
            link.type, link.linkname = tarfile.SYMTYPE, "../.."
            h.addfile(link)
            info = tarfile.TarInfo("out/escaped")
            info.size = 3
            h.addfile(info, io.BytesIO(b"bad"))
        self.run_job("extract", [t], self.b)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "escaped")) or os.path.exists(os.path.join(self.d, "escaped")))
        self.assertFalse(os.path.islink(self.b + "/out"))

    def test_extract_never_overwrites(self):
        z = os.path.join(self.d, "n.zip")
        with zipfile.ZipFile(z, "w") as h:
            h.writestr("f", "new")
        self.put("b/f", "old")
        self.run_job("extract", [z], self.b)
        self.assertEqual(tree(self.b), {"f": "old", "f (2)": "new"})


class Names(Base):
    def test_rename(self):
        f = self.put("a/f", "1")
        self.put("a/g", "2")
        for bad in ("", " ", ".", "..", "x/y", "g"):
            with self.assertRaises(ops.OpError):
                ops.rename(f, bad)
        self.assertEqual(ops.rename(f, "h"), self.a + "/h")
        self.assertEqual(tree(self.a), {"h": "1", "g": "2"})

    def test_sorting_and_formats(self):
        for n in ("a10", "a2", "B1", "a1"):
            self.put("a/" + n)
        os.mkdir(self.a + "/zdir")
        got = [e.name for e in fs.sort_entries(fs.list_dir(self.a), "name", False)]
        self.assertEqual(got, ["zdir", "a1", "a2", "a10", "B1"])
        self.assertEqual([fs.fmt_size(n) for n in (0, 1, 1536, 3365123, 5 << 30)], ["0 bytes", "1 byte", "1.50 KB", "3.21 MB", "5.00 GB"])
        self.assertEqual([fs.split_ext(n) for n in ("a.TXT", ".bashrc", "x", "v1.2 final", "a.tar.gz")], ["txt", "", "", "", "gz"])

    def test_search_query(self):
        m = fs.compile_query("*.py")
        self.assertTrue(m("A.PY", False))
        self.assertFalse(m("a.pyc", False))
        self.assertTrue(fs.compile_query("ext:pdf rep")("Report.pdf", False))
        self.assertFalse(fs.compile_query("kind:folder")("x", False))
        self.assertFalse(fs.compile_query("")("x", False))


if __name__ == "__main__":
    unittest.main(verbosity=1)
