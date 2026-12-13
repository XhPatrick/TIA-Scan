from pathlib import Path
from threading import Event
from unittest.mock import patch

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QTableView

from scan_ui.i18n import tr
from scan_ui.workspace import Workspace
from test_table_interaction import SnapshotTableCase, make_snapshot


class OnlineWorkspace(SnapshotTableCase):
    def test_remove_then_clear_discards_pending_values_and_preserves_the_other_protocol(self):
        self.open_window()
        self.click_page(1)
        page = self.window.online
        page.import_targets(1, [dict(source=None, target="ns=2;s=Speed", kind="")])
        tags = [dict(source=None, target=f"DB1.DBW{i * 2}", kind="Int") for i in range(33)]
        entered, release = Event(), Event()
        self.addCleanup(release.set)

        def read(host, rack, slot, targets, **kwargs):
            entered.set()
            release.wait(5)
            return [(True, "123")] * len(targets)

        driver = self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        page.host.setText("127.0.0.1")
        page.import_targets(0, tags)
        self.wait_for(entered.is_set)
        model = page.table.model()
        page.remove_button.click()
        self.assertEqual(model.rowCount(), 32)
        self.assertEqual(model.rows[0].target, "DB1.DBW2")
        self.assertFalse(page.job.stopped.is_set())
        page.clear_button.click()
        self.assertTrue(page.job.stopped.is_set())
        release.set()
        self.wait_for(lambda: not page.busy)
        QTest.qWait(1100)
        driver.assert_called_once()
        self.assertFalse(page.poll_queue)
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(page.host.text(), "127.0.0.1")
        page.mode.setCurrentIndex(1)
        self.assertEqual([e.target for e in model.rows], ["ns=2;s=Speed"])
        page.clear_button.click()
        self.assertFalse(page.node.text())
        self.assertFalse(page.readings[1])

    def test_opc_ip_is_expanded_for_both_connection_and_periodic_reads(self):
        self.open_window()
        self.click_page(1)
        page = self.window.online
        page.mode.setCurrentIndex(1)
        connect = self.enterContext(patch("scan_ui.online_page.read_opc", return_value="Running"))
        read = self.enterContext(patch("scan_ui.online_page.read_opc_batch", return_value=[(True, "17")]))
        page.endpoint.setText("127.0.0.999")
        page.connect_button.click()
        self.assertIn(tr("连接失败"), page.feedback.text())
        connect.assert_not_called()
        page.endpoint.setText("127.0.0.1")
        page.connect_button.click()
        self.wait_for(lambda: tr("连接测试通过") in page.feedback.text())
        connect.assert_called_once_with("opc.tcp://127.0.0.1:4840", None)
        page.import_targets(1, [dict(source=None, target="ns=2;s=Speed", kind="Real")])
        self.wait_for(lambda: page.table.model().index(0, 3).data() == "17")
        self.assertEqual(read.call_args.args[0], "opc.tcp://127.0.0.1:4840")
        self.assertEqual(page.endpoint.text(), "127.0.0.1")
        page.endpoint.setText("opc.tcp://localhost:5000/Line1")
        self.wait_for(lambda: read.call_args.args[0] == page.endpoint.text())

    def test_connection_loss_invalidates_all_batches_then_recovers_with_one_bad_tag(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.host.setText("127.0.0.1")
        tags = [dict(source=None, target=f"DB1.DBW{i * 2}", kind="Int") for i in range(97)]
        tags.append(dict(source=None, target="DB1.DBD220", kind=""))
        calls = []

        def read(host, rack, slot, targets, **kwargs):
            calls.append(targets[0][0])
            if len(calls) == 6:
                raise ConnectionRefusedError("offline")
            if len(calls) <= 5:
                return [(True, "7")] * len(targets)
            return [(False, "bad address") if address == "DB1.DBW2" else (True, "8")
                    for address, kind in targets]

        self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        online.import_targets(0, tags)
        rows = list(online.readings[0].values())
        self.wait_for(lambda: rows[96].value == "7")
        online.poll_timer.start(0)
        self.wait_for(lambda: rows[32].failed)
        self.assertTrue(all(e.failed and e.value == "offline" and e.timestamp is None for e in rows[:97]))
        self.assertFalse(rows[-1].failed)
        self.assertFalse(online.poll_queue)
        self.assertEqual(len(calls), 6)
        online.poll_timer.start(0)
        self.wait_for(lambda: rows[96].value == "8")
        self.assertEqual(calls[6:], calls[:4])
        self.assertEqual([e.value for e in rows if e.failed], ["bad address"])
        self.assertEqual(sum(e.value == "8" for e in rows), 96)

    def test_same_address_on_another_plc_does_not_hide_the_bound_plcs_type(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.load_tag(dict(plc="PLC_A", symbol="Count", absolute_address="DB8.DBD0", data_type="DInt"))
        online.address.setText("DB8.DBD4")
        online.set_matches([
            dict(plc="PLC_A", symbol="Speed", absolute_address="DB8.DBD4", data_type="Real"),
            dict(plc="PLC_B", symbol="Count", absolute_address="DB8.DBD4", data_type="DInt"),
        ])
        self.wait_for(lambda: not online.input_timer.isActive())
        self.assertEqual([(entry.plc, entry.target, entry.kind) for entry in online.readings[0].values()],
                         [("PLC_A", "DB8.DBD0", "DInt"), ("PLC_A", "DB8.DBD4", "Real")])
        self.assertEqual(online.source["symbol"], "Speed")

    def test_s7_scanned_and_imported_string_lengths_reach_the_reader(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        read = self.enterContext(patch("scan_ui.online_page.read_s7_batch",
                                      side_effect=lambda host, rack, slot, targets, **kw: [(True, "sample")] * len(targets)))
        online.host.setText("127.0.0.1")
        online.load_tag(dict(plc="PLC_A", symbol="Name", absolute_address="DB1.DBB28", data_type="String[20]"))
        self.assertEqual(online.data_type.currentText(), "String[20]")
        self.wait_for(lambda: read.called)
        self.assertEqual(read.call_args.args[3], [("DB1.DBB28", "String[20]")])
        online.import_targets(0, [dict(source=None, target="DB1.DBB80", kind="WString[12]")])
        self.assertEqual(online.data_type.currentText(), "WString[12]")
        self.wait_for(lambda: ("DB1.DBB80", "WString[12]") in read.call_args.args[3])
        online.import_targets(0, [dict(source=None, target="DB1.DBB120", kind="String[999]")])
        self.assertEqual(online.data_type.currentIndex(), -1)

    def test_manual_address_is_scoped_to_the_selected_plc_and_merges_its_scan_row(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        first = dict(plc="PLC_A", symbol="Run", absolute_address="DB1.DBX0.0", data_type="Bool")
        address = "DB9.DBX4.0"
        other = dict(plc="PLC_B", symbol="Alarm", absolute_address=address, data_type="Bool")
        def item(row):
            return dict(source=row, target=row["absolute_address"], kind=row["data_type"])
        def read(host, rack, slot, targets, **kwargs):
            return [(True, host) for _ in targets]
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        online.import_targets(0, [item(first), item(other)])
        online.host.setText("127.0.0.1")
        online.address.setText(address)
        online.set_matches([other])
        self.wait_for(lambda: not online.input_timer.isActive())
        records = [entry for entry in online.readings[0].values() if entry.target == address]
        self.assertEqual(len(records), 2)
        manual = next(entry for entry in records if entry.source is None)
        self.wait_for(lambda: manual.value == "127.0.0.1")
        self.assertIsNone(next(entry for entry in records if entry.source).timestamp)

        same = dict(other, plc="PLC_A")
        online.import_targets(0, [item(same)])
        self.assertEqual(len(online.readings[0]), 3)
        self.assertEqual(manual.source, same)
        self.assertEqual(manual.value, "127.0.0.1")
        online.load_tag(other)
        self.assertEqual(online.host.text(), "")
        online.host.setText("127.0.0.2")
        self.wait_for(lambda: any(entry.value == "127.0.0.2" for entry in records))
        self.assertEqual(next(entry for entry in records if entry.source == other).value, "127.0.0.2")
        self.assertIsNone(manual.timestamp)

    def open_window(self):
        self.window = Workspace()
        self.addCleanup(self.close_window)
        self.window.show()

    def click_page(self, index):
        tabs = self.window.title.pages
        QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tabRect(index).center())

    def test_reversing_a_slide_then_resizing(self):
        self.open_window()
        pages = self.window.pages
        for index in (1, 0, 1):
            self.click_page(index)
            self.assertEqual(pages.currentIndex(), index)
            QTest.qWait(15)
        self.window.resize(920, 580)
        self.wait_for(lambda: self.window.online.geometry() == pages.contentsRect() and not pages.outgoing.isVisible())
        self.assertTrue(self.window.online.isVisible())
        self.assertFalse(self.window.project.isVisible())

    def test_return_to_online_keeps_loaded_pages_selection_and_scroll(self):
        leaves = [(f"Channel{i}", "Bool", i, f"DB7.DBX{i // 8}.{i % 8}", "absolute") for i in range(140)]
        self.open_table(len(leaves), block=(7, "Signals", 0), leaves=leaves, policy=4)
        self.click_page(1)
        online = self.window.online
        online.address.setText("Channel")
        self.wait_for(lambda: len(online.matches) == 50 and online.more.isVisible())
        online.more.click()
        self.wait_for(lambda: len(online.matches) == 100)
        table = online.table
        table.setCurrentIndex(table.model().index(97, 0))
        table.scrollToBottom()
        position = table.verticalScrollBar().value()
        self.assertGreater(position, 0)
        with patch.object(self.window.online_search.session, "review", wraps=self.window.review.session.review) as query:
            self.click_page(0)
            self.click_page(1)
            self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
            self.assertFalse(any(call.kwargs.get("address_prefix") for call in query.call_args_list))
        self.assertEqual((len(online.matches), table.currentIndex().row(), table.verticalScrollBar().value()),
                         (100, 97, position))

        self.click_page(0)
        other = online.matches[12]
        self.window.test_tag(other)
        self.assertEqual([entry.source for entry in online.table.model().rows], [other])
        self.assertFalse(online.more.isVisible())
        self.assertEqual(online.address.text(), other["absolute_address"])
        online.address.setText("Channel")
        self.wait_for(lambda: len(online.matches) == 50)

    def test_visible_catalog_edits_and_new_session_refresh_the_same_query(self):
        leaves = [("Run", "Bool", 0, "DB7.DBX0.0", "absolute")]
        self.open_table(1, block=(7, "First", 0), leaves=leaves, policy=4)
        online = self.window.online
        self.click_page(1)
        online.address.setText("Run")
        self.wait_for(lambda: len(online.matches) == 1)
        self.click_page(0)
        review = self.window.review
        review.pick(0, 0, 0)
        self.wait_for(lambda: not review.pending_picks and review.page["checked_count"] == 1)
        review.run("delete")
        lookup = self.window.online_search
        self.wait_for(lambda: self.window.job is None and not online.matches and not lookup.timer.isActive() and lookup.job is None)
        review.run("restore")
        self.wait_for(lambda: len(online.matches) == 1)

        second = Path(self.folder.name) / "second.sqlite"
        make_snapshot(second, block=(7, "Second", 0), leaves=leaves, policy=4)
        self.window.open_path(str(second))
        self.wait_for(lambda: self.window.job is None and online.query == "")
        online.address.setText("Run")
        self.click_page(1)
        self.wait_for(lambda: len(online.matches) == 1 and "Second" in online.matches[0]["symbol"])

    def test_open_row_and_return_to_same_scan(self):
        leaves = [(f"Signal{i}", "Bool", i, f"DB7.DBX{i // 8}.{i % 8}", "absolute") for i in range(160)]
        self.open_table(len(leaves), block=(7, "Signals", 0), leaves=leaves)
        query = self.window.points.query
        query.setText("Signal")
        query.returnPressed.emit()
        self.wait_for(lambda: self.window.job is None and self.window.review.query == "Signal")
        index = self.model.index(90, 1)
        self.table.scrollTo(index, QTableView.ScrollHint.PositionAtCenter)
        self.wait_for(lambda: self.model.member(index.row()) is not None)
        row = self.model.member(index.row())
        scroll = self.table.verticalScrollBar().value()
        self.assertGreater(scroll, 0)

        def choose_test():
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                for action in menu.actions():
                    if action.text() == tr("在线测试此点位"):
                        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
                        break
                menu.close()

        viewport = self.table.viewport()
        point = self.table.visualRect(index).center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point))
        QTimer.singleShot(0, choose_test)
        QApplication.sendEvent(viewport, event)
        online = self.window.online
        self.assertIs(self.window.pages.currentWidget(), online)
        self.assertEqual(online.address.text(), row["absolute_address"])
        self.assertEqual(online.data_type.currentText(), row["data_type"])
        self.assertIn(row["symbol"], online.source_label.text())
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "False")]))
        online.host.setText("127.0.0.1")
        self.assertEqual(online.mode.tabText(0), tr("S7 直连"))
        QTest.mouseClick(online.mode, Qt.MouseButton.LeftButton, pos=online.mode.tabRect(1).center())
        self.assertEqual(online.tag_modes.currentIndex(), 1)
        self.assertEqual(online.node.text(), "")
        online.node.setText("ns=2;s=Sample")
        self.click_page(0)
        self.assertEqual(query.text(), "Signal")
        self.assertEqual(self.table.currentIndex(), index)
        self.assertEqual(self.table.verticalScrollBar().value(), scroll)
        self.click_page(1)
        self.assertEqual(online.node.text(), "ns=2;s=Sample")
        online.mode.setFocus()
        QTest.keyClick(online.mode, Qt.Key.Key_Left)
        self.assertEqual(online.tag_modes.currentIndex(), 0)
        self.assertEqual(online.host.text(), "127.0.0.1")

    def test_test_connection_and_read_show_distinct_results(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.host.setText("127.0.0.1")
        connect = self.enterContext(patch("scan_ui.online_page.read_s7", return_value="RUN"))
        read = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "False")]))
        online.connect_button.click()
        self.wait_for(lambda: tr("连接测试通过") in online.feedback.text())
        self.assertIsNone(connect.call_args.args[3])
        online.address.setText("DB7.DBX1.0")
        model = online.table.model()
        self.wait_for(lambda: model.index(0, 3).data() == "False")
        self.assertEqual(read.call_args.args[3], [("DB7.DBX1.0", "Bool")])
        online.mode.setCurrentIndex(1)
        self.assertEqual(model.rowCount(), 0)
        online.endpoint.setText("opc.tcp://localhost:4840")
        read = self.enterContext(patch("scan_ui.online_page.read_opc_batch", return_value=[(True, "0")]))
        online.node.setText("ns=2;s=Speed")
        self.wait_for(lambda: model.index(0, 3).data() == "0")
        self.assertEqual(read.call_args.args, ("opc.tcp://localhost:4840", [("ns=2;s=Speed", "")]))
        self.assertRegex(model.index(0, 4).data(), r"^\d{2}:\d{2}:\d{2}$")
        online.node.setText("ns=2;s=Other")
        self.assertNotEqual(model.index(0, 3).data(), "0")
        online.node.setText("ns=2;s=Sp")
        self.assertEqual(online.table.model().index(0, 3).data(), "0")
        online.endpoint.setText("opc.tcp://other:4840")
        self.assertEqual(online.table.model().index(0, 3).data(), "—")

    def test_candidate_selection_repeated_reads_and_project_reset(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.host.setText("127.0.0.1")
        requested = []
        online.search_requested.connect(requested.append)
        online.address.setText("Conv")
        row = dict(id=1, symbol="Conveyor.Run", plc="PLC_1", absolute_address="DB7.DBX0.0", data_type="Bool")
        online.set_matches([row])
        model = online.table.model()
        before = len(requested)
        release = Event()
        self.addCleanup(release.set)
        def read(*args, **kwargs):
            if driver.call_count == 1:
                return [(True, "False")]
            if driver.call_count == 2:
                return [(False, "offline")]
            release.wait(5)
            return [(True, "True")]
        driver = self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        QTest.mouseClick(online.table.viewport(), Qt.MouseButton.LeftButton,
                         pos=online.table.visualRect(model.index(0, 0)).center())
        self.assertEqual(online.address.text(), "DB7.DBX0.0")
        self.assertEqual(requested[before:], [""])
        for value in ("False", tr("读取失败") + " · offline"):
            self.wait_for(lambda: model.index(0, 3).data() == value)
            self.assertEqual(model.rowCount(), 1)
        self.wait_for(lambda: driver.call_count == 3)
        online.reset_catalog()
        release.set()
        self.wait_for(lambda: not online.busy)
        self.assertEqual(model.rowCount(), 0)

    def test_imported_addresses_survive_host_entry_without_guessing_a_type(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        address = "DB7.DBW2"
        online.import_targets(0, [dict(source=None, target=address, kind="")] * 2)
        self.assertEqual(online.data_type.currentIndex(), -1)
        online.host.setText("127.0.0.1")
        model = online.table.model()
        read = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "-3")]))
        QTest.qWait(500)
        read.assert_not_called()
        self.assertEqual(model.rowCount(), 1)
        online.data_type.setCurrentText("Int")
        self.wait_for(lambda: model.index(0, 3).data() == "-3")
        self.assertEqual(read.call_args.args[3], [(address, "Int")])
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, 3).data(), "-3")
        online.import_targets(0, [dict(source=None, target=address, kind="")])
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, 3).data(), "-3")

    def test_manual_read_attaches_only_to_an_unambiguous_address(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.host.setText("127.0.0.1")
        address = "DB2.DBX0.0"
        row = dict(id=1, symbol="Run", plc="PLC_A", absolute_address=address, data_type="Bool")
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "False")]))
        for matches, expected_rows in (([row, dict(row, id=2, plc="PLC_B")], 3), ([row], 1)):
            online.reset_catalog()
            online.address.setText(address)
            self.wait_for(lambda: online.table.model().index(0, 3).data() == "False")
            online.set_matches(matches)
            model = online.table.model()
            self.assertEqual(model.rowCount(), expected_rows)
            self.assertEqual(model.index(0, 3).data(), "False")
            self.assertEqual(model.index(0, 0).data(), "—" if expected_rows == 3 else "PLC_A / Run")

    def test_imported_rows_merge_with_scan_rows_without_losing_plc_or_address(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        first = dict(symbol="Run", plc="PLC_A", absolute_address="DB1.DBX0.0", data_type="Bool")
        rows = [first, dict(first, plc="PLC_B"), dict(first, absolute_address="DB1.DBX1.0")]
        entries = [dict(source=row, target=row["absolute_address"], kind="Bool") for row in rows]
        with patch("scan_ui.online_page.read_s7_batch") as read:
            self.assertTrue(online.import_targets(0, entries + entries))
            read.assert_not_called()
        online.set_matches([dict(row, id=i) for i, row in enumerate(rows)])
        model = online.table.model()
        self.assertEqual(model.rowCount(), 3)
        self.assertEqual([model.index(i, 0).data() for i in range(3)], ["PLC_A / Run", "PLC_B / Run", "PLC_A / Run"])
        self.assertEqual(model.index(2, 1).data(), "DB1.DBX1.0")
        def read(host, rack, slot, targets, **kwargs):
            return [(True, "True") for _ in targets]
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        online.host.setText("127.0.0.1")
        self.wait_for(lambda: model.index(2, 3).data() == "True")
        self.assertEqual([model.index(i, 3).data() for i in range(3)], ["True", "—", "True"])

    def test_close_waits_for_pending_read(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.host.setText("127.0.0.1")
        release = Event()
        entered = Event()
        def read(*args, **kwargs):
            entered.set()
            release.wait(5)
            return [(True, "False")]
        with patch("scan_ui.online_page.read_s7_batch", side_effect=read):
            online.address.setText("DB8.DBX0.0")
            self.wait_for(entered.is_set)
            self.assertTrue(online.busy)
            try:
                self.window.close()
                self.assertTrue(self.window.isVisible())
            finally:
                release.set()
            self.wait_for(lambda: not self.window.isVisible())

    def test_open_editor_restores_each_protocols_pending_input_and_focus(self):
        self.open_window()
        self.click_page(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        online = self.window.online
        s7 = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "17")]))
        opc = self.enterContext(patch("scan_ui.online_page.read_opc_batch", return_value=[(True, "18")]))
        online.host.setText("127.0.0.1")
        QTest.mouseClick(online.editor_toggle, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: online.editor.isVisible() and online.editor.y() == 0)
        self.assertIn("DB1.DBX0.0", online.address.placeholderText())
        online.data_type.setCurrentText("Int")
        QTest.keyClicks(online.address, "DB7.DBW4")
        online.paste.setFocus()
        QTest.mouseClick(online.mode, Qt.MouseButton.LeftButton, pos=online.mode.tabRect(1).center())
        self.assertIs(QApplication.focusWidget(), online.node)
        self.assertFalse(online.data_type.isVisible())
        self.assertIn("ns=2;s=Speed", online.node.placeholderText())
        online.endpoint.setText("opc.tcp://localhost:4840")
        QTest.qWait(420)
        s7.assert_not_called()

        QTest.keyClicks(online.node, "ns=2;s=")
        online.mode.setFocus()
        QTest.keyClick(online.mode, Qt.Key.Key_Left)
        self.assertIs(QApplication.focusWidget(), online.mode)
        self.assertTrue(online.data_type.isVisible())
        self.assertEqual((online.address.text(), online.data_type.currentText()), ("DB7.DBW4", "Int"))
        self.wait_for(lambda: s7.called)
        self.assertEqual(s7.call_args.args[3], [("DB7.DBW4", "Int")])
        QTest.keyClick(online.mode, Qt.Key.Key_Right)
        self.assertEqual(online.node.text(), "ns=2;s=")
        QTest.qWait(420)
        opc.assert_not_called()
        online.node.setFocus()
        QTest.keyClicks(online.node, "Speed")
        self.wait_for(lambda: opc.called)
        self.assertEqual(opc.call_args.args[1], [("ns=2;s=Speed", "")])

        online.node.setText("ns=2;s=Other")
        online.mode.setCurrentIndex(0)
        online.reset_catalog()
        online.mode.setCurrentIndex(1)
        self.assertEqual(online.node.text(), "")
        self.assertFalse(online.input_timer.isActive())

    def test_editor_overlays_table_and_only_complete_input_starts_reading(self):
        self.open_window()
        self.click_page(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        online = self.window.online
        table_rect = online.table.geometry()
        self.assertFalse(online.editor.isVisible())
        self.assertNotIn(tr("读取点位"), [button.text() for button in online.findChildren(QPushButton)])
        QTest.mouseClick(online.editor_toggle, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: online.editor.isVisible() and online.editor.y() == 0)
        self.assertEqual(online.table.geometry(), table_rect)
        read = self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "False")]))
        online.host.setText("127.0.0.1")
        online.address.setFocus()
        QTest.keyClicks(online.address, "DB7.DBX2.")
        QTest.qWait(550)
        read.assert_not_called()
        QTest.keyClicks(online.address, "3")
        self.wait_for(lambda: online.table.model().index(0, 3).data() == "False")
        self.assertEqual(read.call_args.args[3], [("DB7.DBX2.3", "Bool")])
        table_rect = online.table.geometry()
        QTest.keyClick(online.address, Qt.Key.Key_Escape)
        self.wait_for(lambda: not online.editor.isVisible())
        self.assertEqual(online.table.geometry(), table_rect)

    def test_edit_endpoint_discards_an_inflight_result(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        online.mode.setCurrentIndex(1)
        entered = Event()
        release = Event()
        self.addCleanup(release.set)
        def read(endpoint, targets, **kwargs):
            if endpoint == "opc.tcp://first:4840":
                entered.set()
                release.wait(5)
                return [(True, "previous endpoint")]
            return [(True, "current endpoint")]
        self.enterContext(patch("scan_ui.online_page.read_opc_batch", side_effect=read))
        online.endpoint.setText("opc.tcp://first:4840")
        online.node.setText("ns=2;")
        QTest.qWait(550)
        self.assertFalse(entered.is_set())
        online.node.setText("ns=2;s=Speed")
        self.wait_for(entered.is_set)
        model = online.table.model()
        shown = []
        def observe(*args):
            shown.append(model.index(0, 3).data())
        model.modelReset.connect(observe)
        model.dataChanged.connect(observe)
        online.endpoint.setText("opc.tcp://second:4840")
        release.set()
        self.wait_for(lambda: model.index(0, 3).data() == "current endpoint")
        self.assertNotIn("previous endpoint", shown)

    def test_leaving_page_stops_a_batch_and_pauses_polling(self):
        self.open_window()
        self.click_page(1)
        online = self.window.online
        first = Event()
        release = Event()
        self.addCleanup(release.set)
        visited = []
        def read(host, rack, slot, targets, *, port, stopped):
            values = []
            for address, kind in targets:
                if stopped():
                    break
                visited.append(address)
                if len(visited) == 1:
                    first.set()
                    release.wait(5)
                values.append((True, "False"))
            return values
        driver = self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        online.host.setText("127.0.0.1")
        addresses = ("DB7.DBX0.0", "DB7.DBX0.1")
        online.import_targets(0, [dict(target=address, kind="Bool", source=None) for address in addresses])
        self.wait_for(first.is_set)
        self.click_page(0)
        release.set()
        self.wait_for(lambda: not online.busy)
        QTest.qWait(1150)
        driver.assert_called_once()
        self.assertEqual(visited, [addresses[0]])
        self.assertTrue(all(entry.timestamp is None for entry in online.readings[0].values()))
        self.click_page(1)
        self.wait_for(lambda: all(entry.timestamp is not None for entry in online.readings[0].values()))
        self.assertEqual(visited[1:], list(addresses))
