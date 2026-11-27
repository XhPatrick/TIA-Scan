import sys

from PySide6.QtWidgets import QApplication

from .i18n import language
from .theme import style
from .workspace import Workspace


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Mingcedar Scan")
    language.restore()
    style(app)
    window = Workspace(sys.argv[1] if len(sys.argv) > 1 else None)
    window.show()
    return app.exec()
