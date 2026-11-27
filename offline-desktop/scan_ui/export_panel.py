from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QStyle, QStyleOptionComboBox, QStylePainter,
    QVBoxLayout, QWidget,
)

from .files import FORMATS
from .graphics import asset, icon
from .i18n import language, tr
from .theme import button


SCOPES = (("view", "当前视图", "total"), ("checked", "已勾选", "checked_count"),
          ("included", "全部保留点位", "accepted"))
FORMAT_LABELS = {
    ".sqlite": "SQLite 数据库", ".xlsx": "Excel 工作簿", ".csv": "CSV 文件", ".json": "JSON 文件",
}


class ExportChoice(QComboBox):
    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_ComboBox
        field = self.style().subControlRect(control, option, QStyle.SubControl.SC_ComboBoxEditField, self)
        text, option.currentText = option.currentText, ""
        painter.drawComplexControl(control, option)
        painter.setPen(option.palette.text().color())
        label = self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, field.width())
        painter.drawText(field, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)


class ExportPanel(QFrame):
    requested = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("exportPanel")
        self.setMinimumWidth(248)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(27, 17, 23, 20)
        layout.setSpacing(0)

        header = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setObjectName("exportHeading")
        header.addWidget(self.heading, 1)
        self.close_button = button("", "flat", "close")
        self.close_button.setFixedSize(28, 28)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        layout.addSpacing(24)

        preview_area = QWidget()
        preview_area.setFixedHeight(88)
        preview = QHBoxLayout(preview_area)
        preview.setContentsMargins(0, 0, 0, 0)
        preview.setSpacing(17)
        self.picture = QLabel()
        self.picture.setFixedSize(72, 88)
        preview.addWidget(self.picture)
        details = QVBoxLayout()
        details.setSpacing(2)
        self.description = QLabel()
        self.description.setObjectName("formatName")
        self.description.setWordWrap(True)
        self.suffix = QLabel()
        self.suffix.setProperty("role", "caption")
        details.addStretch()
        details.addWidget(self.description)
        details.addWidget(self.suffix)
        details.addStretch()
        preview.addLayout(details, 1)
        layout.addWidget(preview_area)
        layout.addSpacing(22)

        self.scope = ExportChoice()
        for key, label, _ in SCOPES:
            self.scope.addItem(tr(label), key)
        self.format = ExportChoice()
        for label, suffix in FORMATS.items():
            self.format.addItem(label.split(" (", 1)[0], suffix)
        self.format.setCurrentIndex(self.format.findData(".xlsx"))
        self.scope_label = QLabel()
        self.format_label = QLabel()
        for label, combo in ((self.scope_label, self.scope), (self.format_label, self.format)):
            separator = QFrame()
            separator.setObjectName("divider")
            separator.setFixedHeight(1)
            layout.addWidget(separator)
            row = QHBoxLayout()
            row.setContentsMargins(5, 0, 0, 0)
            label.setBuddy(combo)
            combo.setObjectName("exportChoice")
            combo.setFixedHeight(46)
            row.addWidget(label)
            row.addStretch()
            row.addWidget(combo)
            layout.addLayout(row)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(25)

        self.submit = button("导出…", "primary", "export")
        self.submit.setObjectName("exportSubmit")
        self.submit.setMinimumWidth(188)
        layout.addWidget(self.submit, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        self.page = {}
        self.busy = False
        self.scope.currentIndexChanged.connect(self.refresh)
        self.format.currentIndexChanged.connect(self.refresh)
        self.submit.clicked.connect(lambda: self.requested.emit(self.scope.currentData(), self.format.currentData()))
        language.changed.connect(self.retranslate)
        self.retranslate()

    def update_page(self, page, busy):
        self.page, self.busy = page, busy
        self.scope.setEnabled(not busy and any(page.get(field) for _, _, field in SCOPES))
        self.format.setEnabled(self.scope.isEnabled())
        self.refresh()

    def retranslate(self):
        self.heading.setText(tr("导出"))
        self.close_button.setAccessibleName(tr("关闭导出面板"))
        self.scope_label.setText(tr("范围"))
        self.format_label.setText(tr("格式"))
        for index, (_, label, _) in enumerate(SCOPES):
            self.scope.setItemText(index, tr(label))
        self.refresh()

    def refresh(self, _index=None):
        suffix = self.format.currentData()
        if suffix == ".xlsx":
            picture = QPixmap(str(asset("spreadsheet.png"))).scaled(
                self.picture.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            picture = icon("file", "#155d70").pixmap(64, 75)
        self.picture.setPixmap(picture)
        self.description.setText(tr(FORMAT_LABELS[suffix]))
        self.suffix.setText(suffix)
        count = self.page.get(SCOPES[self.scope.currentIndex()][2], 0)
        self.submit.setText(tr("导出 {count:,} 项…", count=count) if count else tr("导出…"))
        self.submit.setEnabled(bool(count) and not self.busy)
