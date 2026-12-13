from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .graphics import icon
from .i18n import language, tr
from .theme import OpenProjectButton, button


PROJECT_TYPES = "*.ap14 *.ap15 *.ap15_1 *.ap16 *.ap17 *.ap18 *.ap19 *.ap20 *.ap21 *.s7p"
BLOCK = Qt.ItemDataRole.UserRole


class ProjectPanel(QFrame):
    picked = Signal(str)
    block_selected = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setMinimumWidth(174)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(10, 14, 9, 9)
        stack.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("projectHeading")
        heading = QHBoxLayout()
        heading.setContentsMargins(5, 0, 3, 0)
        heading.addWidget(self.title)
        heading.addStretch()
        self.db_count = QLabel()
        self.db_count.setObjectName("dbCount")
        self.db_count.hide()
        heading.addWidget(self.db_count)
        stack.addLayout(heading)
        self.source_note = QLabel()
        self.source_note.setTextFormat(Qt.TextFormat.PlainText)
        self.source_note.setStyleSheet("color: #99530f; padding: 5px 5px 0;")
        self.source_note.setWordWrap(True)
        self.source_note.hide()
        self.source_names = None
        stack.addWidget(self.source_note)
        stack.addSpacing(9)
        self.tree = QTreeWidget()
        self.tree.setObjectName("projectTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setIndentation(12)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setIconSize(QSize(15, 15))
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.header().setMinimumSectionSize(36)
        self.tree.setColumnWidth(1, 52)
        self.tree.currentItemChanged.connect(self._selection_changed)
        stack.addWidget(self.tree, 1)
        stack.addSpacing(5)
        self.action_divider = QFrame()
        self.action_divider.setObjectName("divider")
        self.action_divider.setFixedHeight(1)
        stack.addWidget(self.action_divider)
        stack.addSpacing(6)

        self.browse = OpenProjectButton()
        self.scan = button("重新扫描", "flat", "scan")
        self.actions = QHBoxLayout()
        self.actions.setSpacing(4)
        for control in (self.browse, self.scan):
            control.setProperty("role", "sidebar")
            control.setFixedHeight(31)
            control.setIconSize(QSize(16, 16))
            self.actions.addWidget(control)
        stack.addLayout(self.actions)
        self.browse.clicked.connect(self.choose_file)
        self.leaves = {}
        self.program_groups = []
        self.active = None
        self.block_icon = icon("db", "#7183a0")
        self.active_icon = icon("db", "#365fa8")
        self.warning_icon = icon("warning", "#ac5b0d")
        self.number_font = QFont("Consolas")
        self.number_font.setPixelSize(12)
        language.changed.connect(self._retranslate)
        self._retranslate()

    def set_catalog(self, catalog):
        self.source_names = (catalog["entry_name"], catalog["project_name"]) if catalog.get("entry_name") else None
        self._show_source()
        with QSignalBlocker(self.tree):
            self.tree.clear()
            self.active = None
            self.leaves.clear()
            self.program_groups.clear()
            controllers = {}
            groups = {}
            number_metrics = QFontMetrics(self.number_font)
            number_width = 36
            skipped = 0
            for block in catalog.get("blocks", ()):
                plc, number = block["plc"], block["db_number"]
                if plc not in controllers:
                    controller = QTreeWidgetItem(self.tree, [plc])
                    controller.setFirstColumnSpanned(True)
                    controller.setIcon(0, icon("plc", "#536d95"))
                    controller.setToolTip(0, plc)
                    program = QTreeWidgetItem(controller, [tr("程序块")])
                    program.setFirstColumnSpanned(True)
                    program.setIcon(0, icon("folder", "#77859c"))
                    self.program_groups.append(program)
                    controllers[plc] = program
                parent = controllers[plc]
                folders = block.get("folder") or ()
                for depth, folder in enumerate(folders, 1):
                    key = (plc, *folders[:depth])
                    if key not in groups:
                        groups[key] = QTreeWidgetItem(parent, [folder])
                        groups[key].setFirstColumnSpanned(True)
                        groups[key].setIcon(0, icon("folder", "#77859c"))
                        groups[key].setToolTip(0, " / ".join(folders[:depth]))
                    parent = groups[key]
                identifier = f"DB{number}" if number else ""
                item = QTreeWidgetItem(parent, [block["db_name"], identifier])
                number_width = max(number_width, number_metrics.horizontalAdvance(identifier) + 12)
                item.setFont(1, self.number_font)
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setData(0, BLOCK, block)
                reason = block.get("unsupported_reason")
                if reason:
                    skipped += bool(number)
                    item.setData(0, Qt.ItemDataRole.AccessibleDescriptionRole, reason)
                item.setIcon(0, self.warning_icon if reason else self.block_icon)
                item.setForeground(1, QBrush(QColor("#99530f" if reason else "#64738a")))
                detail = " · ".join(filter(None, (block["db_name"], identifier, block.get("name_source"))))
                tooltip = "\n".join(filter(None, (detail, reason, block.get("layout_note"))))
                item.setToolTip(0, tooltip)
                item.setToolTip(1, tooltip)
                self.leaves[(plc, number)] = item
            self.tree.setColumnWidth(1, number_width)
            self.tree.expandToDepth(1)
            dbs = sum(1 for _, number in self.leaves if number)
            self.db_count.setText(f"{dbs - skipped:,} / {dbs:,} DB" if skipped else f"{dbs:,} DB")
            self.db_count.setVisible(bool(dbs))
        self.select_block(None)

    def select_block(self, block):
        item = self.leaves.get((block["plc"], block["db_number"])) if block else None
        if item is self.active and item is self.tree.currentItem():
            return
        with QSignalBlocker(self.tree):
            if self.active is not None and not self.active.data(0, BLOCK).get("unsupported_reason"):
                self.active.setIcon(0, self.block_icon)
            self.tree.clearSelection()
            self.tree.setCurrentItem(item)
            if item is not None:
                if not block.get("unsupported_reason"):
                    item.setIcon(0, self.active_icon)
                if item is not self.active:
                    self.tree.scrollToItem(item)
            self.active = item

    def _selection_changed(self, item, _):
        self.block_selected.emit(item.data(0, BLOCK) if item is not None else None)

    def _arrange_actions(self):
        row_width = self.browse.sizeHint().width() + self.scan.sizeHint().width() + self.actions.spacing()
        margins = self.layout().contentsMargins()
        available = self.width() - margins.left() - margins.right()
        direction = QHBoxLayout.Direction
        self.actions.setDirection(direction.LeftToRight if row_width <= available else direction.TopToBottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_actions()

    def _show_source(self):
        self.source_note.setVisible(self.source_names is not None)
        if self.source_names:
            entry, database = self.source_names
            self.source_note.setText(tr("入口与库名不同 · 只读"))
            self.source_note.setToolTip(tr("入口名　{entry}\n库内名　{database}", entry=entry, database=database))

    def _retranslate(self):
        self._show_source()
        self.title.setText(tr("项目树"))
        self.tree.setAccessibleName(self.title.text())
        for item in self.program_groups:
            item.setText(0, tr("程序块"))
        self._arrange_actions()

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("选择 PLC 工程"), "",
                                              f"TIA Portal / STEP 7 Classic ({PROJECT_TYPES})")
        if path:
            self.picked.emit(path)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr("选择 PLC 工程目录"))
        if path:
            self.picked.emit(path)
