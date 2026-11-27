from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QPushButton, QToolButton

from .graphics import asset, icon
from .i18n import language, tr


def style(app):
    app.setStyle("Fusion")
    sheet = Path(__file__).with_name("theme.qss").read_text(encoding="utf-8")
    app.setStyleSheet(sheet.replace("APP_ASSET", asset("").as_posix()))


class TextButton(QPushButton):
    def __init__(self, source):
        super().__init__(tr(source))
        self.source = source
        language.changed.connect(self.retranslate)

    def retranslate(self):
        self.setText(tr(self.source))


def button(text, role="neutral", graphic=None):
    control = TextButton(text)
    control.setProperty("role", role)
    if graphic:
        control.setIcon(icon(graphic, "#ffffff" if role == "primary" else "#384457"))
        control.setIconSize(QSize(21, 21))
    return control


class OpenProjectButton(QToolButton):
    def __init__(self, primary=False):
        super().__init__()
        self.setObjectName("openProjectButton")
        self.setProperty("primary", primary)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIcon(icon("folder", "#ffffff" if primary else "#39485b"))
        self.setIconSize(QSize(17, 17))
        language.changed.connect(self.retranslate)
        self.retranslate()

    def retranslate(self):
        self.setText(tr("打开工程"))
        self.setToolTip(tr("打开工程，或展开更多文件操作"))
