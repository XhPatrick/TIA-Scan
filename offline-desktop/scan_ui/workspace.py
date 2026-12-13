import json
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMainWindow, QMessageBox, QSizeGrip, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from .branding import BrandFooter, PRODUCT
from .configuration import defaults, read_rules
from .dialogs.configuration import choose_configuration, save_configuration
from .dialogs.rules import RulesDialog
from .dialogs.scope import PlcDialog, ScopeDialog
from .engine import Cancelled, Engine, Job, Scan
from .export_panel import ExportPanel
from .files import SQLITE, choose_output, write_output
from .graphics import asset
from .i18n import tr
from .menus import WorkspaceMenus
from .online_clipboard import OnlineClipboard
from .online_page import OnlinePage
from .online_search import OnlineSearch
from .page_stack import PageStack
from .project import ProjectPanel
from .results.panel import ResultsPanel
from .results.review import Review
from .status import StatusBar
from .titlebar import TitleBar


class Workspace(QMainWindow):
    def __init__(self, initial=None):
        super().__init__()
        self.setWindowTitle(PRODUCT)
        self.setWindowIcon(QIcon(str(asset("HQScan.ico"))))
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        available = self.screen().availableGeometry()
        self.resize(min(1240, available.width()), min(760, available.height()))
        self.setMinimumSize(800, 480)
        self.setAcceptDrops(True)
        self.engine = Engine()
        self.job = self.deferred = self.identity = self.blocks = None
        self.closing = self.cancellable = False
        self.project_path = ""
        self.result_path = ""
        self.catalog = {}
        self.verified_blocks = 0
        self.has_members = False
        self.ready_status = ""
        self.status = StatusBar()
        self.project = ProjectPanel()
        self.points = ResultsPanel()
        self.export_panel = ExportPanel()
        self.online = OnlinePage()
        self.online_search = OnlineSearch(self.engine, self)
        self.title = TitleBar(self)
        self.review = Review(self.points, self.engine, self.perform)
        self.review.rules = defaults()
        self.review.message.connect(self._report_review)
        self._layout()
        self.commands = WorkspaceMenus(self)
        self._wire()
        self.online_clipboard = OnlineClipboard(self)
        self._update_actions()
        # Start on the window so the first Tab focuses the brand button.
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        if initial:
            QTimer.singleShot(0, lambda: self.open_path(initial))

    def _layout(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.title)
        width = self.width()
        tree_width = max(214, min(370, round(width * 0.286)))
        export_width = max(230, min(275, round(width * 0.20)))
        results = QSplitter(Qt.Orientation.Horizontal)
        results.setChildrenCollapsible(False)
        results.addWidget(self.points)
        results.addWidget(self.export_panel)
        results.setStretchFactor(0, 1)
        results.setStretchFactor(1, 0)
        results.setSizes([width - tree_width - export_width, export_width])
        self.export_panel.hide()

        self.sidebars = QStackedWidget()
        self.sidebars.addWidget(self.project)
        self.sidebars.addWidget(self.online.connection_panel)
        self.content_pages = QStackedWidget()
        self.content_pages.addWidget(results)
        self.content_pages.addWidget(self.online.read_panel)
        self.workspace_split = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_split.setChildrenCollapsible(False)
        self.workspace_split.addWidget(self.sidebars)
        self.workspace_split.addWidget(self.content_pages)
        self.workspace_split.setStretchFactor(0, 0)
        self.workspace_split.setStretchFactor(1, 1)
        self.workspace_split.setSizes([tree_width, width - tree_width])
        scan_page = QWidget()
        scan_layout = QVBoxLayout(scan_page)
        scan_layout.setContentsMargins(0, 0, 0, 0)
        scan_layout.addWidget(self.workspace_split)
        self.pages = PageStack()
        self.pages.addWidget(scan_page)
        self.pages.addWidget(self.online)
        layout.addWidget(self.pages, 1)
        policy = self.status.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.status.setSizePolicy(policy)
        layout.addWidget(BrandFooter(self.status))
        self.setCentralWidget(body)
        self.grip = QSizeGrip(self)
        self.grip.setObjectName("windowGrip")
        self.grip.setAccessibleName(tr("调整窗口大小"))
        self.grip.adjustSize()
        self.grip.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "grip"):
            self.grip.move(self.width() - self.grip.width(), self.height() - self.grip.height())
            self.grip.raise_()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title"):
            self.title.sync_window_state()

    def _wire(self):
        self.online.search_requested.connect(self.online_search.request)
        self.review.catalog_changed.connect(lambda: self.online_search.request(self.online.query))
        self.online.more_requested.connect(self.online_search.load_more)
        self.online_search.started.connect(self.online.begin_search)
        self.online_search.more_available.connect(self.online.set_more_available)
        self.online_search.results.connect(self.online.set_matches)
        self.online_search.failed.connect(self.online.search_failed)
        self.title.pages.currentChanged.connect(self.pages.show_page)
        self.pages.currentChanged.connect(self._page_changed)
        self.online.idle.connect(self._online_idle)
        self.review.counts_changed.connect(self._update_selection_actions)
        self.review.picks_idle.connect(self._picks_idle)
        self.project.picked.connect(self._pick_project)
        self.points.open_project.clicked.connect(self.project.choose_file)
        self.points.open_result.clicked.connect(self.choose_result)
        self.project.scan.clicked.connect(self._scan)
        self.project.block_selected.connect(self.review.select_block)
        self.points.rules.clicked.connect(self._edit_rules)
        self.points.export.clicked.connect(lambda: self.show_export(True))
        self.export_panel.close_button.clicked.connect(lambda: self.show_export(False))
        self.export_panel.requested.connect(self.write_result)
        self.status.cancel.clicked.connect(self._cancel)
        self.points.busy_page.cancel.clicked.connect(self._cancel)

    def _page_changed(self, index):
        # PageStack slides the whole incoming page, including the shared splitter.
        self.pages.currentWidget().layout().addWidget(self.workspace_split)
        self.sidebars.setCurrentIndex(index)
        self.content_pages.setCurrentIndex(index)
        self.workspace_split.show()
        self.online.set_active(index == 1)
        if index == 0:
            self.online.set_editor_open(False)
        self.status.setVisible(index == 0)
        self._update_selection_actions()

    def _online_idle(self):
        if self.closing:
            QTimer.singleShot(0, self.close)

    def test_tag(self, row):
        if not self.online.testing_connection:
            self.online.load_tag(row)
            self.title.pages.setCurrentIndex(1)

    def show_export(self, visible):
        self.export_panel.setVisible(visible)
        self.points.export.setVisible(not visible)
        (self.export_panel.scope if visible else self.points.export).setFocus()

    def _cancel(self):
        if self.job and self.cancellable:
            self.status.report("正在取消")
            if self.job.on_cancel:
                self.job.on_cancel()
            self.job.cancel()
            self._update_actions()

    def perform(self, action, done, progress, *, cancellable=False, quiet=False, on_cancel=None,
                activity_path=None):
        if self.closing:
            return
        if self.job:
            if self.job.quiet and not quiet:
                self.deferred = (action, done, progress, cancellable, on_cancel, activity_path)
                self.job.cancel()
            return
        self.cancellable = cancellable
        pending = self.review.last_pick()
        def execute(job):
            if pending is not None:
                pending.result()
                job.check()
            return action(job)
        self.job = Job(execute, self, quiet=quiet)
        self.job.callback = done
        self.job.on_cancel = on_cancel
        self.job.activity_path = activity_path
        self.job.stage = progress
        self.job.finished.connect(self._finish)
        if progress:
            self.status.report(progress)
        if not quiet:
            self._update_actions()
        self.job.start()

    def _finish(self):
        job, self.job = self.job, None
        try:
            if (self.closing or job.stopped.is_set()) and isinstance(job.value, Scan):
                job.value.session.close()
            if not self.closing:
                if isinstance(job.error, Cancelled) or job.stopped.is_set():
                    if not job.quiet:
                        self.status.report("操作已取消")
                elif job.error is None:
                    job.callback(job.value)
                else:
                    raise job.error
        except Exception as error:
            self.status.report(str(error))
            if not job.quiet:
                self._update_actions()
                QMessageBox.warning(self, tr("离线 DB 读取"), str(error))
        finally:
            job.deleteLater()
            if not job.quiet:
                self._update_actions()
            if self.closing:
                QTimer.singleShot(0, self.close)
            elif self.deferred:
                action, done, progress, cancellable, on_cancel, activity_path = self.deferred
                self.deferred = None
                self.perform(action, done, progress, cancellable=cancellable, on_cancel=on_cancel,
                             activity_path=activity_path)
            elif self.review.reload_picks and not self.review.pending_picks:
                self._picks_idle()
            elif not job.quiet:
                self.review.search.start()
                self.review.viewport.start()

    def _picks_idle(self):
        if self.job is None:
            if self.closing:
                QTimer.singleShot(0, self.close)
            elif self.review.reload_picks:
                self.review.reload_picks = False
                self.review.run("page", preserve_position=True)

    def _update_selection_actions(self):
        busy = self.closing or self.job is not None and not self.job.quiet
        loaded = self.review.session is not None
        page = self.review.page
        self.commands.update(busy, loaded and self.verified_blocks > 0, page)
        self.points.selected_only.setEnabled(loaded and not busy and
                                             (self.review.only_checked or page.get("checked_count", 0) > 0))
        self.export_panel.update_page(page, busy)

    def _update_actions(self):
        busy = self.closing or self.job is not None and not self.job.quiet
        loaded = self.review.session is not None
        project = self.project
        allowed = self.identity is None or self.identity["can_scan"]
        self._update_selection_actions()
        project.browse.setVisible(loaded)
        show_rescan = loaded or (bool(self.project_path) and not busy)
        project.scan.setVisible(show_rescan)
        project.action_divider.setVisible(show_rescan)
        for item in (project.browse, self.points.open_project, self.points.open_result, self.points.rules):
            item.setEnabled(not busy)
        project.scan.setEnabled(not busy and bool(self.project_path) and allowed)
        self.commands.scan_scope.setEnabled(project.scan.isEnabled())
        project.tree.setEnabled(loaded and not busy)
        self.points.filters.setEnabled(loaded and not busy)
        self.points.filters.setChecked(not self.points.filter_panel.isHidden())
        self.points.filter_panel.setEnabled(loaded and not busy)
        if not busy and not self.points.filter_panel.isHidden():
            self.points.filter_panel.set_conditions(self.review.filters)
        self.points.selected_only.setChecked(self.review.only_checked)
        self.points.query.setEnabled(loaded)
        self.points.table.enable_selection(loaded and not busy)
        self.points.export.setEnabled(loaded and self.has_members and not busy)
        block_plc, number = (self.review.filters.get(key) for key in ("block_plc", "db_number"))
        blocks = self.catalog.get("blocks", ())
        block = next((item for item in blocks if (item["plc"], item["db_number"]) == (block_plc, number)), None)
        if not number and len(blocks) == 1:
            block = blocks[0]
        self.project.select_block(block)
        self.points.set_block(block, self._empty_scope())
        activity_path = self.job.activity_path if self.job is not None else None
        project_path = self.identity["path"] if self.identity else self.project_path
        self.title.set_project(activity_path or self.result_path or project_path)
        self.status.version.setVisible(bool(self.status.version.text()) and not activity_path)
        self.status.label.setVisible(not activity_path)
        self.status.cancel.setVisible(busy and self.cancellable and not activity_path)
        cancelling = self.job is not None and self.job.stopped.is_set()
        can_cancel = busy and self.cancellable and not cancelling
        self.status.cancel.setEnabled(can_cancel)
        self.points.busy_page.cancel.setEnabled(can_cancel)
        stage = self.job.stage if self.job is not None else ""
        self.points.show_activity("正在取消" if cancelling else stage, activity_path)

    def _set_project_path(self, path):
        if path == self.project_path:
            return
        self.project_path = path
        self.identity = self.blocks = None
        self.project.scan.setToolTip(path)
        if self.review.session is None:
            self.status.set_version(None)
        self._update_actions()

    def _pick_project(self, path):
        self._set_project_path(path)
        self._scan()

    def choose_project_path(self):
        value, accepted = QInputDialog.getText(self, tr("选择 PLC 工程"), tr("工程文件或目录"), text=self.project_path)
        if accepted and (path := value.strip().strip('"')):
            self._pick_project(path)

    def _identify(self, after=None):
        path = self.project_path
        if not path:
            return

        def identified(identity):
            self.identity = identity
            if difference := identity.get("source_difference"):
                if not self._confirm_source(difference):
                    if self.review.session is None:
                        self.status.report("已取消读取异名工程")
                    else:
                        self._report_review()
                    return
            if self.review.session is None:
                self.status.set_version(identity["project_version"])
            if identity["can_scan"]:
                self.status.report("待扫描 · {name}", name=Path(identity["path"]).name)
            else:
                self.status.report("此版本暂未开放扫描")
            if after and identity["can_scan"]:
                after(identity)

        self.perform(lambda job: self.engine.json(job, "identify-project", path), identified,
                     "正在识别工程", cancellable=True, activity_path=path)

    def _confirm_source(self, source):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("核对工程来源"))
        box.setText(tr("入口名与库内工程名不同"))
        box.setInformativeText(tr(
            "入口名　{entry_name}\n库内名　{database_name}\n{path}\n\n"
            "请核对同目录的 System 数据库。继续后只读取所选范围，结果保留名称差异，在线测试不会自动使用这些点位。",
            **source))
        proceed = box.addButton(tr("只读查看"), QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(tr("取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        confirmed = box.clickedButton() == proceed
        box.deleteLater()
        return confirmed

    @staticmethod
    def _selection_args(identity):
        if source := identity.get("source_difference"):
            return identity["path"], "--confirmed-source", json.dumps(source, ensure_ascii=False)
        return (identity["path"],)

    def open_path(self, path):
        self.title.pages.setCurrentIndex(0)
        if Path(path).suffix.lower() == ".sqlite" and not Path(path).is_dir():
            self._open_source(path)
        else:
            self._pick_project(str(path))

    def _scan(self):
        self._identify(self._choose_plc)

    def _choose_plc(self, identity):
        def choose(names):
            if len(names) == 1:
                self._open_project(identity)
            elif not names:
                self.status.report("工程内未找到 PLC")
            else:
                self._update_actions()
                if self.ready_status:
                    self._report_review()
                else:
                    self.status.report("待扫描 · {name}", name=Path(identity["path"]).name)
                dialog = PlcDialog(self, names)
                if dialog.exec():
                    self._open_project(identity, dialog.plc)
                dialog.deleteLater()

        self.perform(lambda job: self.engine.json(job, "project-plcs", *self._selection_args(identity)), choose,
                     "正在识别 PLC", cancellable=True, activity_path=identity["path"])

    def _open_project(self, identity, plc=None):
        blocks = self.blocks
        if plc is not None and blocks:
            blocks = [block for block in blocks if block["plc"] == plc]
            if not blocks:
                self.status.report("当前扫描范围未包含 {plc} 的数据块，请重新选择 PLC 或调整扫描范围", plc=plc)
                return
        options = dict(blocks=blocks, plc=plc, standard_only=False, rules=self.review.rules)
        if source := identity.get("source_difference"):
            options["confirmed_source"] = source
        self._open_source(identity["path"], options)

    def _empty_scope(self):
        if not self.catalog.get("blocks"):
            return "当前范围内没有数据块", ""
        if not self.verified_blocks:
            return "没有通过核验的块", "在项目树中选择带警告标记的块，查看具体原因。"
        if not self.has_members:
            return "已读取的块没有点位", ""
        return None

    def _report_review(self, message=""):
        total = len(self.catalog.get("blocks", ()))
        if message:
            self.status.report(message)
        elif self.verified_blocks < total:
            self.status.report("已读取 {read} / {total} 个块，点击警告标记查看原因",
                               read=self.verified_blocks, total=total)
        elif not total and self.catalog:
            self.status.report("当前范围内没有数据块")
        else:
            self.status.report(self.ready_status)

    def _open_source(self, path, options=None):
        def opened(scan):
            different_names = bool(scan.catalog.get("entry_name"))
            self.online_search.set_source(None if different_names else scan.session)
            changed_source = different_names or (bool(self.result_path) and Path(path).resolve() != Path(self.result_path).resolve())
            if changed_source:
                self.online_clipboard.reset_source()
            self.online.reset_catalog(clear_connections=changed_source)
            self.review.rules = read_rules(scan.rules) if scan.rules else defaults()
            self.catalog = scan.catalog
            blocks = self.catalog["blocks"]
            self.verified_blocks = sum(not block.get("unsupported_reason") for block in blocks)
            self.has_members = any(block["member_count"] for block in blocks)
            self.project.set_catalog(self.catalog)
            self.review.open(scan, scan.view)
            self.result_path = path
            if options is None:
                self._set_project_path("")
            self.status.set_version(scan.catalog.get("project_version"))
            self.ready_status = scan.catalog.get("metadata_note") or ("扫描完成" if options is not None else "结果已加载")
            self._report_review()

        self.perform(lambda job: self.engine.open(job, path, options), opened,
                     "正在扫描" if options is not None else "正在加载结果", cancellable=True,
                     activity_path=path)

    def _choose_scope(self):
        def open_tree(identity):
            def choose(catalog):
                self._update_actions()
                dialog = ScopeDialog(self, catalog, self.blocks)
                if dialog.exec():
                    self.blocks = dialog.selection
                self._report_review()

            self.perform(lambda job: self.engine.json(job, "scope", *self._selection_args(identity)), choose,
                         "正在读取项目树", cancellable=True, activity_path=identity["path"])

        self._identify(open_tree)

    def _edit_rules(self):
        dialog = RulesDialog(self, self.review.rules)
        if dialog.exec():
            self.review.rules = dialog.rules
            if self.review.session:
                self.review.run("apply")
            else:
                self.status.report("规则已设置")

    def choose_result(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("加载结果"), "", SQLITE)
        if path:
            self.open_path(path)

    def write_result(self, scope, extension=None):
        if self.review.session is None or not self.verified_blocks:
            return
        session = scope == "session"
        with QSignalBlocker(self.review.search):
            path = choose_output(self, session, scope=scope, extension=extension)
        query = self.points.query.text().strip()
        if query != self.review.query:
            self.review.search.start()
        if not path:
            return
        view = None
        if session or scope == "view":
            view = self.review.view_filter() | {"query": query}
        elif scope == "checked":
            view = {"only_checked": True}
        source = self.review.session.path
        self.perform(lambda job: write_output(self.engine, job, source, path, session=session, view=view),
                     lambda _: self.status.report("会话已保存 · {path}" if session else "已导出 · {path}", path=path),
                     "正在写入")

    def configuration(self, save):
        try:
            if save:
                settings = dict(projectPath=self.project_path, blocks=self.blocks, rules=self.review.rules)
                if save_configuration(self, settings):
                    self.status.report("配置已保存")
            elif settings := choose_configuration(self):
                self._set_project_path(settings.get("projectPath") or "")
                self.identity = None
                self.blocks = settings.get("blocks")
                self.review.rules = settings["rules"]
                self._update_actions()
                self.status.report("配置已读取")
        except (OSError, TypeError, ValueError) as error:
            QMessageBox.warning(self, tr("保存配置" if save else "读取配置"), str(error))

    def dragEnterEvent(self, event):
        if (self.job is None or self.job.quiet) and len(event.mimeData().urls()) == 1 and event.mimeData().urls()[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.open_path(event.mimeData().urls()[0].toLocalFile())
        event.acceptProposedAction()

    def closeEvent(self, event):
        self.online.set_active(False)
        if self.job or self.review.pending_picks or self.online.busy:
            if not self.closing:
                # A queued selection commit may need the reader held by the catalog search.
                self.online_search.set_source(None)
            self.closing = True
            self.online.setEnabled(False)
            self.points.table.enable_selection(False)
            if self.job and (self.job.quiet or self.cancellable):
                self.job.cancel()
            event.ignore()
        else:
            self.online_search.close()
            self.review.close()
            event.accept()
