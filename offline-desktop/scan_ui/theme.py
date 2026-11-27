from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QPushButton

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
        control.setIcon(icon(graphic, "#ffffff" if role == "primary" else "#263236"))
        control.setIconSize(QSize(21, 21))
    return control
