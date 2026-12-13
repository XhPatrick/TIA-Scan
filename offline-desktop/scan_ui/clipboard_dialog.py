from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QTableView, QVBoxLayout,
)

from .i18n import language, tr
from .theme import SegmentedTabs, button


class ImportPreview(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.entries = []
        self.mode = 0

    def show_group(self, entries, mode):
        self.beginResetModel()
        self.entries, self.mode = entries, mode
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(("NodeId" if self.mode else "绝对地址", "数据类型", "符号地址", "PLC")[section])

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        entry = self.entries[index.row()]
        source = entry["source"] or {}
        return (entry["target"], entry["kind"], source.get("symbol"), source.get("plc"))[index.column()] or ""


class ClipboardImportDialog(QDialog):
    def __init__(self, groups: dict[int, list[dict]], current_mode: int, parent=None, *, replace_checked=False):
        super().__init__(parent)
        self.groups = groups
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)

        heading = QHBoxLayout()
        self.protocol = SegmentedTabs("S7 直连", "OPC UA")
        for mode in (0, 1):
            self.protocol.setTabEnabled(mode, bool(groups.get(mode)))
        if not groups.get(current_mode):
            current_mode = 1 if groups.get(1) else 0
        self.protocol.setCurrentIndex(current_mode)
        heading.addWidget(self.protocol)
        heading.addStretch()
        self.count = QLabel()
        self.count.setProperty("role", "caption")
        heading.addWidget(self.count)
        layout.addLayout(heading)

        self.table = QTableView()
        self.table.setObjectName("onlineTags")
        self.preview = ImportPreview(self.table)
        self.table.setModel(self.preview)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(27)
        header = self.table.horizontalHeader()
        header.setFixedHeight(30)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 195), (1, 86), (3, 100)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.replace_checked = QCheckBox()
        self.replace_checked.setVisible(replace_checked)
        self.replace_checked.setChecked(replace_checked)
        actions.addWidget(self.replace_checked)
        actions.addStretch()
        cancel = button("取消")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.confirm = button("确认导入", "primary")
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)

        self.protocol.currentChanged.connect(self._show_group)
        language.changed.connect(self._retranslate)
        self._retranslate()
        self.confirm.setFocus()
        rows = max((len(items) for items in groups.values()), default=0)
        self.resize(730, 160 + self.table.verticalHeader().defaultSectionSize() * max(1, min(rows, 9)))

    @property
    def selected_mode(self):
        return self.protocol.currentIndex()

    @property
    def entries(self):
        return self.groups.get(self.selected_mode, [])

    def _show_group(self):
        self.preview.show_group(self.entries, self.selected_mode)
        self.count.setText(tr("{count} 个点位", count=f"{len(self.entries):,}"))
        self.confirm.setEnabled(bool(self.entries))

    def _retranslate(self):
        self.setWindowTitle(tr("从剪贴板导入点位"))
        self.protocol.setAccessibleName(tr("连接方式"))
        self.table.setAccessibleName(tr("待导入点位"))
        self.replace_checked.setText(tr("替换原有 S7 点位，仅保留本次勾选"))
        self._show_group()
