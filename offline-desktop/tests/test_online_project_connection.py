from pathlib import Path
from unittest.mock import patch

from PySide6.QtTest import QTest

from test_table_interaction import SnapshotTableCase, make_snapshot


class OnlineProjectConnection(SnapshotTableCase):
    def test_switching_projects_with_the_same_plc_name_requires_a_new_target(self):
        leaves = [("Pressure", "Real", 0, "DB7.DBD0", "absolute")]
        self.open_table(1, block=(7, "OldLine", 0), leaves=leaves, policy=4)
        window = self.window
        online = window.online
        self.wait_for(lambda: self.model.member(0) is not None)
        self.enterContext(patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "12.5")]))
        self.enterContext(patch("scan_ui.online_page.read_opc_batch", return_value=[(True, "7.0")]))
        online.host.setText("127.0.0.1")
        online.port.setValue(1102)
        online.rack.setValue(1)
        online.slot.setValue(3)
        window.test_tag(self.model.member(0))
        self.wait_for(lambda: online.table.model().index(0, 3).data() == "12.5")
        online.mode.setCurrentIndex(1)
        online.endpoint.setText("opc.tcp://old-line:4840")
        online.security = {"username": "old-line-operator"}
        online.load_tag(self.model.member(0))
        online.node.setText("ns=2;s=Pressure")
        self.wait_for(lambda: online.table.model().index(0, 3).data() == "7.0")
        self.assertEqual(online.bound_plcs, ["PLC_1", "PLC_1"])

        original = window.result_path
        window.open_path(original)
        self.wait_for(lambda: window.job is None and not len(online.readings[1]))
        self.assertEqual(online.host.text(), "127.0.0.1")
        self.assertEqual(online.endpoint.text(), "opc.tcp://old-line:4840")
        self.assertEqual((online.port.value(), online.rack.value(), online.slot.value()), (1102, 1, 3))

        second = Path(self.folder.name) / "new-line.sqlite"
        make_snapshot(second, block=(7, "NewLine", 0), leaves=leaves, policy=4)
        window.online_clipboard.pending = True
        window.open_path(str(second))
        self.wait_for(lambda: window.result_path == str(second) and self.model.member(0) is not None)
        self.assertFalse(window.online_clipboard.pending)
        self.assertEqual(self.model.member(0)["plc"], "PLC_1")
        self.assertIn("NewLine", self.model.member(0)["symbol"])
        online.mode.setCurrentIndex(0)
        with patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "old line")]) as old_driver:
            window.test_tag(self.model.member(0))
            QTest.qWait(450)
            old_driver.assert_not_called()
        self.assertEqual(online.table.model().index(0, 3).data(), "—")
        self.assertEqual((online.host.text(), online.endpoint.text(), online.security), ("", "", {}))
        self.assertEqual((online.port.value(), online.rack.value(), online.slot.value()), (102, 0, 1))
        self.assertEqual(online.bound_plcs, ["PLC_1", ""])
        with patch("scan_ui.online_page.read_s7_batch", return_value=[(True, "2.5")]) as new_driver:
            online.host.setText("127.0.0.2")
            self.wait_for(lambda: online.table.model().index(0, 3).data() == "2.5")
            self.assertEqual(new_driver.call_args.args, ("127.0.0.2", 0, 1, [("DB7.DBD0", "Real")]))
