import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtWidgets import QFileDialog, QMessageBox

from .i18n import tr
from .session_view import save_view


SQLITE = "SQLite (*.sqlite)"
FORMATS = {SQLITE: ".sqlite", "Excel (*.xlsx)": ".xlsx", "CSV (*.csv)": ".csv", "JSON (*.json)": ".json"}
EXPORT_TITLES = {"included": "导出全部保留点位", "view": "导出当前视图", "checked": "导出已勾选点位"}


def choose_output(parent, session, *, scope="included", extension=None):
    title = tr("保存结果会话" if session else EXPORT_TITLES[scope])
    name = tr("扫描会话" if session else "DB点位") + datetime.now().strftime("-%Y%m%d-%H%M%S")
    formats = {SQLITE: ".sqlite"} if session else FORMATS
    selected_filter = next((label for label, suffix in formats.items() if suffix == extension), "")
    while True:
        chosen, selected = QFileDialog.getSaveFileName(parent, title, name, ";;".join(formats), selected_filter,
                                                       options=QFileDialog.Option.DontConfirmOverwrite)
        if not chosen:
            return None
        path = Path(chosen.rstrip("."))
        if not path.suffix:
            path = path.with_suffix(formats.get(selected, ".sqlite"))
        if path.suffix.lower() not in formats.values():
            name = str(path)
            QMessageBox.warning(parent, title, tr("仅支持 {formats} 格式。", formats=", ".join(formats.values())))
            continue
        if not path.exists():
            return path
        replace = QMessageBox.question(
            parent, tr("替换文件"), tr("替换现有文件「{name}」？", name=path.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if replace == QMessageBox.StandardButton.Yes:
            return path
        name = str(path)


def write_output(engine, job, source, path, *, session=False, view=None):
    path = Path(path)
    staged = path.with_name(f".scan-{uuid4().hex}{path.suffix}")
    try:
        if session:
            engine.run(job, "export", source, staged)
            save_view(staged, view or {})
        else:
            command = "review-export" if path.suffix.lower() == ".sqlite" else "review-file"
            if view:
                with TemporaryDirectory(prefix="MingcedarExport-") as folder:
                    spec = Path(folder) / "view.json"
                    spec.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
                    engine.run(job, command, source, staged, spec)
            else:
                engine.run(job, command, source, staged)
        job.check()
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
