from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from .i18n import tr


class OnlineTags(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self._positions = {}
        self.watched = ()
        self.opc = False

    def replace(self, rows, opc, watched):
        self.beginResetModel()
        self.rows, self.opc, self.watched = rows, opc, watched
        self._positions = {entry: i for i, entry in enumerate(rows)}
        self.endResetModel()

    def refresh_values(self, entries):
        for entry in entries:
            position = self._positions.get(entry)
            if position is not None:
                self.dataChanged.emit(self.index(position, 3), self.index(position, 4))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 5

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr(("PLC / 符号", "NodeId" if self.opc else "绝对地址", "类型", "读数", "读取时间")[section])

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self.rows[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.ForegroundRole and column == 3 and entry.failed:
            return QColor("#a72e2e")
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        if column == 0:
            if entry.source:
                return " / ".join(filter(None, (entry.plc, entry.source["symbol"])))
            return entry.plc or "—"
        if column == 1:
            if role == Qt.ItemDataRole.ToolTipRole and entry.namespace_uri:
                return f"{entry.target}\n{entry.namespace_uri}"
            return entry.target or "—"
        if column == 2:
            return entry.kind or "—"
        if column == 3:
            if entry not in self.watched:
                return tr("点击选择")
            if not self.opc and not entry.kind:
                return tr("选择类型")
            if entry.failed:
                return tr("读取失败") + " · " + entry.value
            return (entry.value or '""') if entry.timestamp else "—"
        if entry.timestamp:
            return entry.timestamp.strftime("%Y-%m-%d %H:%M:%S" if role == Qt.ItemDataRole.ToolTipRole else "%H:%M:%S")
        return "—"


class OnlineTagTable(QTableView):
    def __init__(self):
        super().__init__()
        self.setObjectName("onlineTags")
        self.setModel(OnlineTags(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(27)
        header = self.horizontalHeader()
        header.setFixedHeight(30)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(46)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 121), (2, 60), (3, 91), (4, 86)):
            self.setColumnWidth(column, width)
