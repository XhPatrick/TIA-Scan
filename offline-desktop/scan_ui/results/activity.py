from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QStyle, QVBoxLayout, QWidget

from ..i18n import language, tr
from ..theme import button


class ScanIndicator(QWidget):
    """Sweep across three rows while the reader is working."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(54, 54)
        self.position = 0.5
        self.sweep = QVariantAnimation(self)
        self.sweep.setDuration(1600)
        self.sweep.setStartValue(0.0)
        self.sweep.setKeyValueAt(0.5, 1.0)
        self.sweep.setEndValue(0.0)
        self.sweep.setLoopCount(-1)
        self.sweep.valueChanged.connect(self._move_line)

    def _move_line(self, value):
        self.position = value
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animate):
            self.sweep.start()

    def hideEvent(self, event):
        self.sweep.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#edf2fd"))
        painter.drawRoundedRect(QRectF(1, 1, 52, 52), 13, 13)
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(QColor("#a3b6dd"), 1.4))
        painter.drawRoundedRect(QRectF(12, 11, 30, 32), 4, 4)
        for y, end in ((19, 35), (26, 31), (33, 35)):
            painter.drawLine(QPointF(19, y), QPointF(end, y))
        pen = QPen(QColor("#355fc0"), 2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        y = 15 + 23 * self.position
        painter.drawLine(QPointF(9, y), QPointF(45, y))
        painter.end()


class ScanActivity(QWidget):
    def __init__(self):
        super().__init__()
        self.stage = self.path = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(0)
        layout.addStretch()
        self.indicator = ScanIndicator()
        layout.addWidget(self.indicator, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(13)
        self.heading = QLabel()
        self.heading.setObjectName("scanStage")
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.heading)
        layout.addSpacing(4)
        self.filename = QLabel()
        self.filename.setObjectName("scanFilename")
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.filename.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.filename)
        layout.addSpacing(14)
        self.cancel = button("取消")
        layout.addWidget(self.cancel, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        language.changed.connect(self._retranslate)

    def set_stage(self, stage, path):
        self.stage, self.path = stage, str(path)
        self.filename.setToolTip(self.path)
        self._retranslate()

    def _retranslate(self):
        self.heading.setText(tr(self.stage))
        self._fit_name()

    def _fit_name(self):
        name = Path(self.path).name or self.path
        self.filename.setText(self.filename.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideMiddle, max(0, self.width() - 40)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_name()
