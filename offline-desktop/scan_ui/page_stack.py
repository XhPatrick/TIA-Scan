from PySide6.QtCore import QEasingCurve, QVariantAnimation
from PySide6.QtWidgets import QLabel, QStackedWidget, QStyle


class PageStack(QStackedWidget):
    """Slide a snapshot of the outgoing page alongside the live incoming page."""

    def __init__(self):
        super().__init__()
        self.outgoing = QLabel(self)
        self.outgoing.hide()
        self.direction = 1
        self.slide = QVariantAnimation(self)
        self.slide.setStartValue(0.0)
        self.slide.setEndValue(1.0)
        self.slide.setDuration(185)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.valueChanged.connect(self._position)
        self.slide.finished.connect(self._settle)

    def show_page(self, index):
        if index == self.currentIndex():
            return
        animate = self.isVisible() and self.style().styleHint(QStyle.StyleHint.SH_Widget_Animate)
        if animate:
            # A second click during the slide picks up the frame currently on screen.
            snapshot = self.grab()
        self._settle()
        self.direction = 1 if index > self.currentIndex() else -1
        self.setCurrentIndex(index)
        if animate:
            self.outgoing.setGeometry(self.contentsRect())
            self.outgoing.setPixmap(snapshot)
            self.outgoing.show()
            self.outgoing.raise_()
            self._position(0.0)
            self.slide.start()

    def _position(self, progress):
        distance = self.direction * self.contentsRect().width()
        offset = round(distance * progress)
        self.outgoing.move(-offset, 0)
        self.currentWidget().move(distance - offset, 0)

    def _settle(self):
        self.slide.stop()
        self.outgoing.hide()
        self.outgoing.clear()
        if self.currentWidget() is not None:
            self.currentWidget().move(self.contentsRect().topLeft())

    def resizeEvent(self, event):
        self._settle()
        super().resizeEvent(event)
