from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy

from .i18n import language, tr
from .theme import button


class StatusBar(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("projectStatus")
        self.message = ("", {})
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self.dot = QFrame()
        self.dot.setObjectName("statusDot")
        self.dot.setFixedSize(7, 7)
        layout.addWidget(self.dot)
        self.version = QLabel()
        self.version.setProperty("role", "caption")
        layout.addWidget(self.version)
        self.label = QLabel()
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.label, 1)
        self.cancel = button("取消", "flat")
        layout.addWidget(self.cancel)
        self.cancel.hide()
        language.changed.connect(self._refresh)
        self._refresh()

    def set_version(self, version):
        if version and version[0].isdigit():
            major, *parts = version.split(".")
            version = f"V{major}"
            if parts and parts[0] != "0":
                version += "." + parts[0]
        self.version.setText(version or "")
        self.version.setVisible(bool(version))

    def report(self, text, **values):
        self.message = text, values
        self._refresh()

    def _refresh(self):
        text, values = self.message
        translated = tr(text, **values)
        self.label.setText(translated)
        self.label.setToolTip(translated)
        self.dot.setVisible(text in ("扫描完成", "结果已加载"))
