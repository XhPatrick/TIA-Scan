from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QVBoxLayout

from .graphics import icon
from .i18n import tr
from .theme import button


PRODUCT = "Mingcedar Scan"
VERSION = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
COPYRIGHT_CREDIT = "2026 MingXu"
COPYRIGHT = f"Copyright (c) {COPYRIGHT_CREDIT}. All rights reserved."
WEBSITE = "https://hqxsys.com/"


def website_link():
    label = QLabel(f'<a href="{WEBSITE}" style="color:#355fc0;">hqxsys.com</a>')
    label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                  Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    label.setOpenExternalLinks(True)
    label.setToolTip(WEBSITE)
    return label


class BrandFooter(QFrame):
    def __init__(self, status):
        super().__init__()
        self.setObjectName("brandFooter")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 3, 23, 3)
        layout.setSpacing(12)
        layout.addWidget(status, 1)
        layout.addWidget(QLabel(COPYRIGHT))
        layout.addWidget(website_link())


class AboutDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint |
                         Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(tr("关于 Mingcedar Scan"))
        self.setMinimumWidth(410)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(0)

        heading = QHBoxLayout()
        heading.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(parent.windowIcon().pixmap(QSize(46, 46), self.devicePixelRatioF()))
        heading.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(2)
        title = QLabel(PRODUCT)
        title.setObjectName("aboutProduct")
        names.addWidget(title)
        subtitle = QLabel(tr("离线 PLC 点位浏览器"))
        subtitle.setProperty("role", "caption")
        names.addWidget(subtitle)
        heading.addLayout(names, 1)
        version = QLabel(f"v{VERSION}")
        version.setObjectName("aboutVersion")
        heading.addWidget(version, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(heading)
        layout.addSpacing(16)

        formats = QFrame()
        formats.setObjectName("aboutFormats")
        columns = QHBoxLayout(formats)
        columns.setContentsMargins(14, 9, 14, 10)
        columns.setSpacing(14)
        for name, scope in (("TIA Portal", tr("V14–V21（含 V15.1）")), ("STEP 7 Classic", ".s7p")):
            column = QVBoxLayout()
            column.setSpacing(2)
            family = QLabel(name)
            family.setObjectName("aboutFamily")
            column.addWidget(family)
            column.addWidget(QLabel(scope))
            columns.addLayout(column, 1)
        layout.addWidget(formats)
        layout.addSpacing(16)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        details = QVBoxLayout()
        details.setSpacing(2)
        site = button("hqxsys.com", role="flat")
        site.setObjectName("aboutWebsite")
        site.setIcon(icon("globe", "#4b6382"))
        site.setIconSize(QSize(14, 14))
        site.setAccessibleName(tr("访问官网 hqxsys.com"))
        site.setToolTip(WEBSITE)
        site.setCursor(Qt.CursorShape.PointingHandCursor)
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(WEBSITE)))
        details.addWidget(site, 0, Qt.AlignmentFlag.AlignLeft)
        credit = QLabel(f"© {COPYRIGHT_CREDIT} · HQ XSYS")
        credit.setToolTip(COPYRIGHT)
        credit.setObjectName("aboutCredit")
        details.addWidget(credit)
        actions.addLayout(details)
        actions.addStretch()
        close = button("关闭")
        close.setObjectName("aboutClose")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        close.setFocus()
        actions.addWidget(close)
        layout.addLayout(actions)
