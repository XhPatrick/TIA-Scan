from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from scan_ui.results.model import ADDRESS
from test_table_interaction import SnapshotTableCase, make_snapshot


class ClipboardFlow(SnapshotTableCase):
    def setUp(self):
        leaves = [("Enable", "Bool", 0, "DB8.DBX0.0", "absolute"),
                  ("ActualSpeed", "Real", 64, "DB8.DBD8", "absolute")]
        self.open_table(2, block=(8, "Conveyor", 0), leaves=leaves, policy=1)
        self.online = self.window.online
        self.transfer = self.window.online_clipboard

    def copy_address(self):
        self.table.setCurrentIndex(self.model.index(1, ADDRESS))
        self.table.setFocus()
        QTest.keyClick(self.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.app.clipboard().text(), "DB8.DBD8")

    def dialog(self):
        self.wait_for(lambda: self.transfer.dialog is not None)
        return self.transfer.dialog

    def open_editor(self):
        if not self.online.editor_toggle.isChecked():
            QTest.mouseClick(self.online.editor_toggle, Qt.MouseButton.LeftButton)
        self.wait_for(self.online.editor.isVisible)

    def test_paste_one_node_for_selected_symbol_preserves_its_source(self):
        self.window.title.pages.setCurrentIndex(1)
        self.online.mode.setCurrentIndex(1)
        self.online.node.setText("Conveyor")
        self.wait_for(lambda: len(self.online.matches) == 2 and not self.window.pages.outgoing.isVisible())
        speed = next(row for row in self.online.matches if row["data_type"] == "Real")
        self.online.load_tag(speed)
        self.wait_for(self.online.node.hasFocus)
        node = "ns=2;s=Conveyor.ActualSpeed"
        self.app.clipboard().setText(node + "\nns=2;s=Conveyor.Enable")
        self.online.paste.click()
        preview = self.dialog()
        self.assertEqual([item["source"] for item in preview.entries], [None, None])
        preview.reject()
        self.assertFalse(self.online.readings[1])

        self.app.clipboard().setText(node)
        QTest.keyClick(self.online.node, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        preview = self.dialog()
        self.assertEqual(preview.entries, [dict(source=speed, target=node, kind="Real")])
        preview.confirm.click()
        self.assertFalse(self.online.matches)
        entry, = self.online.readings[1].values()
        self.assertEqual((entry.source, entry.target, entry.kind), (speed, node, "Real"))
        self.assertEqual(self.online.table.model().rowCount(), 1)

    def test_single_copy_offer_once_and_retry_paste_with_source_type(self):
        self.copy_address()
        self.window.title.pages.setCurrentIndex(1)
        preview = self.dialog()
        self.assertEqual(preview.entries[0]["kind"], "Real")
        self.assertEqual(preview.entries[0]["source"]["plc"], "PLC_1")
        QTest.keyClick(preview, Qt.Key.Key_Escape)
        self.assertFalse(self.online.readings[0])
        self.window.title.pages.setCurrentIndex(0)
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        self.assertIsNone(self.transfer.dialog)
        self.open_editor()
        self.online.address.setFocus()
        QTest.keyClick(self.online.address, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        with patch("scan_ui.online_page.read_s7_batch") as read:
            self.dialog().confirm.click()
            QTest.qWait(450)
            read.assert_not_called()
        self.assertEqual(self.online.address.text(), "DB8.DBD8")
        self.assertEqual(self.online.data_type.currentText(), "Real")
        self.assertEqual(len(self.online.readings[0]), 1)

    def test_copy_checked_while_switching_and_import_without_duplicates(self):
        batches = []
        def read(host, rack, slot, targets, **kwargs):
            batches.append(list(targets))
            return [(True, "8.25" if kind == "Real" else "False") for _, kind in targets]
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", side_effect=read))
        self.window.title.pages.setCurrentIndex(1)
        self.online.host.setText("127.0.0.1")
        self.window.title.pages.setCurrentIndex(0)
        self.window.review.toggle_all()
        self.wait_for(lambda: self.window.job is None and self.window.review.page["checked_count"] == 2)
        self.window.review.copy_checked()
        self.window.title.pages.setCurrentIndex(1)
        preview = self.dialog()
        self.assertEqual({item["target"] for item in preview.entries}, {"DB8.DBD8", "DB8.DBX0.0"})
        self.assertEqual({item["source"]["plc"] for item in preview.entries}, {"PLC_1"})
        self.assertEqual(batches, [])
        preview.confirm.click()
        model = self.online.table.model()
        self.wait_for(lambda: {model.index(i, 3).data() for i in range(model.rowCount())} == {"8.25", "False"})
        self.assertCountEqual(batches[0], [("DB8.DBD8", "Real"), ("DB8.DBX0.0", "Bool")])
        self.open_editor()
        self.online.paste.click()
        self.dialog().confirm.click()
        self.assertEqual(self.online.table.model().rowCount(), 2)
        self.open_editor()
        self.wait_for(self.online.address.hasFocus)
        QTest.keyClick(self.online.address, Qt.Key.Key_Escape)
        self.wait_for(lambda: not self.online.editor.isVisible())

    def test_checked_subset_replaces_only_after_confirmation_and_can_be_appended(self):
        page = self.online
        page.import_targets(0, [dict(source=None, target="DB9.DBW4", kind="Int")])
        review = self.window.review
        review.pick(1, 1, 1)
        self.wait_for(lambda: not review.pending_picks and review.page["checked_count"] == 1)
        review.copy_checked()
        self.window.title.pages.setCurrentIndex(1)
        preview = self.dialog()
        self.assertEqual([item["target"] for item in preview.entries], ["DB8.DBD8"])
        self.assertTrue(preview.replace_checked.isChecked())
        preview.reject()
        model = page.table.model()
        self.assertEqual([e.target for e in model.rows], ["DB9.DBW4"])
        page.paste.click()
        preview = self.dialog()
        preview.replace_checked.click()
        preview.confirm.click()
        self.assertEqual([e.target for e in model.rows], ["DB9.DBW4", "DB8.DBD8"])
        page.paste.click()
        self.dialog().confirm.click()
        self.assertEqual([e.target for e in model.rows], ["DB8.DBD8"])
        self.assertFalse(page.more.isVisible())
        self.assertTrue(page.remove_button.isEnabled())
        page.remove_button.click()
        self.assertEqual(model.rowCount(), 0)
        self.assertFalse(page.remove_button.isEnabled())
        self.assertFalse(page.clear_button.isEnabled())
        self.assertEqual(review.page["checked_count"], 1)

    def test_replaced_clipboard_and_native_text_paste(self):
        self.copy_address()
        self.app.clipboard().setText("ActualSpeed")
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.transfer.pending)
        self.assertIsNone(self.transfer.dialog)
        self.open_editor()
        self.online.address.setFocus()
        QTest.keyClick(self.online.address, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.online.address.text(), "ActualSpeed")
        self.assertIsNone(self.transfer.dialog)

        self.app.clipboard().setText("DB8.DBW10\nns=2;s=Machine.Speed")
        self.online.address.customContextMenuRequested.emit(self.online.address.rect().center())
        menu = QApplication.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        next(action for action in menu.actions() if action.objectName() == "edit-paste").trigger()
        menu.close()
        dialog = self.dialog()
        dialog.protocol.setCurrentIndex(1)
        dialog.confirm.click()
        self.assertEqual(self.online.mode.currentIndex(), 1)
        self.assertEqual(self.online.node.text(), "ns=2;s=Machine.Speed")
        self.assertEqual(self.online.address.text(), "ActualSpeed")

    def test_external_copy_of_identical_address_has_no_scan_provenance(self):
        self.copy_address()
        self.app.clipboard().setText("DB8.DBD8")
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.transfer.pending)
        self.assertIsNone(self.transfer.dialog)
        self.open_editor()
        self.online.paste.click()
        preview = self.dialog()
        self.assertEqual(preview.entries, [dict(target="DB8.DBD8", kind="", source=None)])
        preview.reject()

    def test_switching_projects_drops_hidden_clipboard_type_on_manual_paste(self):
        self.copy_address()
        other = Path(self.folder.name) / "other.sqlite"
        make_snapshot(other, block=(8, "Line", 0), policy=4,
                      leaves=[("Count", "DInt", 64, "DB8.DBD8", "absolute")])
        self.window.open_path(str(other))
        self.wait_for(lambda: self.window.result_path == str(other) and self.window.job is None)
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        self.assertIsNone(self.transfer.dialog)
        self.assertEqual(self.app.clipboard().text(), "DB8.DBD8")
        self.open_editor()
        self.online.paste.click()
        preview = self.dialog()
        self.assertEqual(preview.entries, [dict(target="DB8.DBD8", kind="", source=None)])
        preview.reject()

    def test_window_paste_shortcut_preserves_connection_field_editing(self):
        self.window.title.pages.setCurrentIndex(1)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        self.app.clipboard().setText("127.0.0.1")
        self.online.host.setFocus()
        QTest.keyClick(self.online.host, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.online.host.text(), "127.0.0.1")
        self.assertIsNone(self.transfer.dialog)

        self.app.clipboard().setText("ns=3;s=Line.Speed")
        self.window.title.pages.setFocus()
        QTest.keyClick(self.window.title.pages, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        dialog = self.dialog()
        self.assertEqual(dialog.selected_mode, 1)
        dialog.reject()
        self.assertEqual(self.online.mode.currentIndex(), 0)

    def test_equivalent_nodeids_across_imports_keep_the_first_spelling(self):
        self.window.title.pages.setCurrentIndex(1)
        for text in ("i=84\ns=Pump", "ns=0;i=084\nns=0;s=Pump\ns=Pump2"):
            self.open_editor()
            self.app.clipboard().setText(text)
            self.online.paste.click()
            self.dialog().confirm.click()
        self.assertEqual([entry.target for entry in self.online.readings[1].values()],
                         ["i=84", "s=Pump", "s=Pump2"])
