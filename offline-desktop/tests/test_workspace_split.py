from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from scan_ui.workspace import Workspace
from test_table_interaction import SnapshotTableCase


class WorkspaceSplit(SnapshotTableCase):
    def switch_to(self, page):
        self.window.title.pages.setCurrentIndex(page)
        self.wait_for(lambda: not self.window.pages.outgoing.isVisible())
        self.app.processEvents()

    def test_protocol_switch_preserves_narrow_sidebar_with_custom_port(self):
        self.window = window = Workspace()
        self.addCleanup(self.close_window)
        window.resize(800, 480)
        window.show()
        self.switch_to(1)
        online = window.online
        online.port.setValue(44105)
        online.slot.setValue(31)
        window.workspace_split.setSizes([180, 620])
        self.app.processEvents()
        width = online.connection_panel.width()
        for protocol in (1, 0):
            online.mode.setCurrentIndex(protocol)
            self.app.processEvents()
            self.assertEqual(online.connection_panel.width(), width)
        summary = online.connection_details_toggle
        self.assertIn("44105", summary.text())
        self.assertIn("31", summary.text())
        for line in summary.text().splitlines():
            self.assertLessEqual(summary.fontMetrics().horizontalAdvance(line) + summary.iconSize().width(),
                                 summary.width())

    def test_sidebar_geometry_across_both_pages(self):
        self.window = window = Workspace()
        self.addCleanup(self.close_window)
        window.resize(1040, 640)
        window.show()
        self.app.processEvents()
        initial = window.project.width()
        self.switch_to(1)
        self.assertEqual(window.online.connection_panel.width(), initial)

        handle = window.workspace_split.handle(1)
        start = handle.rect().center()
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(handle, start + QPoint(70, 0))
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())
        dragged = window.online.connection_panel.width()
        self.assertGreater(dragged, initial)
        self.switch_to(0)
        self.assertEqual(window.project.width(), dragged)

        window.show_export(True)
        self.switch_to(1)
        self.assertEqual(window.online.connection_panel.width(), dragged)
        self.switch_to(0)
        self.assertTrue(window.export_panel.isVisible())
        window.resize(800, 480)
        self.app.processEvents()
        compact = window.project.width()
        right_edge = window.export_panel.mapTo(window, window.export_panel.rect().topRight()).x()
        self.assertLess(right_edge, window.width())
        self.switch_to(1)
        self.assertEqual(window.online.connection_panel.width(), compact)
        window.resize(940, 550)
        self.app.processEvents()
        expanded = window.online.connection_panel.width()
        self.switch_to(0)
        self.assertEqual(window.project.width(), expanded)
