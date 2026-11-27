from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtWidgets import QFileDialog, QFrame, QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .graphics import icon
from .i18n import language, tr
from .theme import button


PROJECT_TYPES = "*.ap14 *.ap15 *.ap15_1 *.ap16 *.ap17 *.ap18 *.ap19 *.ap20 *.ap21"
BLOCK = Qt.ItemDataRole.UserRole


class ProjectPanel(QFrame):
    picked = Signal(str)
    block_selected = Signal(object)

    def __init__(self, status):
        super().__init__()
        self.setObjectName("sidebar")
        self.setMinimumWidth(182)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(24, 17, 14, 33)
        stack.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("projectHeading")
        stack.addWidget(self.title)
        stack.addSpacing(12)
        self.tree = QTreeWidget()
        self.tree.setObjectName("projectTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 53)
        self.tree.currentItemChanged.connect(self._selection_changed)
        stack.addWidget(self.tree, 1)
        stack.addSpacing(5)
        tree_divider = QFrame()
        tree_divider.setObjectName("divider")
        tree_divider.setFixedHeight(1)
        stack.addWidget(tree_divider)
        stack.addSpacing(7)

        self.browse = button("打开工程", "flat", "folder")
        self.scan = button("重新扫描", "flat", "scan")
        for control in (self.browse, self.scan):
            control.setProperty("role", "sidebar")
            control.setFixedHeight(32)
            stack.addWidget(control)
        self.browse.clicked.connect(self.choose_file)
        stack.addSpacing(12)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        stack.addWidget(divider)
        stack.addSpacing(15)
        stack.addWidget(status)
        self.leaves = {}
        self.program_groups = []
        self.active = None
        self.block_icon = icon("db")
        self.active_icon = icon("db", "#155d70")
        language.changed.connect(self._retranslate)
        self._retranslate()

    def set_catalog(self, catalog):
        with QSignalBlocker(self.tree):
            self.tree.clear()
            self.active = None
            self.leaves.clear()
            self.program_groups.clear()
            controllers = {}
            groups = {}
            for block in catalog.get("blocks", ()):
                plc, number = block["plc"], block["db_number"]
                if plc not in controllers:
                    controller = QTreeWidgetItem(self.tree, [plc])
                    controller.setFirstColumnSpanned(True)
                    controller.setIcon(0, icon("plc"))
                    program = QTreeWidgetItem(controller, [tr("程序块")])
                    program.setFirstColumnSpanned(True)
                    program.setIcon(0, icon("folder"))
                    self.program_groups.append(program)
                    controllers[plc] = program
                parent = controllers[plc]
                folders = block.get("folder") or ()
                for depth, folder in enumerate(folders, 1):
                    key = (plc, *folders[:depth])
                    if key not in groups:
                        groups[key] = QTreeWidgetItem(parent, [folder])
                        groups[key].setFirstColumnSpanned(True)
                        groups[key].setIcon(0, icon("folder"))
                    parent = groups[key]
                item = QTreeWidgetItem(parent, [block["db_name"], f"DB{number}"])
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setData(0, BLOCK, block)
                item.setIcon(0, self.block_icon)
                item.setToolTip(0, f'{block["db_name"]} · DB{number}')
                self.leaves[(plc, number)] = item
            self.tree.expandToDepth(1)
        self.select_block(None)

    def select_block(self, block):
        item = self.leaves.get((block["plc"], block["db_number"])) if block else None
        if item is self.active and item is self.tree.currentItem():
            return
        with QSignalBlocker(self.tree):
            if self.active is not None:
                self.active.setIcon(0, self.block_icon)
            self.tree.clearSelection()
            self.tree.setCurrentItem(item)
            if item is not None:
                item.setIcon(0, self.active_icon)
                if item is not self.active:
                    self.tree.scrollToItem(item)
            self.active = item

    def _selection_changed(self, item, _):
        self.block_selected.emit(item.data(0, BLOCK) if item is not None else None)

    def _retranslate(self):
        self.title.setText(tr("项目树"))
        self.tree.setAccessibleName(self.title.text())
        for item in self.program_groups:
            item.setText(0, tr("程序块"))

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("选择博图工程"), "",
                                              f"{tr('博图工程')} ({PROJECT_TYPES})")
        if path:
            self.picked.emit(path)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr("选择博图工程目录"))
        if path:
            self.picked.emit(path)
