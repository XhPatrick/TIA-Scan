from html import escape

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget,
)

from ..graphics import icon
from ..i18n import language, tr
from ..theme import OpenProjectButton, button
from .activity import ScanActivity
from .filters import FIELDS, FilterPanel
from .model import Points
from .view import PointTable


class EmptyTagsIcon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(80, 76)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#edf1f9"))
        painter.drawEllipse(QRectF(5, 3, 70, 70))

        outline = QPen(QColor("#7790b6"), 1.6)
        outline.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(outline)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawRoundedRect(QRectF(16, 19, 43, 34), 5, 5)
        painter.drawLine(QPointF(17, 28), QPointF(58, 28))

        painter.setPen(Qt.PenStyle.NoPen)
        for y, width in ((33, 17), (40, 11)):
            painter.setBrush(QColor("#7494bd"))
            painter.drawRoundedRect(QRectF(22, y, 4, 4), 1, 1)
            painter.setBrush(QColor("#cbd7e9"))
            painter.drawRoundedRect(QRectF(30, y + 1, width, 2), 1, 1)

        handle = QPen(QColor("#5475a5"), 3)
        handle.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(handle)
        painter.drawLine(QPointF(60, 54), QPointF(67, 61))
        painter.setPen(QPen(QColor("#5475a5"), 2))
        painter.setBrush(QColor("#e5edf9"))
        painter.drawEllipse(QRectF(44, 38, 19, 19))
        painter.end()


class ResultsPanel(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        self.setMinimumWidth(368)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.screens = QStackedWidget()
        outer.addWidget(self.screens)
        self.welcome = self._welcome()
        self.screens.addWidget(self.welcome)
        self.busy_page = ScanActivity()
        self.screens.addWidget(self.busy_page)
        self.results = QWidget()
        self.screens.addWidget(self.results)
        layout = QVBoxLayout(self.results)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)

        self.breadcrumb = QLabel()
        self.breadcrumb.setObjectName("breadcrumb")
        self.breadcrumb.setTextFormat(Qt.TextFormat.RichText)
        self.breadcrumb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.breadcrumb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.breadcrumb)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(7)
        self.query = QLineEdit()
        self.query.setObjectName("pointSearch")
        self.query.setClearButtonEnabled(True)
        self.query.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        search_box = QWidget()
        search_box.setMaximumWidth(491)
        search_layout = QGridLayout(search_box)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.addWidget(self.query, 0, 0)
        self.hint = hint = QLabel("Ctrl F")
        hint.setObjectName("shortcutHint")
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay = QHBoxLayout()
        overlay.setContentsMargins(0, 0, 9, 0)
        overlay.addStretch()
        overlay.addWidget(hint, alignment=Qt.AlignmentFlag.AlignVCenter)
        search_layout.addLayout(overlay, 0, 0)
        self.query.textChanged.connect(lambda text: hint.setVisible(not text))
        toolbar.addWidget(search_box, 4)
        toolbar.addStretch(1)
        self.rules = button("规则", "flat", "rules")
        self.filters = button("筛选", "flat", "filter")
        self.filters.setCheckable(True)
        self.export = button("导出…", "primary", "export")
        self.export.setObjectName("toolbarExport")
        toolbar.addWidget(self.filters)
        separator = QFrame()
        separator.setObjectName("titleDivider")
        separator.setFixedSize(1, 23)
        toolbar.addWidget(separator)
        toolbar.addWidget(self.rules)
        toolbar.addWidget(self.export)
        layout.addLayout(toolbar)
        self.filter_panel = FilterPanel()
        self.filter_panel.hide()
        layout.addWidget(self.filter_panel)

        self.model = Points(self)
        self.table = PointTable(self.model)
        self.empty = QFrame()
        self.empty.setObjectName("emptyResults")
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(10)
        empty_layout.addWidget(EmptyTagsIcon(), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.empty_message = QLabel()
        self.empty_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_message)
        self.content = QStackedWidget()
        self.content.addWidget(self.empty)
        self.content.addWidget(self.table)
        layout.addWidget(self.content, 1)

        separator = QFrame()
        separator.setObjectName("divider")
        separator.setFixedHeight(1)
        layout.addWidget(separator)
        footer = QHBoxLayout()
        self.count = QLabel()
        self.count.setProperty("role", "caption")
        footer.addWidget(self.count, 1)
        self.selected_only = QCheckBox()
        self.selected_only.setObjectName("selectedOnly")
        self.selected_only.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        footer.addWidget(self.selected_only)
        layout.addLayout(footer)
        self.page, self.only_checked, self.conditions = None, False, {}
        self.block = None
        language.changed.connect(self._retranslate)
        self._retranslate()

    def _welcome(self):
        page = QWidget()
        page.setObjectName("openActions")
        actions = QHBoxLayout(page)
        actions.setAlignment(Qt.AlignmentFlag.AlignCenter)
        actions.setSpacing(10)
        self.open_project = OpenProjectButton(primary=True)
        self.open_result = button("加载结果…", "neutral", "file")
        actions.addWidget(self.open_project)
        actions.addWidget(self.open_result)
        return page

    def show_activity(self, stage, path):
        if path:
            self.busy_page.set_stage(stage, path)
            self.screens.setCurrentWidget(self.busy_page)
        else:
            self.screens.setCurrentWidget(self.results if self.page is not None else self.welcome)

    def show_filters(self, visible):
        self.filter_panel.setVisible(visible)
        self.filters.setChecked(visible)

    def set_block(self, block):
        self.block = block
        self._breadcrumb()

    def _breadcrumb(self):
        count = self.page["total"] if self.page is not None else None
        title = ""
        detail = ""
        if self.block:
            block = self.block
            identifier = f'DB{block["db_number"]}' if block["db_number"] else ""
            detail = " / ".join(part for part in (block["plc"], identifier, block["db_name"]) if part)
            title = f'<b style="color:#263347;font-size:17px">{escape(block["db_name"])}</b>'
            context = " / ".join(part for part in (identifier, block["plc"]) if part)
            if context:
                title += f' &nbsp;·&nbsp; {escape(context)}'
        elif count is not None:
            label = tr("筛选结果") if self.only_checked or self.conditions or self.query.text().strip() else tr("全部点位")
            title = f'<b style="color:#263347;font-size:17px">{label}</b>'
        if count is not None:
            if title:
                title += " &nbsp;·&nbsp; "
            title += tr("{count} 个点位", count=f"{count:,}")
        self.breadcrumb.setText(title)
        self.breadcrumb.setToolTip(detail)
        self.breadcrumb.setVisible(bool(title))

    def set_query(self, text):
        with QSignalBlocker(self.query):
            self.query.setText(text)
        self.hint.setVisible(not text)

    def _retranslate(self):
        self.query.setPlaceholderText(tr("搜索点位"))
        self.query.setAccessibleName(tr("搜索符号、PLC、DB 编号、地址或偏移"))
        self.query.setToolTip(tr("支持符号、PLC、DB 编号、地址和偏移，% 匹配任意字符。"))
        self.count.setAccessibleName(tr("点位统计"))
        self.table.setAccessibleName(tr("DB 点位表"))
        self.selected_only.setText(tr("只看已选"))
        self.welcome.setAccessibleDescription(tr("将工程文件或文件夹拖到此处，即可查看 DB 和点位。"))
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.model.columnCount() - 1)
        self._breadcrumb()
        if self.page is not None:
            self.show_page(self.page, self.only_checked, self.conditions)

    def show_page(self, page, only_checked, conditions):
        self.page, self.only_checked, self.conditions = page, only_checked, conditions
        self._breadcrumb()
        parts = [tr("已选 {count:,} 项", count=page["checked_count"])]
        for key, label in (("alarms", "报警"), ("trends", "趋势")):
            if page[key]:
                parts.append(f"{tr(label)} {page[key]:,}")
        self.count.setText("   ·   ".join(parts))
        filter_count = sum(key in conditions for key in FIELDS)
        self.filters.setText(tr("筛选 · {count}", count=filter_count) if filter_count else tr("筛选"))
        self.selected_only.setChecked(only_checked)
        if self.screens.currentWidget() is not self.busy_page:
            self.screens.setCurrentWidget(self.results)
        self.content.setCurrentWidget(self.table if page["total"] else self.empty)
        self.empty_message.setText(tr("没有符合条件的已选点位") if only_checked else tr("没有匹配的点位"))
        self.table.set_header_state(page["matched_checked"], page["total"])
