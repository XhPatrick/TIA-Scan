from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QMenu

from .i18n import language, tr
from .results.model import ADDRESS


class WorkspaceMenus:
    def __init__(self, window):
        self.labels = []
        self.table = window.points.table
        self.workspace = window
        self.file = QMenu(window)
        for opener in (window.project.browse, window.points.open_project):
            opener.setMenu(self.file)
        self.open_project = self._action(self.file, "打开工程", window.project.choose_file)
        self.open_folder = self._action(self.file, "打开工程目录", window.project.choose_folder)
        self.open_path = self._action(self.file, "输入工程路径", window.choose_project_path)
        self.scan_scope = self._action(self.file, "设置扫描范围", window._choose_scope)
        self.file.addSeparator()
        self.load = self._action(self.file, "加载结果", window.choose_result, "Ctrl+O")
        self.save = self._action(self.file, "保存会话", partial(window.write_result, "session"), "Ctrl+S")
        self.file.addSeparator()
        self.edit_rules = self._action(self.file, "规则", window._edit_rules)
        self.read_config = self._action(self.file, "读取配置", partial(window.configuration, False))
        self.write_config = self._action(self.file, "保存配置", partial(window.configuration, True))

        edit = QMenu(self.table)
        review = window.review
        self.copy_cell = self._action(edit, "复制当前单元格", self._copy_cell, "Ctrl+C", on_table=True)
        self.copy_checked = self._action(edit, "复制已勾选行", review.copy_checked, "Ctrl+Shift+C", on_table=True)
        edit.addSeparator()
        self.select = self._action(edit, "全选当前筛选", partial(review.run, "check_all"), "Ctrl+A", on_table=True)
        self.clear = self._action(edit, "取消全选", partial(review.run, "uncheck_all"), "Esc", on_table=True)
        self.delete = self._action(edit, "删除已选", review.delete, "Delete", on_table=True)
        edit.addSeparator()
        self.apply = self._action(edit, "应用规则", partial(review.run, "apply"))
        self.restore = self._action(edit, "恢复全部", partial(review.run, "restore"))
        self.all_blocks = self._action(edit, "显示所有数据块", partial(review.select_block, None))
        self.table.customContextMenuRequested.connect(self._point_menu)
        self.table.selectionModel().currentChanged.connect(self._update_copy_cell)
        self.table.model().dataChanged.connect(self._update_copy_cell)
        self.search = QShortcut(QKeySequence("Ctrl+F"), window)
        self.search.activated.connect(window.points.query.setFocus)

        for action in (self.load, self.save):
            window.addAction(action)
        for key, menu in (("Alt+F", self.file), ("Alt+E", edit), ("Alt+L", window.title.language_menu)):
            shortcut = QShortcut(QKeySequence(key), window)
            shortcut.activated.connect(partial(self._popup, window, menu))
        language.changed.connect(self.retranslate)
        self.retranslate()

    def _action(self, menu, text, callback, shortcut=None, *, on_table=False):
        action = QAction(menu)
        self.labels.append((action.setText, text))
        action.triggered.connect(lambda: callback())
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        if on_table:
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.table.addAction(action)
        menu.addAction(action)
        return action

    def retranslate(self):
        for setter, text in self.labels:
            setter(tr(text))

    def _popup(self, window, menu):
        if menu is window.title.language_menu:
            anchor = window.title.locale
        elif menu is self.file:
            anchor = window.project.browse if window.project.browse.isVisible() else window.points.open_project
        elif self.table.isVisible():
            anchor = self.table.horizontalHeader()
        else:
            return
        if anchor.isVisible() and anchor.isEnabled():
            menu.popup(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _point_menu(self, position):
        self.table.setCurrentIndex(self.table.indexAt(position))
        menu = QMenu(self.table)
        menu.addActions([self.copy_cell, self.copy_checked])
        index = self.table.currentIndex()
        row = self.table.model().member(index.row()) if index.isValid() else None
        test = menu.addAction(tr("在线测试此点位"))
        test.setEnabled(row is not None and self.select.isEnabled() and not self.workspace.online.testing_connection)
        test.triggered.connect(lambda: self.workspace.test_tag(row))
        menu.addSeparator()
        menu.addActions([self.select, self.clear, self.delete, self.apply, self.restore, self.all_blocks])
        menu.exec(self.table.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _copy_cell(self):
        index = self.table.currentIndex()
        value = index.data()
        if value is not None:
            row = self.table.model().member(index.row()) if index.column() == ADDRESS else None
            self.workspace.review.copy_result(value, row)

    def _update_copy_cell(self):
        index = self.table.currentIndex()
        self.copy_cell.setEnabled(self.select.isEnabled() and index.column() > 0 and index.data() is not None)

    def update(self, busy, loaded, page):
        scanning = self.workspace.pages.currentIndex() == 0
        self.search.setEnabled(loaded and scanning)
        for action in (self.load, self.edit_rules, self.read_config, self.write_config, self.open_project, self.open_folder, self.open_path):
            action.setEnabled(not busy)
        for action in (self.apply, self.restore, self.all_blocks):
            action.setEnabled(loaded and not busy)
        self.save.setEnabled(loaded and scanning and not busy)
        has_matches = not busy and page.get("total", 0) > 0
        has_picks = not busy and page.get("checked_count", 0) > 0
        self.select.setEnabled(has_matches)
        self._update_copy_cell()
        self.copy_checked.setEnabled(has_picks)
        self.clear.setEnabled(has_picks)
        self.delete.setEnabled(has_picks)
