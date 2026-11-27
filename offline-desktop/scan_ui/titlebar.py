from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from .branding import AboutDialog, PRODUCT
from .graphics import icon
from .i18n import LANGUAGES, LanguageMenu, language, tr


class CaptionLanguageMenu(LanguageMenu):
    def showEvent(self, event):
        super().showEvent(event)
        button = self.parentWidget()
        anchor = button.mapToGlobal(button.rect().bottomRight())
        anchor.setX(anchor.x() - self.width() + 9)
        anchor.setY(anchor.y() - 2)
        self.move(anchor)


class TitleBar(QFrame):
    def __init__(self, window):
        super().__init__()
        self.workspace = window
        self.setObjectName("titleBar")
        self.setFixedHeight(52)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 0, 6, 0)
        layout.setSpacing(12)

        self.brand = QPushButton(PRODUCT)
        self.brand.setObjectName("brandButton")
        self.brand.setIcon(window.windowIcon())
        self.brand.setIconSize(QSize(26, 26))
        self.brand.clicked.connect(self.show_about)
        layout.addWidget(self.brand)

        divider = QFrame()
        divider.setObjectName("titleDivider")
        divider.setFixedSize(1, 26)
        layout.addSpacing(24)
        layout.addWidget(divider)
        layout.addSpacing(10)

        self.file_icon = QLabel()
        self.file_icon.setPixmap(icon("file").pixmap(19, 19))
        layout.addWidget(self.file_icon)
        self.file = QLabel()
        self.file.setObjectName("projectName")
        self.file.setTextFormat(Qt.TextFormat.PlainText)
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.file, 1)
        self.filename = ""
        self.set_project("")

        self.app_menu = QPushButton()
        self.app_menu.setObjectName("commandMenu")
        self.app_menu.setProperty("role", "flat")
        layout.addWidget(self.app_menu)
        self.locale = QPushButton()
        self.locale.setObjectName("locale")
        self.locale.setIcon(icon("globe"))
        self.locale.setIconSize(QSize(18, 18))
        self.language_menu = CaptionLanguageMenu(self.locale)
        self.language_menu.setObjectName("languageMenu")
        self.language_menu.setMinimumWidth(202)
        self.locale.setMenu(self.language_menu)
        layout.addWidget(self.locale)
        layout.addSpacing(24)

        self.minimize = self._window_button("minimize", window.showMinimized)
        self.maximize = self._window_button("maximize", self.toggle_maximized)
        self.close_button = self._window_button("close", window.close)
        self.close_button.setObjectName("closeWindow")
        for control in (self.minimize, self.maximize, self.close_button):
            layout.addWidget(control)
        language.changed.connect(self.retranslate)
        self.retranslate()

    def _window_button(self, graphic, action):
        control = QPushButton()
        control.setObjectName("windowControl")
        control.setIcon(icon(graphic))
        control.setIconSize(QSize(17, 17))
        control.setFixedSize(44, 42)
        control.clicked.connect(action)
        return control

    def set_project(self, path, name=None):
        self.filename = name or (Path(path).name if path else "")
        self.file_icon.setVisible(bool(self.filename))
        self.file.setToolTip(str(path))
        self._elide()

    def show_about(self):
        dialog = AboutDialog(self.workspace)
        dialog.exec()
        dialog.deleteLater()

    def _elide(self):
        self.file.setText(self.file.fontMetrics().elidedText(
            self.filename, Qt.TextElideMode.ElideMiddle, self.file.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def retranslate(self):
        self.brand.setAccessibleName(tr("关于 Mingcedar Scan"))
        self.brand.setToolTip(tr("关于 Mingcedar Scan"))
        self.app_menu.setText(tr("菜单"))
        self.app_menu.setToolTip(tr("应用菜单"))
        self.locale.setText(LANGUAGES[language.code])
        self.locale.setAccessibleName(tr("界面语言"))
        self.minimize.setAccessibleName(tr("最小化"))
        self.close_button.setAccessibleName(tr("关闭"))
        self.sync_window_state()

    def sync_window_state(self):
        maximized = self.workspace.isMaximized()
        self.maximize.setIcon(icon("restore" if maximized else "maximize"))
        self.maximize.setAccessibleName(tr("还原窗口" if maximized else "最大化"))

    def toggle_maximized(self):
        if self.workspace.isMaximized():
            self.workspace.showNormal()
        else:
            self.workspace.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.workspace.windowHandle().startSystemMove():
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
