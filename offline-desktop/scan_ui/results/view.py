from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QTableView

from .model import PLC_COLUMN, display_value


INK = QColor("#172428")
LOW = QColor("#556268")
HAIRLINE = QColor("#e8eaeb")
ACCENT = QColor("#155d70")
SELECTED = QColor("#e7f0f2")


def paint_check(painter, rect, state):
    box = QRectF(rect.center().x() - 9, rect.center().y() - 9, 18, 18)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if state == "□":
        painter.setPen(QPen(LOW, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ACCENT)
    painter.drawRoundedRect(box, 4, 4)
    painter.setPen(QPen(Qt.GlobalColor.white, 1.5))
    center = box.center()
    if state == "−":
        painter.drawLine(center + QPointF(-4, 0), center + QPointF(4, 0))
    if state == "✓":
        middle = center + QPointF(-1, 3)
        painter.drawLine(center + QPointF(-4, 0), middle)
        painter.drawLine(middle, center + QPointF(4, -3))


class PointHeader(QHeaderView):
    def paintSection(self, painter, rect, index):
        if index != 0:
            super().paintSection(painter, rect, index)
            return
        painter.save()
        painter.fillRect(rect, QColor("#fafbfa"))
        painter.setPen(HAIRLINE)
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        paint_check(painter, rect, self.model().header_state)
        painter.restore()


class PointCell(QStyledItemDelegate):
    def __init__(self, table):
        super().__init__(table)
        self.table = table
        self.points = table.model()
        self.data_font = QFont("Consolas")
        self.data_font.setStyleHint(QFont.StyleHint.Monospace)
        self.data_font.setPixelSize(14)
        self.name_font = QFont(self.data_font)
        self.name_font.setWeight(QFont.Weight.Medium)

    def paint(self, painter, option, index):
        painter.save()
        rect, column = option.rect, index.column()
        position = index.row()
        row = self.points.member(position)
        picked = self.points.checked_at(position, row)
        if picked:
            painter.fillRect(rect, SELECTED)
        else:
            painter.setPen(HAIRLINE)
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        if column == 0 and picked is not None:
            paint_check(painter, rect, "✓" if picked else "□")
        elif text := display_value(row, column):
            data_rect = rect.adjusted(9, 0, -8, 0)
            painter.setPen(INK)
            painter.setFont(self.data_font if column in (1, 2, 3) else option.font)
            metrics = painter.fontMetrics()
            if column in (4, 5):
                painter.setPen(ACCENT if text == "T" else LOW)
                painter.drawText(data_rect, Qt.AlignmentFlag.AlignCenter, "✓" if text == "T" else "–")
            elif column == 1 and (prefix := text.partition('".'))[1]:
                tag = prefix[0] + prefix[1]
                width = metrics.horizontalAdvance(tag)
                if width < data_rect.width() * 0.7:
                    painter.setPen(LOW)
                    painter.drawText(data_rect, Qt.AlignmentFlag.AlignVCenter, tag)
                    data_rect.adjust(width, 0, 0, 0)
                    painter.setPen(INK)
                    painter.setFont(self.name_font)
                    value = painter.fontMetrics().elidedText(prefix[2], Qt.TextElideMode.ElideRight, data_rect.width())
                    painter.drawText(data_rect, Qt.AlignmentFlag.AlignVCenter, value)
                else:
                    painter.drawText(data_rect, Qt.AlignmentFlag.AlignVCenter,
                                     metrics.elidedText(text, Qt.TextElideMode.ElideRight, data_rect.width()))
            else:
                painter.drawText(data_rect, Qt.AlignmentFlag.AlignVCenter,
                                 metrics.elidedText(text, Qt.TextElideMode.ElideRight, data_rect.width()))
        if self.table.hasFocus() and index == self.table.currentIndex():
            painter.setPen(QPen(ACCENT, 1, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
        painter.restore()


class PointTable(QTableView):
    pick = Signal(int, int, int)
    viewport_moved = Signal()
    toggle_all = Signal()

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.setObjectName("pointTable")
        self.setHorizontalHeader(PointHeader(Qt.Orientation.Horizontal, self))
        self.setModel(model)
        self.setItemDelegate(PointCell(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(30)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.horizontalHeader()
        header.setFixedHeight(36)
        header.setSectionsClickable(True)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.sectionClicked.connect(self._header_clicked)
        header.setMinimumSectionSize(34)
        self.setColumnWidth(PLC_COLUMN, 100)
        header.moveSection(header.visualIndex(PLC_COLUMN), 1)
        self.setColumnHidden(PLC_COLUMN, True)
        self.verticalScrollBar().valueChanged.connect(self.viewport_moved)
        self.pressed_row = self.anchor = -1
        self._end = -1
        self._drag_y = 0
        self._drag_picked = None
        self.selection_enabled = True
        self.verticalScrollBar().valueChanged.connect(self._preview_at_pointer)

    def enable_selection(self, enabled):
        if enabled and not self.selection_enabled:
            self.model().preview_selection(None)
        self.selection_enabled = enabled
        self.horizontalHeader().setSectionsClickable(enabled)
        if not enabled and self.pressed_row >= 0:
            self.pressed_row = self._end = -1
            self.model().preview_selection(None)

    def reset_selection(self):
        self.anchor = self.pressed_row = self._end = -1

    def _header_clicked(self, column):
        if column == 0 and self.selection_enabled:
            self.toggle_all.emit()

    def set_header_state(self, checked, total):
        text = "✓" if total and checked == total else "−" if checked else "□"
        self.model().header_state = text
        self.model().headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 0)
        self.horizontalHeader().viewport().update()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        index = self.indexAt(event.position().toPoint())
        if self.selection_enabled and event.button() == Qt.MouseButton.LeftButton and index.isValid():
            self.pressed_row = index.row()
            self._drag_y = event.position().toPoint().y()
            self._drag_picked = None
            if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier or self.anchor < 0:
                self.anchor = index.row()
            self._preview(index.row())

    def mouseMoveEvent(self, event):
        self._drag_y = event.position().toPoint().y()
        super().mouseMoveEvent(event)
        self._preview_at_pointer()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.pressed_row >= 0:
            self._drag_y = event.position().toPoint().y()
            self._preview_at_pointer()
            pressed = self.pressed_row
            low, high = sorted((self.anchor, self._end))
            self.anchor, self.pressed_row = self._end, -1
            self.pick.emit(low, high, pressed)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and self.currentIndex().isValid():
            row = self.currentIndex().row()
            if self.selection_enabled:
                self.anchor = row
                self.pick.emit(row, row, row)
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        for column, ratio, minimum, maximum in ((0, .07, 41, 62), (2, .25, 143, 220),
                                                  (3, .117, 62, 104), (4, .113, 55, 100),
                                                  (5, .113, 57, 100)):
            self.setColumnWidth(column, max(minimum, min(maximum, round(width * ratio))))
        self.viewport_moved.emit()

    def _preview(self, end):
        self._end = end
        if self._drag_picked is None:
            pressed = self.model().member(self.pressed_row)
            if pressed is None:
                return
            self._drag_picked = not pressed["picked"]
        self.model().preview_selection((*sorted((self.anchor, end)), self._drag_picked))

    def _preview_at_pointer(self, _scroll_value=None):
        if self.pressed_row >= 0:
            y = min(max(self._drag_y, 0), self.viewport().height() - 1)
            row = self.rowAt(y)
            self._preview(row if row >= 0 else self.model().rowCount() - 1)
