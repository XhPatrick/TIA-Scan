from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, Qt, QVariantAnimation
from PySide6.QtWidgets import QFrame, QStyle


class AddressEditor(QFrame):
    """Reveal the address form over the table without resizing its viewport."""

    def __init__(self, list_area):
        super().__init__(list_area)
        self.setObjectName("onlineEditor")
        self.opened = False
        self.progress = 0.0
        self.slide = QVariantAnimation(self)
        self.slide.setStartValue(0.0)
        self.slide.setEndValue(1.0)
        self.slide.setDuration(140)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.valueChanged.connect(self._place)
        self.slide.finished.connect(self._settle)
        list_area.installEventFilter(self)
        self.hide()

    def set_open(self, opened):
        animate = self.parentWidget().isVisible() and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animate)
        if self.opened == opened and (animate or self.slide.state() == QAbstractAnimation.State.Stopped):
            return
        self.opened = opened
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not opened)
        if opened:
            self._place(self.progress)
            self.show()
            self.raise_()
        if animate:
            direction = QAbstractAnimation.Direction
            self.slide.setDirection(direction.Forward if opened else direction.Backward)
            self.slide.start()
        else:
            self.slide.stop()
            self._settle()

    def _place(self, progress):
        self.progress = progress
        width = min(410, self.parentWidget().width())
        height = max(self.sizeHint().height(), self.layout().totalHeightForWidth(width))
        self.setGeometry(self.parentWidget().width() - width, round((progress - 1) * height), width, height)

    def _settle(self):
        self._place(float(self.opened))
        if not self.opened:
            self.hide()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.opened:
            self._place(self.progress)
        return super().eventFilter(watched, event)

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.isVisible():
            self._place(self.progress)
        return result
