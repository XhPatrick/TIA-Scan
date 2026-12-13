import csv
import gc
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTableView

from scan_ui.i18n import tr
from scan_ui.results.model import ADDRESS, BATCH
from scan_ui.workspace import Workspace


def make_snapshot(path, *, block=(8, "Signals", 1), leaves=None, section="Static", policy=None):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            PRAGMA application_id = 0x53534442;
            PRAGMA user_version = 1;
            CREATE TABLE origin(project_name, project_version, read_db, is_subset);
            INSERT INTO origin VALUES ('Conveyor', 'V18', NULL, 0);
            CREATE TABLE blocks(id INTEGER PRIMARY KEY, plc, db_number, db_name, optimized);
            CREATE TABLE leaves(block_id, section, path, symbol, data_type, layout_bit,
                                absolute_address, address_status, PRIMARY KEY(block_id, path));
        """)
        db.execute("INSERT INTO blocks VALUES (1, 'PLC_1', ?, ?, ?)", block)
        if policy is not None:
            db.execute("CREATE TABLE db_operand_policy_v1(version INTEGER PRIMARY KEY)")
            if policy:
                db.execute("INSERT INTO db_operand_policy_v1 VALUES (?)", (policy,))
        if leaves is None:
            leaves = ((f"Run{i}", "Bool", None, None, "symbolic-only") for i in range(2000))
        db.executemany("INSERT INTO leaves VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                       ((section, name, f'"{block[1]}".{name}', *fields) for name, *fields in leaves))


class SnapshotTableCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def open_table(self, count, *, prepare=None, **snapshot_options):
        # Collect previous test windows and their signal handlers on the GUI thread.
        gc.collect()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        path = Path(self.folder.name) / "conveyor.sqlite"
        make_snapshot(path, **snapshot_options)
        if prepare is not None:
            prepare(path)
        self.window = Workspace()
        self.addCleanup(self.close_window)
        self.assertTrue(self.window.engine.path.is_file(), "Set SSDB_EXECUTABLE to a built ssdb executable")
        self.window.show()
        self.window.open_path(str(path))
        self.table = self.window.points.table
        self.model = self.table.model()
        self.wait_for(lambda: self.model.rowCount() == count and self.window.job is None)

    def close_window(self):
        self.window.close()
        self.wait_for(lambda: not self.window.isVisible())

    def wait_for(self, condition):
        deadline = monotonic() + 10
        while not condition():
            self.assertLess(monotonic(), deadline, "timed out waiting for the table")
            QTest.qWait(5)


class TableInteraction(SnapshotTableCase):
    def setUp(self):
        self.open_table(2000)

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


class PointAddresses(SnapshotTableCase):
    def test_copy_address_after_jump_to_unloaded_page_preserves_scan_row(self):
        leaves = [(f"Speed{i}", "Real", 32 * i, f"DB8.DBD{4 * i}", "absolute") for i in range(BATCH + 1)]
        self.open_table(len(leaves), block=(8, "Line", 0), leaves=leaves, policy=1)
        copied = []
        self.window.review.result_copied.connect(lambda text, row: copied.append((text, row)))
        self.table.setFocus()
        self.table.setCurrentIndex(self.model.index(BATCH, ADDRESS))
        self.assertIsNone(self.table.currentIndex().data())
        self.wait_for(lambda: self.table.currentIndex().data() is not None)
        QTest.keyClick(self.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(copied, [(f"DB8.DBD{4 * BATCH}", self.model.member(BATCH))])

    def test_twin_blocks_keep_controller_across_selection_export_and_session_reopen(self):
        def add_twin(path):
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript("""
                    INSERT INTO blocks VALUES(2, 'PLC_2', 7, 'Signals', 0);
                    INSERT INTO leaves SELECT 2,section,path,symbol,data_type,layout_bit,absolute_address,address_status
                        FROM leaves WHERE block_id=1;
                """)

        self.open_table(2, block=(7, "Signals", 0), leaves=[("Run", "Bool", 3, "DB7.DBX0.3", "absolute")],
                        prepare=add_twin)
        review = self.window.review
        source = self.window.result_path
        query = self.window.points.query
        query.setText("DB7.DBX0.3")
        query.returnPressed.emit()
        self.wait_for(lambda: self.window.job is None and review.query == query.text())
        self.assertEqual([self.model.member(i)["plc"] for i in range(2)], ["PLC_1", "PLC_2"])
        tree = self.window.project
        tree.tree.setCurrentItem(tree.leaves["PLC_2", 7])
        self.wait_for(lambda: self.window.job is None and self.model.rowCount() == 1)
        self.assertEqual(self.model.member(0)["plc"], "PLC_2")
        review.toggle_all()
        self.wait_for(lambda: self.window.job is None and review.page["checked_count"] == 1)
        self.app.clipboard().clear()
        review.copy_checked()
        self.wait_for(lambda: self.window.job is None and bool(self.app.clipboard().text()))
        copied, = csv.reader(io.StringIO(self.app.clipboard().text()), dialect="excel-tab")
        self.assertEqual(copied[:4], ["PLC_2", '"Signals".Run', "DB7.DBX0.3", "0.3"])

        def save(name, scope):
            path = Path(self.folder.name) / name
            with patch("scan_ui.workspace.choose_output", return_value=path):
                self.window.write_result(scope, path.suffix)
            self.wait_for(lambda: path.exists() and self.window.job is None)
            return path

        saved = save("work.sqlite", "session")
        with closing(sqlite3.connect(saved)) as db, db:
            # An old session must be rebuilt on open. Its saved block selection still applies.
            db.execute("ALTER TABLE review_rows ADD COLUMN scan_ms INTEGER")
        tree.tree.setCurrentItem(tree.leaves["PLC_1", 7])
        self.wait_for(lambda: self.window.job is None and self.model.member(0)["plc"] == "PLC_1")
        self.assertFalse(self.model.member(0)["picked"])
        checked = save("picked.csv", "checked")
        with checked.open(encoding="utf-8-sig", newline="") as stream:
            entry, = csv.DictReader(stream)
            self.assertEqual((entry["plcName"], entry["absoluteAddress"]), ("PLC_2", "DB7.DBX0.3"))
        self.window.open_path(str(saved))
        self.wait_for(lambda: self.window.job is None and self.window.result_path == str(saved))
        self.assertEqual((review.query, review.filters), ("DB7.DBX0.3", {"block_plc": "PLC_2", "db_number": 7}))
        self.assertEqual(self.model.rowCount(), 1)
        self.assertEqual((self.model.member(0)["plc"], self.model.member(0)["picked"]), ("PLC_2", True))
        self.window.open_path(source)
        self.wait_for(lambda: self.window.job is None and self.window.result_path == source)
        self.assertEqual((review.filters, review.query, review.page["checked_count"], self.model.rowCount()),
                         ({}, "", 0, 2))

    def test_address_and_offset_in_table_copy_and_exports(self):
        # Type, verified bit offset, stored operand, visible address and TIA editor offset.
        cases = (
            ("Bool", 0, "DB1.DBX0.0", "DB1.DBX0.0", "0.0"),
            ("Bool", 7, "DB1.DBX0.7", "DB1.DBX0.7", "0.7"),
            ("Byte", 8, "DB1.DBB1", "DB1.DBB1", "1.0"),
            ("Int", 16, "DB1.DBW2", "DB1.DBW2", "2.0"),
            ("LReal", 64, None, "DB1.DBB8", "8.0"),
            ("DInt", 128, "DB1.DBD16", "DB1.DBD16", "16.0"),
            ("String[20]", 224, "DB1.DBX28.0", "DB1.DBB28", "28.0"),
            ("SInt", 400, "DB1.DBB50", "DB1.DBB50", "50.0"),
            ("USInt", 408, "DB1.DBB51", "DB1.DBB51", "51.0"),
            ("DT", 416, "DB1.DBX52.0", "P#DB1.DBX52.0", "52.0"),
            ("Date_And_Time", 480, "DB1.DBX60.0", "P#DB1.DBX60.0", "60.0"),
            ("WString[8]", 544, None, "DB1.DBB68", "68.0"),
            ("WChar", 704, None, "DB1.DBW88", "88.0"),
            ("LInt", 720, None, "DB1.DBB90", "90.0"),
            ("DTL", 784, None, "DB1.DBB98", "98.0"),
            ("LReal", None, None, "", ""),
            ("String", 880, None, "DB1.DBB110", "110.0"),
            ("WString", 2928, "DB1.DBX366.0", "DB1.DBB366", "366.0"),
            ("String[20]", None, None, "", ""),
            ("String[20]", 224, "DB1.DBX18.1", "", ""),
            ("ULInt", 7200, None, "DB1.DBB900", "900.0"),
            ("LWord", 7264, None, "DB1.DBB908", "908.0"),
            ("LTime", 7328, None, "DB1.DBB916", "916.0"),
            ("LTOD", 7392, None, "DB1.DBB924", "924.0"),
            ("LTime_Of_Day", 7456, None, "DB1.DBB932", "932.0"),
            ("LDT", 7520, None, "DB1.DBB940", "940.0"),
            ("LDate_And_Time", 7584, None, "DB1.DBB948", "948.0"),
            ("Bool", 9, "DB2.DBX1.1", "", ""),
            ("Bool", 9, "DB1.DBX1.7", "", ""),
            ("Bool", 13, "%db1.dbx1.5", "DB1.DBX1.5", "1.5"),
            ("PackedValue", 99, None, "", "12.3"),
            ("BOOL", 0, "DB1.DBW0", "", ""),
            ("Real", 32, "DB1.DBB4", "", ""),
            ("WChar", 16, "DB1.DBB2", "", ""),
            ("HW_ANY", 10, "DB1.DBX1.2", "", ""),
            ("CONN_OUC", 16, "DB1.DBW2", "DB1.DBW2", "2.0"),
            ("DT", 17, "DB1.DBX2.1", "", ""),
            ("LReal", 64, "DB1.DBD8", "", ""),
            ("USInt", -1, None, "", ""),
        )
        leaves = []
        for i, (datatype, bit, stored, _, _) in enumerate(cases):
            status = "absolute" if stored else "layout-only" if bit is not None else "symbolic-only"
            leaves.append((f"Value{i}", datatype, bit, stored, status))
        self.open_table(len(cases), block=(1, "DB_Snap7", 0), leaves=leaves, policy=0)
        headings = [self.model.headerData(i, Qt.Orientation.Horizontal)
                    for i in range(self.model.columnCount())]
        columns = [headings.index(tr(label)) for label in ("符号地址", "绝对地址", "偏移量", "类型")]
        for column in columns:
            self.assertFalse(self.table.isColumnHidden(column))
        expected = {f'"DB_Snap7".Value{i}': [address, offset, datatype]
                    for i, (datatype, _, _, address, offset) in enumerate(cases)}
        displayed = [[self.model.index(i, column).data() for column in columns] for i in range(len(cases))]
        self.assertEqual({symbol: fields for symbol, *fields in displayed}, expected)

        self.window.review.toggle_all()
        self.wait_for(lambda: self.window.review.page["checked_count"] == len(cases) and self.window.job is None)
        self.app.clipboard().clear()
        self.window.review.copy_checked()
        self.wait_for(lambda: bool(self.app.clipboard().text()))
        copied = csv.reader(io.StringIO(self.app.clipboard().text()), dialect="excel-tab")
        self.assertEqual({row[0]: row[1:4] for row in copied}, expected)

        expected_export = {symbol: (address.removeprefix("P#"), offset, datatype)
                           for symbol, (address, offset, datatype) in expected.items()}
        for extension in (".csv", ".sqlite"):
            path = Path(self.folder.name) / f"export{extension}"
            with patch("scan_ui.workspace.choose_output", return_value=path):
                self.window.write_result("checked", extension)
            self.wait_for(lambda: path.is_file() and self.window.job is None)
            if extension == ".csv":
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    actual = {}
                    for row in csv.DictReader(stream):
                        offset = f'{row["ioOffset"]}.{row["bitOffset"] or "0"}' if row["ioOffset"] else ""
                        actual[row["symbolicAddress"]] = (row["absoluteAddress"], offset, row["dataType"])
            else:
                with closing(sqlite3.connect(path)) as db:
                    actual = {symbol: (address or "", f"{bit // 8}.{bit % 8}" if bit is not None else "", dtype)
                              for symbol, address, bit, dtype in
                              db.execute("SELECT symbol,absolute_address,layout_bit,data_type FROM leaves")}
            self.assertEqual(actual, expected_export, extension)

    def test_search_by_visible_offset_and_address(self):
        leaves = [
            ("Count", "Int", 16, "DB1.DBW2", "absolute"),
            ("Reading", "LReal", 64, None, "layout-only"),
            ("Label", "String[20]", 224, "DB1.DBX28.0", "absolute"),
            ("WideLabel", "WString[8]", 544, None, "layout-only"),
            ("Stamp", "DT", 704, "DB1.DBX88.0", "absolute"),
        ]
        self.open_table(len(leaves), block=(1, "Signals", 0), leaves=leaves)
        query_box = self.window.points.query
        for query, name in (("2.0", "Count"), ("DB1.DBB8", "Reading"),
                            ("DB1.DBB28", "Label"), ("DB1.DBB68", "WideLabel"),
                            ("P#DB1.DBX88.0", "Stamp")):
            with self.subTest(query=query):
                query_box.setText(query)
                query_box.returnPressed.emit()
                self.wait_for(lambda: self.window.review.query == query and self.window.job is None)
                self.assertEqual(self.model.rowCount(), 1)
                self.assertEqual(self.model.index(0, 1).data(), f'"Signals".{name}')

    def test_optimized_block_has_no_fixed_start(self):
        leaves = [("Reading", "LReal", 64, None, "layout-only"),
                  ("Count", "LInt", None, None, "symbolic-only"),
                  ("Character", "WChar", 128, None, "layout-only"),
                  ("Timestamp", "DTL", 144, None, "layout-only")]
        self.open_table(len(leaves), block=(1, "Optimized", 1), leaves=leaves)
        headers = [self.model.headerData(i, Qt.Orientation.Horizontal) for i in range(self.model.columnCount())]
        address = headers.index(tr("绝对地址"))
        self.assertEqual([self.model.index(i, address).data() for i in range(len(leaves))], [""] * len(leaves))
        self.assertTrue(all(self.model.member(i)["layout_bit"] is None for i in range(len(leaves))))

    def test_inout_reference_slot_does_not_supply_the_target_address(self):
        self.open_table(1, block=(1, "Instance", 0), section="InOut",
                        leaves=[("Timestamp", "DT", 64, None, "layout-only")])
        headers = [self.model.headerData(i, Qt.Orientation.Horizontal) for i in range(self.model.columnCount())]
        self.assertEqual(self.model.index(0, headers.index(tr("绝对地址"))).data(), "")

    def test_legacy_nested_slot_introduces_no_target_address(self):
        self.open_table(1, block=(1, "Instance", 0), leaves=[("fb.target", "String[12]", 48, None, "layout-only")])
        row = self.model.member(0)
        self.assertEqual((row["absolute_address"], row["layout_bit"], row["address_status"]), (None, 48, "layout-only"))

    def test_current_snapshot_keeps_decoder_address_state_after_export(self):
        self.open_table(1, block=(1, "Instance", 0), policy=2,
                        leaves=[("Local", "LReal", 64, None, "layout-only")])
        row = self.model.member(0)
        self.assertEqual((row["absolute_address"], row["layout_bit"], row["address_status"]), (None, 64, "layout-only"))
        path = Path(self.folder.name) / "copy.sqlite"
        with patch("scan_ui.workspace.choose_output", return_value=path):
            self.window.write_result("included", ".sqlite")
        self.wait_for(lambda: path.is_file() and self.window.job is None)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT absolute_address,layout_bit,address_status FROM leaves").fetchone(),
                             (None, 64, "layout-only"))

    def test_global_symbol_export_keeps_its_operand_db(self):
        self.open_table(1, block=(0, "Symbols", 0), section="Global",
                        leaves=[("Alarm", "Bool", 15, "%DB12.DBX1.7", "absolute")])
        path = Path(self.folder.name) / "global.csv"
        with patch("scan_ui.workspace.choose_output", return_value=path):
            self.window.write_result("included", ".csv")
        self.wait_for(lambda: path.is_file() and self.window.job is None)
        with path.open(encoding="utf-8-sig", newline="") as src:
            row, = csv.DictReader(src)
        self.assertEqual((row["dbNo"], row["ioOffset"], row["bitOffset"], row["absoluteAddress"]),
                         ("DB12", "1", "7", "DB12.DBX1.7"))


if __name__ == "__main__":
    unittest.main()
