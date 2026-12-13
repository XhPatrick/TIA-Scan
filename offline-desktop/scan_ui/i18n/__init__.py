from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QObject, QSettings, QTranslator, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu

from .english_dialogs import DIALOGS
from .english_online import ONLINE
from .english_workspace import WORKSPACE


ENGLISH = WORKSPACE | DIALOGS | ONLINE
LANGUAGES = {"zh_CN": "简体中文", "en": "English"}


class Language(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.code = "zh_CN"
        self._qt = None

    def restore(self):
        settings = QSettings("Mingcedar", "Scan")
        code = settings.value("language", "zh_CN")
        self._apply(code if code in LANGUAGES else "zh_CN")

    def select(self, code):
        if code == self.code:
            return
        if code not in LANGUAGES:
            raise ValueError(code)
        self._apply(code)
        QSettings("Mingcedar", "Scan").setValue("language", code)
        self.changed.emit()

    def _apply(self, code):
        app = QCoreApplication.instance()
        if self._qt is not None:
            app.removeTranslator(self._qt)
            self._qt = None
        self.code = code
        QLocale.setDefault(QLocale(code))
        if code == "zh_CN":
            qt = QTranslator()
            directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
            if qt.load("qtbase_zh_CN", directory):
                self._qt = qt
                app.installTranslator(qt)

language = Language()


def tr(source, **values):
    template = ENGLISH.get(source, source) if language.code == "en" else source
    return template.format(**values) if values else template


class LanguageMenu(QMenu):
    def __init__(self, parent):
        super().__init__(parent)
        options = QActionGroup(self)
        for code, label in LANGUAGES.items():
            action = self.addAction(label)
            action.setData(code)
            action.setCheckable(True)
            options.addAction(action)
        options.triggered.connect(lambda action: language.select(action.data()))
        language.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.setTitle(tr("语言(&L)"))
        for action in self.actions():
            action.setChecked(action.data() == language.code)
