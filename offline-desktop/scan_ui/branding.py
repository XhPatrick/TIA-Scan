from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout

from .graphics import icon
from .i18n import tr
from .theme import TextButton, button


PRODUCT = "Mingcedar Scan"
VERSION = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
COPYRIGHT_CREDIT = "2026 MingXu"
COPYRIGHT = f"© {COPYRIGHT_CREDIT} · HQ XSYS"
WEBSITE = "https://hqxsys.com/"
SOURCE = "https://github.com/XhPatrick/TIA-Scan"


class LicenseDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("第三方许可"))
        self.resize(640, 440)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        # Both frozen and unpacked Cython modules live under runtime/scan_ui.
        root = Path(__file__).resolve().parents[1]
        if root.name == "runtime":
            folder = root.parent / "licenses"
            notices = folder / "THIRD_PARTY_NOTICES.txt"
        else:
            folder = root / "Packaging" / "licenses"
            notices = root / "Packaging" / "THIRD_PARTY_NOTICES.txt"
        for label, paths in (
            (tr("声明与源码"), (folder / "Qt/NOTICE.txt", notices)),
            ("LGPLv3", (folder / "Qt/LGPL-3.0.txt",)),
            ("GPLv3", (folder / "Qt/GPL-3.0.txt",)),
        ):
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setTabChangesFocus(True)
            texts = []
            for path in paths:
                try:
                    texts.append(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeError):
                    texts.append(tr("许可文件不可用，请核对安装目录。") + "\n" + str(path))
            view.setPlainText("\n".join(texts))
            tabs.addTab(view, label)

        actions = QHBoxLayout()
        directory = button("打开许可目录", graphic="folder")
        directory.setToolTip(str(folder))
        directory.clicked.connect(lambda checked=False: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        actions.addWidget(directory)
        actions.addStretch()
        close = button("关闭")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        actions.addWidget(close)
        layout.addLayout(actions)


class LicenseButton(TextButton):
    def __init__(self):
        super().__init__("第三方许可")
        self.setProperty("role", "flat")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QPushButton { color: #355fc0; font-size: 12px; padding: 0 2px; min-height: 16px; }")
        self.clicked.connect(self.show_licenses)

    @Slot()
    def show_licenses(self):
        LicenseDialog(self.window()).open()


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
        layout.addSpacing(12)
        license_info = QLabel(f'Mingcedar Scan · <a href="{SOURCE}/blob/v{VERSION}/LICENSE.txt">GPL-3.0-only</a>'
                              f' · <a href="{SOURCE}/releases/tag/v{VERSION}">{tr("对应源码")}</a>')
        license_info.setOpenExternalLinks(True)
        license_info.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                            Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        layout.addWidget(license_info)
        layout.addSpacing(6)
        libraries = QLabel("Qt · PySide6 · Shiboken6 © The Qt Company Ltd. and contributors\n"
                           "asyncua © opcua-asyncio contributors")
        libraries.setWordWrap(True)
        libraries.setObjectName("aboutCredit")
        layout.addWidget(libraries)
        terms = QHBoxLayout()
        terms.addWidget(LicenseButton())
        versions = QLabel("LGPLv3 · GPLv3")
        versions.setObjectName("aboutCredit")
        terms.addWidget(versions)
        terms.addStretch()
        layout.addLayout(terms)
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
        credit = QLabel(COPYRIGHT)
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
