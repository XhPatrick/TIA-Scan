from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..graphics import icon
from ..i18n import tr
from ..theme import button


CHECKED = Qt.CheckState.Checked
UNCHECKED = Qt.CheckState.Unchecked
USER_ROLE = Qt.ItemDataRole.UserRole


class PlcDialog(QDialog):
    def __init__(self, parent, names):
        super().__init__(parent)
        self.setWindowTitle(tr("选择 PLC"))
        self.setMinimumWidth(360)
        self.plc = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 17)
        layout.setSpacing(12)
        heading = QLabel(tr("选择一台 PLC 进行扫描"))
        heading.setProperty("role", "heading")
        layout.addWidget(heading)

        self.controllers = QListWidget()
        self.controllers.setObjectName("scanControllers")
        self.controllers.setAccessibleName(tr("选择 PLC"))
        self.controllers.setUniformItemSizes(True)
        self.controllers.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.controllers.setIconSize(QSize(18, 18))
        controller_icon = icon("plc")
        for name in names:
            item = QListWidgetItem(controller_icon, name, self.controllers)
            item.setToolTip(name)
        self.controllers.setFixedHeight(2 + self.controllers.sizeHintForRow(0) * min(len(names), 6))
        layout.addWidget(self.controllers)

        actions = QHBoxLayout()
        actions.addStretch()
        cancel = button("取消")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        scan = button("开始扫描", "primary")
        scan.setDefault(True)
        scan.setEnabled(False)
        scan.clicked.connect(self.accept)
        self.controllers.itemSelectionChanged.connect(lambda: scan.setEnabled(bool(self.controllers.selectedItems())))
        actions.addWidget(cancel)
        actions.addWidget(scan)
        layout.addLayout(actions)
        self.controllers.setFocus()

    def accept(self):
        if selected := self.controllers.selectedItems():
            self.plc = selected[0].text()
            super().accept()


class ScopeDialog(QDialog):
    def __init__(self, parent, catalog, selection):
        super().__init__(parent)
        self.setWindowTitle(tr("项目树范围"))
        self.resize(570, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 17)
        layout.setSpacing(12)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setAccessibleName(tr("选择 PLC、程序组或 DB"))
        self.tree.setAlternatingRowColors(True)
        self.leaves = []
        self.selection = None
        blocks = catalog["blocks"]
        missing = sum(bool(block.get("unsupported_reason")) for block in blocks)
        if missing:
            notice = QLabel(tr("{count} 个块未通过核验，可在项目树查看原因" if catalog.get("project_version") == "STEP 7 Classic"
                               else "{count} 个工艺 DB 暂不可读", count=missing))
            notice.setProperty("role", "caption")
            layout.addWidget(notice)
        layout.addWidget(self.tree, 1)
        self._populate(catalog["project_name"], blocks, selection)
        actions = QHBoxLayout()
        clear = button("使用默认范围")
        clear.clicked.connect(lambda: self.root.setCheckState(0, UNCHECKED))
        actions.addWidget(clear)
        actions.addStretch()
        close = button("取消")
        close.clicked.connect(self.reject)
        apply = button("应用范围", "primary")
        apply.clicked.connect(self._selected)
        actions.addWidget(close)
        actions.addWidget(apply)
        layout.addLayout(actions)

    def _populate(self, name, blocks, selection):
        chosen = {(block["plc"], block["db_number"]) for block in selection or []}
        self.root = self._group(self.tree, name)
        groups = {}
        for block in sorted(blocks, key=lambda item: (item["plc"], item["db_number"])):
            parent = self.root
            folders = [block["plc"], *(block.get("folder") or [])]
            for end, folder in enumerate(folders, 1):
                key = tuple(folders[:end])
                if key not in groups:
                    groups[key] = self._group(parent, folder)
                parent = groups[key]
            text = block["db_name"]
            if block["db_number"]:
                text += f' [DB{block["db_number"]}]'
            if block["optimized"]:
                text += " · " + tr("优化")
            reason = block.get("unsupported_reason")
            if reason:
                text += " · " + tr("未支持")
            leaf = QTreeWidgetItem(parent, [text])
            leaf.setToolTip(0, f"{text}\n{reason}" if reason else text)
            leaf.setData(0, USER_ROLE, block)
            leaf.setCheckState(0, CHECKED if (block["plc"], block["db_number"]) in chosen else UNCHECKED)
            self.leaves.append(leaf)
        self.tree.expandToDepth(1)

    @staticmethod
    def _group(parent, title):
        item = QTreeWidgetItem(parent, [title])
        item.setToolTip(0, title)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsAutoTristate)
        item.setCheckState(0, UNCHECKED)
        return item

    def _selected(self):
        self.selection = [item.data(0, USER_ROLE) for item in self.leaves if item.checkState(0) == CHECKED] or None
        self.accept()
