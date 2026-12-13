from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QToolTip

from .clipboard_dialog import ClipboardImportDialog
from .clipboard_tags import parse_clipboard
from .i18n import tr


class OnlineClipboard(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.page = window.online
        self.dialog = None
        self.reset_source()
        window.review.result_copied.connect(self._result_copied)
        window.pages.currentChanged.connect(self._schedule_offer)
        self.page.idle.connect(self._offer_pending)
        self.page.paste_requested.connect(self._paste_button)
        self.shortcut = QShortcut(QKeySequence.StandardKey.Paste, window)
        self.shortcut.setEnabled(False)
        window.pages.currentChanged.connect(lambda index: self.shortcut.setEnabled(index == 1))
        self.shortcut.activated.connect(self._paste_button)
        for field in (self.page.address, self.page.node):
            field.installEventFilter(self)
            field.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            field.customContextMenuRequested.connect(lambda pos, edit=field: self._field_menu(edit, pos))

    def reset_source(self):
        self.copied_data = None
        self.copied_row = None
        self.copied_plc = ""
        self.pending = False

    def _result_copied(self, text, row):
        # Keep scan metadata tied to this copy, even if the next copy has identical text.
        self.copied_data = QApplication.clipboard().mimeData()
        self.copied_row = row
        plcs = self.window.review.plcs
        self.copied_plc = plcs[0] if len(plcs) == 1 else ""
        self.pending = bool(text)
        self._schedule_offer()

    def _schedule_offer(self):
        if self.pending and self.window.pages.currentIndex() == 1:
            QTimer.singleShot(self.window.pages.slide.duration(), self._offer_pending)

    def _offer_pending(self):
        if (not self.pending or self.window.pages.currentIndex() != 1 or not self.window.isVisible()
                or self.window.closing or self.page.testing_connection or self.dialog):
            return
        self.pending = False
        data = QApplication.clipboard().mimeData()
        if data is not None and data is self.copied_data:
            self._open_preview(data)

    def _paste_button(self):
        if not self._paste():
            button = self.page.paste
            QToolTip.showText(button.mapToGlobal(button.rect().bottomLeft()),
                              tr("剪贴板中未找到 DB 地址或 OPC UA NodeId。"), button)

    def _paste(self):
        self.pending = False
        return self._open_preview(QApplication.clipboard().mimeData())

    def _open_preview(self, data):
        if self.dialog or self.page.testing_connection:
            return True
        groups = parse_clipboard(data.text() if data is not None else "")
        if not any(groups.values()):
            return False
        if data is self.copied_data:
            for item in groups[0]:
                if self.copied_row is not None:
                    item.update(source=self.copied_row, kind=self.copied_row["data_type"])
                elif self.copied_plc and item["source"]:
                    item["source"]["plc"] = self.copied_plc
        if (self.page.mode.currentIndex() == 1 and self.page.editor.opened and self.page.source
                and not self.page.node.text().strip() and not groups[0] and len(groups[1]) == 1):
            source = self.page.source
            groups[1][0].update(source=source, kind=source["data_type"])
        # Only checked-row copies carry a scan source per line without a single-cell source.
        checked = (data is self.copied_data and self.copied_row is None and not groups[1]
                   and all(item["source"] for item in groups[0]))
        dialog = ClipboardImportDialog(groups, self.page.mode.currentIndex(), self.window,
                                       replace_checked=checked and bool(self.page.readings[0]))
        self.dialog = dialog
        dialog.finished.connect(self._confirmed)
        dialog.open()
        return True

    def _confirmed(self, result):
        dialog, self.dialog = self.dialog, None
        if self.window.isVisible() and not self.window.closing:
            self.window.activateWindow()
        if result == QDialog.DialogCode.Accepted and not self.window.closing:
            imported = self.page.import_targets(dialog.selected_mode, dialog.entries,
                                                replace=dialog.replace_checked.isChecked())
            if imported and not self.page.editor_toggle.isChecked():
                self.page.table.setFocus(Qt.FocusReason.OtherFocusReason)
        dialog.deleteLater()
        self._schedule_offer()

    def eventFilter(self, field, event):
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and event.matches(QKeySequence.StandardKey.Paste):
            if event.type() == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if self._paste():
                return True
        return super().eventFilter(field, event)

    def _field_menu(self, field, pos):
        menu = field.createStandardContextMenu()
        # Keep the platform's paste label and all the usual editing actions.
        for action in menu.actions():
            if action.objectName() == "edit-paste":
                paste = menu.addAction(action.icon(), action.text())
                paste.setObjectName(action.objectName())
                paste.setEnabled(action.isEnabled())
                menu.insertAction(action, paste)
                menu.removeAction(action)
                paste.triggered.connect(lambda: self._paste() or field.paste())
                break
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(field.mapToGlobal(pos))
