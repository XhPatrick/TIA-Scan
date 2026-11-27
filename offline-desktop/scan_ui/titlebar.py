from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from .branding import AboutDialog, PRODUCT, VERSION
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
        self.setFixedHeight(47)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 4, 0)
        layout.setSpacing(6)

        self.brand = QPushButton(PRODUCT)
        self.brand.setObjectName("brandButton")
        self.brand.setIcon(window.windowIcon())
        self.brand.setIconSize(QSize(28, 28))
        self.brand.clicked.connect(self.show_about)
        layout.addWidget(self.brand)
        version = QLabel("v" + VERSION)
        version.setObjectName("releaseVersion")
        layout.addWidget(version, 0, Qt.AlignmentFlag.AlignVCenter)

        self.divider = QFrame()
        self.divider.setObjectName("titleDivider")
        self.divider.setFixedSize(1, 20)
        layout.addSpacing(10)
        layout.addWidget(self.divider)
        layout.addSpacing(6)

        self.file_icon = QLabel()
        self.file_icon.setPixmap(icon("file", "#66758c").pixmap(16, 16))
        layout.addWidget(self.file_icon)
        self.file = QLabel()
        self.file.setObjectName("projectName")
        self.file.setTextFormat(Qt.TextFormat.PlainText)
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.file, 1)
        self.filename = ""
        self.set_project("")

        self.locale = QPushButton()
        self.locale.setObjectName("locale")
        self.locale.setIcon(icon("globe", "#617086"))
        self.locale.setIconSize(QSize(16, 16))
        self.language_menu = CaptionLanguageMenu(self.locale)
        self.language_menu.setObjectName("languageMenu")
        self.language_menu.setMinimumWidth(202)
        self.locale.setMenu(self.language_menu)
        layout.addWidget(self.locale)
        layout.addSpacing(8)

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
        control.setIcon(icon(graphic, "#536073"))
        control.setIconSize(QSize(15, 15))
        control.setFixedSize(36, 31)
        control.clicked.connect(action)
        return control

    def set_project(self, path, name=None):
        self.filename = name or (Path(path).name if path else "")
        self.divider.setVisible(bool(self.filename))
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
        self.locale.setText(LANGUAGES[language.code] + "  ▾")
        self.locale.setAccessibleName(tr("界面语言"))
        self.minimize.setAccessibleName(tr("最小化"))
        self.close_button.setAccessibleName(tr("关闭"))
        self.sync_window_state()

    def sync_window_state(self):
        maximized = self.workspace.isMaximized()
        self.maximize.setIcon(icon("restore" if maximized else "maximize", "#536073"))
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
