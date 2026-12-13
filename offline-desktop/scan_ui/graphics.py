from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


LINES = {
    "search": (((12.8, 12.8), (16.4, 16.4)),),
    "folder": (((3, 6), (3, 4.8), (8, 4.8), (10, 6.8), (17, 6.8), (17, 15.4),
                (3, 15.4), (3, 6)),),
    "save": (((3, 3), (14, 3), (17, 6), (17, 17), (3, 17), (3, 3)),
             ((6, 3), (6, 8), (13, 8), (13, 3)), ((6, 17), (6, 11), (14, 11), (14, 17))),
    "scan": (((13, 3), (17, 3), (17, 7)), ((7, 17), (3, 17), (3, 13))),
    "export": (((10, 4), (4, 4), (4, 16), (16, 16), (16, 11)),
               ((10, 10), (17, 3)), ((12, 3), (17, 3), (17, 8))),
    "rules": (((4, 6), (16, 6)), ((4, 10), (16, 10)), ((4, 14), (16, 14))),
    "file": (((4, 2), (11, 2), (16, 7), (16, 18), (4, 18), (4, 2)),
             ((11, 2), (11, 7), (16, 7))),
    "filter": (((3, 4), (17, 4), (12, 10), (12, 15), (8, 17), (8, 10), (3, 4)),),
    "globe": (((3, 10), (17, 10)),),
    "close": (((5, 5), (15, 15)), ((15, 5), (5, 15))),
    "minimize": (((3, 10), (17, 10)),),
    "maximize": (((3.5, 3.5), (16.5, 3.5), (16.5, 16.5), (3.5, 16.5), (3.5, 3.5)),),
    "restore": (((3, 7), (13, 7), (13, 17), (3, 17), (3, 7)), ((7, 7), (7, 3), (17, 3), (17, 13), (13, 13))),
    "plc": (((3, 3), (17, 3), (17, 17), (3, 17), (3, 3)),
            ((7, 6), (7, 14)), ((10, 6), (10, 14)), ((13, 6), (13, 14))),
    "db": (((3, 5), (3, 15)), ((17, 5), (17, 15))),
    "warning": (((10, 2), (19, 17), (1, 17), (10, 2)), ((10, 7.5), (10, 11)), ((10, 14), (10, 14.3))),
}


def asset(name):
    return Path(__file__).with_name("assets") / name


def icon(name, color="#263236"):
    pixels = QPixmap(QSize(40, 40))
    pixels.setDevicePixelRatio(2)
    pixels.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixels)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    ink = QColor(color)
    pen = QPen(ink, 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    for shape in LINES[name]:
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in shape]))
    if name == "search":
        painter.drawEllipse(QRectF(3.4, 3.4, 10.7, 10.7))
    elif name == "globe":
        painter.drawEllipse(QRectF(2, 2, 16, 16))
        painter.drawEllipse(QRectF(6.5, 2, 7, 16))
    elif name == "scan":
        painter.drawArc(QRectF(3, 3, 14, 14), 28 * 16, 139 * 16)
        painter.drawArc(QRectF(3, 3, 14, 14), 208 * 16, 139 * 16)
    elif name == "db":
        painter.drawEllipse(QRectF(3, 2, 14, 6))
        for y in (7, 12):
            painter.drawArc(QRectF(3, y, 14, 6), 180 * 16, 180 * 16)
    elif name == "rules":
        for x, y in ((8, 6), (12, 10), (7, 14)):
            painter.drawLine(QPointF(x, y - 1.8), QPointF(x, y + 1.8))
    painter.end()
    return QIcon(pixels)
