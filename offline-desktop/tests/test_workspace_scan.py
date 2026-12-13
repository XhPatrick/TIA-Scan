import gc
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QAbstractAnimation, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox, QStyle

from scan_ui.dialogs.scope import PlcDialog
from scan_ui.i18n import language, tr
from scan_ui.workspace import Workspace
from test_table_interaction import make_snapshot


class WorkspaceScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # Reclaim previous Qt objects here, before the reader thread allocates the large snapshot.
        gc.collect()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.snapshot = Path(self.folder.name) / "signals.sqlite"
        make_snapshot(self.snapshot)
        self.window = Workspace()
        self.points = self.window.points
        self.window.show()
        self.stage = None
        self.release = {stage: Event() for stage in ("identify-project", "project-plcs", "scan", "load")}
        self.plcs = ["PLC_1"]
        self.read_snapshot = self.window.engine.open
        self.engine_json = self.window.engine.json
        self.window.engine.json = self.project_command
        self.window.engine.open = self.open_source
        self.addCleanup(self.close_window)
        self.wait_for(self.window.isVisible)

    def wait_for(self, condition):
        deadline = monotonic() + 10
        while not condition():
            self.assertLess(monotonic(), deadline, f"timed out during {self.stage}")
            QTest.qWait(5)

    def close_window(self):
        for gate in self.release.values():
            gate.set()
        self.window.close()
        self.wait_for(lambda: not self.window.isVisible())

    def hold(self, job, stage):
        self.stage = stage
        while not self.release[stage].wait(0.02):
            job.check()
        job.check()

    def project_command(self, job, command, *args):
        if command == "identify-project":
            self.hold(job, command)
            return dict(path=args[0], can_scan=True, project_version="V19")
        if command == "project-plcs":
            self.hold(job, command)
            return self.plcs
        return self.engine_json(job, command, *args)

    def open_source(self, job, path, options=None):
        self.hold(job, "load" if options is None else "scan")
        return self.read_snapshot(job, path if options is None else self.snapshot)

    def assert_busy(self, stage):
        self.wait_for(lambda: self.stage == stage)
        activity = self.points.busy_page
        self.assertTrue(activity.isVisible(), stage)
        headings = {"identify-project": "正在识别工程", "project-plcs": "正在识别 PLC",
                    "scan": "正在扫描", "load": "正在加载结果"}
        self.assertEqual(activity.heading.text(), tr(headings[stage]))
        self.assertTrue(activity.filename.text())
        self.assertTrue(self.window.project.isVisible())
        self.assertFalse(self.points.open_project.isVisible())
        self.assertFalse(self.points.open_result.isVisible())
        self.assertFalse(self.points.table.isVisible())

    def click_cancel(self):
        buttons = [b for b in self.window.findChildren(QAbstractButton)
                   if b.isVisible() and b.isEnabled() and b.text() == tr("取消")]
        self.assertEqual(len(buttons), 1)
        QTest.mouseClick(buttons[0], Qt.MouseButton.LeftButton)
        self.wait_for(lambda: self.window.job is None)

    def scan_to_table(self):
        self.window.open_path("demo.ap19")
        for stage in ("identify-project", "project-plcs", "scan"):
            self.assert_busy(stage)
            self.release[stage].set()
        self.wait_for(lambda: self.window.job is None and self.points.table.isVisible())
        self.assertEqual(self.points.model.rowCount(), 2000)

    def test_mismatched_source_requires_confirmation_before_listing_and_reading(self):
        source = dict(path="Demo.ap20", entry_name="Demo", database_name="Original")
        seen = []
        def identify(job, command, *args):
            if command == "identify-project":
                return dict(path=source["path"], can_scan=True, project_version="20.0.0.0",
                            source_difference=source)
            seen.append((command, args))
            return self.project_command(job, command, *args)

        def answer(accept):
            box = self.app.activeModalWidget()
            if not isinstance(box, QMessageBox):
                return
            self.dialog_body = box.text() + box.informativeText()
            if accept:
                next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole).click()
            else:
                box.reject()

        self.window.engine.json = identify
        for gate in self.release.values():
            gate.set()
        self.dialog_body = ""
        timer = QTimer(self.window)
        timer.setInterval(10)
        accepted = False
        timer.timeout.connect(lambda: answer(accepted))
        timer.start()
        self.window.open_path(source["path"])
        self.wait_for(lambda: self.window.job is None)
        self.assertIn("Original", self.dialog_body)
        self.assertIn(source["path"], self.dialog_body)
        self.assertEqual(seen, [])
        self.assertIsNone(self.window.review.session)
        accepted = True
        def open_read_only(job, path, options):
            self.read_options = options
            scan = self.read_snapshot(job, self.snapshot)
            scan.catalog.update(entry_name="Demo", project_name="Original")
            return scan
        self.window.engine.open = open_read_only
        self.window.online.host.setText("127.0.0.1")
        self.window.project.scan.click()
        self.wait_for(lambda: self.window.job is None and self.points.table.isVisible())
        timer.stop()
        self.assertEqual(seen[0][0], "project-plcs")
        self.assertIn("--confirmed-source", seen[0][1])
        self.assertEqual(self.read_options["confirmed_source"], source)
        self.assertTrue(self.window.project.source_note.isVisible())
        self.assertIn("Original", self.window.project.source_note.toolTip())
        self.assertEqual(self.window.online.host.text(), "")
        self.assertIsNone(self.window.online_search.session)

    def test_startup_and_project_scan(self):
        self.assertTrue(self.window.project.isVisible())
        self.assertTrue(self.points.open_project.isVisible())
        self.assertTrue(self.points.open_result.isVisible())
        width = self.window.project.width()
        self.scan_to_table()
        self.assertEqual(self.window.project.width(), width)
        self.assertFalse(self.points.busy_page.isVisible())

    def scan_with_skipped_db(self, *, failed_only=False):
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.executescript("""
                UPDATE origin SET is_subset=1;
                CREATE TABLE scan_failures(plc, db_number, db_name, optimized, reason, PRIMARY KEY(plc, db_number));
                INSERT INTO scan_failures VALUES ('PLC_1', 11, 'PID_Compact_1', 1, 'PID unavailable');
            """)
            if failed_only:
                db.execute("DELETE FROM leaves")
                db.execute("DELETE FROM blocks")
        for gate in self.release.values():
            gate.set()
        self.window.open_path("demo.ap19")
        self.wait_for(lambda: self.window.job is None and self.window.review.session is not None)

    def test_partial_scan_keeps_verified_rows_and_reports_skipped_db(self):
        self.scan_with_skipped_db()
        self.assertEqual(self.points.model.rowCount(), 2000)
        self.assertIn("1 / 2", self.window.status.label.text())
        self.assertFalse(self.window.status.dot.isVisible())
        self.assertTrue(self.window.commands.scan_scope.isEnabled())
        self.assertTrue(self.points.export.isEnabled())
        tree = self.window.project
        good, skipped = tree.leaves["PLC_1", 8], tree.leaves["PLC_1", 11]
        self.assertEqual(skipped.icon(0).cacheKey(), tree.warning_icon.cacheKey())
        self.assertIn("PID unavailable", skipped.toolTip(0))
        tree.tree.setCurrentItem(skipped)
        self.wait_for(lambda: self.window.job is None)
        self.assertTrue(self.points.empty.isVisible())
        self.assertEqual(self.points.empty_reason.text(), "PID unavailable")
        self.assertNotIn(tr("{count} 个点位", count=0), self.points.breadcrumb.text())
        self.addCleanup(language.select, language.code)
        language.select("en")
        self.assertIn("1 / 2", self.window.status.label.text())
        self.assertIn("block", self.window.status.label.text().lower())
        self.assertEqual(self.points.empty_message.text(), tr("此块未通过核验"))
        tree.tree.setCurrentItem(good)
        self.wait_for(lambda: self.window.job is None and self.points.table.isVisible())
        self.assertEqual(self.points.model.rowCount(), 2000)
        self.assertFalse(self.points.empty_reason.isVisible())
        self.assertEqual(skipped.icon(0).cacheKey(), tree.warning_icon.cacheKey())

    def test_session_reopens_skipped_block_without_exporting_it_as_an_empty_db(self):
        self.scan_with_skipped_db()
        tree = self.window.project
        tree.tree.setCurrentItem(tree.leaves["PLC_1", 11])
        self.wait_for(lambda: self.window.job is None)
        saved = Path(self.folder.name) / "partial.sqlite"
        with patch("scan_ui.workspace.choose_output", return_value=saved):
            self.window.write_result("session")
        self.wait_for(lambda: self.window.job is None and saved.exists())
        with closing(sqlite3.connect(saved)) as db:
            self.assertEqual(db.execute("SELECT db_number FROM blocks").fetchall(), [(8,)])
            self.assertEqual(db.execute("SELECT db_number FROM scan_failures").fetchall(), [(11,)])
        self.window.open_path(saved)
        self.wait_for(lambda: self.window.job is None)
        self.assertIs(tree.tree.currentItem(), tree.leaves["PLC_1", 11])
        self.assertIn("1 / 2", self.window.status.label.text())
        self.assertTrue(self.points.empty_reason.isVisible())
        self.assertEqual(self.points.empty_reason.text(), "PID unavailable")

    def test_all_skipped_no_export_but_can_select_another_scope(self):
        self.scan_with_skipped_db(failed_only=True)
        self.assertIn("0 / 1", self.window.status.label.text())
        self.assertFalse(self.window.status.dot.isVisible())
        self.assertEqual(self.points.empty_reason.text(), "PID unavailable")
        self.assertTrue(self.points.empty_reason.isVisible())
        self.assertTrue(self.window.project.tree.isEnabled())
        self.assertTrue(self.window.commands.scan_scope.isEnabled())
        self.assertTrue(self.window.project.scan.isEnabled())
        self.assertFalse(self.points.export.isEnabled())
        self.assertFalse(self.window.commands.save.isEnabled())

    def test_empty_db_and_no_blocks_are_distinct_from_failed_db(self):
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.execute("DELETE FROM leaves")
        self.release["load"].set()
        self.window.open_path(self.snapshot)
        self.wait_for(lambda: self.window.job is None)
        self.assertEqual(self.points.empty_message.text(), tr("此块没有点位"))
        self.assertFalse(self.points.empty_reason.isVisible())
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.execute("DELETE FROM blocks")
        self.window.open_path(self.snapshot)
        self.wait_for(lambda: self.window.job is None)
        self.assertEqual(self.points.empty_message.text(), tr("当前范围内没有数据块"))
        self.assertFalse(self.points.export.isEnabled())

    def test_cancel_first_load(self):
        self.window.open_path(self.snapshot)
        self.assert_busy("load")
        self.assertEqual(self.points.busy_page.filename.text(), self.snapshot.name)
        indicator = self.points.busy_page.indicator
        if indicator.style().styleHint(QStyle.StyleHint.SH_Widget_Animate):
            frame = indicator.grab().toImage()
            self.wait_for(lambda: indicator.grab().toImage() != frame)
        self.click_cancel()
        self.assertEqual(indicator.sweep.state(), QAbstractAnimation.State.Stopped)
        self.assertTrue(self.points.open_project.isVisible())
        self.assertTrue(self.points.open_result.isVisible())
        self.assertIsNone(self.window.review.session)

    def test_cancel_rescan_preserves_results(self):
        self.scan_to_table()
        original = self.window.review.session
        self.release["scan"].clear()
        self.stage = None
        self.window.project.scan.click()
        self.assert_busy("scan")
        self.window.review._show_counts()
        self.assertTrue(self.points.busy_page.isVisible())
        self.click_cancel()
        self.assertIs(self.window.review.session, original)
        self.assertTrue(self.points.table.isVisible())
        self.assertEqual(self.points.model.rowCount(), 2000)

    def test_scan_failure_returns_to_start(self):
        with patch.object(self.window.engine, "json", side_effect=ValueError("project read failed")), \
                patch.object(QMessageBox, "warning") as warning:
            self.window.open_path("invalid.ap19")
            self.wait_for(lambda: self.window.job is None)
            warning.assert_called_once()
        self.assertTrue(self.points.open_project.isVisible())
        self.assertFalse(self.points.busy_page.isVisible())

    def test_dismiss_plc_picker(self):
        self.plcs = ["PLC_1", "PLC_2"]
        self.window.open_path("multiple.ap19")
        self.assert_busy("identify-project")
        self.release["identify-project"].set()
        self.assert_busy("project-plcs")
        picker_seen = []
        timer = QTimer(self.window)
        timer.setInterval(5)
        def dismiss():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, PlcDialog):
                picker_seen.append(True)
                dialog.reject()
        timer.timeout.connect(dismiss)
        timer.start()
        try:
            self.release["project-plcs"].set()
            self.wait_for(lambda: picker_seen and self.window.job is None)
        finally:
            timer.stop()
        self.assertTrue(self.points.open_project.isVisible())
        self.assertIsNone(self.window.review.session)

    def test_scan_scope_is_intersected_with_selected_plc(self):
        identity = {"path": "multiple.ap19"}
        first = dict(plc="PLC_1", db_number=7, db_name="Signals")
        second = dict(plc="PLC_2", db_number=7, db_name="Signals")
        self.window.blocks = [first]
        with patch.object(self.window, "_open_source") as scan:
            self.window._open_project(identity, "PLC_2")
            scan.assert_not_called()
            self.assertIn("PLC_2", self.window.status.label.text())
            self.window.blocks.append(second)
            self.window._open_project(identity, "PLC_2")
            self.assertEqual(scan.call_args.args[1]["blocks"], [second])
            self.window.blocks = None
            self.window._open_project(identity, "PLC_2")
            self.assertIsNone(scan.call_args.args[1]["blocks"])

    def test_load_result_and_browse_without_switching_screens(self):
        self.window.open_path(self.snapshot)
        self.assert_busy("load")
        self.release["load"].set()
        self.wait_for(lambda: self.window.job is None and self.points.table.isVisible())
        screens = []
        self.points.screens.currentChanged.connect(screens.append)
        self.window.review.pick(0, 0, 0)
        self.wait_for(lambda: not self.window.review.pending_picks)
        self.points.table.scrollToBottom()
        self.wait_for(lambda: self.points.model.member(1999) is not None)
        self.assertEqual(self.window.review.page["checked_count"], 1)
        self.assertEqual(screens, [])


if __name__ == "__main__":
    unittest.main()
