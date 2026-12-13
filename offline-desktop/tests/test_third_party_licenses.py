import os
import unittest

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QTabWidget, QWidget

from scan_ui.branding import AboutDialog, BrandFooter
from scan_ui.i18n import tr


class ThirdPartyLicenses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_about_shows_notices_and_offline_licenses(self):
        parent = QWidget()
        self.addCleanup(parent.close)
        about = AboutDialog(parent)
        self.addCleanup(about.close)
        about.show()
        notices = " ".join(label.text() for label in about.findChildren(QLabel) if label.isVisible())
        for name in ("The Qt Company", "PySide6", "Shiboken6", "asyncua", "opcua-asyncio contributors"):
            self.assertIn(name, notices)
        self.assertIn("LGPL", notices)
        self.assertIn("GPL", notices)

        footer = BrandFooter(QLabel())
        self.addCleanup(footer.close)
        self.assertNotIn(tr("第三方许可"), [b.text() for b in footer.findChildren(QPushButton)])
        link, = [b for b in about.findChildren(QPushButton) if b.text() == tr("第三方许可")]
        self.assertTrue(link.isVisible())
        link.click()
        dialog = about.findChild(QDialog)
        self.assertIsNotNone(dialog)
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.isVisible())
        tabs = dialog.findChild(QTabWidget)
        texts = {tabs.tabText(i): tabs.widget(i).toPlainText() for i in range(tabs.count())}
        self.assertIn("GNU GENERAL PUBLIC LICENSE", texts["GPLv3"])
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", texts["LGPLv3"])
        sources = texts[tr("声明与源码")]
        for expected in ("qt-everywhere-src-6.10.2", "pyside-setup-everywhere-src-6.10.2",
                         "asyncua/2.2.0/#files", "python-snap7 3.8.0", "Microsoft.Data.Sqlite"):
            self.assertIn(expected, sources)
