from html import escape

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QStackedWidget,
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
        self.query.setMaximumWidth(491)
        toolbar.addWidget(self.query, 1)
        toolbar.addStretch()
        self.rules = button("规则", "flat", "rules")
        self.filters = button("筛选", "flat", "filter")
        self.filters.setCheckable(True)
        self.export = button("导出", "primary", "export")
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
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        empty_layout.setSpacing(10)
        empty_layout.addWidget(EmptyTagsIcon(), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.empty_message = QLabel()
        self.empty_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_message)
        self.empty_reason = QLabel()
        self.empty_reason.setProperty("role", "caption")
        self.empty_reason.setTextFormat(Qt.TextFormat.PlainText)
        self.empty_reason.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.empty_reason.setWordWrap(True)
        self.empty_reason.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_reason.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        empty_layout.addWidget(self.empty_reason)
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
        self.empty_scope = None
        language.changed.connect(self._retranslate)
        self._retranslate()

    def _welcome(self):
        page = QWidget()
        page.setObjectName("openActions")
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)
        actions = QHBoxLayout()
        actions.setAlignment(Qt.AlignmentFlag.AlignCenter)
        actions.setSpacing(10)
        self.open_project = OpenProjectButton(primary=True)
        self.open_result = button("加载结果", "neutral", "file")
        actions.addWidget(self.open_project)
        actions.addWidget(self.open_result)
        layout.addLayout(actions)
        self.drop_hint = QLabel()
        self.drop_hint.setProperty("role", "caption")
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_hint.setWordWrap(True)
        layout.addWidget(self.drop_hint)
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

    def set_block(self, block, empty_scope):
        self.block = block
        self.empty_scope = empty_scope
        self._breadcrumb()
        self._show_empty()

    def _show_empty(self):
        if self.page is None or self.page["total"]:
            return
        reason = self.block.get("unsupported_reason") if self.block else ""
        if reason:
            message = "此块未通过核验"
        elif self.block and not self.block["member_count"]:
            message = "此块没有点位"
        elif self.empty_scope:
            message, hint = self.empty_scope
            reason = tr(hint)
        else:
            message = "没有符合条件的已选点位" if self.only_checked else "没有匹配的点位"
        self.empty_message.setText(tr(message))
        self.empty_reason.setText(reason or "")
        self.empty_reason.setVisible(bool(reason))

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
        if count is not None and not self.empty_scope and not (self.block and self.block.get("unsupported_reason")):
            if title:
                title += " &nbsp;·&nbsp; "
            title += tr("{count} 个点位", count=f"{count:,}")
        self.breadcrumb.setText(title)
        self.breadcrumb.setToolTip(detail)
        self.breadcrumb.setVisible(bool(title))

    def set_query(self, text):
        with QSignalBlocker(self.query):
            self.query.setText(text)

    def _retranslate(self):
        self.query.setPlaceholderText(tr("搜索点位") + "  (Ctrl+F)")
        self.query.setAccessibleName(tr("搜索符号、PLC、DB 编号、地址或偏移"))
        self.query.setToolTip(tr("支持符号、PLC、DB 编号、地址和偏移，% 匹配任意字符。"))
        self.count.setAccessibleName(tr("点位统计"))
        self.table.setAccessibleName(tr("DB 点位表"))
        self.selected_only.setText(tr("只看已选"))
        self.drop_hint.setText(tr("也可拖入工程文件或文件夹"))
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
        self._show_empty()
        self.table.set_header_state(page["matched_checked"], page["total"])
