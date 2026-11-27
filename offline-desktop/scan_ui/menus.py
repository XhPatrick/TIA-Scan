from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMenu

from .i18n import language, tr


class WorkspaceMenus:
    def __init__(self, window):
        self.labels = []
        self.table = window.points.table
        app_menu = QMenu(window.title.app_menu)
        window.title.app_menu.setMenu(app_menu)
        self.file = self._menu(app_menu, "文件(&F)")
        self.open_project = self._action(self.file, "打开工程", window.project.choose_file)
        self.open_folder = self._action(self.file, "打开工程目录…", window.project.choose_folder)
        self.open_path = self._action(self.file, "输入工程路径…", window.choose_project_path)
        self.scan_scope = self._action(self.file, "设置扫描范围…", window._choose_scope)
        self.file.addSeparator()
        self.load = self._action(self.file, "加载结果…", window.choose_result, "Ctrl+O")
        self.save = self._action(self.file, "保存会话…", partial(window.write_result, "session"), "Ctrl+S")
        self.file.addSeparator()
        self.read_config = self._action(self.file, "读取配置…", partial(window.configuration, False))
        self.write_config = self._action(self.file, "保存配置…", partial(window.configuration, True))

        edit = self._menu(app_menu, "编辑(&E)")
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
        QShortcut(QKeySequence("Ctrl+F"), window).activated.connect(window.points.query.setFocus)

        self.export_menu = self._menu(app_menu, "导出")
        self.export_view = self._action(self.export_menu, "导出当前视图…", partial(window.write_result, "view"))
        self.export_picked = self._action(self.export_menu, "导出已勾选…", partial(window.write_result, "checked"))
        self.export_all = self._action(self.export_menu, "导出全部保留点位…", partial(window.write_result, "included"))
        for action in (self.load, self.save):
            window.addAction(action)
        for key, menu in (("Alt+F", self.file), ("Alt+E", edit), ("Alt+L", window.title.language_menu)):
            shortcut = QShortcut(QKeySequence(key), window)
            shortcut.activated.connect(partial(self._popup, window, menu))
        language.changed.connect(self.retranslate)
        self.retranslate()

    def _menu(self, bar, text):
        menu = bar.addMenu(tr(text))
        self.labels.append((menu.setTitle, text))
        return menu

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
        button = window.title.locale if menu is window.title.language_menu else window.title.app_menu
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def _point_menu(self, position):
        self.table.setCurrentIndex(self.table.indexAt(position))
        menu = QMenu(self.table)
        menu.addActions([self.copy_cell, self.copy_checked])
        menu.addSeparator()
        menu.addActions([self.select, self.clear, self.delete, self.restore, self.all_blocks])
        menu.exec(self.table.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _copy_cell(self):
        value = self.table.currentIndex().data()
        if value is not None:
            QApplication.clipboard().setText(value)

    def _update_copy_cell(self, _current=None, _previous=None):
        index = self.table.currentIndex()
        self.copy_cell.setEnabled(self.select.isEnabled() and index.column() > 0 and index.data() is not None)

    def update(self, busy, loaded, page):
        for action in (self.load, self.read_config, self.write_config, self.open_project, self.open_folder, self.open_path):
            action.setEnabled(not busy)
        for action in (self.save, self.apply, self.restore, self.all_blocks):
            action.setEnabled(loaded and not busy)
        has_matches = not busy and page.get("total", 0) > 0
        has_picks = not busy and page.get("checked_count", 0) > 0
        self.export_view.setEnabled(has_matches)
        self.export_picked.setEnabled(has_picks)
        self.export_all.setEnabled(not busy and page.get("accepted", 0) > 0)
        self.select.setEnabled(has_matches)
        self._update_copy_cell()
        self.copy_checked.setEnabled(has_picks)
        self.clear.setEnabled(has_picks)
        self.delete.setEnabled(has_picks)
