from threading import Event
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from test_table_interaction import SnapshotTableCase


class OnlineCatalogFlow(SnapshotTableCase):
    def test_only_checked_rows_refresh_including_the_last_batch_beyond_the_first_search_page(self):
        leaves = [(f"Tag{i}", "Int", i * 16, f"DB7.DBW{i * 2}", "absolute") for i in range(100)]
        self.open_table(len(leaves), block=(7, "Signals", 0), leaves=leaves, policy=4)
        page = self.window.online
        review = self.window.review
        review.pick(20, 84, 20)
        self.wait_for(lambda: not review.pending_picks and review.page["checked_count"] == 65)
        review.copy_checked()
        self.window.title.pages.setCurrentIndex(1)
        transfer = self.window.online_clipboard
        self.wait_for(lambda: transfer.dialog is not None)
        model = page.table.model()
        self.assertEqual(model.rowCount(), 0)
        calls = []

        def read(host, rack, slot, targets, **kwargs):
            calls.append(targets)
            return [(True, f"{(len(calls) - 1) // 3}-{target}") for target, _ in targets]

        self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        page.host.setText("127.0.0.1")
        transfer.dialog.confirm.click()
        expected = [(row[3], row[1]) for row in leaves[20:85]]
        self.assertEqual([(e.target, e.kind) for e in model.rows], expected)
        self.wait_for(lambda: model.index(64, 3).data() == "1-DB7.DBW168")
        self.assertEqual(calls[:6], [expected[:32], expected[32:64], expected[64:]] * 2)
        self.assertTrue(all(e.value == f"1-{e.target}" and e.timestamp for e in model.rows))
        page.mode.setCurrentIndex(1)
        page.mode.setCurrentIndex(0)
        self.assertEqual(model.rowCount(), 65)
        self.assertFalse(page.more.isVisible())

    def test_clear_cancels_a_delayed_search_and_keeps_the_catalog_searchable(self):
        self.open_table(1, block=(8, "Line", 0), policy=4,
                        leaves=[("Speed", "Real", 32, "DB8.DBD4", "absolute")])
        page = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        page.import_targets(0, [dict(source=None, target="DB8.DBD0", kind="Real")])
        search = self.window.online_search
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        original = search.session.review

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(5)
            return original(*args, **kwargs)

        with patch.object(search.session, "review", side_effect=delayed):
            page.address.setText("DB8.DBD4")
            self.wait_for(entered.is_set)
            self.wait_for(lambda: not page.input_timer.isActive())
            page.clear_button.click()
            release.set()
            self.wait_for(lambda: search.job is None)
        self.assertFalse(page.readings[0])
        self.assertEqual(page.table.model().rowCount(), 0)
        self.assertFalse(page.search_pending)
        self.assertFalse(search.timer.isActive())
        page.address.setText("Speed")
        self.wait_for(lambda: page.table.model().rowCount() == 1)
        self.assertFalse(page.remove_button.isEnabled())
        page.show_watched.click()
        self.assertEqual(page.table.model().rowCount(), 0)

    def test_identifiers_keep_the_declared_type_when_selected_or_entered(self):
        self.open_table(2, block=(3, "Modbus", 0), policy=4,
                        leaves=[("InterfaceId", "HW_ANY", 0, "DB3.DBW0", "absolute"),
                                ("ID", "CONN_OUC", 16, "DB3.DBW2", "absolute")])
        online = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        online.address.setText("Modbus")
        self.wait_for(lambda: len(online.matches) == 2)
        online.load_tag(online.matches[0])
        self.assertEqual(online.data_type.currentText(), "HW_ANY")
        online.address.setText("DB3.DBW2")
        self.wait_for(lambda: not online.input_timer.isActive() and not online.search_pending)
        self.assertEqual(online.data_type.currentText(), "CONN_OUC")
        self.assertEqual([(e.target, e.kind) for e in online.readings[0].values()],
                         [("DB3.DBW0", "HW_ANY"), ("DB3.DBW2", "CONN_OUC")])

    def test_stopping_another_tag_keeps_pending_address_and_catalog_type(self):
        self.open_table(1, block=(8, "Line", 0), policy=4,
                        leaves=[("Speed", "Real", 32, "DB8.DBD4", "absolute")])
        online = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        online.import_targets(0, [dict(target="DB8.DBD40", source=None, kind="DInt")])
        online.set_editor_open(True)
        online.address.setText("DB8.DBD4")
        table = online.table
        self.assertEqual(table.model().index(0, 1).data(), "DB8.DBD40")
        table.setCurrentIndex(table.model().index(0, 0))
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Delete)
        self.wait_for(lambda: not online.input_timer.isActive() and not online.search_pending)
        self.assertEqual([(e.target, e.kind) for e in online.readings[0].values()], [("DB8.DBD4", "Real")])

    def test_exact_address_uses_the_declared_type_on_the_first_page(self):
        offsets = [4, *range(4000, 4240, 4)]
        leaves = [(f"Speed{i}", "Real", i * 8, f"DB8.DBD{i}", "absolute") for i in offsets]
        self.open_table(len(leaves), block=(8, "Line", 0), leaves=leaves, policy=4)
        online = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        driver = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "12.5")]))
        online.host.setText("127.0.0.1")
        online.data_type.setCurrentText("DInt")
        online.address.setText("DB8.DBD4")
        self.wait_for(lambda: driver.called and not online.busy)
        self.assertTrue(online.has_more)
        self.assertEqual(driver.call_args_list[0].args[3], [("DB8.DBD4", "Real")])
        self.assertEqual(online.table.model().index(0, 3).data(), "12.5")
        self.assertEqual(len(online.readings[0]), 1)

    def test_late_catalog_never_reads_with_the_previous_data_type(self):
        self.open_table(1, block=(8, "Line", 0), policy=4,
                        leaves=[("Speed", "Real", 32, "DB8.DBD4", "absolute")])
        online = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        driver = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "12.5")]))
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        session = self.window.online_search.session
        review = session.review

        def delayed_review(*args, **kwargs):
            entered.set()
            release.wait(5)
            return review(*args, **kwargs)

        with patch.object(session, "review", side_effect=delayed_review):
            online.host.setText("127.0.0.1")
            online.data_type.setCurrentText("DInt")
            online.address.setText("%DB008.DBD0004")
            self.wait_for(entered.is_set)
            QTest.qWait(450)
            driver.assert_not_called()
            release.set()
            self.wait_for(lambda: driver.called)
        self.assertEqual(driver.call_args_list[0].args[3], [("DB8.DBD4", "Real")])
        self.assertEqual(online.data_type.currentText(), "Real")

    def test_type_find_and_read_a_tag_outside_the_scan_viewport(self):
        leaves = [(f"Run{i}", "Bool", i, f"DB7.DBX{i // 8}.{i % 8}", "absolute") for i in range(600)]
        leaves += [("PumpSpeed", "Real", 19200, "DB7.DBD2400", "absolute"),
                   ("PumpLimit", "Real", 19232, "DB7.DBD2404", "absolute")]
        self.open_table(len(leaves), block=(7, "Signals", 0), leaves=leaves, policy=1)
        window = self.window
        online = window.online
        window.title.pages.setCurrentIndex(1)
        table = online.table
        model = table.model()

        def cells(row):
            return [str(model.index(row, col).data()) for col in range(model.columnCount())]

        def matching(name):
            return next((i for i in range(model.rowCount()) if any(name in v for v in cells(i))), None)

        self.wait_for(lambda: not window.pages.outgoing.isVisible())
        self.assertEqual(model.rowCount(), 0)
        online.host.setText("127.0.0.1")
        def values(host, rack, slot, targets, **kwargs):
            return [(True, "0.0") for _ in targets]
        with patch("scan_ui.online_page.read_s7_batch", side_effect=values) as read:
            QTest.mouseClick(online.editor_toggle, Qt.MouseButton.LeftButton)
            online.address.setFocus()
            QTest.keyClicks(online.address, "db7.dbd24")
            self.wait_for(lambda: model.rowCount() == 2 and matching("PumpLimit") is not None)
            QTest.qWait(450)
            read.assert_not_called()
            QTest.keyClick(online.address, Qt.Key.Key_Escape)
            target = model.index(matching("PumpLimit"), 0)
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(target).center())
            self.assertEqual(online.address.text(), "DB7.DBD2404")
            self.assertEqual(online.data_type.currentText(), "Real")
            self.wait_for(lambda: not online.busy and "0.0" in cells(matching("PumpLimit")))
            self.assertEqual(model.rowCount(), 1)
            self.assertEqual(read.call_args.args, ("127.0.0.1", 0, 1, [("DB7.DBD2404", "Real")]))
            self.assertEqual(read.call_args.kwargs["port"], 102)
            QTest.mouseClick(online.editor_toggle, Qt.MouseButton.LeftButton)
            online.address.setFocus()
            online.address.selectAll()
            QTest.keyClicks(online.address, "pumpsp")
            self.wait_for(lambda: model.rowCount() == 1 and matching("PumpSpeed") is not None)
            online.data_type.setCurrentText("Bool")
            online.address.selectAll()
            QTest.keyClicks(online.address, "db7.dbd2400")
            self.wait_for(lambda: online.data_type.currentText() == "Real" and
                          model.rowCount() == 1 and model.index(0, 3).data() == "0.0")
            self.assertIn(("DB7.DBD2400", "Real"), read.call_args.args[3])

        window.title.pages.setCurrentIndex(0)
        self.assertEqual(window.points.query.text(), "")
        self.assertEqual(window.points.model.rowCount(), len(leaves))

    def test_removed_tag_stays_out_of_the_list_but_can_be_found_again(self):
        self.open_table(1, block=(7, "Signals", 0),
                        leaves=[("Run", "Bool", 0, "DB7.DBX0.0", "absolute")], policy=4)
        online = self.window.online
        self.window.title.pages.setCurrentIndex(1)
        online.address.setText("Run")
        self.wait_for(lambda: len(online.matches) == 1 and not self.window.pages.outgoing.isVisible())
        read = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "False")]))
        online.host.setText("127.0.0.1")
        table = online.table
        model = table.model()
        def click_point():
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                             pos=table.visualRect(model.index(0, 0)).center())
        click_point()
        self.wait_for(lambda: model.index(0, 3).data() == "False")
        QTest.keyClick(table, Qt.Key.Key_Delete)
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(online.address.text(), "")
        calls = read.call_count
        QTest.qWait(1150)
        self.assertEqual(read.call_count, calls)
        online.address.setText("Run")
        self.wait_for(lambda: model.rowCount() == 1)
        self.assertIn("Run", model.index(0, 0).data())
        click_point()
        self.wait_for(lambda: model.index(0, 3).data() == "False")
