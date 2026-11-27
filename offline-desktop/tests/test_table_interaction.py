import csv
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTableView

from scan_ui.workspace import Workspace


def make_snapshot(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            PRAGMA application_id = 0x53534442;
            PRAGMA user_version = 1;
            CREATE TABLE origin(project_name, project_version, read_db, is_subset);
            INSERT INTO origin VALUES ('Conveyor', 'V18', NULL, 0);
            CREATE TABLE blocks(id INTEGER PRIMARY KEY, plc, db_number, db_name, optimized);
            INSERT INTO blocks VALUES (1, 'PLC_1', 8, 'Signals', 1);
            CREATE TABLE leaves(block_id, section, path, symbol, data_type, layout_bit,
                                absolute_address, address_status, PRIMARY KEY(block_id, path));
        """)
        db.executemany("INSERT INTO leaves VALUES (1, 'Static', ?, ?, 'Bool', NULL, NULL, 'symbolic-only')",
                       ((f"Run{i}", f'"Signals".Run{i}') for i in range(2000)))


class TableInteraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        path = Path(self.folder.name) / "conveyor.sqlite"
        make_snapshot(path)
        self.window = Workspace()
        self.addCleanup(self.close_window)
        self.assertTrue(self.window.engine.path.is_file(), "Set SSDB_EXECUTABLE to a built ssdb executable")
        self.window.show()
        self.window.open_path(str(path))
        self.table = self.window.points.table
        self.model = self.table.model()
        self.wait_for(lambda: self.model.rowCount() == 2000 and self.window.job is None)

    def close_window(self):
        self.window.close()
        self.wait_for(lambda: not self.window.isVisible())

    def wait_for(self, condition):
        deadline = monotonic() + 10
        while not condition():
            self.assertLess(monotonic(), deadline, "timed out waiting for the table")
            QTest.qWait(5)

    def test_rapid_clicks_followed_by_copy(self):
        rows = (0, 1, 2, 3, 2, 4, 5, 1, 6, 7)
        expected = set()
        for row in rows:
            cell = self.model.index(row, 1)
            QTest.mouseClick(self.table.viewport(), Qt.MouseButton.LeftButton,
                             pos=self.table.visualRect(cell).center())
            expected.symmetric_difference_update({row})
            for visited in set(rows):
                state = self.model.index(visited, 0).data(Qt.ItemDataRole.CheckStateRole)
                self.assertEqual(state == Qt.CheckState.Checked, visited in expected)
        self.app.clipboard().clear()
        self.window.review.copy_checked()
        self.wait_for(lambda: bool(self.app.clipboard().text()))
        copied = list(csv.reader(io.StringIO(self.app.clipboard().text()), dialect="excel-tab"))
        self.assertEqual([fields[0] for fields in copied], [f'"Signals".Run{i}' for i in sorted(expected)])

    def test_fills_visible_rows_while_still_scrolling(self):
        row = 1550

        def scroll():
            nonlocal row
            row = 1550 if row >= 1580 else row + 1
            self.table.scrollTo(self.model.index(row, 1), QTableView.ScrollHint.PositionAtCenter)

        timer = QTimer(self.table, interval=8)
        timer.timeout.connect(scroll)
        scroll()
        timer.start()
        try:
            self.wait_for(lambda: self.model.index(row, 1).data() == f'"Signals".Run{row}')
        finally:
            timer.stop()

    def test_scrolling_during_drag_extends_selection_under_cursor(self):
        first = 2
        viewport = self.table.viewport()
        origin = self.table.visualRect(self.model.index(first, 1)).center()
        cursor = self.table.visualRect(self.model.index(7, 1)).center()
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=origin)
        try:
            QTest.mouseMove(viewport, cursor)
            self.table.verticalScrollBar().setValue(240)
            last = self.table.indexAt(cursor).row()
            self.assertGreater(last, 7)
            self.assertEqual(self.model.index(last, 0).data(Qt.ItemDataRole.CheckStateRole),
                             Qt.CheckState.Checked)
        finally:
            QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=cursor)
        self.assertEqual(self.window.review.page["checked_count"], last - first + 1)


if __name__ == "__main__":
    unittest.main()
