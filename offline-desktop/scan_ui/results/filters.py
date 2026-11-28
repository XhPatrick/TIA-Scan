from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from ..i18n import language, tr
from ..theme import button


FIELDS = ("plc", "data_type", "has_address", "alarm_only", "trend_only")


class FilterPanel(QFrame):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("pointFilters")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 7)
        layout.setSpacing(6)

        choices = QHBoxLayout()
        choices.setSpacing(8)
        self.plc_field, self.plc_label, self.plc_box = self._choice()
        type_field, self.type_label, self.type_box = self._choice()
        address_field, self.address_label, self.address = self._choice()
        for field in (self.plc_field, type_field, address_field):
            choices.addWidget(field, 1)
        layout.addLayout(choices)
        for control in (self.plc_box, self.type_box, self.address):
            control.activated.connect(self.changed)

        flags = QHBoxLayout()
        self.alarm = QCheckBox()
        self.trend = QCheckBox()
        for flag in (self.alarm, self.trend):
            flags.addWidget(flag)
            flag.clicked.connect(self.changed)
        flags.addStretch()
        clear = button("清除条件", "flat")
        clear.clicked.connect(self._clear)
        flags.addWidget(clear)
        layout.addLayout(flags)

        self.plc_box.addItem("", "")
        self.type_box.addItem("", "")
        for value in (None, True, False):
            self.address.addItem("", value)
        self.plc_field.hide()
        language.changed.connect(self._retranslate)
        self._retranslate()

    @staticmethod
    def _choice():
        field = QWidget()
        layout = QVBoxLayout(field)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        label = QLabel()
        control = QComboBox()
        control.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        control.currentTextChanged.connect(control.setToolTip)
        control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        control.setMinimumContentsLength(5)
        label.setBuddy(control)
        label.setProperty("role", "caption")
        layout.addWidget(label)
        layout.addWidget(control)
        return field, label, control

    def populate(self, data_types, plcs):
        self.plc_box.clear()
        self.plc_box.addItem(tr("全部 PLC"), "")
        for name in plcs:
            self.plc_box.addItem(name, name)
        self.plc_field.setVisible(len(plcs) > 1)
        self.type_box.clear()
        self.type_box.addItem(tr("所有类型"), "")
        for name in data_types:
            self.type_box.addItem(name, name)

    def _retranslate(self):
        self.setAccessibleName(tr("筛选点位"))
        self.plc_label.setText("PLC")
        self.plc_box.setItemText(0, tr("全部 PLC"))
        self.type_label.setText(tr("数据类型"))
        self.type_box.setItemText(0, tr("所有类型"))
        self.address_label.setText(tr("绝对地址"))
        for index, caption in enumerate(("全部", "有", "无")):
            self.address.setItemText(index, tr(caption))
        self.alarm.setText(tr("报警"))
        self.trend.setText(tr("趋势"))

    def _clear(self):
        self.set_conditions({})
        self.changed.emit()

    def set_conditions(self, values):
        self.plc_box.setCurrentIndex(max(0, self.plc_box.findData(values.get("plc", ""))))
        self.type_box.setCurrentIndex(max(0, self.type_box.findData(values.get("data_type", ""))))
        self.address.setCurrentIndex({None: 0, True: 1, False: 2}[values.get("has_address")])
        self.alarm.setChecked(values.get("alarm_only", False))
        self.trend.setChecked(values.get("trend_only", False))

    def conditions(self):
        values = {}
        if not self.plc_field.isHidden() and self.plc_box.currentData():
            values["plc"] = self.plc_box.currentData()
        if name := self.type_box.currentData():
            values["data_type"] = name
        if self.address.currentIndex():
            values["has_address"] = self.address.currentData()
        if self.alarm.isChecked():
            values["alarm_only"] = True
        if self.trend.isChecked():
            values["trend_only"] = True
        return values
