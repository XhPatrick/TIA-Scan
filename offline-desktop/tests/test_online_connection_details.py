from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from snap7 import Client

from scan_ui.i18n import tr
from scan_ui.online_page import OnlinePage
from test_table_interaction import SnapshotTableCase


class S7ConnectionDetails(SnapshotTableCase):
    def test_settings_survive_collapse_and_protocol_switch_and_reach_s7(self):
        page = OnlinePage()
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        self.app.processEvents()
        toggle = page.connection_details_toggle
        fields = (page.port, page.rack, page.slot)

        def check_collapsed(values):
            self.assertTrue(toggle.isVisible())
            self.assertFalse(toggle.isChecked())
            self.assertFalse(page.connection_details.isVisible())
            self.assertEqual(tuple(field.value() for field in fields), values)
            for label, value in zip(("端口", "机架", "槽位"), values):
                self.assertIn(f"{tr(label)} {value}", toggle.text())

        check_collapsed((102, 0, 1))
        QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
        self.assertTrue(page.connection_details.isVisible())
        configured = (1102, 3, 12)
        for field, value in zip(fields, configured):
            self.assertTrue(field.isVisible())
            field.setFocus()
            field.selectAll()
            QTest.keyClicks(field, str(value))

        QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
        check_collapsed(configured)
        QTest.mouseClick(page.mode, Qt.MouseButton.LeftButton, pos=page.mode.tabRect(1).center())
        self.assertTrue(page.endpoint.isVisible())
        self.assertFalse(toggle.isVisible())
        QTest.mouseClick(page.mode, Qt.MouseButton.LeftButton, pos=page.mode.tabRect(0).center())
        check_collapsed(configured)

        page.host.setText("127.0.0.1")
        with patch.object(Client, "connect") as connect:
            for name, field in (("port", page.port), ("rack", page.rack), ("slot", page.slot), ("host", page.host)):
                with self.subTest(field=name):
                    QTest.mouseClick(page.connect_button, Qt.MouseButton.LeftButton)
                    self.wait_for(lambda: tr("连接测试通过") in page.feedback.text())
                    connect.assert_called_once_with(page.host.text(), page.rack.value(), page.slot.value(),
                                                    tcp_port=page.port.value())
                    connect.reset_mock()
                    if field is page.host:
                        field.setText("127.0.0.2")
                    else:
                        field.stepUp()
                    self.assertFalse(page.feedback.isVisible())
                    self.assertEqual(page.feedback.text(), "")
