from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QLabel, QMessageBox, QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget,
)

from ..configuration import RULE_GROUPS, read_json, read_rules, rule_entries, save_json
from ..i18n import tr
from ..theme import button


RULE_HELP = {
    "keepEnabled": "DB 和关键词都填写时须同时命中。留空的字段不限。",
    "excludeEnabled": "任一条件命中即排除。排除优先于保留。",
    "alarmEnabled": "只有命中关键词的 Bool 点位会标记为报警。",
    "trendEnabled": "Bool 按关键词标记。模拟量可单独启用，排除关键词对两者都生效。",
}


class RulesDialog(QDialog):
    def __init__(self, parent, rules):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint
                            | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(tr("规则"))
        self.resize(660, 535)
        self.rules = rules
        self.editors = {}
        self.enabled = {}
        self.file = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 17)
        layout.setSpacing(15)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        separators = QLabel(tr("建议每行一条，也可用英文逗号或分号分隔。关键词按包含匹配，忽略大小写。"))
        separators.setWordWrap(True)
        separators.setProperty("role", "caption")
        layout.addWidget(separators)
        tabs = QTabWidget()
        for title, enabled, *fields in RULE_GROUPS:
            tabs.addTab(self._section(title, enabled, fields), tr(title))
        layout.addWidget(tabs, 1)
        toolbar = QHBoxLayout()
        for text, callback in (("加载规则…", self._load), ("保存规则…", self._save)):
            action = button(text)
            action.clicked.connect(callback)
            toolbar.addWidget(action)
        toolbar.addStretch()
        apply = button("应用", "primary")
        apply.setDefault(True)
        apply.clicked.connect(self._apply)
        toolbar.addWidget(apply)
        layout.addLayout(toolbar)
        self._fill(rules)

    def _section(self, title, enabled_key, fields):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(13, 12, 13, 12)
        switch = QCheckBox(tr("启用{group}规则", group=tr(title)))
        self.enabled[enabled_key] = switch
        switch.toggled.connect(self._update_summary)
        layout.addWidget(switch)
        form = QFormLayout()
        for key, caption in fields:
            edit = QPlainTextEdit()
            edit.setAccessibleName(tr("{group}规则 {field}", group=tr(title), field=tr(caption)))
            edit.setPlaceholderText("DB8-DB11\nDB20" if key.endswith("DBs") else "Motor\nPump")
            edit.textChanged.connect(self._update_summary)
            self.editors[key] = edit
            form.addRow(tr(caption), edit)
            switch.toggled.connect(edit.setEnabled)
        if enabled_key == "trendEnabled":
            self.analog = QCheckBox(tr("标记支持的模拟量"))
            self.analog.toggled.connect(self._update_trend_controls)
            switch.toggled.connect(self._update_trend_controls)
            form.addRow(self.analog)
            self.deadband = QLineEdit()
            self.deadband.setAccessibleName(tr("模拟量死区"))
            form.addRow(tr("模拟量死区"), self.deadband)
        layout.addLayout(form, 1)
        help_text = QLabel(tr(RULE_HELP[enabled_key]))
        help_text.setWordWrap(True)
        help_text.setProperty("role", "caption")
        layout.addWidget(help_text)
        return box

    def _update_trend_controls(self, _checked=None):
        enabled = self.enabled["trendEnabled"].isChecked()
        self.analog.setEnabled(enabled)
        self.deadband.setEnabled(enabled and self.analog.isChecked())

    def _update_summary(self, _checked=None):
        restricted = any(self.enabled[group].isChecked()
                         and any(next(rule_entries(self.editors[key].toPlainText()), None) for key, _ in fields)
                         for _, group, *fields in RULE_GROUPS[:2])
        self.summary.setText(tr("按保留和排除规则限定点位" if restricted else "保留和排除均未设条件，保留扫描范围内的点位"))

    def _fill(self, rules):
        self.rules = rules
        for key, control in self.enabled.items():
            control.setChecked(rules[key])
            control.toggled.emit(rules[key])
        for key, edit in self.editors.items():
            edit.setPlainText("\n".join(rules[key]))
        self.deadband.setText(str(rules["analogDeadband"]))
        self.analog.setChecked(rules["trendAnalogEnabled"])
        self._update_trend_controls()
        self._update_summary()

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
