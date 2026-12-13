from datetime import datetime
from functools import partial
from ipaddress import IPv4Address

from PySide6.QtCore import QElapsedTimer, QEvent, QModelIndex, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QSpinBox, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from .engine import Job
from .graphics import asset
from .i18n import language, tr
from .online_addresses import node_identity, normalize_address
from .online_editor import AddressEditor
from .online_opc import opc_endpoint, read_opc, read_opc_batch
from .online_s7 import S7_TYPES, is_readable_s7, is_supported_type, read_s7, read_s7_batch
from .online_table import OnlineTagTable
from .online_tags import TagReading, WatchedTags, exact_s7_match
from .theme import SegmentedTabs, button


REFRESH_MS = 1000


class OpcSecurityDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle(tr("OPC UA 安全设置"))
        self.resize(475, 330)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.policy = QComboBox()
        self.policy.addItems((tr("无加密（匿名）"), "Basic256Sha256 · SignAndEncrypt"))
        form.addRow(tr("安全策略"), self.policy)

        self.secure_options = QWidget()
        secure = QFormLayout(self.secure_options)
        secure.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.secure_options)
        self.fields = {}
        for key, caption in (("certificate", "客户端证书"), ("private_key", "客户端私钥"),
                             ("server_certificate", "受信任的服务器证书")):
            row = QHBoxLayout()
            field = QLineEdit(settings.get(key, ""))
            if key == "private_key":
                field.setPlaceholderText("*.pem / *.der")
            self.fields[key] = field
            row.addWidget(field, 1)
            browse = QPushButton(tr("浏览…"))
            browse.setAccessibleName(tr(caption))
            browse.clicked.connect(partial(self._choose_file, field, caption))
            row.addWidget(browse)
            label = QLabel(tr(caption))
            label.setBuddy(field)
            secure.addRow(label, row)

        for key, caption in (("username", "用户名（可选）"), ("password", "密码")):
            field = QLineEdit(settings.get(key, ""))
            self.fields[key] = field
            secure.addRow(tr(caption), field)
        self.fields["password"].setEchoMode(QLineEdit.EchoMode.Password)
        self.policy.currentIndexChanged.connect(lambda index: self.secure_options.setEnabled(index == 1))
        self.policy.setCurrentIndex(int(bool(settings)))
        self.secure_options.setEnabled(bool(settings))

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setProperty("role", "caption")
        layout.addWidget(self.error)
        layout.addStretch()
        choices = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        choices.accepted.connect(self._save)
        choices.rejected.connect(self.reject)
        layout.addWidget(choices)
        self.settings = settings

    def _choose_file(self, field, caption):
        path, _ = QFileDialog.getOpenFileName(self, tr(caption), field.text(), "PEM / DER (*.pem *.der);;All files (*)")
        if path:
            field.setText(path)

    def _save(self):
        self.settings = {}
        if self.policy.currentIndex():
            for key, field in self.fields.items():
                value = field.text()
                self.settings[key] = value if key == "password" else value.strip()
            if not all(self.settings[k] for k in ("certificate", "private_key", "server_certificate")):
                self.error.setText(tr("请选择客户端证书、私钥和受信任的服务器证书。"))
                return
            if self.settings["password"] and not self.settings["username"]:
                self.error.setText(tr("使用密码时请输入用户名。"))
                return
        self.accept()


def _number(minimum, maximum, default):
    field = QSpinBox()
    field.setRange(minimum, maximum)
    field.setValue(default)
    field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    field.setKeyboardTracking(False)
    return field


def _disclosure_button(name):
    toggle = QToolButton()
    toggle.setObjectName(name)
    toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    chevron = QPixmap(str(asset("chevron.png")))
    icon = QIcon(chevron)
    icon.addPixmap(chevron.transformed(QTransform().rotate(180)), QIcon.Mode.Normal, QIcon.State.On)
    toggle.setIcon(icon)
    toggle.setIconSize(chevron.size())
    toggle.setCheckable(True)
    toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return toggle


class OnlinePage(QFrame):
    idle = Signal()
    search_requested = Signal(str)
    more_requested = Signal()
    paste_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("onlinePage")
        self.labels = []
        self.job = None
        self.operation = None
        self.outcome = None
        self.sources = [None, None]
        self.security = {}
        self.matches = []
        self.search_pending = False
        self.has_more = False
        self.query = ""
        self.search_error = ""
        self.readings = [WatchedTags(opc=False), WatchedTags(opc=True)]
        self.bound_node = ""
        self.typed_address = ""
        self.paused_edits = {}
        self.bound_plcs = ["", ""]
        self.active = False
        self.connect_pending = False
        self.poll_queue = []
        self.pending_batch = []
        self.pending_namespaces = []
        self.poll_cycle = QElapsedTimer()
        self.poll_timer = QTimer(self)
        self.poll_timer.setSingleShot(True)
        self.poll_timer.timeout.connect(self._poll)
        self.input_timer = QTimer(self)
        self.input_timer.setSingleShot(True)
        self.input_timer.setInterval(350)
        self.input_timer.timeout.connect(self._remember_input)
        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.connection_panel = QFrame()
        self.connection_panel.setObjectName("onlineConnection")
        left = QVBoxLayout(self.connection_panel)
        left.setContentsMargins(14, 18, 14, 16)
        left.setSpacing(8)
        body.addWidget(self.connection_panel, 4)
        left.addWidget(self._label("PLC 连接", role="heading"))
        left.addSpacing(5)
        self.mode = SegmentedTabs("S7 直连", "OPC UA", expanding=True)
        self._field(left, "连接方式", self.mode)

        self.connection_modes = QStackedWidget()
        self.connection_modes.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        left.addWidget(self.connection_modes)
        s7 = QWidget()
        self.connection_modes.addWidget(s7)
        fields = QVBoxLayout(s7)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(8)
        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.0.10")
        self._field(fields, "PLC IPv4 地址", self.host)
        self.port = _number(1, 65535, 102)
        self.rack = _number(0, 7, 0)
        self.slot = _number(0, 31, 1)
        self.connection_details_toggle = _disclosure_button("connectionDetailsToggle")
        self.connection_details_toggle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        fields.addWidget(self.connection_details_toggle)
        self.connection_details = QWidget()
        location = QHBoxLayout(self.connection_details)
        location.setContentsMargins(0, 0, 0, 0)
        location.setSpacing(6)
        for name, field, stretch in (("端口", self.port, 3), ("机架", self.rack, 2), ("槽位", self.slot, 2)):
            group = QVBoxLayout()
            group.setSpacing(3)
            location.addLayout(group, stretch)
            self._field(group, name, field)
        fields.addWidget(self.connection_details)
        self.connection_details.hide()
        self.connection_details_toggle.toggled.connect(self.connection_details.setVisible)
        self.connection_details_toggle.toggled.connect(self._update_connection_summary)

        opc = QWidget()
        opc.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.connection_modes.addWidget(opc)
        fields = QVBoxLayout(opc)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(8)
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("192.168.0.10")
        self._field(fields, "服务器 IP 地址", self.endpoint)
        self.security_button = QPushButton()
        self.security_button.clicked.connect(self._configure_security)
        self._field(fields, "安全设置", self.security_button)
        self.connect_button = button("测试连接")
        self.connect_button.clicked.connect(self._test_connection)
        left.addWidget(self.connect_button)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setProperty("role", "caption")
        self.feedback.setWordWrap(True)
        self.feedback.setMaximumHeight(self.feedback.fontMetrics().lineSpacing() * 3)
        self.feedback.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left.addWidget(self.feedback)
        left.addStretch()

        self.read_panel = QWidget()
        right = QVBoxLayout(self.read_panel)
        right.setContentsMargins(24, 18, 24, 16)
        right.setSpacing(8)
        body.addWidget(self.read_panel, 6)
        heading = QHBoxLayout()
        heading.addWidget(self._label("测试点位表", role="heading"), 1)
        self.remove_button = button("移除所选")
        self.remove_button.clicked.connect(self._remove_selected)
        heading.addWidget(self.remove_button)
        self.clear_button = button("一键清空")
        self.clear_button.clicked.connect(self._clear_targets)
        heading.addWidget(self.clear_button)
        self.editor_toggle = _disclosure_button("onlineEditorToggle")
        self.editor_toggle.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.editor_toggle.clicked.connect(self.set_editor_open)
        heading.addWidget(self.editor_toggle)
        right.addLayout(heading)
        list_area = QWidget()
        list_layout = QVBoxLayout(list_area)
        list_layout.setContentsMargins(0, 0, 0, 0)
        self.table = OnlineTagTable()
        list_layout.addWidget(self.table)
        right.addWidget(list_area, 1)

        self.editor = AddressEditor(list_area)
        editor_layout = QVBoxLayout(self.editor)
        editor_layout.setContentsMargins(14, 12, 14, 12)
        editor_layout.setSpacing(8)
        self.source_label = QLabel()
        self.source_label.setProperty("role", "caption")
        self.source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.source_label.setWordWrap(True)
        self.source_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.source_label.setMaximumHeight(self.source_label.fontMetrics().lineSpacing() * 3)

        self.tag_modes = QStackedWidget()
        self.tag_modes.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        editor_layout.addWidget(self.tag_modes)
        s7_tag = QWidget()
        fields = QHBoxLayout(s7_tag)
        fields.setContentsMargins(0, 0, 0, 0)
        self.address = QLineEdit()
        self.address.setObjectName("onlineAddress")
        self.address.setClearButtonEnabled(True)
        self.data_type = QComboBox()
        self.data_type.addItems(S7_TYPES)
        for name, field, stretch in (("绝对地址", self.address, 3), ("数据类型", self.data_type, 2)):
            group = QVBoxLayout()
            fields.addLayout(group, stretch)
            self._field(group, name, field)
        self.tag_modes.addWidget(s7_tag)
        opc_tag = QWidget()
        fields = QVBoxLayout(opc_tag)
        fields.setContentsMargins(0, 0, 0, 0)
        self.node = QLineEdit()
        self.node.setObjectName("onlineNode")
        self.node.setClearButtonEnabled(True)
        self._field(fields, "NodeId", self.node)
        self.tag_modes.addWidget(opc_tag)

        editor_layout.addWidget(self.source_label)
        self.paste = button("粘贴点位")
        self.paste.clicked.connect(self.paste_requested)
        editor_layout.addWidget(self.paste, 0, Qt.AlignmentFlag.AlignLeft)
        self.editor_escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.read_panel)
        self.editor_escape.setEnabled(False)
        self.editor_escape.activated.connect(lambda: self.set_editor_open(False))
        self.table.clicked.connect(self._select_match)
        self.table.activated.connect(self._select_match)
        self.table.selectionModel().currentChanged.connect(self._update_actions)
        self.table.installEventFilter(self)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        footer = QHBoxLayout()
        self.table_note = QLabel()
        self.table_note.setProperty("role", "caption")
        self.table_note.setTextFormat(Qt.TextFormat.PlainText)
        self.table_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.table_note, 1)
        self.show_watched = button("返回测试表", "flat")
        self.show_watched.clicked.connect(self._reset_input)
        footer.addWidget(self.show_watched)
        self.more = button("显示更多", "flat")
        self.more.clicked.connect(self._load_more)
        self.more.hide()
        footer.addWidget(self.more)
        right.addLayout(footer)

        # PySide passes the new value to Cython callbacks even when a plain
        # Python lambda would have its unused signal argument dropped.
        self.host.textChanged.connect(lambda _text: self._connection_edited(0))
        self.endpoint.textChanged.connect(lambda _text: self._connection_edited(1, endpoint_changed=True))
        for field in (self.port, self.rack, self.slot):
            field.valueChanged.connect(lambda _value: self._connection_edited(0))
            field.valueChanged.connect(self._update_connection_summary)
        self.address.textChanged.connect(self._text_edited)
        self.node.textChanged.connect(self._text_edited)
        self.data_type.currentIndexChanged.connect(self._type_edited)
        self.mode.currentChanged.connect(self._change_mode)
        self.connection_details_toggle.installEventFilter(self)
        language.changed.connect(self._retranslate)
        self._retranslate()

    @property
    def busy(self):
        return self.job is not None

    @property
    def source(self):
        return self.sources[self.mode.currentIndex()]

    @source.setter
    def source(self, row):
        self.sources[self.mode.currentIndex()] = row

    @property
    def bound_plc(self):
        return self.bound_plcs[self.mode.currentIndex()]

    @property
    def testing_connection(self):
        return self.connect_pending or self.operation == "connect"

    def eventFilter(self, watched, event):
        if watched is self.connection_details_toggle and event.type() == QEvent.Type.Resize:
            self._update_connection_summary()
        if watched is self.table and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Delete:
            self._remove_selected()
            return True
        if watched is self.table and event.type() == QEvent.Type.KeyRelease:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageDown,
                               Qt.Key.Key_PageUp, Qt.Key.Key_End, Qt.Key.Key_Home):
                self._select_match(self.table.currentIndex())
        return super().eventFilter(watched, event)

    def _watched_entry(self, index):
        if index.isValid():
            entry = self.table.model().rows[index.row()]
            mode = self.mode.currentIndex()
            if entry in self.readings[mode]:
                return entry

    def _update_actions(self):
        enabled = not self.testing_connection
        self.remove_button.setEnabled(enabled and self._watched_entry(self.table.currentIndex()) is not None)
        self.clear_button.setEnabled(enabled and bool(self.readings[self.mode.currentIndex()]))
        self.show_watched.setEnabled(enabled)

    def _table_menu(self, point):
        entry = self._watched_entry(self.table.indexAt(point))
        if entry is not None:
            menu = QMenu(self.table)
            stop = menu.addAction(tr("移除此点位"))
            action = menu.exec(self.table.viewport().mapToGlobal(point))
            if action == stop:
                self._stop_reading(entry)
            menu.deleteLater()

    def _reset_input(self):
        self._fill_target(None, "", "Bool")
        self._request_matches("")

    def _clear_targets(self):
        mode = self.mode.currentIndex()
        self.readings[mode] = WatchedTags(opc=bool(mode))
        self.poll_timer.stop()
        self.poll_queue.clear()
        if self.job:
            self.job.cancel()
        self._reset_input()

    def _remove_selected(self):
        self._stop_reading(self._watched_entry(self.table.currentIndex()))

    def _stop_reading(self, entry):
        if entry is None:
            return
        mode = self.mode.currentIndex()
        editing = node_identity(self.node.text().strip()) if mode else normalize_address(self.address.text())
        self.readings[mode].discard(entry)
        self.poll_queue = [item for item in self.poll_queue if item is not entry]
        # record() ignores discarded entries. Keep the other rows in an in-flight batch.
        if self.job and self.pending_batch and not any(item in self.readings[mode] for item in self.pending_batch):
            self.job.cancel()
        if entry.plc in ("", self.bound_plc) and entry.operand(mode) == editing:
            self._reset_input()
        else:
            self._show_rows()

    def _label(self, text, buddy=None, role=None):
        label = QLabel()
        if role:
            label.setProperty("role", role)
        if buddy:
            label.setBuddy(buddy)
        self.labels.append((label, text))
        return label

    def _field(self, layout, caption, control):
        label = self._label(caption, control)
        layout.addWidget(label)
        layout.addWidget(control)

    def set_editor_open(self, opened):
        was_open = self.editor.opened
        self.editor_toggle.setChecked(opened)
        self.editor_escape.setEnabled(opened)
        self.editor.set_open(opened)
        if self.read_panel.isVisible():
            if opened and not was_open:
                (self.node if self.mode.currentIndex() else self.address).setFocus()
            elif not opened and self.editor.isAncestorOf(QApplication.focusWidget()):
                self.editor_toggle.setFocus()

    def _retranslate(self):
        for label, key in self.labels:
            label.setText(tr(key))
            if label.buddy():
                label.buddy().setAccessibleName(tr(key))
        self._update_connection_summary()
        self.endpoint.setToolTip(tr("默认端口为 4840，也可输入完整的 opc.tcp:// 端点。"))
        self.security_button.setText("Basic256Sha256…" if self.security else tr("无加密（匿名）…"))
        self.table.setAccessibleName(tr("测试点位表"))
        self.editor_toggle.setText(tr("地址与粘贴"))
        self.editor.setAccessibleName(tr("地址与粘贴"))
        self.data_type.setPlaceholderText(tr("选择类型"))
        self.address.setPlaceholderText(tr("搜索符号或输入 DB1.DBX0.0"))
        self.node.setPlaceholderText(tr("搜索符号或输入 ns=2;s=Speed"))
        self._refresh()
        self._show_rows()

    def _update_connection_summary(self):
        toggle = self.connection_details_toggle
        port = f"{tr('端口')} {self.port.value()}"
        location = f"{tr('机架')} {self.rack.value()} · {tr('槽位')} {self.slot.value()}"
        summary = f"{port} · {location}"
        if toggle.isChecked():
            label = tr("连接参数")
        elif toggle.fontMetrics().horizontalAdvance(summary) + toggle.iconSize().width() + 20 > toggle.width():
            label = f"{port}\n{location}"
        else:
            label = summary
        toggle.setText(label)
        toggle.setToolTip(tr("连接参数") + "\n" + summary)
        toggle.setAccessibleName(tr("连接参数") + " · " + summary)

    def _configure_security(self):
        dialog = OpcSecurityDialog(self, self.security)
        if dialog.exec():
            self.security = dialog.settings
            self._connection_edited(1)
            self._retranslate()
        dialog.deleteLater()

    def _change_mode(self, index):
        focus_in_editor = self.editor.opened and self.editor.isAncestorOf(QApplication.focusWidget())
        previous = self.tag_modes.currentIndex()
        self.paused_edits[previous] = (self.input_timer.isActive() or bool(self.typed_address),
                                       self.typed_address, self.query)
        self.input_timer.stop()
        resume, self.typed_address, query = self.paused_edits.pop(index, (False, "", ""))
        self._restart_poll(350)
        self.connection_modes.setCurrentIndex(index)
        # Both protocols contribute to the sidebar width. Only the visible form needs height.
        for i in range(self.connection_modes.count()):
            height = QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
            self.connection_modes.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, height)
        self.tag_modes.setCurrentIndex(index)
        self.outcome = None
        field = self.node if index else self.address
        if resume:
            self.input_timer.start()
        self._request_matches(query)
        self._refresh()
        if focus_in_editor:
            field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _connection_edited(self, mode, *, endpoint_changed=False):
        if mode == self.mode.currentIndex():
            self._restart_poll(350)
        self.outcome = None
        for entry in self.readings[mode].values():
            entry.value, entry.timestamp, entry.failed = "", None, False
            if endpoint_changed:
                entry.namespace_uri = None
        self._refresh()
        self._show_rows()

    def _type_edited(self):
        self.typed_address = ""
        if self.source and is_readable_s7(self.address.text(), self.source["data_type"]):
            self.source = None
            self._request_matches(self.address.text())
        self.input_timer.start()
        self._refresh()

    def _text_edited(self, text):
        self.typed_address = text.strip() if self.sender() is self.address else ""
        if self.sender() is self.address:
            self.source = None
        elif self.bound_node:
            self.source = None
            self.bound_node = ""
        self.table.setCurrentIndex(QModelIndex())
        self.input_timer.start()
        self._request_matches(text)
        self._refresh()

    def _request_matches(self, text):
        query = text.strip()
        if query == self.query and not self.search_error:
            self._show_rows()
            return
        self.query = query
        if not query:
            self.set_more_available(False)
            self.set_matches([])
        self.search_requested.emit(self.query)

    def begin_search(self):
        self.matches = []
        self.search_pending = True
        self.search_error = ""
        self._show_rows()

    def set_matches(self, rows):
        resume = self.query and self.search_pending and self.typed_address and not self.input_timer.isActive()
        self.search_pending = False
        self.matches = rows
        self.search_error = ""
        self._show_rows()
        if resume:
            self._remember_input()

    def search_failed(self, message):
        self.search_pending = False
        self.search_error = message
        self._show_rows()

    def set_more_available(self, available):
        self.has_more = available
        self.more.setVisible(available)
        self.more.setEnabled(available)

    def _load_more(self):
        self.more.setEnabled(False)
        self.more_requested.emit()

    def reset_catalog(self, *, clear_connections=False):
        self.paused_edits.clear()
        self.input_timer.stop()
        self._restart_poll(350)
        self.readings = [WatchedTags(opc=False), WatchedTags(opc=True)]
        self.sources = [None, None]
        if clear_connections:
            self.bound_plcs = ["", ""]
            self.security = {}
            self.security_button.setText(tr("无加密（匿名）…"))
            with QSignalBlocker(self.host), QSignalBlocker(self.endpoint):
                self.host.clear()
                self.endpoint.clear()
            for field, default in ((self.port, 102), (self.rack, 0), (self.slot, 1)):
                with QSignalBlocker(field):
                    field.setValue(default)
            self._update_connection_summary()
        self.outcome = None
        self.bound_node = ""
        self.typed_address = ""
        with QSignalBlocker(self.address), QSignalBlocker(self.data_type), QSignalBlocker(self.node):
            self.address.clear()
            self.data_type.setCurrentIndex(self.data_type.findText("Bool"))
            self.node.clear()
        self._refresh()
        self.query = ""
        self.set_more_available(False)
        self.set_matches([])

    def _bind_plc(self, plc):
        if not plc or self.bound_plc == plc:
            return
        mode = self.mode.currentIndex()
        if not self.bound_plc:
            self.readings[mode].bind_unassigned(plc)
        elif mode:
            self.endpoint.clear()
            self.security = {}
            self.security_button.setText(tr("无加密（匿名）…"))
        else:
            self.host.clear()
        self.bound_plcs[mode] = plc

    def _fill_target(self, row, node, kind):
        self.typed_address = ""
        self.input_timer.stop()
        if row:
            self._bind_plc(row.get("plc"))
        self.source = row
        if self.mode.currentIndex():
            self.bound_node = node
            with QSignalBlocker(self.node):
                self.node.setText(node)
        else:
            with QSignalBlocker(self.address), QSignalBlocker(self.data_type):
                self.address.setText((row.get("absolute_address") or "") if row else "")
                self._set_s7_type(kind)
        self._refresh()

    def _set_s7_type(self, kind):
        kind = kind.strip()
        index = self.data_type.findText(kind, Qt.MatchFlag.MatchFixedString)
        if index < 0 and is_supported_type(kind):
            self.data_type.addItem(kind)
            index = self.data_type.count() - 1
        self.data_type.setCurrentIndex(index)

    def load_tag(self, row):
        if self.testing_connection:
            return
        self._fill_target(row, "", row["data_type"] if row else "Bool")
        self._request_matches("")
        if row:
            self._remember_input(reveal_missing=True)

    def import_targets(self, mode, entries, *, replace=False):
        if self.testing_connection or not entries:
            return False
        self.mode.setCurrentIndex(mode)
        if replace:
            self._clear_targets()
        history = self.readings[mode]
        first_plc = (entries[0]["source"] or {}).get("plc")
        if first_plc:
            self._bind_plc(first_plc)
        elif not self.bound_plc:
            plcs = {item["source"]["plc"] for item in entries if item["source"] and item["source"]["plc"]}
            if len(plcs) == 1:
                self._bind_plc(plcs.pop())
        imported = [history.add(TagReading(item["source"], item["target"], item["kind"]), self.bound_plc)
                    for item in entries]
        self._request_matches("")
        model = self.table.model()
        position = model.rows.index(imported[0])
        index = model.index(position, 0)
        self.table.setCurrentIndex(index)
        self._select_match(index)
        self.table.scrollTo(index)
        self._schedule_targets()
        return True

    def _select_match(self, current):
        if self.testing_connection or not current.isValid():
            return
        self.input_timer.stop()
        self.typed_address = ""
        entry = self.table.model().rows[current.row()]
        if entry.source:
            node = entry.target if self.mode.currentIndex() else ""
            self._fill_target(entry.source, node, entry.kind)
        else:
            self._bind_plc(entry.plc)
            self.source = None
            if self.mode.currentIndex():
                self.bound_node = entry.target
            field = self.node if self.mode.currentIndex() else self.address
            with QSignalBlocker(field), QSignalBlocker(self.data_type):
                field.setText(entry.target)
                if not self.mode.currentIndex():
                    self._set_s7_type(entry.kind)
            self._refresh()
        self._remember_input(reveal_missing=True, selected=entry)
        if self.query:
            self._request_matches("")

    def _remember_input(self, reveal_missing=False, selected=None):
        opc = self.mode.currentIndex() == 1
        if not opc and self.typed_address:
            if self.search_pending or self.search_error:
                return
            row = exact_s7_match(self.matches, self.typed_address, self.bound_plc, self.has_more)
            self.typed_address = ""
            if row:
                self._fill_target(row, "", row["data_type"])
        target = (self.node if opc else self.address).text().strip()
        kind = (self.source["data_type"] if self.source else "") if opc else self.data_type.currentText()
        if not self._readable(opc, target, kind):
            if reveal_missing:
                self.set_editor_open(True)
            return
        if reveal_missing:
            self.set_editor_open(False)
        if opc:
            self.bound_node = target
        history = self.readings[int(opc)]
        entry = selected if selected is not None else TagReading(self.source, target, kind)
        if entry not in history:
            saved = history.add(entry, self.bound_plc)
            current = self.table.currentIndex()
            if (selected is None or not current.isValid()
                    or self.table.model().rows[current.row()] is not saved):
                self._show_rows()
            self._schedule_targets()

    @staticmethod
    def _readable(opc, target, kind):
        return node_identity(target) is not None if opc else is_readable_s7(target, kind)

    def _show_rows(self):
        opc = self.mode.currentIndex() == 1
        history = self.readings[int(opc)]
        if not opc:
            row = exact_s7_match(self.matches, self.query, self.bound_plc, self.has_more)
            if row and history.associate(row):
                self._bind_plc(row["plc"])
        rows = history.rows(self.matches, self.query)

        model = self.table.model()
        current = self.table.currentIndex()
        key = model.rows[current.row()].key(opc) if current.isValid() and model.opc == opc else None
        scroll = self.table.verticalScrollBar().value()
        with QSignalBlocker(self.table.selectionModel()):
            model.replace(rows, opc, history)
            if key is not None:
                position = next((i for i, entry in enumerate(rows) if entry.key(opc) == key), -1)
                if position >= 0:
                    self.table.setCurrentIndex(model.index(position, 0))
            self.table.verticalScrollBar().setValue(scroll)
        self._update_actions()
        self.show_watched.setVisible(bool(self.query))
        if self.search_error:
            summary = tr("点位查询失败") + " · " + self.search_error
        elif self.search_pending:
            summary = tr("正在搜索")
        elif self.has_more:
            summary = tr("已显示 {count} 个点位", count=len(rows))
        elif rows:
            summary = tr("{count} 个点位", count=len(rows))
        elif self.query:
            summary = tr("没有匹配的点位")
        else:
            summary = tr("打开「地址与粘贴」搜索或添加点位。")
        self.table_note.setText(summary)
        self.table_note.setToolTip(summary)

    def _refresh(self):
        opc = self.mode.currentIndex() == 1
        for control in (self.mode, self.connection_modes, self.tag_modes):
            control.setEnabled(not self.testing_connection)
        has_server = bool((self.endpoint if opc else self.host).text().strip())
        self.connect_button.setEnabled(not self.testing_connection and has_server)
        self.paste.setEnabled(not self.testing_connection)
        self._update_actions()

        self.source_label.setVisible(bool(self.source))
        if self.source:
            text = tr("扫描参考：{plc} / {symbol}", plc=self.source["plc"], symbol=self.source["symbol"])
            if opc and not self.node.text().strip():
                text += "\n" + tr("请填写此点位在服务器中的 NodeId。")
            elif not opc and not self.source.get("absolute_address"):
                text += "\n" + tr("该扫描点位没有可用的绝对地址。")
            elif not opc and self.data_type.currentIndex() < 0:
                text += "\n" + tr("当前 S7 读取不支持扫描类型 {kind}。", kind=self.source["data_type"])
            self.source_label.setText(text)
            self.source_label.setToolTip(text)
        self.table.setEnabled(not self.testing_connection)
        self.feedback.setVisible(self.outcome is not None or self.testing_connection)
        if self.testing_connection:
            self.feedback.setText(tr("正在测试连接…"))
        elif self.outcome:
            success, content, when = self.outcome
            title = tr("连接测试通过" if success else "连接失败")
            self.feedback.setText(f"{title}  {when:%H:%M:%S}\n{content}")
        else:
            self.feedback.clear()
        self.feedback.setToolTip(self.feedback.text())

    def set_active(self, active):
        if self.active == active:
            return
        self.active = active
        self._restart_poll(0)

    def _restart_poll(self, delay):
        self.poll_queue.clear()
        self.poll_timer.stop()
        self.connect_pending = False
        if self.job:
            self.job.cancel()
        if self.active:
            self.poll_timer.start(delay)

    def _schedule_targets(self):
        if self.active and not self.busy and not self.testing_connection:
            self.poll_timer.start(0)

    def _poll_endpoint(self, opc):
        try:
            if opc:
                return opc_endpoint(self.endpoint.text())
            return str(IPv4Address(self.host.text().strip()))
        except ValueError:
            return None

    def _poll_targets(self, opc):
        return [entry for entry in self.readings[int(opc)].values()
                if (not entry.plc or entry.plc == self.bound_plc)
                and self._readable(opc, entry.target, entry.kind)]

    def _poll(self):
        opc = self.mode.currentIndex() == 1
        if not self.active or self.busy:
            return
        endpoint = self._poll_endpoint(opc)
        if not endpoint:
            return
        if not self.poll_queue:
            self.poll_cycle.start()
            self.poll_queue = self._poll_targets(opc)
        if not self.poll_queue:
            return
        self.pending_batch = self.poll_queue[:32]
        del self.poll_queue[:32]
        targets = [(entry.target, entry.kind) for entry in self.pending_batch]
        if opc:
            # Workers only update the batch copy. Cancelled jobs must not rebind watched rows.
            self.pending_namespaces = [entry.namespace_uri for entry in self.pending_batch]
            request = partial(read_opc_batch, endpoint, targets,
                              namespace_uris=self.pending_namespaces, **self.security)
        else:
            request = partial(read_s7_batch, endpoint, self.rack.value(), self.slot.value(),
                              targets, port=self.port.value())
        self._launch("read", lambda job: request(stopped=job.stopped.is_set))

    def _test_connection(self):
        if self.testing_connection:
            return
        self.outcome = None
        self.poll_timer.stop()
        self.poll_queue.clear()
        if self.busy:
            self.connect_pending = True
            self.job.cancel()
            self._refresh()
            return
        if self.mode.currentIndex() == 1:
            try:
                endpoint = opc_endpoint(self.endpoint.text())
            except ValueError as error:
                self.outcome = False, str(error), datetime.now()
                self._refresh()
                return
            request = partial(read_opc, endpoint, None, **self.security)
        else:
            request = partial(read_s7, self.host.text().strip(), self.rack.value(), self.slot.value(),
                              None, self.data_type.currentText(), port=self.port.value())
        self._launch("connect", lambda _job: request())

    def _launch(self, operation, action):
        self.operation = operation
        self.job = Job(action, self)
        self.job.finished.connect(self._finished)
        self._refresh()
        self.job.start()

    def _apply_readings(self, batch, results, error):
        mode = self.mode.currentIndex()
        # Drivers return individual tag errors as results. A failed session invalidates
        # the whole endpoint, including rows already read in an earlier batch.
        if error:
            self.poll_queue.clear()
            batch = self._poll_targets(mode == 1)
            results = [(False, error)] * len(batch)
        updated = self.readings[mode].record(batch, results, None if error else datetime.now())
        self.table.model().refresh_values(updated)

    def _finished(self):
        job, self.job = self.job, None
        operation, self.operation = self.operation, None
        batch, self.pending_batch = self.pending_batch, []
        namespaces, self.pending_namespaces = self.pending_namespaces, []
        stopped = job.stopped.is_set()
        if not stopped:
            error = ""
            if job.error is not None:
                error = str(job.error) or type(job.error).__name__
            if operation == "connect":
                self.outcome = job.error is None, error or str(job.value), datetime.now()
            else:
                if namespaces and not error:
                    for entry, uri in zip(batch, namespaces, strict=True):
                        entry.namespace_uri = uri
                self._apply_readings(batch, job.value, error)
        job.deleteLater()
        self._refresh()
        self.idle.emit()
        if self.connect_pending and self.active:
            self.connect_pending = False
            self._test_connection()
        elif self.active and not self.busy and not self.poll_timer.isActive():
            # Finish every batch before starting the next cycle. Slow reads never overlap.
            delay = 0
            if not self.poll_queue and not stopped and operation == "read":
                delay = REFRESH_MS if job.error is not None else max(0, REFRESH_MS - self.poll_cycle.elapsed())
            self.poll_timer.start(delay)
