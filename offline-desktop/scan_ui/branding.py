from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QVBoxLayout

from .i18n import tr
from .theme import button


PRODUCT = "Mingcedar Scan"
VERSION = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
COPYRIGHT = "Copyright (c) 2026 MingXu. All rights reserved."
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
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint |
                         Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(tr("关于 Mingcedar Scan"))
        self.setMinimumWidth(338)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 16)
        layout.setSpacing(12)

        heading = QHBoxLayout()
        heading.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(parent.windowIcon().pixmap(42, 42))
        heading.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(1)
        title = QLabel(PRODUCT)
        title.setObjectName("aboutProduct")
        names.addWidget(title)
        owner = QLabel(f"{VERSION} · HQ XSYS")
        owner.setProperty("role", "caption")
        names.addWidget(owner)
        heading.addLayout(names)
        heading.addStretch()
        layout.addLayout(heading)
        layout.addWidget(QLabel(tr("离线扫描、筛选和导出 TIA Portal 和 STEP 7 Classic 工程中的 PLC 点位。")))
        copyright_label = QLabel(COPYRIGHT)
        copyright_label.setProperty("role", "caption")
        layout.addWidget(copyright_label)

        actions = QHBoxLayout()
        actions.addWidget(website_link())
        actions.addStretch()
        close = button("关闭")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        actions.addWidget(close)
        layout.addLayout(actions)
