import csv
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from ..files import write_output
from ..i18n import tr
from .filters import FIELDS
from .model import BATCH, PLC_COLUMN, batch_start, display_address


BLOCK_FIELDS = ("block_plc", "db_number")


class Pick(NamedTuple):
    page: dict
    low: int
    high: int
    picked: bool
    delta: int
    uncertain: bool


class Review(QObject):
    message = Signal(str)
    result_copied = Signal(str, object)
    catalog_changed = Signal()
    counts_changed = Signal()
    pick_finished = Signal(object)
    picks_idle = Signal()

    def __init__(self, panel, engine, perform):
        super().__init__(panel)
        self.panel, self.engine, self.perform = panel, engine, perform
        self.session = None
        self.page = {}
        self.query = ""
        self.only_checked = False
        self.filters = {}
        self.types = None
        self.plcs = []
        self.rules = {}
        self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="point-selection")
        self.pending_picks = {}
        self.pick_revision = 0
        self.reload_picks = False
        self.pick_error = ""
        self.pick_finished.connect(self._pick_finished)
        self.search = QTimer(self, interval=220, singleShot=True)
        self.search.timeout.connect(self._search)
        panel.query.textChanged.connect(lambda _text: self.search.start())
        panel.query.returnPressed.connect(self._search)
        self.viewport = QTimer(self, interval=0, singleShot=True)
        self.viewport.timeout.connect(self._load_view)
        panel.table.viewport_moved.connect(self._schedule_window)
        panel.table.pick.connect(self.pick)
        panel.table.toggle_all.connect(self.toggle_all)
        panel.filters.clicked.connect(self.toggle_filters)
        panel.filter_panel.changed.connect(self.apply_filters)
        panel.selected_only.clicked.connect(lambda: self.run("page", only_checked=not self.only_checked))

    def open(self, scan, view=None):
        if self.session:
            self.session.close()
        self.session = scan.session
        self.plcs = sorted({block["plc"] for block in scan.catalog["blocks"] if block["member_count"]})
        self.panel.table.setColumnHidden(PLC_COLUMN, len(self.plcs) < 2)
        view = view or {}
        self.filters = {key: view[key] for key in (*FIELDS, *BLOCK_FIELDS) if key in view}
        self.types = None
        self.panel.show_filters(False)
        query = view.get("query", "")
        self.panel.set_query(query)
        self.search.stop()
        self._display_page(scan.page, query, view.get("only_checked", False))

    def close(self):
        self.writer.shutdown(wait=True)
        if self.session:
            self.session.close()

    def view_filter(self):
        return dict(query=self.query, only_checked=self.only_checked, **self.filters)

    def toggle_filters(self):
        if not self.session:
            return
        controls = self.panel.filter_panel
        if not controls.isHidden():
            self.panel.show_filters(False)
            return

        def show(types):
            self.types = types
            controls.populate(types, self.plcs)
            controls.set_conditions(self.filters)
            self.panel.show_filters(True)
            self.message.emit("")

        if self.types is None:
            self.perform(lambda job: self.session.review(self.engine, job, action="types"), show, "正在读取数据类型")
        else:
            self.panel.show_filters(True)
            controls.set_conditions(self.filters)

    def apply_filters(self):
        conditions = {key: self.filters[key] for key in BLOCK_FIELDS if key in self.filters}
        conditions.update(self.panel.filter_panel.conditions())
        if conditions != self.filters:
            self.run("page", filters=conditions)

    def select_block(self, block):
        conditions = {key: value for key, value in self.filters.items() if key not in BLOCK_FIELDS}
        if block:
            conditions.update(block_plc=block["plc"], db_number=block["db_number"])
        if conditions != self.filters:
            self.run("page", filters=conditions)

    def _search(self):
        self.search.stop()
        if self.session and self.panel.query.text().strip() != self.query:
            self.run("page")

    def _cancel_search(self):
        self.search.stop()
        self.panel.set_query(self.query)

    def pick(self, low, high, pressed):
        if not self.session or not self.panel.table.selection_enabled:
            return
        model = self.panel.model
        if not (0 <= low <= high < model.total and 0 <= pressed < model.total):
            model.preview_selection(None)
            return
        if self.panel.query.text().strip() != self.query:
            model.preview_selection(None)
            self.run("page")
            return
        row = model.member(pressed)
        checked = self.page["matched_checked"]
        uniform = not self.pending_picks and checked in (0, model.total)
        pending_unknown = any(pick.uncertain for pick in self.pending_picks.values())
        uncertain = not self.only_checked and (pending_unknown or (row is None and not uniform))
        picked = not (row["picked"] if row else self.only_checked or checked == model.total)
        ids, delta = model.pick_cached(low, high, picked)
        model.preview_selection(None)
        length = high - low + 1
        if self.only_checked:
            delta = -length
            model.remove_span(low, high)
            self.panel.table.reset_selection()
            self.page["total"] = model.total
            self._schedule_window()
        elif uniform:
            missing = length - len(ids)
            delta += missing * (int(picked) - int(checked == model.total))
        elif row is None and low <= pressed <= high:
            delta += 1 if picked else -1
        self.page["checked_count"] += delta
        self.page["matched_checked"] += delta
        self.pick_revision += 1
        session, filters = self.session, self.view_filter()
        before = self.last_pick()

        def commit():
            if before is not None:
                before.result()
            if len(ids) == length and not uncertain:
                session.review(self.engine, None, action="pick_ids", ids=ids, picked=picked, **filters)
                return None
            value = picked
            if uncertain:
                first = session.review(self.engine, None, action="window", skip=pressed, take=1, **filters)
                value = not first["rows"][0]["picked"]
            summary = session.review(self.engine, None, action="pick_range", range_start=low,
                                     range_end=high, picked=value, take=1, **filters)
            return summary, value

        future = self.writer.submit(commit)
        self.pending_picks[future] = Pick(self.page, low, high, picked, delta, uncertain)
        future.add_done_callback(self.pick_finished.emit)
        self._show_counts()

    def last_pick(self):
        return next(reversed(self.pending_picks), None)

    def _show_counts(self):
        self.panel.show_page(self.page, self.only_checked, self.filters)
        self.counts_changed.emit()

    def _pick_finished(self, future):
        pick = self.pending_picks.pop(future)
        error = future.exception()
        if pick.page is self.page:
            if error is not None:
                self.reload_picks = True
                self.pick_error = str(error)
                self.message.emit(str(error))
            elif (result := future.result()) is not None:
                summary, actual = result
                later = [p for p in self.pending_picks.values() if p.page is self.page]
                if actual != pick.picked:
                    model = self.panel.model
                    model.pick_cached(pick.low, pick.high, actual)
                    for p in later:
                        model.pick_cached(p.low, p.high, p.picked)
                for key in ("checked_count", "matched_checked"):
                    self.page[key] = summary[key] + sum(p.delta for p in later)
                self._show_counts()
        if not self.pending_picks:
            self.picks_idle.emit()

    def toggle_all(self):
        if not self.session or not self.page["total"]:
            return
        if self.panel.query.text().strip() != self.query:
            self.run("page")
            return
        self.run("uncheck_matches" if self.page["matched_checked"] == self.page["total"] else "check_all")

    def delete(self):
        if not self.page.get("checked_count"):
            return
        if QMessageBox.question(self.panel, tr("删除已选"),
                                tr("删除 {count:,} 个点位？可在「编辑」中恢复。", count=self.page["checked_count"])) == QMessageBox.StandardButton.Yes:
            self.run("delete")

    def copy_checked(self):
        if not self.page.get("checked_count"):
            return
        source = self.session.path
        fields = ["symbolicAddress", "absoluteAddress", "offset", "dataType", "alarm", "trend"]
        if not self.panel.table.isColumnHidden(PLC_COLUMN):
            fields.insert(0, "plcName")

        def collect(job):
            text = StringIO(newline="")
            writer = csv.writer(text, dialect="excel-tab")
            with TemporaryDirectory(prefix="MingcedarCopy-") as folder:
                path = Path(folder) / "checked.csv"
                write_output(self.engine, job, source, path, view={"only_checked": True})
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    for row in csv.DictReader(stream):
                        job.check()
                        row["absoluteAddress"] = display_address(row["absoluteAddress"], row["dataType"])
                        row["offset"] = f'{row["ioOffset"]}.{row["bitOffset"] or "0"}' if row["ioOffset"] else ""
                        writer.writerow([row[field] for field in fields])
            return text.getvalue().removesuffix("\r\n")

        def copied(text):
            self.copy_result(text)
            self.message.emit("")

        self.perform(collect, copied, "正在复制已勾选行", cancellable=True)

    def copy_result(self, text, row=None):
        QApplication.clipboard().setText(text)
        self.result_copied.emit(text, row)

    def run(self, action, *, only_checked=None, filters=None, preserve_position=False):
        if not self.session:
            return
        self.search.stop()
        query = self.panel.query.text().strip()
        only = self.only_checked if only_checked is None else only_checked
        filters = self.filters if filters is None else filters
        if action in ("apply", "restore", "delete", "uncheck_all"):
            only = False
        keep = not only and not self.only_checked and query == self.query and action in (
            "check_all", "uncheck_all", "uncheck_matches")
        model, table = self.panel.model, self.panel.table
        start = batch_start(max(0, table.rowAt(0))) if keep or preserve_position else 0
        scroll = table.verticalScrollBar().value() if preserve_position else 0
        request = dict(action=action, query=query, only_checked=only, skip=start, take=BATCH, **filters)
        if action == "apply":
            request["rules"] = self.rules
        session = self.session

        def done(page):
            self.filters = filters
            update = None
            if keep:
                update = (0, model.total - 1, action == "check_all")
            self._display_page(page, query, only, update)
            if preserve_position:
                table.verticalScrollBar().setValue(scroll)
            text = {"apply": "规则已应用", "restore": "已恢复全部点位", "delete": "已删除所选点位"}.get(action, "")
            if text:
                self.catalog_changed.emit()
            self.message.emit(self.pick_error or text)
            self.pick_error = ""

        self.perform(lambda job: session.review(self.engine, job, **request), done,
                     "正在搜索" if action == "page" else "正在更新点位",
                     cancellable=action == "page", on_cancel=self._cancel_search if action == "page" else None)

    def _display_page(self, page, query, only, update=None):
        self.page, self.query, self.only_checked = page, query, only
        self.reload_picks = False
        model = self.panel.model
        if update is None:
            self.panel.table.reset_selection()
            model.reset(page)
            self.panel.table.scrollToTop()
        else:
            model.update_selection(page, *update)
        self.panel.show_page(page, only, self.filters)

    def _window(self, job, start):
        return self.session.review(self.engine, job, action="window", skip=start, take=BATCH, **self.view_filter())

    def _schedule_window(self):
        if not self.viewport.isActive():
            self.viewport.start()

    def _load_view(self):
        model, table = self.panel.model, self.panel.table
        if not self.session or not model.total or not table.isVisible():
            return
        first = max(0, table.rowAt(0))
        last = table.rowAt(max(0, table.viewport().height() - 2))
        last = model.total - 1 if last < 0 else last
        pages = list(range(batch_start(first), batch_start(last) + BATCH, BATCH))
        # Fetch the adjacent page about two screens before it becomes visible.
        margin = 2 * (last - first + 1)
        if pages[-1] + BATCH < model.total and last + margin >= pages[-1] + BATCH:
            pages.append(pages[-1] + BATCH)
        if pages[0] > 0 and first - margin < pages[0]:
            pages.append(pages[0] - BATCH)
        start = next((offset for offset in pages if offset not in model.pages or offset in model.partial), None)
        if start is None:
            return

        revision = self.pick_revision

        def done(page):
            if revision == self.pick_revision:
                model.window(page)
            self.viewport.start()

        self.perform(lambda job: self._window(job, start), done, "", quiet=True)
