from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget,
)

from ..branding import PRODUCT
from ..configuration import RULE_GROUPS, read_json, read_rules, rule_entries, save_json
from ..graphics import icon
from ..i18n import tr
from ..theme import button


SECTIONS = {
    "keepEnabled": ("保留点位", "两项均填写时须同时命中"),
    "excludeEnabled": ("排除点位", "任一条件命中即排除"),
    "alarmEnabled": ("报警标记", "匹配 Bool 点位，排除词优先"),
    "trendEnabled": ("趋势标记", "Bool 按关键词匹配，模拟量可单独启用"),
}
FIELD_EXAMPLES = {
    "includeDBs": "DB8-DB11\nDB20", "excludeDBs": "DB90-DB99",
    "includeNames": "Motor\nPump", "excludeNames": "Spare\nReserved",
    "alarmIncludeNames": "Alarm\nFault", "alarmExcludeNames": "Reset\nAck",
    "trendIncludeNames": "Running\nStart", "trendExcludeNames": "Test\nSimulation",
}


class RuleSwitch(QCheckBox):
    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(44, 25)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, position):
        return self.rect().contains(position)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(3, 3, 38, 19)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2165b7" if self.isChecked() else "#818995"))
        painter.drawRoundedRect(track, 9.5, 9.5)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawEllipse(QRectF(23 if self.isChecked() else 5, 5, 15, 15))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#315f9e"), 1))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 11.5, 11.5)
        painter.end()


class ColumnHint(QLabel):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.setMinimumHeight(self.heightForWidth(event.size().width()))


class RulesDialog(QDialog):
    def __init__(self, parent, rules):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint
                            | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(tr("点位规则"))
        self.setObjectName("rulesDialog")
        self.resize(800, 466)
        self.rules = rules
        self.editors = {}
        self.enabled = {}
        self.file = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 12)
        layout.setSpacing(0)

        brand = QHBoxLayout()
        brand.setSpacing(12)
        wordmark = QLabel(PRODUCT)
        wordmark.setObjectName("ruleBrand")
        brand.addWidget(wordmark)
        divider = QFrame()
        divider.setObjectName("ruleBrandDivider")
        divider.setFixedSize(1, 14)
        brand.addWidget(divider)
        tagline = QLabel(tr("PLC 工程扫描工具"))
        tagline.setObjectName("ruleTagline")
        brand.addWidget(tagline)
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(9)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(tr("点位规则"))
        title.setObjectName("ruleTitle")
        header.addWidget(title)
        header.addStretch()
        load = button("加载", "flat")
        load.setIcon(icon("folder", "#25466e"))
        load.clicked.connect(self._load)
        save = button("保存", "flat")
        save.setIcon(icon("save", "#25466e"))
        save.clicked.connect(self._save)
        for action in (load, save):
            action.setObjectName("ruleFileAction")
            action.setIconSize(QSize(19, 19))
            action.setAutoDefault(False)
        header.addWidget(load)
        action_divider = QFrame()
        action_divider.setObjectName("ruleActionDivider")
        action_divider.setFixedSize(1, 14)
        header.addWidget(action_divider)
        header.addWidget(save)
        layout.addLayout(header)
        layout.addSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("ruleTabs")
        self.tabs.setAccessibleName(tr("点位规则"))
        scope = self._matrix(RULE_GROUPS[:2], ("DB 编号", "符号关键词"))
        flags = self._matrix(RULE_GROUPS[2:], ("匹配关键词", "排除关键词"), analog=True)
        self.tabs.addTab(scope, tr("点位范围"))
        self.tabs.addTab(flags, tr("报警与趋势"))
        layout.addWidget(self.tabs, 1)

        hint = QLabel(tr("每行一项，关键词忽略大小写"))
        hint.setObjectName("ruleHint")
        hint.setToolTip(tr("也可用英文逗号或分号分隔。"))
        layout.addSpacing(8)
        layout.addWidget(hint)
        layout.addSpacing(13)
        footer = QFrame()
        footer.setObjectName("ruleFooter")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(0, 10, 0, 0)
        actions.setSpacing(10)
        actions.addStretch()
        cancel = button("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        apply = button("应用规则", "primary")
        apply.setDefault(True)
        apply.clicked.connect(self._apply)
        actions.addWidget(apply)
        layout.addWidget(footer)
        self._fill(rules)
        self.tabs.tabBar().setFocus(Qt.FocusReason.OtherFocusReason)

    def _matrix(self, groups, row_names, *, analog=False):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 18, 0, 0)
        layout.setSpacing(6)
        grid = QGridLayout()
        grid.setSpacing(1)
        grid.setColumnMinimumWidth(0, 104)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        corner = QFrame()
        corner.setObjectName("ruleMatrixHead")
        grid.addWidget(corner, 0, 0)
        for row, name in enumerate(row_names, 1):
            label = QLabel(tr(name))
            label.setObjectName("ruleMatrixLabel")
            grid.addWidget(label, row, 0)
            grid.setRowStretch(row, 1)

        for column, (group, key, *fields) in enumerate(groups, 1):
            title, help_text = SECTIONS[key]
            head = QFrame()
            head.setObjectName("ruleMatrixHead")
            head_layout = QVBoxLayout(head)
            head_layout.setContentsMargins(15, 7 if analog else 11, 8, 8 if analog else 13)
            head_layout.setSpacing(2)
            top = QHBoxLayout()
            top.setSpacing(9)
            label = QLabel(tr(title))
            label.setObjectName("ruleColumnTitle")
            top.addWidget(label)
            switch = RuleSwitch(tr("启用{group}规则", group=tr(group)))
            self.enabled[key] = switch
            top.addWidget(switch)
            top.addStretch()
            head_layout.addLayout(top)
            caption = ColumnHint(tr(help_text))
            caption.setObjectName("ruleColumnHint")
            caption.setWordWrap(True)
            head_layout.addWidget(caption)
            grid.addWidget(head, 0, column)
            for row, (field, field_name) in enumerate(fields, 1):
                edit = QPlainTextEdit()
                edit.setMinimumHeight(40)
                edit.setTabChangesFocus(True)
                edit.setAccessibleName(tr("{group}规则 {field}", group=tr(group), field=tr(field_name)))
                edit.setPlaceholderText(FIELD_EXAMPLES[field])
                edit.setToolTip(tr("也可用英文逗号或分号分隔。"))
                edit.setEnabled(False)
                switch.toggled.connect(edit.setEnabled)
                self.editors[field] = edit
                cell = QVBoxLayout()
                cell.setContentsMargins(9, 6, 6, 6)
                cell.addWidget(edit)
                grid.addLayout(cell, row, column)
        layout.addLayout(grid, 1)

        if analog:
            analog_row = QHBoxLayout()
            self.analog = QCheckBox(tr("标记支持的模拟量"))
            self.analog.toggled.connect(self._update_trend_controls)
            self.enabled["trendEnabled"].toggled.connect(self._update_trend_controls)
            analog_row.addWidget(self.analog)
            analog_row.addStretch()
            deadband_label = QLabel(tr("模拟量死区"))
            self.deadband = QLineEdit()
            self.deadband.setFixedWidth(72)
            self.deadband.setAccessibleName(tr("模拟量死区"))
            deadband_label.setBuddy(self.deadband)
            analog_row.addWidget(deadband_label)
            analog_row.addWidget(self.deadband)
            layout.addLayout(analog_row)
        return page

    def _update_trend_controls(self, _checked=None):
        enabled = self.enabled["trendEnabled"].isChecked()
        self.analog.setEnabled(enabled)
        self.deadband.setEnabled(enabled and self.analog.isChecked())

    def _fill(self, rules):
        self.rules = rules
        for key, control in self.enabled.items():
            control.setChecked(rules[key])
        for key, edit in self.editors.items():
            edit.setPlainText("\n".join(rules[key]))
        self.deadband.setText(str(rules["analogDeadband"]))
        self.analog.setChecked(rules["trendAnalogEnabled"])
        self._update_trend_controls()

    def _edited(self):
        data = {key: box.isChecked() for key, box in self.enabled.items()}
        data.update((key, list(rule_entries(edit.toPlainText()))) for key, edit in self.editors.items())
        data["analogDeadband"] = self.deadband.text()
        data["trendAnalogEnabled"] = self.analog.isChecked()
        return read_rules(data)

    def _apply(self):
        try:
            self.rules = self._edited()
            self.accept()
        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, tr("规则"), str(error))

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("读取规则"), self.file, tr("规则 (*.json)"))
        if path:
            try:
                raw = read_json(path)
                if "includeDBs" not in raw:
                    raise ValueError(tr("请选择规则文件。"))
                self._fill(read_rules(raw))
                self.file = path
            except (OSError, TypeError, ValueError) as error:
                QMessageBox.warning(self, tr("读取规则"), str(error))

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("保存规则"), self.file or "rules.json", tr("规则 (*.json)"))
        if path:
            try:
                save_json(path, self._edited())
                self.file = path
            except (OSError, TypeError, ValueError) as error:
                QMessageBox.warning(self, tr("保存规则"), str(error))
