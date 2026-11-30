from collections import OrderedDict

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from ..i18n import tr


BATCH = 500
KEEP_PAGES = 6
HEADERS = ("", "符号地址", "绝对地址", "偏移量", "类型", "报警", "趋势", "PLC")
CHECK, SYMBOL, ADDRESS, OFFSET, DATA_TYPE, ALARM, TREND, PLC_COLUMN = range(len(HEADERS))
DISPLAY_FIELDS = (None, "symbol", "absolute_address", "layout_bit", "data_type", "alarm", "trend", "plc")


def batch_start(row):
    return row // BATCH * BATCH


def offset(row):
    bit = row["layout_bit"]
    return f"{bit // 8}.{bit % 8}" if bit is not None else ""


def display_address(address, data_type):
    # The DT watch operand is a pointer to the start of the eight-byte value.
    if address and ".DBX" in address and data_type.upper() in ("DT", "DATE_AND_TIME"):
        return "P#" + address
    return address or ""


def display_value(row, column):
    if row is None or column == CHECK:
        return ""
    if column == OFFSET:
        return offset(row)
    value = row[DISPLAY_FIELDS[column]]
    if column == ADDRESS:
        return display_address(value, row["data_type"])
    if column in (ALARM, TREND):
        return "T" if value else "F"
    return value or ""


class Points(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages = OrderedDict()
        self.partial = set()
        self.total = 0
        self.preview = None
        self.header_state = "□"

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.total

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.header_state if section == 0 else tr(HEADERS[section])
        if role == Qt.ItemDataRole.ToolTipRole:
            return tr("勾选或取消当前筛选的全部点位") if section == 0 else tr(HEADERS[section])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            horizontal = Qt.AlignmentFlag.AlignHCenter if section in (CHECK, ALARM, TREND) else Qt.AlignmentFlag.AlignLeft
            return int(horizontal | Qt.AlignmentFlag.AlignVCenter)

    def member(self, index):
        start = batch_start(index)
        rows = self.pages.get(start)
        if rows and index - start < len(rows):
            self.pages.move_to_end(start)
            return rows[index - start]
        return None

    def checked_at(self, position, row):
        if self.preview is not None:
            low, high, picked = self.preview
            if low <= position <= high:
                return picked
        return row["picked"] if row is not None else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        position, column = index.row(), index.column()
        row = self.member(position)
        if role == Qt.ItemDataRole.CheckStateRole and column == 0:
            checked = self.checked_at(position, row)
            if checked is not None:
                return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        if row is None:
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == SYMBOL:
                return f'{row["plc"]} / {row["symbol"]}'
            if column == ADDRESS:
                position = offset(row)
                detail = tr("偏移 {position}", position=position) if position else ""
                group = f'DB{row["db_number"]}' if row["db_number"] else row["db_name"]
                address = display_value(row, ADDRESS)
                if ".DBB" in address:
                    address = tr("{data_type} 的起始字节 {address}", data_type=row["data_type"], address=address)
                parts = (f'{row["plc"]} / {group}', address, detail)
                return " · ".join(part for part in parts if part)
            if column in (OFFSET, DATA_TYPE, PLC_COLUMN):
                return display_value(row, column)
        if role == Qt.ItemDataRole.DisplayRole:
            return display_value(row, column)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (ALARM, TREND):
            return int(Qt.AlignmentFlag.AlignCenter)

    def reset(self, page):
        self.beginResetModel()
        self.preview = None
        self.pages = OrderedDict(((page["skip"], page["rows"]),))
        self.partial.clear()
        self.total = page["total"]
        self.endResetModel()

    def window(self, page):
        start, rows = page["skip"], page["rows"]
        if start >= self.total or len(rows) != min(BATCH, self.total - start):
            raise ValueError(tr("预览行数与当前结果不一致。"))
        self.pages[start] = rows
        self.partial.discard(start)
        self.pages.move_to_end(start)
        if len(self.pages) > KEEP_PAGES:
            evicted, _ = self.pages.popitem(last=False)
            self.partial.discard(evicted)
        self.notify(start, start + len(rows) - 1)

    def notify(self, start, end):
        if self.total and end >= start:
            self.dataChanged.emit(self.index(start, 0), self.index(min(end, self.total - 1), self.columnCount() - 1))

    def preview_selection(self, selection):
        if selection == self.preview:
            return
        previous, self.preview = self.preview, selection
        if previous and selection and previous[2] == selection[2]:
            left, right = sorted((previous[0], selection[0]))
            self.notify(left, right - 1)
            left, right = sorted((previous[1], selection[1]))
            self.notify(left + 1, right)
            return
        for span in (previous, selection):
            if span:
                low, high, _ = span
                self.notify(low, high)

    def pick_cached(self, first, last, picked):
        ids, changed = [], 0
        for start, rows in self.pages.items():
            for i in range(max(0, first - start), min(len(rows), last - start + 1)):
                row = rows[i]
                if row is not None:
                    ids.append(row["id"])
                    changed += row["picked"] != picked
                    row["picked"] = picked
        self.notify(first, last)
        return ids, changed if picked else -changed

    def remove_span(self, first, last):
        count = last - first + 1
        self.beginRemoveRows(QModelIndex(), first, last)
        self.total -= count
        pages = OrderedDict()
        for start, rows in self.pages.items():
            for i, row in enumerate(rows, start):
                if row is None or first <= i <= last:
                    continue
                pos = i if i < first else i - count
                base = batch_start(pos)
                if base not in pages:
                    pages[base] = [None] * min(BATCH, self.total - base)
                pages[base][pos - base] = row
        while len(pages) > KEEP_PAGES:
            pages.popitem(last=False)
        self.pages = pages
        self.partial = {base for base, rows in pages.items() if None in rows}
        self.endRemoveRows()

    def update_selection(self, page, first, last, picked):
        self.pick_cached(first, last, picked)
        if page["rows"]:
            self.window(page)
