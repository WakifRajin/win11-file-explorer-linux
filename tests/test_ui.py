"""Drives the real window with clicks and keys, offscreen and inside a temporary home folder."""
import os
import sys
import tempfile
import time
import unittest

HOME = tempfile.mkdtemp(prefix="explorer-ui-", dir=os.environ.get("EXPLORER_TEST_DIR"))
os.environ.update(HOME=HOME, XDG_DATA_HOME=HOME + "/.data", XDG_CONFIG_HOME=HOME + "/.config", XDG_CACHE_HOME=HOME + "/.cache", QT_QPA_PLATFORM="offscreen")
for d in ("Documents", "Downloads", "Pictures", "Desktop", ".config", ".data"):
    os.makedirs(os.path.join(HOME, d))
with open(HOME + "/.config/user-dirs.dirs", "w") as f:
    f.write("".join(f'XDG_{k}_DIR="$HOME/{v}"\n' for k, v in (("DOCUMENTS", "Documents"), ("DOWNLOAD", "Downloads"), ("PICTURES", "Pictures"), ("DESKTOP", "Desktop"))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import QEventLoop, QMimeData, QPoint, Qt, QTimer, QUrl  # noqa: E402
from PyQt5.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLineEdit  # noqa: E402

from explorer import defaults, fs, ops, service  # noqa: E402
from explorer.app import create_app, to_items, to_location  # noqa: E402

app = create_app(["test"])
from explorer.jobs import Clip, Jobs  # noqa: E402
from explorer.settings import S  # noqa: E402
from explorer.widgets import FluentDialog  # noqa: E402
from explorer.window import open_window, windows  # noqa: E402

errors = []


def hook(kind, value, tb):
    errors.append(value)
    sys.__excepthook__(kind, value, tb)


sys.excepthook = hook


def until(test, ms=4000):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents(QEventLoop.AllEvents, 10)
        if test():
            return True
        time.sleep(.003)
    return False


def pause(ms=60):
    until(lambda: False, ms)


def dialog():
    found = [w for w in app.topLevelWidgets() if isinstance(w, FluentDialog) and w.isVisible()]
    return found[-1] if found else None


class UI(unittest.TestCase):
    def setUp(self):
        errors.clear()
        self.dir = tempfile.mkdtemp(dir=HOME + "/Documents")
        for n in ("a1.txt", "a2.txt", "a10.txt", "b.py"):
            with open(os.path.join(self.dir, n), "w") as f:
                f.write(n)
        os.mkdir(self.dir + "/sub")
        ops.Undo.undo.clear()
        ops.Undo.redo.clear()
        self.w = open_window([self.dir])
        self.w.resize(1174, 704)
        app.setActiveWindow(self.w)
        self.settle()

    def tearDown(self):
        for w in list(windows):
            w.close()
        pause(30)
        self.assertEqual(errors, [])

    # -- helpers
    def settle(self):
        self.assertTrue(until(lambda: not Jobs.active and not self.w.tab.loading and not self.w.tab.later.isActive()))
        pause(40)

    @property
    def v(self):
        return self.w.view

    def names(self):
        return [e.name for e in self.v.flat]

    def disk(self, sub=""):
        return sorted(os.listdir(os.path.join(self.dir, sub)))

    def spot(self, name):
        i = self.names().index(name)
        return self.v.name_rect(i).center() - self.v.offset()

    def click(self, name, mods=Qt.NoModifier, button=Qt.LeftButton):
        QTest.mouseClick(self.v.viewport(), button, mods, self.spot(name))

    def key(self, key, mods=Qt.NoModifier, to=None):
        QTest.keyClick(to or self.v, key, mods)

    def picked(self):
        return [e.name for e in self.v.selected()]

    def answer(self, value):
        """Answer the next dialog with value."""
        def go():
            d = dialog()
            d.finish(value) if d else QTimer.singleShot(30, go)
        QTimer.singleShot(30, go)

    # -- tests
    def test_listing_and_selection(self):
        self.assertEqual(self.names(), ["sub", "a1.txt", "a2.txt", "a10.txt", "b.py"])
        self.click("a1.txt")
        self.click("a10.txt", Qt.ShiftModifier)
        self.assertEqual(self.picked(), ["a1.txt", "a2.txt", "a10.txt"])
        self.click("a2.txt", Qt.ControlModifier)
        self.assertEqual(self.picked(), ["a1.txt", "a10.txt"])
        self.key(Qt.Key_Home)
        self.key(Qt.Key_Down, Qt.ShiftModifier)
        self.assertEqual(self.picked(), ["sub", "a1.txt"])
        self.key(Qt.Key_B)
        self.assertEqual(self.picked(), ["b.py"])
        self.assertIn("1 item selected", self.w.status.text[1])

    def test_rubber_band(self):
        vp = self.v.viewport()
        start, end = QPoint(self.v.width() - 40, 20), self.spot("a2.txt") + QPoint(0, 2)
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
        for k in range(1, 9):
            p = start + (end - start) * k / 8
            QTest.mouseMove(vp, p)
            app.sendEvent(vp, QMouseEvent(QMouseEvent.MouseMove, p, vp.mapToGlobal(p), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        self.assertIsNotNone(self.v.band)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(self.picked(), ["sub", "a1.txt", "a2.txt"])

    def test_open_folder_back_up(self):
        p = self.spot("sub")
        QTest.mouseDClick(self.v.viewport(), Qt.LeftButton, Qt.NoModifier, p)
        self.settle()
        self.assertEqual(self.w.tab.loc, self.dir + "/sub")
        self.assertIn("sub - File Explorer", self.w.windowTitle())
        self.assertEqual(self.v.message, "This folder is empty.")
        self.w.go_up()
        self.settle()
        self.assertEqual(self.picked(), ["sub"])            # we land on the folder we came from
        self.w.tab.go_history(-1)
        self.settle()
        self.assertEqual(self.w.tab.loc, self.dir + "/sub")
        self.key(Qt.Key_Backspace)
        self.settle()
        self.assertEqual(self.w.tab.loc, self.dir)

    def test_rename_and_undo(self):
        self.click("a1.txt")
        self.w.rename()
        ed = self.v.editor
        self.assertEqual(ed.selectedText(), "a1")
        QTest.keyClicks(ed, "renamed")
        QTest.keyClick(ed, Qt.Key_Return)
        self.settle()
        self.assertIn("renamed.txt", self.disk())
        self.assertEqual(self.picked(), ["renamed.txt"])
        Jobs.undo(self.w)
        self.settle()
        self.assertIn("a1.txt", self.disk())
        Jobs.undo(self.w, True)
        self.settle()
        self.assertIn("renamed.txt", self.disk())

    def test_rename_refuses_existing_name(self):
        self.click("a1.txt")
        self.w.rename()
        self.v.editor.setText("a2.txt")
        self.answer(True)
        QTest.keyClick(self.v.editor, Qt.Key_Return)
        self.settle()
        self.assertEqual(self.disk(), ["a1.txt", "a10.txt", "a2.txt", "b.py", "sub"])

    def test_rename_escape(self):
        self.click("a1.txt")
        self.w.rename()
        QTest.keyClicks(self.v.editor, "zzz")
        QTest.keyClick(self.v.editor, Qt.Key_Escape)
        self.settle()
        self.assertIn("a1.txt", self.disk())

    def test_batch_rename(self):
        self.click("a1.txt")
        self.click("a10.txt", Qt.ShiftModifier)
        self.w.rename()
        self.v.editor.setText("trip.txt")
        QTest.keyClick(self.v.editor, Qt.Key_Return)
        self.settle()
        self.assertEqual(self.disk(), ["b.py", "sub", "trip (1).txt", "trip (2).txt", "trip (3).txt"])
        Jobs.undo(self.w)
        self.settle()
        self.assertEqual(self.disk(), ["a1.txt", "a10.txt", "a2.txt", "b.py", "sub"])

    def test_new_folder_goes_straight_to_naming(self):
        self.w.new_item("New folder", True)
        self.assertTrue(until(lambda: self.v.editor is not None))
        QTest.keyClicks(self.v.editor, "Plans")
        QTest.keyClick(self.v.editor, Qt.Key_Return)
        self.settle()
        self.assertIn("Plans", self.disk())

    def test_copy_paste_cut_paste(self):
        self.click("a1.txt")
        self.w.copy()
        self.w.paste()
        self.settle()
        self.assertIn("a1 - Copy.txt", self.disk())
        self.assertEqual(self.picked(), ["a1 - Copy.txt"])
        self.click("b.py")
        self.w.cut()
        self.assertEqual(self.v.cut_paths, {self.dir + "/b.py"})
        self.w.go(self.dir + "/sub")
        self.settle()
        self.w.paste()
        self.settle()
        self.assertEqual(self.disk("sub"), ["b.py"])
        self.assertNotIn("b.py", self.disk())
        self.assertEqual(Clip.get()[0], [])

    def test_paste_conflict_dialog(self):
        with open(self.dir + "/sub/a1.txt", "w") as f:
            f.write("old")
        for choice, want in (("skip", "old"), ("cancel", "old"), ("replace", "a1.txt")):
            Clip.put([self.dir + "/a1.txt"], False)
            self.answer(choice if choice != "cancel" else None)
            self.w.paste(self.dir + "/sub")
            self.settle()
            with open(self.dir + "/sub/a1.txt") as f:
                self.assertEqual(f.read(), want)

    def test_delete_goes_to_recycle_bin_and_back(self):
        self.click("a1.txt")
        self.click("sub", Qt.ControlModifier)
        self.w.delete()
        self.settle()
        self.assertEqual(self.disk(), ["a10.txt", "a2.txt", "b.py"])
        self.w.go("trash:")
        self.settle()
        self.assertTrue({"a1.txt", "sub"} <= set(self.names()))
        self.assertFalse(self.w.c_empty.isHidden())
        self.v.select_paths([e.path for e in self.v.flat if e.extra["origin"].startswith(self.dir)])
        self.w.restore()
        self.settle()
        self.assertEqual(self.disk(), ["a1.txt", "a10.txt", "a2.txt", "b.py", "sub"])

    def test_permanent_delete_asks_first(self):
        self.click("a1.txt")
        self.answer(False)
        self.w.delete(True)
        self.settle()
        self.assertIn("a1.txt", self.disk())
        self.answer(True)
        self.w.delete(True)
        self.settle()
        self.assertNotIn("a1.txt", self.disk())

    def test_typing_in_search_never_touches_files(self):
        self.click("a1.txt")
        self.w.search.setFocus()
        QTest.keyClicks(self.w.search, "a1")
        for k in (Qt.Key_Delete, Qt.Key_Backspace):
            QTest.keyClick(self.w.search, k)
        QTest.keyClick(self.w.search, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(self.w.search, Qt.Key_X, Qt.ControlModifier)
        self.settle()
        self.assertIn("a1.txt", self.disk())

    def test_search(self):
        with open(self.dir + "/sub/deep a1.md", "w") as f:
            f.write("x")
        self.w.search.setText("a1")
        self.w.search._enter()
        self.settle()
        self.assertEqual(set(self.names()), {"a1.txt", "a10.txt", "deep a1.md"})
        self.w.search._press()
        self.settle()
        self.assertEqual(self.w.tab.loc, self.dir)

    def test_external_changes_show_up(self):
        with open(self.dir + "/from outside.txt", "w") as f:
            f.write("x")
        self.assertTrue(until(lambda: "from outside.txt" in self.names()))

    def test_open_folder_removed(self):
        gone = self.dir + "/sub"
        self.w.go(gone)
        self.settle()
        os.rmdir(gone)
        self.assertTrue(until(lambda: self.w.tab.loc == self.dir))

    def test_tabs(self):
        self.w.add_tab("home:")
        self.w.add_tab("thispc:")
        self.assertEqual([t.loc for t in self.w.tabs], [self.dir, "home:", "thispc:"])
        self.w.pick_tab(0)
        self.w.close_tab(1)
        self.assertEqual((len(self.w.tabs), self.w.at), (2, 0))
        self.w.reopen_tab()
        self.assertEqual(self.w.tab.loc, "home:")
        self.w._tab_command("others", 0)
        self.assertEqual([t.loc for t in self.w.tabs], [self.dir])
        self.settle()

    def test_every_view_mode_and_group_paints(self):
        for mode in ("xl", "large", "medium", "small", "list", "details", "tiles", "content"):
            for group in ("", "name", "mtime", "type", "size"):
                self.w.tab.configure(mode=mode, group=group)
                self.v.grab()
                for i in range(len(self.v.flat)):
                    c = self.v.plate(self.v.cell(i), mode).center() - self.v.offset()
                    self.assertEqual(self.v.index_at(c), i, (mode, group))
        self.w.tab.configure(mode="details", group="")
        for loc in ("home:", "gallery:", "thispc:", "network:", "trash:", HOME, "/"):
            self.w.go(loc)
            self.settle()
            self.w.grab()

    def test_arrow_keys_visit_everything(self):
        for mode in ("medium", "list", "details", "tiles"):
            self.w.tab.configure(mode=mode, group="type")
            self.key(Qt.Key_Home)
            seen = set(self.picked())
            for _ in self.v.flat:
                self.key(Qt.Key_Down)
                seen |= set(self.picked())
            if mode == "details":
                self.assertEqual(seen, set(self.names()))
            self.key(Qt.Key_End)
            self.assertEqual(self.picked(), [self.names()[-1]])
        self.w.tab.configure(mode="details", group="")

    def test_address_bar(self):
        self.w.address.start_edit()
        self.assertEqual(self.w.address.edit.text(), self.dir)
        self.w.go_typed("~/Pictures")
        self.settle()
        self.assertEqual(self.w.tab.loc, HOME + "/Pictures")
        self.w.go_typed("this pc")
        self.assertEqual(self.w.tab.loc, "thispc:")
        self.answer(True)
        self.w.go_typed("/no/such/place")
        self.assertEqual(self.w.tab.loc, "thispc:")
        from explorer.addressbar import crumbs
        self.assertEqual([c[0] for c in crumbs(self.dir + "/sub")], ["Documents", os.path.basename(self.dir), "sub"])
        self.assertEqual([c[0] for c in crumbs("/usr/share")], ["This PC", "Local Disk (/)", "usr", "share"])

    def test_menus_build(self):
        self.click("a1.txt")
        for m in (self.w._item_menu(self.w.selected()), self.w._blank_menu(), self.w._more_menu(), self.w._sort_menu(), self.w._view_menu(), self.w._new_menu()):
            self.assertGreater(len(m.actions()), 3)
            m.open_at(QPoint(50, 50))
            pause(20)
            m.grab()
            m.close()

    def test_drop_moves_or_copies(self):
        self.w._dropped([self.dir + "/a1.txt"], self.dir + "/sub", Qt.CopyAction)
        self.settle()
        self.w._dropped([self.dir + "/a2.txt"], self.dir + "/sub", Qt.MoveAction)
        self.settle()
        self.w._dropped([self.dir + "/b.py"], self.dir + "/sub", Qt.LinkAction)
        self.settle()
        self.assertEqual(self.disk("sub"), ["a1.txt", "a2.txt", "b.py - Shortcut"])
        self.assertEqual(self.disk(), ["a1.txt", "a10.txt", "b.py", "sub"])

    def drag(self, paths, name, mods=Qt.NoModifier):
        """Deliver the events of dragging paths onto an item (or the blank area)."""
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(p) for p in paths])
        at = self.spot(name) if name else QPoint(self.v.width() - 30, self.v.viewport().height() - 20)
        every = Qt.CopyAction | Qt.MoveAction | Qt.LinkAction
        enter = QDragEnterEvent(at, every, data, Qt.LeftButton, mods)
        app.sendEvent(self.v.viewport(), enter)
        move = QDragMoveEvent(at, every, data, Qt.LeftButton, mods)
        app.sendEvent(self.v.viewport(), move)
        drop = QDropEvent(at, every, data, Qt.LeftButton, mods)
        if move.isAccepted():
            app.sendEvent(self.v.viewport(), drop)
        pause(30)
        self.settle()
        return move.isAccepted() and move.dropAction()

    def test_drag_events(self):
        self.assertEqual(self.drag([self.dir + "/a1.txt"], "sub"), Qt.MoveAction)
        self.assertEqual(self.disk("sub"), ["a1.txt"])
        self.assertEqual(self.drag([self.dir + "/a2.txt"], "sub", Qt.ControlModifier), Qt.CopyAction)
        self.assertEqual(self.disk("sub"), ["a1.txt", "a2.txt"])
        self.assertIn("a2.txt", self.disk())
        self.assertFalse(self.drag([self.dir + "/sub"], "sub"))
        self.assertEqual(self.drag([self.dir + "/sub/a1.txt"], None), Qt.MoveAction)
        self.assertIn("a1.txt", self.disk())

    def test_shortcuts(self):
        C, SH = Qt.ControlModifier, Qt.ControlModifier | Qt.ShiftModifier
        self.click("a1.txt")
        self.key(Qt.Key_C, C)
        self.key(Qt.Key_V, C)
        self.settle()
        self.assertIn("a1 - Copy.txt", self.disk())
        self.key(Qt.Key_Z, C)
        self.settle()
        self.assertNotIn("a1 - Copy.txt", self.disk())
        self.key(Qt.Key_Y, C)
        self.settle()
        self.assertIn("a1 - Copy.txt", self.disk())
        self.click("a1 - Copy.txt")
        self.key(Qt.Key_Delete)
        self.settle()
        self.assertNotIn("a1 - Copy.txt", self.disk())
        self.key(Qt.Key_A, C)
        self.assertEqual(len(self.picked()), 5)
        self.click("a1.txt")
        self.key(Qt.Key_F2)
        self.assertIsNotNone(self.v.editor)
        QTest.keyClick(self.v.editor, Qt.Key_Escape)
        for n, mode in ((2, "large"), (6, "details")):
            self.w.tab.configure(mode="tiles")
            self.key(getattr(Qt, f"Key_{n}"), SH)
            self.assertEqual(self.w.tab.cfg["mode"], mode)
        self.key(Qt.Key_T, C)
        self.assertEqual(len(self.w.tabs), 2)
        self.key(Qt.Key_1, C)
        self.assertEqual(self.w.at, 0)
        self.key(Qt.Key_Tab, C)
        self.assertEqual(self.w.at, 1)
        self.key(Qt.Key_W, C)
        self.assertEqual(len(self.w.tabs), 1)
        self.key(Qt.Key_Up, Qt.AltModifier)
        self.settle()
        self.assertEqual(self.w.tab.loc, HOME + "/Documents")
        self.key(Qt.Key_Left, Qt.AltModifier)
        self.settle()
        self.key(Qt.Key_L, C)
        self.assertFalse(self.w.address.edit.isHidden())
        QTest.keyClick(self.w.address.edit, Qt.Key_Escape)
        self.key(Qt.Key_N, SH)
        self.assertTrue(until(lambda: self.v.editor is not None))
        QTest.keyClick(self.v.editor, Qt.Key_Return)
        self.settle()
        self.assertIn("New folder", self.disk())

    def test_compress_then_extract(self):
        self.click("a1.txt")
        self.click("sub", Qt.ControlModifier)
        self.w.compress()
        self.assertTrue(until(lambda: self.v.editor is not None))
        QTest.keyClick(self.v.editor, Qt.Key_Escape)
        self.settle()
        name = next(n for n in self.disk() if n.endswith(".zip"))
        self.v.select_paths([os.path.join(self.dir, name)])
        self.assertFalse(self.w.c_extract.isHidden())
        self.answer((self.dir + "/out", False))
        self.w.extract()
        self.settle()
        self.assertEqual(self.disk("out"), ["a1.txt", "sub"])

    def test_settings_and_themes(self):
        for key in ("show_ext", "checkboxes", "compact", "show_hidden", "nav_pane", "status_bar"):
            S[key] = not S[key]
            self.settle()
            self.w.grab()
            S[key] = not S[key]
        for theme in ("light", "dark"):
            S["theme"] = theme
            self.w.grab()
        for pane in ("details", "preview", ""):
            S["side_pane"] = pane
            self.click("a1.txt")
            pause(80)
            self.w.grab()

    def test_pins_follow_renames(self):
        self.w.pin(self.dir + "/sub")
        self.click("sub")
        self.w.rename()
        self.v.editor.setText("moved")
        QTest.keyClick(self.v.editor, Qt.Key_Return)
        self.settle()
        self.assertIn(self.dir + "/moved", S["pins"])
        self.w.pin(self.dir + "/moved")
        self.assertNotIn(self.dir + "/moved", S["pins"])

    def test_no_permission(self):
        os.chmod(self.dir + "/sub", 0)
        self.answer(True)
        self.w.go(self.dir + "/sub")
        self.settle()
        os.chmod(self.dir + "/sub", 0o755)
        self.assertEqual(self.v.message, "This folder can't be opened.")

    def test_large_folder_is_quick(self):
        big = self.dir + "/sub"
        for i in range(5000):
            open(f"{big}/file {i}.txt", "w").close()
        t = time.time()
        self.w.go(big)
        self.settle()
        self.v.grab()
        self.assertEqual(len(self.names()), 5000)
        self.assertLess(time.time() - t, 2)

    def test_closing_one_window_leaves_the_other_working(self):
        other = open_window([self.dir + "/sub"])
        pause(80)
        other.close()
        S["compact"] = not S["compact"]
        S["compact"] = not S["compact"]
        self.click("a1.txt")
        self.w.delete()
        self.settle()
        self.assertNotIn("a1.txt", self.names())

    def test_job_survives_its_window(self):
        with open(self.dir + "/big", "wb") as f:
            f.truncate(1 << 20)
        other = open_window([self.dir])
        pause(80)
        gate = ops.Job._copy_file
        ops.Job._copy_file = lambda job, *a: (time.sleep(.4), gate(job, *a))[1]
        try:
            other.transfer([self.dir + "/big"], self.dir + "/sub", False)
            pause(30)
            other.close()
            self.settle()
        finally:
            ops.Job._copy_file = gate
        self.assertEqual(self.disk("sub"), ["big"])

    def test_command_line_locations(self):
        self.assertEqual(to_location(self.dir), (self.dir, None))
        self.assertEqual(to_location("file://" + self.dir + "/a1.txt"), (self.dir, self.dir + "/a1.txt"))
        self.assertEqual(to_location("trash:///"), ("trash:", None))

    def test_show_in_folder(self):
        a, sub = self.dir + "/a1.txt", self.dir + "/sub"
        self.assertEqual(to_items([a, sub, a + ".gone"]), ([self.dir], [a, sub]))
        self.assertEqual(to_items([a, self.dir]), ([self.dir, os.path.dirname(self.dir)], [a, self.dir]))
        self.assertEqual(to_items(["/"]), (["/"], []))
        self.w = open_window(*to_items([a, sub]))
        self.settle()
        self.assertEqual(sorted(self.picked()), ["a1.txt", "sub"])

    def test_undo_default_keeps_other_settings(self):
        path, ours = self.dir + "/mimeapps.list", defaults.APP_ID
        with open(path, "w") as f:
            f.write(f"# mine\n[Default Applications]\ntext/html=web.desktop\ninode/directory={ours}\n\n[Added Associations]\ninode/directory={ours};other.desktop;\n")
        self.assertTrue(defaults.drop_association(path))
        with open(path) as f:
            self.assertEqual(f.read(), "# mine\n[Default Applications]\ntext/html=web.desktop\n\n[Added Associations]\ninode/directory=other.desktop;\n")
        self.assertFalse(defaults.drop_association(path))
        self.assertFalse(defaults.drop_association(path + ".gone"))

    def test_show_in_folder_commands(self):
        uri = "file://" + self.dir + "/a%20%231.txt"
        self.assertEqual(service.command("ShowItems", [uri])[1:], [service.LAUNCHER, "--select", "--", self.dir + "/a #1.txt"])
        self.assertEqual(service.command("ShowFolders", [uri])[1:], [service.LAUNCHER, "--", self.dir + "/a #1.txt"])
        self.assertIsNone(service.command("ShowItems", ["http://example.com/x"]))
        self.assertTrue(os.access(service.LAUNCHER, os.X_OK))

    def test_text_shortcuts_stay_in_text(self):
        self.assertIsInstance(self.w.search, QLineEdit)
        self.assertEqual(fs.loc_title(HOME + "/Documents"), "Documents")
        self.assertIsNotNone(QApplication.instance())


if __name__ == "__main__":
    unittest.main(verbosity=1)
